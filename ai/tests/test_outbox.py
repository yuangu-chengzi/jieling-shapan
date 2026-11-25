# -*- coding: utf-8 -*-
"""结果 outbox（P4）：算完但没落库的那一句，Java 重启后还能接回来。

没配 Redis 时跳过。
跑法：python ai/tests/test_outbox.py
"""

from __future__ import annotations

import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import outbox


def _ok() -> bool:
    return outbox._redis() is not None


def test_roundtrip_and_id_guard():
    if not _ok():
        print("  SKIP  未配置 Redis")
        return
    neg = "n_ob_" + uuid.uuid4().hex[:8]
    try:
        oid = outbox.put(neg, {"kind": "step", "turn_index": 3,
                               "turn": {"speech": "这一句还没落库"}})
        assert oid
        data = outbox.get(neg)
        assert data["outbox_id"] == oid
        assert data["turn_index"] == 3
        assert data["turn"]["speech"] == "这一句还没落库"

        # 拿错 id 清：不能删
        assert outbox.clear(neg, "wrong-id") is False
        assert outbox.get(neg) is not None

        assert outbox.clear(neg, oid) is True
        assert outbox.get(neg) is None
    finally:
        outbox.clear(neg)


def test_empty_neg_id_noops():
    if not _ok():
        print("  SKIP  未配置 Redis")
        return
    assert outbox.put("", {"kind": "step"}) == ""
    assert outbox.get("") is None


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
