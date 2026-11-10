# -*- coding: utf-8 -*-
"""华为云 bge-reranker-v2-m3 重排。

## 它解决什么

BM25 和向量都是**双塔**：query 和 doc 各自编码，最后算个相似度。
重排是**交叉编码**：把 query 和 doc 拼在一起过一遍模型，能看懂"这两个
东西到底在不在说同一件事"。

所以它擅长的是**精排**——把已经召回上来的 20 条重新排一遍。
⚠️ **它不负责召回**：目标条不在候选池里，重排一点用都没有。

实测（2026-11-09）：
  「邻居在公共过道装了扇铁门」目标在第 14 名 → 重排能救
  「小区里有人加盖了一层，没人管」根本不在前 20 → 重排救不了

## ⚠️ 冷启动会返回越界分数

第一次调用时见过 `relevance_score = 1.806`（正常是 0~1），而且把完全
不相干的文档排到了第一。同一请求再调一次就正常了。

所以这里做两件事：
1. 校验分数必须落在 [0, 1]，越界就重试；
2. 重试还不行就**放弃重排、保持原顺序** —— 宁可用没重排的结果，
   也不能让一个抽风的重排把正确答案踢出去。
"""

from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.llm import load_env  # noqa: E402

#: 和对话/向量同一个网关，但路径又不一样：`/v1/rerank`
RERANK_URL = "https://api.modelarts-maas.com/v1/rerank"
MODEL = "bge-reranker-v2-m3"


class RerankError(RuntimeError):
    pass


#: ⚠️ 限流：**20000 tokens/分钟**（实测 HTTP 429 报的原文）。
#: 一次重排 10 条 ≈ 500 tokens，连着跑十几个查询就会撞上。
#: 撞上之后有的成功、有的失败退回原顺序 —— 表现为**同一份评测两次跑出不同结果**，
#: 很容易被误当成「模型不稳定」。其实是我们把配额打爆了。
_MIN_INTERVAL = 1.2
_lock = threading.Lock()
_last = 0.0

#: 复用连接：每次新建 Session 要多一次 TCP + TLS 握手
_SESSION = requests.Session()
_SESSION.trust_env = False


def _pace() -> None:
    global _last
    with _lock:
        gap = time.time() - _last
        if gap < _MIN_INTERVAL:
            time.sleep(_MIN_INTERVAL - gap)
        _last = time.time()


def rerank(query: str, documents: list[str], *, retries: int = 3,
           timeout: int = 60) -> list[tuple[int, float]] | None:
    """按相关度重排，返回 [(原下标, 分数)]，**已按分数从高到低排好**。

    失败返回 None —— 调用方保持原顺序即可，不要让重排的故障变成检索的故障。
    """
    if not documents:
        return []
    session = _SESSION      # 复用连接，别每次新建

    last = ""
    for attempt in range(retries):
        try:
            _pace()
            r = session.post(
                RERANK_URL,
                headers={"Authorization": "Bearer " + load_env()["JIELING_LLM_API_KEY"],
                         "Content-Type": "application/json"},
                json={"model": MODEL, "query": query, "documents": documents},
                timeout=timeout, verify=False,
                proxies={"http": None, "https": None})
            if r.status_code == 429:
                # 撞限流要等久一点 —— 令牌是按分钟窗口恢复的，退避 1.5s 没用
                last = "HTTP 429 限流"
                time.sleep(8)
                continue
            if r.status_code != 200:
                last = f"HTTP {r.status_code}: {r.text[:160]}"
                raise RerankError(last)
            results = r.json().get("results") or []
            if len(results) != len(documents):
                last = f"返回 {len(results)} 条，传了 {len(documents)} 条"
                raise RerankError(last)
            pairs = [(int(x["index"]), float(x["relevance_score"])) for x in results]
            # ⚠️ 冷启动时见过 1.806 这种越界分数，而且排序是乱的
            if any(s < 0 or s > 1 for _, s in pairs):
                last = f"分数越界（冷启动），最大值 {max(s for _, s in pairs):.2f}"
                raise RerankError(last)
            return sorted(pairs, key=lambda kv: kv[1], reverse=True)
        except Exception as exc:  # noqa: BLE001
            last = last or f"{type(exc).__name__}: {exc}"
            if attempt < retries - 1:
                time.sleep(1.5 * (attempt + 1))
    print(f"  ⚠️ 重排不可用，保持原顺序：{last}")
    return None
