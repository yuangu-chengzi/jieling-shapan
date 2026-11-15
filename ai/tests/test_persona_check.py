# -*- coding: utf-8 -*-
"""人设检查的回归测试。

用例全部来自 2026-11-15 那次实验里**真实的人设原文**，
不是编的 —— 那三个案子的让步占比差了三倍，差别就在底线怎么写。

跑法：python ai/tests/test_persona_check.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.persona_check import check, check_one


def test_flags_vague_money_line():
    """P3 甲方的原话 —— 让步占比 83% 的那个。"""
    h = check_one("甲方", "孙某",
                  "道歉必须有，这个不能让。赔偿可以让，甚至不要都行。但不能再这么吵下去。")
    assert h is not None and "可以让" in h.message


def test_flags_vague_proportion():
    """P2 的原话 —— 「大部分」，让步占比 75%。"""
    h = check_one("甲方", "郭某", "必须修，而且要有个说法证明修好了。鉴定费至少要有大部分回来。")
    assert h is not None


def test_does_not_flag_when_numbers_present():
    """P1 的原话 —— 有 18000，让步占比只有 33%。不该提醒。"""
    assert check_one("甲方", "李某", "低于18000我不接受。我主要是不想再拖了，但数字不能太离谱。") is None


def test_does_not_flag_hard_refusal():
    """「绝不道歉」没有数字，但一点也不模糊 —— 不该提醒。"""
    assert check_one("乙方", "赵某", "练琴不能停，时间可以调。绝不道歉——一道歉就等于承认我错了。") is None


def test_does_not_flag_empty():
    assert check_one("甲方", "某", "") is None


def test_check_returns_all_offenders():
    personas = {
        "甲方": {"name": "孙某",
                 "bottom_line": "道歉必须有。赔偿可以让，甚至不要都行。"},
        "乙方": {"name": "赵某",
                 "bottom_line": "超过22000我宁可去法院判。"},
    }
    hits = check(personas)
    assert len(hits) == 1 and hits[0].role == "甲方"


def test_message_tells_them_what_to_write():
    """提醒必须给出**具体写法**，不能只说「太模糊了」。"""
    h = check_one("甲方", "孙某", "赔偿可以让")
    assert h is not None
    assert "至少要" in h.message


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
