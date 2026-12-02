# -*- coding: utf-8 -*-
"""任务队列（P4 完整版）：入队 → worker 取 → 回结果 → ack。

用独立的 Stream / group 名，不碰生产队列。
没配 Redis 时跳过。
跑法：python ai/tests/test_jobs.py
"""

from __future__ import annotations

import json
import sys
import threading
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import jobs


def _ok() -> bool:
    return jobs.client() is not None


def test_enqueue_read_finish_ack():
    if not _ok():
        print("  SKIP  未配置 Redis")
        return
    old = (jobs.STREAM, jobs.GROUP)
    suffix = uuid.uuid4().hex[:6]
    stream = f"jieling:test:jobs:{suffix}"
    jobs.STREAM, jobs.GROUP = stream, f"test-workers-{suffix}"
    job_id = ""
    try:
        job_id = jobs.enqueue("step", {"case_id": "x"}, "n_test_" + suffix)
        assert job_id
        assert jobs.status(job_id)["status"] == "queued"

        item = jobs.read_job("tester", block_ms=100)
        assert item is not None, "队列里明明有一条"
        entry_id, job = item
        assert job["job_id"] == job_id
        assert job["kind"] == "step"

        jobs.finish(job_id, {"ok": 1}, status="done")
        st = jobs.status(job_id)
        assert st["status"] == "done"
        assert json.loads(st["result"]) == {"ok": 1}

        jobs.ack(entry_id)
        assert jobs.read_job("tester", block_ms=100) is None, "ack 之后不应再被读到"
    finally:
        c = jobs.client()
        if c is not None:
            c.delete(stream)
            if job_id:
                c.delete(jobs.JOB_KEY.format(job_id=job_id))
        jobs.STREAM, jobs.GROUP = old


def test_sensitivity_and_step_can_queue_together():
    """扫描和「下一轮」同时入队：两条都要在，不能互相覆盖。"""
    if not _ok():
        print("  SKIP  未配置 Redis")
        return
    old = (jobs.STREAM, jobs.GROUP)
    suffix = uuid.uuid4().hex[:6]
    jobs.STREAM, jobs.GROUP = f"jieling:test:race:{suffix}", f"cg-{suffix}"
    ids: dict[str, str] = {}
    try:
        def enqueue(kind):
            ids[kind] = jobs.enqueue(kind, {"kind": kind}, "n_test_" + suffix)

        threads = [threading.Thread(target=enqueue, args=(k,))
                   for k in ("sensitivity", "step")]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert len(set(ids.values())) == 2, ids
        assert jobs.status(ids["sensitivity"])["status"] == "queued"
        assert jobs.status(ids["step"])["status"] == "queued"

        kinds = []
        for _ in range(2):
            item = jobs.read_job("tester", block_ms=100)
            assert item is not None, "两条任务应该都能读到"
            kinds.append(item[1]["kind"])
            jobs.ack(item[0])
        assert set(kinds) == {"sensitivity", "step"}, kinds
    finally:
        c = jobs.client()
        if c is not None:
            c.delete(jobs.STREAM)
            for jid in ids.values():
                c.delete(jobs.JOB_KEY.format(job_id=jid))
        jobs.STREAM, jobs.GROUP = old


def test_claim_stale_from_dead_worker():
    """一个 worker 读了没 ack（崩了），另一个能认领走。"""
    if not _ok():
        print("  SKIP  未配置 Redis")
        return
    old = (jobs.STREAM, jobs.GROUP)
    suffix = uuid.uuid4().hex[:6]
    jobs.STREAM, jobs.GROUP = f"jieling:test:claim:{suffix}", f"cg-{suffix}"
    job_id = ""
    try:
        job_id = jobs.enqueue("step", {}, "n_test_" + suffix)
        c = jobs.client()
        rows = c.xreadgroup(jobs.GROUP, "dead-worker",
                            {jobs.STREAM: ">"}, count=1)
        assert rows and rows[0][1], "dead-worker 应该读到了"

        claimed = jobs.claim_stale("alive-worker", min_idle_ms=0)
        assert len(claimed) == 1
        entry_id, job = claimed[0]
        assert job["job_id"] == job_id

        jobs.ack(entry_id)
        assert jobs.claim_stale("alive-worker", min_idle_ms=0) == [], \
            "ack 过的不该再被认领"
    finally:
        c = jobs.client()
        if c is not None:
            c.delete(jobs.STREAM)
            if job_id:
                c.delete(jobs.JOB_KEY.format(job_id=job_id))
        jobs.STREAM, jobs.GROUP = old


def test_claim_skips_job_with_fresh_heartbeat():
    """正在跑的长任务（扫描）不能被当成「原 worker 崩了」抢走重跑。"""
    if not _ok():
        print("  SKIP  未配置 Redis")
        return
    old = (jobs.STREAM, jobs.GROUP)
    suffix = uuid.uuid4().hex[:6]
    jobs.STREAM, jobs.GROUP = f"jieling:test:alive:{suffix}", f"ag-{suffix}"
    job_id = ""
    try:
        job_id = jobs.enqueue("sensitivity", {}, "n_test_" + suffix)
        c = jobs.client()
        c.xreadgroup(jobs.GROUP, "dead-worker", {jobs.STREAM: ">"}, count=1)

        jobs.touch(job_id)   # 原 worker 还活着
        assert jobs.claim_stale("alive-worker", min_idle_ms=0,
                                alive_ms=60_000) == [], "心跳还新，不能抢"

        # 模拟原 worker 崩了：心跳停在很久以前 → 可以认领
        c.hset(jobs.JOB_KEY.format(job_id=job_id), mapping={"updated_at": "0"})
        claimed = jobs.claim_stale("alive-worker", min_idle_ms=0,
                                   alive_ms=60_000)
        assert len(claimed) == 1
        jobs.ack(claimed[0][0])
    finally:
        c = jobs.client()
        if c is not None:
            c.delete(jobs.STREAM)
            if job_id:
                c.delete(jobs.JOB_KEY.format(job_id=job_id))
        jobs.STREAM, jobs.GROUP = old


def test_redis_failure_is_retried():
    """Redis 晚于 Python 启动时，失败不能被缓存一辈子。"""
    import app.redisconn as rc

    old_connect = rc.connect
    old_client, old_retry = jobs._client, jobs._next_retry
    calls = []

    def flaky(env, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("Redis 还没起")
        return "fake-client"

    rc.connect = flaky
    jobs._client, jobs._next_retry = None, 0.0
    try:
        assert jobs.client() is None, "第一次应该连不上"
        jobs._next_retry = 0.0      # 模拟过了 30 秒冷却
        assert jobs.client() == "fake-client", "第二次应该重试成功"
        assert jobs._client == "fake-client"
    finally:
        rc.connect = old_connect
        jobs._client, jobs._next_retry = old_client, old_retry


def test_worker_acks_job_without_id():
    """没有 job_id 的任务：写不了结果、也心跳不了 —— 直接 ack，别卡队列。"""
    import worker

    acked = []
    old_ack = worker.jobs.ack
    worker.jobs.ack = lambda entry_id: acked.append(entry_id)
    try:
        worker.handle(None, "e_empty", {"kind": "step"})
    finally:
        worker.jobs.ack = old_ack
    assert acked == ["e_empty"]


def test_error_status_carries_message():
    if not _ok():
        print("  SKIP  未配置 Redis")
        return
    suffix = uuid.uuid4().hex[:6]
    old = (jobs.STREAM, jobs.GROUP)
    jobs.STREAM, jobs.GROUP = f"jieling:test:jobs:{suffix}", f"tw-{suffix}"
    job_id = ""
    try:
        job_id = jobs.enqueue("step", {}, "n_test_" + suffix)
        jobs.finish(job_id, {"message": "模型挂了"}, status="error",
                    message="模型挂了")
        st = jobs.status(job_id)
        assert st["status"] == "error"
        assert st["message"] == "模型挂了"
    finally:
        c = jobs.client()
        if c is not None:
            c.delete(jobs.STREAM)
            if job_id:
                c.delete(jobs.JOB_KEY.format(job_id=job_id))
        jobs.STREAM, jobs.GROUP = old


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
