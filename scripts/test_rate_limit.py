# -*- coding: utf-8 -*-
"""P4 验收：**两个 worker 进程合计仍 ≤ 1 请求/秒**。

做法：起两个独立的 Python 进程，各自建一个 `MaaSClient`（和真实服务一样从
`.env` 读配置），各调 2 次 `_pace()`。它们不共享任何 Python 对象，
只共享 Redis 里的那把令牌桶。

⚠️ 不调模型 —— 只走限流，所以不花 token、也不等模型。

跑法：
    D:/python/python.exe scripts/test_rate_limit.py

没配 Redis 时打印「跳过」并返回 0（本地开发可以不装）。
"""

from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys
import time
import uuid

ROOT = pathlib.Path(__file__).resolve().parents[1]
AI = ROOT / "ai"
ACCEPT_MIN_GAP = 0.85        # 1 秒配额，留 15% 的调度抖动


def child() -> int:
    """子进程：只做 2 次 _pace，把时间戳打给父进程。"""
    sys.path.insert(0, str(AI))
    from app.llm import MaaSClient

    client = MaaSClient.from_env()
    if client.limiter is None:
        print("NO_LIMITER")
        return 2
    client.limiter.key = os.environ["JIELING_TEST_RATE_KEY"]
    stamps = []
    for _ in range(2):
        client._pace()
        stamps.append(time.time())
    print("TS " + json.dumps(stamps))
    return 0


def main() -> int:
    if "--child" in sys.argv:
        return child()

    sys.path.insert(0, str(AI))
    from app.llm import load_env
    from app.ratelimit import limiter_from_env

    env = load_env()
    probe = limiter_from_env(env)
    if probe is None:
        print("跳过：.env 里没配 JIELING_REDIS_HOST")
        return 0
    key = "jieling:rate:accept:" + uuid.uuid4().hex[:8]
    probe.client.delete(key)
    probe.client.close()

    env_vars = dict(os.environ, JIELING_TEST_RATE_KEY=key)
    procs = [
        subprocess.Popen([sys.executable, str(pathlib.Path(__file__).resolve()),
                          "--child"],
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         text=True, env=env_vars)
        for _ in range(2)
    ]
    stamps: list[float] = []
    ok = True
    for i, p in enumerate(procs, start=1):
        out, err = p.communicate(timeout=60)
        if p.returncode == 2:
            print("跳过：子进程没拿到 Redis 令牌桶")
            return 0
        if p.returncode != 0:
            print(f"worker {i} 失败：{err.strip()}")
            ok = False
            continue
        line = [x for x in out.splitlines() if x.startswith("TS ")]
        got = json.loads(line[0][3:]) if line else []
        stamps.extend(got)
        print(f"worker {i}: " + ", ".join(f"{t - min(got):.2f}s" for t in got))

    cleanup = limiter_from_env(env)
    if cleanup:
        cleanup.client.delete(key)
        cleanup.client.close()

    if not ok or len(stamps) < 4:
        print("没有拿到足够的样本")
        return 1

    stamps.sort()
    gaps = [stamps[i + 1] - stamps[i] for i in range(len(stamps) - 1)]
    print("合并后相邻间隔：" + ", ".join(f"{g:.2f}s" for g in gaps))
    print(f"最小间隔 {min(gaps):.2f}s（要求 ≥ {ACCEPT_MIN_GAP:.2f}s）")
    if min(gaps) < ACCEPT_MIN_GAP:
        print("❌ 有 worker 抢跑了 —— 限流没有真正共享")
        return 1
    print("✅ 两个 worker 合计仍 ≤ 1 请求/秒")
    return 0


if __name__ == "__main__":
    sys.exit(main())
