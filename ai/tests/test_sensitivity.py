# -*- coding: utf-8 -*-
"""敏感度扫描（P6）：只改一条底线，看结论在哪一格翻。

这套测试守的是四条线：

1. **扫描从头跑** —— 这一场已经说过的话不能带进扫描，否则四条底线
   不是站在同一个起点上，比较没有意义。
2. **扫描不拦停** —— 拦停会等人，扫描必须自己跑完；越界让步只标不等。
3. **翻在哪一条上要说清楚** —— `sequence` / `flip_at` 是给调解员看的判断。
4. **某条底线没跑出来时，表不完整** —— 不能把「缺」当成「翻」。

跑法：python ai/tests/test_sensitivity.py
"""

from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# 不往 ai/data/checkpoints.db 里写测试数据
os.environ.setdefault("JIELING_CHECKPOINT", "memory")

from app import negotiate as ng
from app import sensitivity as sens


def _state() -> ng.NegState:
    return ng.NegState(
        case_id="t_sens",
        summary="漏水纠纷，乙方同意修但只肯赔一部分。",
        plan=[ng.Clause(clause_id="1", text="乙方修复漏水并赔偿")],
        personas={
            "甲方": ng.Persona(name="甲", position="要求全赔",
                              bottom_line="低于两千五不接受"),
            "乙方": ng.Persona(name="乙", position="愿意修，钱少赔",
                              bottom_line="最多赔 1800 元"),
        },
        max_rounds=4,
    )


_AMOUNT = re.compile(r"补偿不低于\s*(\d+)")


class ScanClient:
    """按提示词里的金额决定「重合 / 不重合」，模拟一条被挪动的底线。

    - 发言：把这一方读到的底线金额写进 `acceptable_if`（分析师能看到）
    - 分析师：金额 < cap → 有重合；否则没有
    """

    def __init__(self, cap: int = 2500, fail_calls: set[int] | None = None):
        self.cap = cap
        self.calls = 0
        self.fail_calls = fail_calls or set()
        self.temperatures: list[float] = []

    def chat(self, system, user, *, temperature=0.3, max_tokens=1200,
             on_delta=None, on_reasoning=None, thinking=None, retries=None):
        self.calls += 1
        self.temperatures.append(temperature)
        if self.calls in self.fail_calls:
            return "这不是 JSON"
        if "分析师" in system:
            m = _AMOUNT.search(user)
            n = int(m.group(1)) if m else 0
            # cap 是「最低能接受」：达到 cap 才算有重合
            overlap = "有" if n >= self.cap else "没有"
            return json.dumps({
                "plan": [{"clause_id": "1", "text": f"乙方赔偿 {n} 元"}],
                "why": "按对话里的数字",
                "zopa": [{"issue": "赔偿金额", "a_needs": "两千五",
                          "b_offers": str(n), "overlap": overlap, "note": ""}],
                "unresolved": [],
                "next_move": f"先确认 {n} 元能不能接受",
            }, ensure_ascii=False)
        m = re.search(r"守住\*\*）：(.*)", user)
        bottom = (m.group(1) if m else "").strip()
        num = re.search(r"(\d+)", bottom)
        return json.dumps({
            "speech": f"我这边最多就按 {num.group(1) if num else '原来'} 的说法。",
            "position": "守住底线",
            "acceptable_if": (f"补偿不低于 {num.group(1)}" if num else "还不能"),
            "conceded": "无",
            "probing": "对方能加到多少",
            "concession_source": "没让",
            "concession_trigger": "",
        }, ensure_ascii=False)


VALUES = ["最多赔 1800 元", "最多赔 2000 元", "最多赔 2500 元", "最多赔 3000 元"]


def test_flip_is_reported_with_value():
    client = ScanClient(cap=2500)
    out = sens.run_scan(client, _state(), "乙方", VALUES, rounds=2)
    assert out["kind"] == "sensitivity"
    assert out["party"] == "乙方"
    assert len(out["runs"]) == 4
    assert all(r["ok"] for r in out["runs"]), [r["error"] for r in out["runs"]]
    assert out["complete"] is True
    assert out["changed"] is True

    issue = out["issues"][0]
    assert issue["issue"] == "赔偿金额"
    assert issue["sequence"] == ["没有", "没有", "有", "有"], issue
    assert issue["flip_at"] == "最多赔 2500 元"
    assert issue["flip_from"] == "最多赔 1800 元"
    assert len(out["flips"]) == 1
    # 发言温度被压到扫描温度（分析师用 0.15，不走这个口）
    speak_temps = [t for t in client.temperatures if t != 0.15]
    assert speak_temps and set(speak_temps) == {sens.SCAN_TEMPERATURE}


def test_no_flip_when_conclusion_does_not_depend_on_it():
    client = ScanClient(cap=99999)
    out = sens.run_scan(client, _state(), "乙方", VALUES, rounds=2)
    assert out["changed"] is False
    assert out["issues"][0]["sequence"] == ["没有", "没有", "没有", "没有"]


def test_scan_starts_from_scratch():
    """这一场已经说过的话不能带进扫描 —— 四条底线必须同一个起点。"""
    s = _state()
    s.turns = [ng.Turn(round_no=1, speaker="甲方", speech="旧对话",
                       position="", acceptable_if="", conceded="无", probing="")]
    client = ScanClient()
    out = sens.run_scan(client, s, "乙方", ["最多赔 1800 元", "最多赔 3000 元"],
                        rounds=2)
    for run in out["runs"]:
        assert [i for i in run["issues"]], "扫描跑出了结果"
    # 每场只有 2 轮 × 2 句 = 4 句；旧对话的「旧对话」一句都不该出现
    assert all("旧对话" not in r["next_move"] for r in out["runs"])
    assert s.turns, "原状态不能被扫描改掉"


def test_all_failed_message_carries_each_candidate():
    """全挂的时候不能只报一句笼统的失败 —— 每条为什么失败要带出去。"""
    client = ScanClient(fail_calls=set(range(1, 12)))
    try:
        sens.run_scan(client, _state(), "乙方",
                      ["最多赔 1800 元", "最多赔 3000 元"])
    except RuntimeError as exc:
        text = str(exc)
        assert "全部无效" in text, text
        assert "1800" in text and "3000" in text, text
    else:
        raise AssertionError("全部失败却没报错")


def test_sensitivity_endpoint_marks_queued():
    """入队就写「已排队」：扫描可能要等前面的任务，前端不能一片空白。"""
    import server

    body = server.SensitivityIn.model_validate({
        "case_id": "t_scan", "summary": "漏水",
        "plan": [{"clause_id": "1", "text": "乙方修复漏水"}],
        "personas": {
            "甲方": {"name": "甲", "position": "索赔", "bottom_line": "低于一千不接受"},
            "乙方": {"name": "乙", "position": "愿修", "bottom_line": "最多赔两千"},
        },
        "turns": [], "max_rounds": 4, "neg_id": "n_scan_test",
        "party": "乙方", "values": ["最多赔一千", "最多赔三千"], "rounds": 2,
    })
    old_enqueue, old_publish = server.jobs.enqueue, server.prog.publish
    calls = []

    def fake_enqueue(kind, state, neg_id, params=None):
        calls.append(("enqueue", kind, params))
        return "j_scan_test"

    def fake_publish(neg_id, scan=False, **fields):
        calls.append(("publish", neg_id, scan, fields))

    server.jobs.enqueue, server.prog.publish = fake_enqueue, fake_publish
    try:
        out = server.internal_jobs_sensitivity(body)
        assert out["job_id"] == "j_scan_test"
        assert out["values"] == ["最多赔一千", "最多赔三千"]
        assert calls[0][0] == "enqueue" and calls[0][1] == "sensitivity"
        pubs = [c for c in calls if c[0] == "publish"]
        assert pubs, "没有写「已排队」进度"
        assert pubs[0][1] == "n_scan_test"
        assert pubs[0][2] is True, "扫描进度必须写 scan 专用的 key"
        assert pubs[0][3]["status"] == "queued"
        assert pubs[0][3]["total"] == 2
    finally:
        server.jobs.enqueue, server.prog.publish = old_enqueue, old_publish


def test_failed_candidate_marks_table_incomplete():
    # 第 3 条底线的分析师两次输出都不合 schema：调用号 15、16
    client = ScanClient(fail_calls={15, 16})
    out = sens.run_scan(client, _state(), "乙方", VALUES, rounds=2)
    assert out["complete"] is False
    assert [r["ok"] for r in out["runs"]] == [True, True, False, True]
    assert out["runs"][2]["error"]
    assert out["runs"][2]["issues"] == []


def test_progress_is_emitted_per_speech_and_analyze():
    events = []
    sens.run_scan(ScanClient(), _state(), "乙方",
                  ["最多赔 1800 元", "最多赔 3000 元"], rounds=2,
                  on_progress=events.append)
    # 每条底线：4 句发言 + 1 次分析师 = 5 个事件
    assert len(events) == 10, len(events)
    assert events[0]["i"] == 1 and events[0]["n"] == 2
    assert events[0]["step"] == 1 and events[0]["steps"] == 4
    assert events[4]["phase"] == "analyze"
    assert events[5]["i"] == 2


def test_validation():
    try:
        sens.run_scan(ScanClient(), _state(), "丙方", ["a", "b"])
    except ValueError as exc:
        assert "当事人" in str(exc)
    else:
        raise AssertionError("不存在的当事人没被拒")

    try:
        sens.run_scan(ScanClient(), _state(), "乙方", ["一样", "一样"])
    except ValueError as exc:
        assert "不同" in str(exc)
    else:
        raise AssertionError("重复的底线没被拒")

    try:
        sens.run_scan(ScanClient(), _state(), "乙方",
                      [f"底线 {i}" for i in range(sens.MAX_VALUES + 1)])
    except ValueError as exc:
        assert "最多" in str(exc)
    else:
        raise AssertionError("超过上限没被拒")


def test_issue_grouping_merges_names():
    runs = [
        {"issues": [{"issue": "赔偿金额", "overlap": "有"}]},
        {"issues": [{"issue": "金额", "overlap": "没有"}]},
    ]
    groups = sens.group_issues(runs)
    assert len(groups) == 1, groups
    summary = sens.summarize(runs)
    assert summary["issues"][0]["sequence"] == ["有", "没有"]
    assert summary["issues"][0]["changed"] is True
    assert summary["issues"][0]["kind"] == "判断翻转"
    assert len(summary["judgment_flips"]) == 1
    assert summary["presence_flips"] == []


def test_short_word_does_not_swallow_long_issue():
    """二字片段对子串天然是 1.0 —— 短词不能把长争点吞成同一个。"""
    assert sens.similar("赔偿金额", "金额") is True
    assert sens.similar("赔偿金额", "赔偿") is True          # 2/4 = 0.5
    assert sens.similar("付款期限", "期限") is True          # 2/4
    assert sens.similar("支付方式与期限", "期限") is False   # 2/6 < 0.5
    assert sens.similar("逾期强制执行", "执行") is False     # 2/6


def test_scan_does_not_touch_sqlite():
    """扫描永远不暂停，不需要 checkpoint —— 不能每句开一次 SQLite。"""
    original = sens.gr._make_saver

    def boom(*args, **kwargs):
        raise AssertionError("扫描不应该新建 checkpoint 连接")

    sens.gr._make_saver = boom
    try:
        out = sens.run_scan(ScanClient(), _state(), "乙方",
                            ["最多赔 1800 元", "最多赔 3000 元"], rounds=2)
        assert all(r["ok"] for r in out["runs"])
    finally:
        sens.gr._make_saver = original


def test_scan_refuses_to_interrupt():
    """扫描必须显式关掉拦停；万一图停下来等人，扫描自己就得报错。"""
    original = sens.gr.run_step
    seen = []

    def fake_step(client, state, **kw):
        seen.append(kw.get("interrupt_on_risk"))
        pending = sens.gr.Pending(
            token="t", reason="越界让步", topic="道歉", speaker="乙方",
            conceded="道歉", turn={"speech": "对不起"})
        return state, pending

    sens.gr.run_step = fake_step
    try:
        try:
            sens.run_scan(ScanClient(), _state(), "乙方",
                          ["最多赔 1800 元", "最多赔 3000 元"])
        except RuntimeError as exc:
            assert "拦停" in str(exc), exc
        else:
            raise AssertionError("扫描拦停了却没报错")
    finally:
        sens.gr.run_step = original
    assert seen and all(flag is False for flag in seen), seen


def test_disappearing_issue_is_not_called_a_verdict_flip():
    """「有 → 这次没提这个争点」不是「结论翻了」，是争点本身不稳定。"""
    runs = [
        {"value": "16000", "issues": [{"issue": "赔偿金额", "overlap": "有"}]},
        {"value": "22000", "issues": []},
    ]
    summary = sens.summarize(runs)
    assert summary["issues"][0]["sequence"] == ["有", None]
    assert summary["issues"][0]["changed"] is True
    assert summary["issues"][0]["kind"] == "时有时无"
    assert summary["judgment_flips"] == []
    assert len(summary["presence_flips"]) == 1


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
