# -*- coding: utf-8 -*-
"""进度广播（P4）：写进去、读出来、能清掉。

没配 Redis 时跳过 —— 进度是加分项，不是主流程。
跑法：python ai/tests/test_progress.py
"""

from __future__ import annotations

import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import progress


def _redis_ok() -> bool:
    return progress._redis() is not None


def test_roundtrip():
    if not _redis_ok():
        print("  SKIP  未配置 Redis")
        return
    neg = "n_test_" + uuid.uuid4().hex[:8]
    try:
        progress.publish(neg, status="running", speaker="乙方", round=2,
                         speech="我还没说完")
        data = progress.get(neg)
        assert data is not None
        assert data["status"] == "running"
        assert data["speaker"] == "乙方"
        assert data["speech"] == "我还没说完"
        assert "updated_at" in data

        progress.publish(neg, status="done", speech="说完了")
        assert progress.get(neg)["status"] == "done"
    finally:
        progress.clear(neg)


def test_missing_is_none_and_empty_id_noops():
    if not _redis_ok():
        print("  SKIP  未配置 Redis")
        return
    assert progress.get("n_never_" + uuid.uuid4().hex[:8]) is None
    progress.publish("", status="running")   # 不能炸
    assert progress.get("") is None


def test_ttl_is_set():
    if not _redis_ok():
        print("  SKIP  未配置 Redis")
        return
    neg = "n_ttl_" + uuid.uuid4().hex[:8]
    try:
        progress.publish(neg, status="running")
        ttl = progress._redis().ttl(progress._key(neg))
        assert 0 < ttl <= progress.TTL_SECONDS
    finally:
        progress.clear(neg)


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
