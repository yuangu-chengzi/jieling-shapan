# -*- coding: utf-8 -*-
"""分布式令牌桶 —— MaaS 限流 1 请求/秒，配额必须所有 worker 共享。

## 为什么需要它（P4 的硬理由）

原来 `MaaSClient._pace` 的节流状态存在**进程自己**里（`self._last`）。
一个进程时够用；一旦开两个 worker，两边各按 1 次/秒发，
**合计就是 2 次/秒**，必然撞 429。

现在配额放在 Redis 里，所有 worker 读同一个桶。取时间、补令牌、扣令牌、
写回四步在**一个 Lua 脚本**里完成 —— 不会有两个 worker 同时读到「还有令牌」。

## 本地 / 线上

- 本地：Memurai（Redis 7.2 兼容）跑在 `127.0.0.1:6379`
- 线上：华为云 DCS，只改连接串（`JIELING_REDIS_HOST` 等）

## 降级

Redis 连不上时**退回进程内节流**，主流程不停 —— 单 worker 行为和以前一样；
多 worker 时会退化，日志里会明确喊一声。降级后 30 秒内不再重试，
避免每个请求都先等一次连接超时。
"""

from __future__ import annotations

import logging
import time

try:
    from redis.exceptions import NoScriptError
except ImportError:  # pragma: no cover - redis-py 不在时仍能 import 本模块
    class NoScriptError(Exception):
        pass

log = logging.getLogger(__name__)

#: 所有 worker、所有案子共用一把配额 —— MaaS 的 1 次/秒是账号级的。
KEY = "jieling:rate:maas"

# 令牌桶。TIME 用 Redis 服务端时钟，避免两个 worker 的机器时钟差。
_SCRIPT = """
local key = KEYS[1]
local rate = tonumber(ARGV[1])
local capacity = tonumber(ARGV[2])
local t = redis.call('TIME')
local now = tonumber(t[1]) + tonumber(t[2]) / 1000000

local data = redis.call('HMGET', key, 'tokens', 'ts')
local tokens = tonumber(data[1])
local ts = tonumber(data[2])
if tokens == nil then tokens = capacity end
if ts == nil then ts = now end

local delta = now - ts
if delta < 0 then delta = 0 end
tokens = math.min(capacity, tokens + delta * rate)

local got = 0
local wait = 0
if tokens >= 1 then
    tokens = tokens - 1
    got = 1
else
    wait = (1 - tokens) / rate
end

redis.call('HSET', key, 'tokens', tostring(tokens), 'ts', tostring(now))
redis.call('PEXPIRE', key, 60000)
return {got, tostring(wait)}
"""


class RedisTokenBucket:
    """跨进程共享的令牌桶。

    `client` 传 redis.Redis 实例（测试里可以传假的）。
    """

    def __init__(self, client, *, rate: float = 1.0, capacity: float = 1.0,
                 key: str = KEY):
        if rate <= 0:
            raise ValueError("rate 必须 > 0")
        self.client = client
        self.rate = float(rate)
        self.capacity = max(1.0, float(capacity))
        self.key = key
        self._sha = self.client.script_load(_SCRIPT)
        #: 上一次 acquire 实际等了多久（日志/测试用）
        self.last_wait = 0.0

    def acquire(self, timeout: float = 60.0) -> float:
        """拿一个令牌。拿不到就按服务端算的 wait 睡；返回实际等待秒数。"""
        start = time.monotonic()
        deadline = start + timeout
        while True:
            try:
                got, wait = self.client.evalsha(
                    self._sha, 1, self.key, self.rate, self.capacity)
            except NoScriptError:
                # Redis 重启后脚本缓存没了，重新加载再试
                self._sha = self.client.script_load(_SCRIPT)
                continue
            if int(got) == 1:
                self.last_wait = time.monotonic() - start
                return self.last_wait
            remain = deadline - time.monotonic()
            if remain <= 0:
                raise TimeoutError("等模型配额超时（Redis 令牌桶）")
            time.sleep(min(float(wait) + 0.005, remain))


def limiter_from_env(env: dict[str, str]) -> "RedisTokenBucket | None":
    """按 .env 建一个 Redis 令牌桶；没配 `JIELING_REDIS_HOST` 就返回 None。

    ⚠️ 不打印连接串 —— 里面有密码。
    """
    host = (env.get("JIELING_REDIS_HOST") or "").strip()
    if not host:
        return None
    import redis

    port = int(env.get("JIELING_REDIS_PORT") or 6379)
    db = int(env.get("JIELING_REDIS_DB") or 0)
    password = env.get("JIELING_REDIS_PASSWORD") or None
    rate = float(env.get("JIELING_RATE_PER_SEC") or 1.0)
    timeout = float(env.get("JIELING_REDIS_TIMEOUT") or 2.0)

    client = redis.Redis(
        host=host, port=port, db=db, password=password,
        decode_responses=True,
        socket_timeout=timeout, socket_connect_timeout=timeout,
    )
    client.ping()          # 连不上就让调用方走降级，不要等到第一次调用
    return RedisTokenBucket(client, rate=rate, capacity=1.0)
