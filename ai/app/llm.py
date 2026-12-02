# -*- coding: utf-8 -*-
"""
华为云 MaaS 客户端。

⚠️ 实测约束（docs/Phase0-发现记录.md D1 / D6）：
  - 限流 1 request/second，并发只会 429
  - 11 个模型只有 deepseek-v4-flash 能调
  - 单次调用 p50 ≈ 7 秒

所以这一层只负责「不把请求打爆」：**Redis 分布式令牌桶**（所有 worker
共享 MaaS 的 1 次/秒配额）+ 429 重试；Redis 不可用时退回进程内节流。
并发批次仍是上层的事。
"""

from __future__ import annotations

import json
import logging
import os
import pathlib
import threading
import time
import urllib.error
import urllib.request

DEFAULT_MIN_INTERVAL = 1.15
log = logging.getLogger(__name__)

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
                 min_interval: float = DEFAULT_MIN_INTERVAL, timeout: int = 120,
                 thinking: bool = False, limiter=None, limiter_factory=None):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.min_interval = min_interval
        self.timeout = timeout
        #: 跨进程共享的令牌桶（P4）。None = 退回下面的进程内节流。
        self.limiter = limiter
        #: 首次连不上 Redis 时的重试入口 —— 不能永久退回进程内节流，
        #: 否则双 worker 会各自按 1 次/秒发，合计 2 次/秒撞 429。
        self._limiter_factory = limiter_factory
        self._limiter_next_try = 0.0
        self._limiter_down_until = 0.0
        #: 全局「先想再写」开关。**2026-11-19 起默认关。**
        #:
        #: 换到 deepseek-v4.1-flash-1017 之后，它的思考比旧模型长得多，
        #: 而且是英文长推导。实测：
        #:   · 起草方案 1800 个 token **全被思维链吃光**，正文为空
        #:     （finish_reason=length）—— 表现是「方案起草失败：JSON 解析失败」
        #:   · 推演一句 13.2 秒，一轮 26 秒，调解员体感就是「点一下等半天」
        #: 关掉之后起草从 34 秒降到 19 秒，且三份方案不再雷同（相似度 0.20–0.36）。
        #:
        #: 想开回来：`.env` 里写 JIELING_THINKING=1，不用改代码。
        self.thinking = thinking
        self._lock = threading.Lock()
        self._last = 0.0
        #: 同一时刻最多一个在飞（P4 复查）。速率是 Redis 令牌桶管，
        #: 并发是这里管；两个都不做，多个线程会间隔 1 秒一起等模型。
        self._inflight = threading.BoundedSemaphore(1)
        self.calls = 0
        self.retries = 0

    @classmethod
    def from_env(cls, env_path: str | os.PathLike | None = None) -> "MaaSClient":
        env = load_env(env_path)
        missing = [k for k in ("JIELING_LLM_BASE_URL", "JIELING_LLM_API_KEY") if not env.get(k)]
        if missing:
            raise LLMError(f".env 缺少配置：{', '.join(missing)}")
        think = (env.get("JIELING_THINKING") or "0").strip().lower()

        def make_limiter():
            from .ratelimit import limiter_from_env
            return limiter_from_env(env)

        limiter = None
        try:
            limiter = make_limiter()
        except Exception as exc:  # noqa: BLE001
            # 限流是保护，不是主流程 —— Redis 挂了也要能继续跑（单 worker 够用）
            log.warning("Redis 令牌桶初始化失败，退回进程内节流：%s", exc)
        return cls(
            base_url=env["JIELING_LLM_BASE_URL"],
            api_key=env["JIELING_LLM_API_KEY"],
            model=env.get("JIELING_MODEL_PARTY") or "deepseek-v4.1-flash-1017",
            thinking=think in ("1", "true", "yes", "on"),
            limiter=limiter,
            limiter_factory=make_limiter,
        )

    def _pace(self) -> None:
        # 首次没连上 Redis（limiter=None）：每 30 秒再建一次。
        # 不能永久退回进程内节流 —— 后起 Redis 时双 worker 会各发各的。
        if self.limiter is None and self._limiter_factory is not None:
            now = time.time()
            if now >= self._limiter_next_try:
                self._limiter_next_try = now + 30
                try:
                    self.limiter = self._limiter_factory()
                except Exception as exc:  # noqa: BLE001
                    log.warning("Redis 令牌桶仍不可用，30 秒后再试：%s", exc)
                if self.limiter is None:
                    log.debug("Redis 未配置或连不上，先用进程内节流")
                else:
                    log.info("Redis 令牌桶已连上，恢复跨进程限流")

        # 先走共享配额。多 worker 时这是唯一的真限流。
        if self.limiter is not None and time.time() >= self._limiter_down_until:
            try:
                waited = self.limiter.acquire()
                if waited >= 0.05:
                    # 多 worker 时「谁在排队」要能看见 —— 演示时这就是 DCS 的证据
                    log.info("等模型配额 %.2fs（Redis 令牌桶）", waited)
                return
            except Exception as exc:  # noqa: BLE001
                # 30 秒内不再重试，避免每个请求都先等一次连接超时
                self._limiter_down_until = time.time() + 30
                log.warning("Redis 令牌桶不可用，先退回进程内节流：%s", exc)
        with self._lock:
            gap = time.time() - self._last
            if gap < self.min_interval:
                time.sleep(self.min_interval - gap)
            self._last = time.time()

    def chat(self, system: str, user: str, *, temperature: float = 0.3,
             max_tokens: int = 1200, on_delta=None, on_reasoning=None,
             thinking: bool | None = None, retries: int | None = None) -> str:
        """调一次模型。

        `retries` 是**这一层**允许的 429 重试次数；None = 默认 MAX_RETRIES。
        上层的格式重试会传 0 —— 两层各重试一遍，最坏会变成 8 次调用。

        `on_delta` 不为空时走**流式**：每收到一小段文本就回调一次，最后返回全文。
        **返回值和流式与否无关** —— 上层拿到的永远是完整字符串，
        所以校验、重试、解析这些逻辑一行都不用改。

        `on_reasoning` 收的是**思维链**的片段（模型的「想」和「写」是分开的两路）。

        ⚠️ **实测：起草方案时模型先想 17 秒，正文才出来。**
        只流 `content` 等于让用户盯着空屏 17 秒 —— 流式白做。
        所以思维链也要接出来，界面上至少能显示「正在思考」。

        `thinking=False` 时关掉思维链。

        ⚠️ **2026-11-19 换模型后必须知道的事**：`deepseek-v4.1-flash-1017`
        比旧模型**想得久得多**。实测起草方案时 1800 个 token 的预算
        **全被思维链吃光**（`reasoning_tokens: 1800`），`content` 是空的，
        `finish_reason: "length"` —— 表现为「方案起草失败：JSON 解析失败」。
        它思考时写的是英文长推导，正文一个字都没轮到。

        两个办法：把 max_tokens 开大，或者 `thinking=False`。
        能不能关，看 `docs/换模型-2026-11-19.md` 里量出来的结果。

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
        if not (self.thinking if thinking is None else thinking):
            # 实测：加上这句 reasoning_tokens 归零（不加是 49，加了是 0）
            body["thinking"] = {"type": "disabled"}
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

        # ⚠️ 速率用令牌桶，**并发用信号量** —— 两个管的是不同的事：
        #    令牌桶保证「每秒最多发起 1 次」，信号量保证「同一时刻最多 1 个在飞」。
        #    进程内有效；跨进程的发起速率仍然由 Redis 桶兜底。
        budget = MAX_RETRIES if retries is None else max(0, int(retries))
        with self._inflight:
            for attempt in range(budget + 1):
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
                    if exc.code == 429 and attempt < budget:
                        self.retries += 1
                        log.info("模型 429，第 %d 次重试（%.1fs 后）",
                                 attempt + 1, 1.5 * (attempt + 1))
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
