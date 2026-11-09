# -*- coding: utf-8 -*-
"""
华为云 MaaS 客户端。

⚠️ 实测约束（docs/Phase0-发现记录.md D1 / D6）：
  - 限流 1 request/second，并发只会 429
  - 11 个模型只有 deepseek-v4-flash 能调
  - 单次调用 p50 ≈ 7 秒

所以这里**串行 + 节流 + 429 重试**，不做并发。想做异步批次是上层的事，
这一层只保证「不把请求打爆」。
"""

from __future__ import annotations

import json
import os
import pathlib
import threading
import time
import urllib.error
import urllib.request

DEFAULT_MIN_INTERVAL = 1.15

#: ⚠️ **不用系统代理**。实测（2026-11-09）本机有个 127.0.0.1:33210 的代理：
#:   · 向量服务：走代理 8 条 7.03 秒，直连 0.85 秒（差 8 倍）
#:   · 对话模型：走代理直接 ConnectionError，直连 3.05 秒
#: 之前「模型慢」有一部分是这个代理造成的，不是模型本身。
#: 只在这个客户端里绕开，不影响系统其它程序。
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
MAX_RETRIES = 3


class LLMError(RuntimeError):
    pass


def load_env(path: str | os.PathLike | None = None) -> dict[str, str]:
    """从 .env 读配置。不打印、不记录任何值。"""
    root = pathlib.Path(__file__).resolve().parents[2]
    env_path = pathlib.Path(path) if path else root / ".env"
    env: dict[str, str] = {}
    if not env_path.exists():
        return env
    for line in env_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip()
    return env


class MaaSClient:
    def __init__(self, base_url: str, api_key: str, model: str,
                 min_interval: float = DEFAULT_MIN_INTERVAL, timeout: int = 120):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.min_interval = min_interval
        self.timeout = timeout
        self._lock = threading.Lock()
        self._last = 0.0
        self.calls = 0
        self.retries = 0

    @classmethod
    def from_env(cls, env_path: str | os.PathLike | None = None) -> "MaaSClient":
        env = load_env(env_path)
        missing = [k for k in ("JIELING_LLM_BASE_URL", "JIELING_LLM_API_KEY") if not env.get(k)]
        if missing:
            raise LLMError(f".env 缺少配置：{', '.join(missing)}")
        return cls(
            base_url=env["JIELING_LLM_BASE_URL"],
            api_key=env["JIELING_LLM_API_KEY"],
            model=env.get("JIELING_MODEL_PARTY") or "deepseek-v4-flash",
        )

    def _pace(self) -> None:
        with self._lock:
            gap = time.time() - self._last
            if gap < self.min_interval:
                time.sleep(self.min_interval - gap)
            self._last = time.time()

    def chat(self, system: str, user: str, *, temperature: float = 0.3,
             max_tokens: int = 1200, on_delta=None, on_reasoning=None) -> str:
        """调一次模型。

        `on_delta` 不为空时走**流式**：每收到一小段文本就回调一次，最后返回全文。
        **返回值和流式与否无关** —— 上层拿到的永远是完整字符串，
        所以校验、重试、解析这些逻辑一行都不用改。

        `on_reasoning` 收的是**思维链**的片段（模型的「想」和「写」是分开的两路）。

        ⚠️ **实测：起草方案时模型先想 17 秒，正文才出来。**
        只流 `content` 等于让用户盯着空屏 17 秒 —— 流式白做。
        所以思维链也要接出来，界面上至少能显示「正在思考」。

        ⚠️ 流式只在「**首字之前**」重试。已经吐出字了再重试，用户会看到
        同一句话说两遍 —— 宁可这一轮失败，也别让它看起来像模型结巴。
        """
        body = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        stream = on_delta is not None or on_reasoning is not None
        if stream:
            body["stream"] = True
        req = urllib.request.Request(
            self.base_url + "/chat/completions",
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": "Bearer " + self.api_key,
            },
            method="POST",
        )

        for attempt in range(MAX_RETRIES + 1):
            self._pace()
            self.calls += 1
            try:
                with _OPENER.open(req, timeout=self.timeout) as resp:
                    if stream:
                        return _read_sse(resp, on_delta, on_reasoning)
                    payload = json.load(resp)
                return payload["choices"][0]["message"]["content"].strip()
            except urllib.error.HTTPError as exc:
                detail = exc.read()[:300].decode("utf-8", "replace")
                if exc.code == 429 and attempt < MAX_RETRIES:
                    self.retries += 1
                    time.sleep(1.5 * (attempt + 1))
                    continue
                raise LLMError(f"HTTP {exc.code}: {detail}") from exc
            except Exception as exc:  # noqa: BLE001
                raise LLMError(f"{type(exc).__name__}: {exc}") from exc

        raise LLMError("重试耗尽")


def _read_sse(resp, on_delta=None, on_reasoning=None) -> str:
    """读 SSE 流，拼成全文。

    实测（2026-10-27）：MaaS 支持 `stream: true`，返回 `text/event-stream`，
    **首字 0.6 秒**，整句 8 秒 —— 差 13 倍，这就是流式的全部价值。
    """
    parts: list[str] = []
    for raw in resp:
        line = raw.decode("utf-8", "replace").strip()
        if not line or line.startswith(":") or not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if data == "[DONE]":
            break
        try:
            obj = json.loads(data)
        except json.JSONDecodeError:
            continue          # 心跳/注释行，跳过即可，不必炸整场
        choices = obj.get("choices") or []
        if not choices:
            continue
        d = choices[0].get("delta") or {}
        # 思维链和正文分两路来，都叫 delta。**思维链不算正文**，
        # 拼进返回值会让 JSON 解析炸掉。
        think = d.get("reasoning_content")
        if think and on_reasoning is not None:
            on_reasoning(think)
        content = d.get("content")
        if content:
            parts.append(content)
            if on_delta is not None:
                on_delta(content)
    return "".join(parts).strip()


def parse_json(raw: str) -> dict:
    """剥掉可能出现的 ```json 围栏再解析。

    解析失败**不吞掉** —— 抛出来，让上层决定是重试还是标失败。
    Phase 0 的教训：静默降级会掩盖真正的 bug。
    """
    text = raw.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else text
        if text.rstrip().endswith("```"):
            text = text.rstrip()[:-3]
        if text.lstrip().startswith("json"):
            text = text.lstrip()[4:]
    return json.loads(text.strip())
