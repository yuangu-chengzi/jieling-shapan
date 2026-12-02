# -*- coding: utf-8 -*-
"""预演状态：快照能不能原样恢复，以及 speak / commit 那一刀有没有切对。

为什么要这条测试（P0）：

1. `to_json → from_json` 是 checkpoint、回放、评测复现的地基。
   恢复出来必须**逐字段相等**，否则回放出来的和当时根本不是一回事。
2. `step` 拆成 `speak`（有模型）+ `commit`（无模型）之后，
   「模型说完了但还没核对」这个中间态必须真的存在 ——
   图上的 audit 节点就是在这一刀上跑的。如果 speak 偷偷把发言记进去，
   图上那个「没有模型的节点」就成了摆设。

跑法：python ai/tests/test_negotiate.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import negotiate as ng

TURN_JSON = json.dumps({
    "speech": "三千？您这话就没诚意了，我最多给两千五。",
    "position": "愿意谈钱，但不接受低于两千五",
    "acceptable_if": "对方把拆除时间放宽到两周",
    "conceded": "无",
    "probing": "他家到底能接受多少钱",
    "concession_source": "没让",
    "concession_trigger": "",
}, ensure_ascii=False)

REC_JSON = json.dumps({
    "plan": [
        {"clause_id": "1", "text": "乙方于两周内拆除天井搭建物"},
        {"clause_id": "2", "text": "甲方补偿乙方三千元"},
    ],
    "why": "第 2 轮甲方提到可以放宽工期",
    "zopa": [{"issue": "金额", "a_needs": "两千五", "b_offers": "三千",
              "overlap": "有重合", "note": ""}],
    "unresolved": [],
    "next_move": "先确认工期",
}, ensure_ascii=False)


class FakeClient:
    """只回一段固定 JSON 的假模型。"""

    def __init__(self, *replies: str):
        self.replies = list(replies)
        self.calls = 0

    def chat(self, system, user, *, temperature=0.3, max_tokens=1200,
             on_delta=None, on_reasoning=None, thinking=None, retries=None):
        self.calls += 1
        return self.replies.pop(0)


class RecordingClient(FakeClient):
    """记下每次 chat 拿到的重试预算 —— 用来验两层重试没有叠加。"""

    def __init__(self, *replies: str):
        super().__init__(*replies)
        self.retries: list[int | None] = []

    def chat(self, system, user, **kwargs):
        self.retries.append(kwargs.get("retries"))
        return super().chat(system, user, **kwargs)


def test_stabilize_zopa_turns_unsupported_yes_into_new_variable():
    """一方没给出明确条件时，「有」降成「需要新变量」；金额不重叠的「有」改「没有」。"""
    rec = ng.Recommendation(
        plan=[ng.Clause(clause_id="1", text="乙方赔偿两千元")],
        why="测试", next_move="继续谈",
        zopa=[
            ng.ZopaItem(issue="道歉", a_needs="当面道歉", b_offers="未明确表态",
                        overlap="有"),
            ng.ZopaItem(issue="赔偿金额", a_needs="3000", b_offers="2000",
                        overlap="有"),
            ng.ZopaItem(issue="道歉形式", a_needs="当面道歉", b_offers="愿意当面",
                        overlap="有"),
            ng.ZopaItem(issue="金额", a_needs="3000", b_offers="5000",
                        overlap="没有"),
        ],
    )
    notes = ng._stabilize_zopa(rec)
    assert [z.overlap for z in rec.zopa] == ["需要新变量", "没有", "有", "没有"]
    assert any("双方条件不明确" in n for n in notes)
    assert any("甲要 3000，乙给 2000" in n for n in notes)


def test_format_retry_disables_transport_retry():
    """格式重试的第二遍不再让 chat 重试 429：最坏 4 + 1 = 5 次，不是 8 次。"""
    fake = RecordingClient("不是 JSON", TURN_JSON)
    turn, notes = ng._call(fake, "s", "u", ng.Turn,
                           temperature=0.3, max_tokens=100)
    assert turn is not None and notes == []
    assert fake.retries == [None, 0], fake.retries


def _state() -> ng.NegState:
    return ng.NegState(
        case_id="t_neg",
        summary="楼上天井搭建影响采光，双方谈拆除和补偿。",
        plan=[ng.Clause(clause_id="1", text="乙方拆除天井搭建物")],
        personas={
            "甲方": ng.Persona(name="孙某", role="房屋所有权人",
                              position="要求拆除并赔偿",
                              bottom_line="低于两千五不接受",
                              life_situation=["退休"]),
            "乙方": ng.Persona(name="赵某", role="搭建人",
                              position="愿意补偿，但不同意拆除",
                              bottom_line="不拆，钱可以谈"),
        },
        max_rounds=3,
    )


def test_roundtrip_is_equal():
    s = _state()
    turn = ng.Turn(speech="先说一句", position="观望", acceptable_if="还不能",
                   conceded="无", probing="对方底线")
    turn.round_no = 1
    turn.speaker = "甲方"
    s.turns.append(turn)
    s.warnings.append("一条提醒")

    back = ng.NegState.from_json(s.to_json())
    assert back == s, "快照恢复出来和原状态不一致"


def test_snapshot_is_json_serializable():
    """checkpoint 存的是 JSON，不是 Python 对象。"""
    s = _state()
    text = json.dumps(s.to_json(), ensure_ascii=False)
    assert "t_neg" in text
    # 也接受字符串形式直接恢复
    assert ng.NegState.from_json(text) == s


def test_version_mismatch_raises():
    """旧快照必须明确报错，不能按新结构读出默认值。"""
    data = _state().to_json()
    data["version"] = 999
    try:
        ng.NegState.from_json(data)
    except ValueError as exc:
        assert "版本" in str(exc)
    else:
        raise AssertionError("版本不匹配却恢复了")


def test_speak_does_not_touch_turns():
    """speak 只调模型；发言还没进对话 —— 这是 audit 节点存在的理由。"""
    s = _state()
    turn = ng.speak(FakeClient(TURN_JSON), s)
    assert turn is not None
    assert turn.speaker == "甲方" and turn.round_no == 1
    assert s.turns == [], "speak 把发言记进去了，audit 节点就成了摆设"
    assert s.warnings == []


def test_commit_appends_after_audit():
    s = _state()
    turn = ng.speak(FakeClient(TURN_JSON), s)
    ng.commit(s, turn)
    assert len(s.turns) == 1 and s.turns[0].speaker == "甲方"
    assert s.round_no == 0, "一轮 = 双方各说一句，现在只说了半轮"


def test_step_equals_speak_plus_commit():
    """拆完之后 `step` 的行为必须和以前一模一样。"""
    a, b = _state(), _state()
    t1 = ng.step(FakeClient(TURN_JSON), a)
    t2 = ng.speak(FakeClient(TURN_JSON), b)
    ng.commit(b, t2)
    assert t1.model_dump() == t2.model_dump()
    assert a.turns == b.turns and a.warnings == b.warnings


def test_http_turn_keeps_concession_fields():
    """Java 存的是完整 turn，回传时不能把代码判定过的让步标记丢掉。

    这个字段决定分析师能不能看到「← 换来的」。漏了的话，
    每一轮在推荐方案阶段都显示成「没让」，等于把让步核对的结论作废。
    """
    from server import NegStateIn, _to_state
    body = NegStateIn.model_validate({
        "case_id": "t_http", "summary": "x",
        "plan": [{"clause_id": "1", "text": "赔钱"}],
        "personas": {"甲方": {"name": "孙某"}, "乙方": {"name": "赵某"}},
        "turns": [{
            "round_no": 1, "speaker": "乙方", "speech": "行，三千就三千",
            "position": "松口", "acceptable_if": "无", "conceded": "从一千让到三千",
            "probing": "对方还想怎样",
            "concession_source": "换来的", "concession_trigger": "你出三千",
            "concession_risk": "",
        }],
    })
    s = _to_state(body)
    assert s.turns[0].concession_source == "换来的"
    assert s.turns[0].concession_trigger == "你出三千"


def test_http_rejects_three_parties():
    """状态层泛化，但编排层只支持两方 —— 接口必须 400，不能静默。"""
    from server import NegStateIn, _to_state
    body = NegStateIn.model_validate({
        "case_id": "x", "summary": "x",
        "plan": [{"clause_id": "1", "text": "x"}],
        "personas": {"甲方": {"name": "甲"}, "乙方": {"name": "乙"},
                     "丙方": {"name": "丙"}},
    })
    try:
        _to_state(body)
    except Exception as exc:  # noqa: BLE001
        assert getattr(exc, "status_code", None) == 400
    else:
        raise AssertionError("三方居然没被接口拒掉")


def test_finalize_splits_model_and_rule():
    """analyst 只出方案，rules 收口由 attach_caution 做。"""
    s = _state()
    assert ng.analyze(FakeClient(REC_JSON), s) is not None
    assert s.recommendation is not None
    assert s.recommendation.caution == [], "规则不该在 analyze 里跑"
    found = ng.attach_caution(s)
    assert s.recommendation.caution == [f.as_dict() for f in found]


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
