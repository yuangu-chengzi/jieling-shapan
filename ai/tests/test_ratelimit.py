# -*- coding: utf-8 -*-
"""分布式令牌桶：两个实例（= 两个 worker）抢同一个配额。

这是 P4 的硬理由：进程内节流在多 worker 下会变成 N 倍。
这里用**两个独立的 RedisTokenBucket 实例**模拟两个 worker，
它们只共享 Redis，不共享任何 Python 对象。

没配 Redis 时跳过（本地开发可以不装）；跑法：
    python ai/tests/test_ratelimit.py
"""

from __future__ import annotations

import sys
import threading
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.llm import MaaSClient, load_env
from app.ratelimit import limiter_from_env

ENV = load_env()
KEY = "jieling:rate:test:" + uuid.uuid4().hex[:8]


def _bucket(key: str = KEY):
    b = limiter_from_env(ENV)
    if b is not None:
        b.key = key
    return b


def test_no_redis_means_none():
    assert limiter_from_env({}) is None
    assert limiter_from_env({"JIELING_REDIS_HOST": ""}) is None


def test_bad_numbers_fall_back():
    """配置里写成 `1,0` 这种，不该让服务起不来。"""
    from app.redisconn import env_float, env_int
    assert env_float({"JIELING_RATE_PER_SEC": "1,0"},
                     "JIELING_RATE_PER_SEC", 1.0) == 1.0
    assert env_int({"JIELING_REDIS_PORT": "六三七九"},
                   "JIELING_REDIS_PORT", 6379) == 6379
    assert env_float({"X": "2.5"}, "X", 1.0) == 2.5


def test_two_workers_share_one_quota():
    """两个实例各抢 2 次 —— 合并起来的间隔必须还是 ~1 秒。"""
    a = _bucket()
    if a is None:
        print("  SKIP  未配置 JIELING_REDIS_HOST")
        return
    b = _bucket()
    a.client.delete(KEY)
    try:
        stamps: list[float] = []
        lock = threading.Lock()

        def worker(bucket):
            for _ in range(2):
                bucket.acquire()
                with lock:
                    stamps.append(time.monotonic())

        threads = [threading.Thread(target=worker, args=(x,)) for x in (a, b)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        stamps.sort()
        gaps = [stamps[i + 1] - stamps[i] for i in range(len(stamps) - 1)]
        assert len(gaps) == 3, gaps
        assert min(gaps) >= 0.85, f"有 worker 抢跑了：{gaps}"
    finally:
        a.client.delete(KEY)


def test_limiter_is_recreated_after_initial_failure():
    """首次连不上 Redis 不能永久降级 —— 后起 Redis 时要能接上。"""
    class Fake:
        def acquire(self, timeout=0):
            return 0

    calls = []

    def factory():
        calls.append(1)
        return Fake() if len(calls) >= 2 else None

    c = MaaSClient("http://example.invalid", "k", "m",
                   min_interval=0, limiter=None, limiter_factory=factory)
    c._pace()
    assert c.limiter is None, "第一次连不上，先退回进程内节流"
    assert c._limiter_next_try > time.time(), "要等 30 秒再试"

    c._limiter_next_try = 0          # 模拟 30 秒过去
    c._pace()
    assert c.limiter is not None, "第二次应该接上 Redis 令牌桶"
    assert len(calls) == 2


def test_fallback_when_redis_is_down():
    """Redis 挂了就退回进程内节流，主流程不能停。"""
    class Down:
        def acquire(self, timeout=0):
            raise RuntimeError("redis down")

    c = MaaSClient("http://example.invalid", "k", "m",
                   min_interval=0.05, limiter=Down())
    c._last = time.time()          # 模拟「刚刚调过一次」
    t0 = time.monotonic()
    c._pace()
    assert time.monotonic() - t0 >= 0.04, "降级后也要节流"
    assert c._limiter_down_until > time.time(), "应该进入 30 秒冷却"


# ── 简单 runner ─────────────────────────────────────────────────────

def _run_all() -> int:
    tests = [(n, f) for n, f in sorted(globals().items())
             if n.startswith("test_") and callable(f)]
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print(f"  PASS  {name}")
        except AssertionError as exc:
            failed += 1
            print(f"  FAIL  {name}  {exc}")
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print(f"  ERROR {name}  {type(exc).__name__}: {exc}")
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(_run_all())
