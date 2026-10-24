# -*- coding: utf-8 -*-
"""
持久化层测试。

用临时库，不碰真实数据。
跑法：D:/python/python.exe ai/tests/test_store.py
"""

from __future__ import annotations

import pathlib
import sys
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app import store

_TMP = pathlib.Path(tempfile.mkdtemp()) / "t.db"
store.DB_PATH = _TMP
store.init()

PARTIES = [
    {"role": "甲方", "name": "孙某", "position": "要道歉", "bottom_line": "道歉必须有", "notes": ""},
    {"role": "乙方", "name": "赵某", "position": "绝不道歉", "bottom_line": "练琴不能停", "notes": ""},
]


def test_case_crud():
    cid = store.create_case("测试案子", "摘要", PARTIES)
    got = store.get_case(cid)
    assert got and got["title"] == "测试案子"
    assert got["parties"][0]["bottom_line"] == "道歉必须有"

    assert store.update_case(cid, title="改名了") is True
    assert store.get_case(cid)["title"] == "改名了"

    assert store.delete_case(cid) is True
    assert store.get_case(cid) is None


def test_plan_version_autoincrements():
    cid = store.create_case("版本测试", "", PARTIES)
    p1 = store.create_plan(cid, [{"clause_id": "1", "text": "A"}], "初稿")
    p2 = store.create_plan(cid, [{"clause_id": "1", "text": "B"}], "改过")
    assert (p1["version"], p2["version"]) == (1, 2)
    assert [p["version"] for p in store.list_plans(cid)] == [1, 2]
    store.delete_case(cid)


def test_run_keeps_clause_snapshot():
    """预演记录存的是条款快照，改方案不能污染历史。"""
    cid = store.create_case("快照测试", "", PARTIES)
    plan = store.create_plan(cid, [{"clause_id": "1", "text": "原条款"}])
    rid = store.create_run(cid, [{"clause_id": "1", "text": "原条款"}], plan["plan_id"])
    store.finish_run(rid, {"judge": {"overall": "能成", "rejection_points": []}})

    got = store.get_run(rid)
    assert got["clauses"][0]["text"] == "原条款"
    assert got["status"] == "done"
    assert got["result"]["judge"]["overall"] == "能成"

    # 再存一个新版本，旧记录不受影响
    store.create_plan(cid, [{"clause_id": "1", "text": "新条款"}])
    assert store.get_run(rid)["clauses"][0]["text"] == "原条款"
    store.delete_case(cid)


def test_runs_list_is_summary_only():
    cid = store.create_case("列表测试", "", PARTIES)
    rid = store.create_run(cid, [{"clause_id": "1", "text": "x"}], None)
    store.finish_run(rid, {"judge": {"overall": "谈不成",
                                     "rejection_points": [{"clause_id": "1"}]}})
    rows = store.list_runs(cid)
    assert len(rows) == 1
    assert rows[0]["overall"] == "谈不成"
    assert rows[0]["rejection_count"] == 1
    assert "result" not in rows[0]        # 列表不返回整份结果
    store.delete_case(cid)


def test_delete_case_cascades():
    cid = store.create_case("级联删除", "", PARTIES)
    store.create_plan(cid, [{"clause_id": "1", "text": "x"}])
    rid = store.create_run(cid, [{"clause_id": "1", "text": "x"}], None)
    store.delete_case(cid)
    assert store.get_case(cid) is None
    assert store.list_plans(cid) == []
    assert store.get_run(rid) is None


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
