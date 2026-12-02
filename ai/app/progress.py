# -*- coding: utf-8 -*-
"""推演进度广播（P4）—— 关掉页面再回来，还知道「谁正在说」。

## 为什么在 Redis 里

前端连的是 Java；这一步可能落在**另一个 Python worker** 上。
进度放进程里，换个 worker 就查不到。Redis Hash 天然被所有 worker 共享：

    jieling:progress:{neg_id}
      status      running / interrupted / done / error
      speaker     谁在说
      round       第几轮
      speech      到目前为止的整句话（流式时约 0.4 秒更新一次）
      updated_at  最后更新时间
      message     失败信息（status=error 时）

## 纪律

- **不是业务真相**：进度只是「屏幕正在显示什么」，落库仍然走 Java。
- TTL 600 秒，自己会过期；不需要清理任务。
- Redis 不可用时**静默跳过** —— 进度是锦上添花，不能拖垮推演。
"""

from __future__ import annotations

import logging
import time

log = logging.getLogger(__name__)

KEY = "jieling:progress:{neg_id}"
#: 敏感度扫描（P6）单独一把 key —— 它和「本场推演走到哪」是两件事。
#: 写同一个 key 的话，扫描一开，主面板会误以为有一步在跑。
SCAN_KEY = "jieling:progress:scan:{neg_id}"
TTL_SECONDS = 600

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
        log.warning("进度广播不可用（Redis 连不上）：%s", exc)
        _client = None
        _next_retry = now + _RETRY_SECONDS
    return _client


def _key(neg_id: str, scan: bool = False) -> str:
    return (SCAN_KEY if scan else KEY).format(neg_id=neg_id)


def publish(neg_id: str, scan: bool = False, **fields) -> None:
    """写一次进度。`neg_id` 为空或 Redis 不可用时静默跳过。

    `scan=True` 写扫描专用的 key（P6），和本场推演的进度互不覆盖。
    """
    if not neg_id:
        return
    client = _redis()
    if client is None:
        return
    data = {k: str(v) for k, v in fields.items() if v is not None}
    data["updated_at"] = f"{time.time():.3f}"
    try:
        client.hset(_key(neg_id, scan), mapping=data)
        client.expire(_key(neg_id, scan), TTL_SECONDS)
    except Exception as exc:  # noqa: BLE001
        log.debug("写进度失败：%s", exc)


def get(neg_id: str, scan: bool = False) -> dict | None:
    """读进度。没有记录返回 None。"""
    if not neg_id:
        return None
    client = _redis()
    if client is None:
        return None
    try:
        data = client.hgetall(_key(neg_id, scan))
    except Exception:  # noqa: BLE001
        return None
    return data or None


def clear(neg_id: str, scan: bool = False) -> None:
    client = _redis()
    if client is None:
        return
    try:
        client.delete(_key(neg_id, scan))
    except Exception:  # noqa: BLE001
        pass
