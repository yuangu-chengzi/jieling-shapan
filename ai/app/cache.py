# -*- coding: utf-8 -*-
"""跨 worker 的小缓存（P4）—— 法条 / 类案检索结果。

为什么值得：检索本身是毫秒级，但**编码那个问题**要一次网络往返
（约 600ms）。同一个争点调解员会反复查，两个 worker 又各有一份内存缓存。
放 Redis 里，所有 worker 共享，重复查询直接零网络。

⚠️ 只缓存**确定性**的东西：检索结果只由（查询, top_k, 是否带判决结果）决定。
   预演、方案这些带模型的**不缓存** —— 同输入不同输出，缓存等于骗人。

Redis 不可用时静默跳过，主流程不受影响。
"""

from __future__ import annotations

import hashlib
import json
import logging
import time

log = logging.getLogger(__name__)

KEY = "jieling:cache:{ns}:{digest}"
TTL_SECONDS = 3600

_client = None
#: 上次连接失败的时间点。Redis 晚于 Python 启动时，别把失败缓存一辈子。
_next_retry = 0.0
_RETRY_SECONDS = 30.0


def _redis():
    global _client, _next_retry
    if _client is not None:
        return _client
    now = time.time()
    if now < _next_retry:
        return None
    try:
        from .llm import load_env
        from .redisconn import connect
        _client = connect(load_env())
    except Exception as exc:  # noqa: BLE001
        log.warning("检索缓存不可用（Redis 连不上）：%s", exc)
        _client = None
        _next_retry = now + _RETRY_SECONDS
    return _client


def _key(ns: str, payload: dict) -> str:
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True)
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]
    return KEY.format(ns=ns, digest=digest)


def get(ns: str, payload: dict):
    client = _redis()
    if client is None:
        return None
    try:
        raw = client.get(_key(ns, payload))
    except Exception:  # noqa: BLE001
        return None
    if raw is None:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return None


def put(ns: str, payload: dict, value, ttl: int = TTL_SECONDS) -> None:
    client = _redis()
    if client is None:
        return
    try:
        client.set(_key(ns, payload), json.dumps(value, ensure_ascii=False),
                   ex=ttl)
    except Exception as exc:  # noqa: BLE001
        log.debug("写缓存失败：%s", exc)


def clear(ns: str, payload: dict) -> None:
    client = _redis()
    if client is None:
        return
    try:
        client.delete(_key(ns, payload))
    except Exception:  # noqa: BLE001
        pass
