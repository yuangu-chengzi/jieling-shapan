# -*- coding: utf-8 -*-
"""Redis 连接（限流 / 进度 / 缓存共用一套配置）。

没配 `JIELING_REDIS_HOST` 或连不上就返回 None —— 调用方自己决定是降级
还是跳过。**不要把 Redis 变成主流程的硬依赖**：演示时它是加分项，不是命门。
"""

from __future__ import annotations

import logging

log = logging.getLogger(__name__)


def env_int(env, key: str, default: int) -> int:
    """读一个整数配置。写错了就用默认值 —— 一个错字不该让服务起不来。"""
    raw = env.get(key)
    if raw is None or str(raw).strip() == "":
        return default
    try:
        return int(str(raw).strip())
    except (TypeError, ValueError):
        log.warning("%s=%r 不是整数，用默认值 %s", key, raw, default)
        return default


def env_float(env, key: str, default: float) -> float:
    raw = env.get(key)
    if raw is None or str(raw).strip() == "":
        return default
    try:
        return float(str(raw).strip())
    except (TypeError, ValueError):
        log.warning("%s=%r 不是数字，用默认值 %s", key, raw, default)
        return default


def connect(env: dict[str, str], *, timeout: float = 2.0):
    """按 .env 建一个 Redis 客户端；没配或连不上返回 None。"""
    host = (env.get("JIELING_REDIS_HOST") or "").strip()
    if not host:
        return None
    import redis

    port = env_int(env, "JIELING_REDIS_PORT", 6379)
    db = env_int(env, "JIELING_REDIS_DB", 0)
    password = env.get("JIELING_REDIS_PASSWORD") or None
    client = redis.Redis(
        host=host, port=port, db=db, password=password,
        decode_responses=True,
        socket_timeout=timeout, socket_connect_timeout=timeout,
    )
    client.ping()
    return client
