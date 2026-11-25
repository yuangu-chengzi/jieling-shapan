# -*- coding: utf-8 -*-
"""检索缓存（P4）：同一份查询跨 worker 命中，不同参数不串。

没配 Redis 时跳过。
跑法：python ai/tests/test_cache.py
"""

from __future__ import annotations

import sys
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import cache


def _ok() -> bool:
    return cache._redis() is not None


def test_roundtrip():
    if not _ok():
        print("  SKIP  未配置 Redis")
        return
    payload = {"q": "楼上漏水 " + uuid.uuid4().hex[:6], "top_k": 5}
    try:
        assert cache.get("law", payload) is None
        cache.put("law", payload, {"statutes": [{"id": 1}]})
        got = cache.get("law", payload)
        assert got == {"statutes": [{"id": 1}]}
    finally:
        cache.clear("law", payload)


def test_params_do_not_collide():
    if not _ok():
        print("  SKIP  未配置 Redis")
        return
    q = "噪声 " + uuid.uuid4().hex[:6]
    a, b = {"q": q, "top_k": 5}, {"q": q, "top_k": 10}
    try:
        cache.put("law", a, {"v": "a"})
        cache.put("law", b, {"v": "b"})
        assert cache.get("law", a)["v"] == "a"
        assert cache.get("law", b)["v"] == "b"
    finally:
        cache.clear("law", a)
        cache.clear("law", b)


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
