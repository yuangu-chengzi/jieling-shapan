# -*- coding: utf-8 -*-
"""Redis 连接（限流 / 进度 / 缓存共用一套配置）。

没配 `JIELING_REDIS_HOST` 或连不上就返回 None —— 调用方自己决定是降级
还是跳过。**不要把 Redis 变成主流程的硬依赖**：演示时它是加分项，不是命门。
"""

from __future__ import annotations


def connect(env: dict[str, str], *, timeout: float = 2.0):
    """按 .env 建一个 Redis 客户端；没配或连不上返回 None。"""
    host = (env.get("JIELING_REDIS_HOST") or "").strip()
    if not host:
        return None
    import redis

    port = int(env.get("JIELING_REDIS_PORT") or 6379)
    db = int(env.get("JIELING_REDIS_DB") or 0)
    password = env.get("JIELING_REDIS_PASSWORD") or None
    client = redis.Redis(
        host=host, port=port, db=db, password=password,
        decode_responses=True,
        socket_timeout=timeout, socket_connect_timeout=timeout,
    )
    client.ping()
    return client
