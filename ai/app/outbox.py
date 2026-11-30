# -*- coding: utf-8 -*-
"""结果 outbox（P4）—— Java 重启时，没来得及落库的那一句不丢。

## 为什么

正常链路是：Java 调 Python → Python 算完 → 结果回 Java → Java 落库。
如果结果已经算出来、**还没回到 Java** 时 Java 重启了，这一句就没了 ——
模型白跑、轮次对不上，调解员只能重来。

现在 Python 在返回**之前**先把结果写进 Redis：

    jieling:outbox:{neg_id} = {kind, turn_index, turn, outbox_id, ...}

Java 收到正常响应就落库、然后清掉 outbox；如果它没收到（重启了），
下次 `GET /api/negotiations/{id}` 会先读 outbox，把这一句补进 turnsJson。

## 不重复落库

outbox 带 `turn_index`：只有 `turns.size() == turn_index` 时才补。
Java 已经落过（size = index + 1）就只清 outbox，不追加。

## 边界

- **不是任务队列**：Java 挂了仍然不能发起新的一步；这里只保证「算出来的结果不丢」
- TTL **6 小时**（比 job 的 1 小时长得多）：outbox 要等的是「Java 什么时候回来」，
  job hash 只是前端轮询的窗口。两者语义不同，别用同一个 TTL。
- Redis 不可用时静默跳过 —— 和进度一样，不能拖垮主流程
"""

from __future__ import annotations

import json
import logging
import time
import uuid

log = logging.getLogger(__name__)

KEY = "jieling:outbox:{neg_id}"
#: ⚠️ 6 小时，不是 1 小时 —— 这里等的是「Java 什么时候重启回来」，
#:    而 job hash（1 小时）只是前端轮询窗口。语义不同，别抄同一个数。
TTL_SECONDS = 6 * 3600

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
        log.warning("结果 outbox 不可用（Redis 连不上）：%s", exc)
        _client = None
        _next_retry = now + _RETRY_SECONDS
    return _client


def _key(neg_id: str) -> str:
    return KEY.format(neg_id=neg_id)


def put(neg_id: str, payload: dict) -> str:
    """写一份结果，返回 outbox_id。没配 Redis 或 neg_id 为空返回空串。"""
    if not neg_id:
        return ""
    client = _redis()
    if client is None:
        return ""
    outbox_id = uuid.uuid4().hex[:12]
    data = {**payload, "outbox_id": outbox_id}
    try:
        client.set(_key(neg_id), json.dumps(data, ensure_ascii=False),
                   ex=TTL_SECONDS)
        return outbox_id
    except Exception as exc:  # noqa: BLE001
        log.debug("写 outbox 失败：%s", exc)
        return ""


def get(neg_id: str) -> dict | None:
    client = _redis()
    if client is None:
        return None
    try:
        raw = client.get(_key(neg_id))
    except Exception:  # noqa: BLE001
        return None
    if raw is None:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return None


def clear(neg_id: str, outbox_id: str = "") -> bool:
    """清掉结果。给了 outbox_id 就只在它匹配时清 —— 别误删新结果。"""
    client = _redis()
    if client is None:
        return False
    try:
        if outbox_id:
            current = get(neg_id)
            if current and current.get("outbox_id") != outbox_id:
                return False
        client.delete(_key(neg_id))
        return True
    except Exception:  # noqa: BLE001
        return False
