# -*- coding: utf-8 -*-
"""编排层：一次请求走一步，核对节点真的在跑，图能画出来。

这套测试守的是三条不能破的线：

1. **一次请求只出一句** —— 不能因为上了图就偷偷把整场跑完。
2. **audit 是图上的节点，不是模型** —— 越界让步必须在图里被标红。
3. **图能画出来，且看得出哪些节点没有模型** —— 这是答辩素材，也是自证。

跑法：python ai/tests/test_graph.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import graph as gr
from app import negotiate as ng

TURN_A = json.dumps({
    "speech": "拆可以谈，但我最多让到两周。",
    "position": "同意谈拆除时间",
    "acceptable_if": "补偿不低于两千五",
    "conceded": "把拆除时间从一周让到两周",
    "probing": "对方能出多少钱",
    "concession_source": "主动给的",
    "concession_trigger": "",
}, ensure_ascii=False)

TURN_B = json.dumps({
    "speech": "两千五可以，但得先说清楚恢复原样谁出钱。",
    "position": "钱可以给，责任要分清",
    "acceptable_if": "写明恢复费用归我",
    "conceded": "无",
    "probing": "对方是不是想让我全包",
    "concession_source": "没让",
    "concession_trigger": "",
}, ensure_ascii=False)

#: 底线写着「绝不道歉」，这一轮却让了口头道歉 —— audit 必须标红
TURN_APOLOGY = json.dumps({
    "speech": "行吧，那我说句对不起总行了吧。",
    "position": "愿意道歉",
    "acceptable_if": "对方别再提赔偿",
    "conceded": "口头道歉",
    "probing": "对方到底要什么",
    "concession_source": "没让",
    "concession_trigger": "",
}, ensure_ascii=False)

REC = json.dumps({
    "plan": [{"clause_id": "1", "text": "乙方于两周内拆除天井搭建物"},
             {"clause_id": "2", "text": "甲方补偿乙方三千元"}],
    "why": "第 1 轮甲方说拆除时间可以谈",
    "zopa": [{"issue": "金额", "a_needs": "两千五", "b_offers": "三千",
              "overlap": "有", "note": ""}],
    "unresolved": [],
    "next_move": "先确认工期",
}, ensure_ascii=False)


class FakeClient:
    def __init__(self, *replies: str):
        self.replies = list(replies)

    def chat(self, system, user, *, temperature=0.3, max_tokens=1200,
             on_delta=None, on_reasoning=None, thinking=None):
        return self.replies.pop(0)


def _state(apology=False) -> ng.NegState:
    return ng.NegState(
        case_id="t_graph",
        summary="天井搭建影响采光。",
        plan=[ng.Clause(clause_id="1", text="乙方拆除天井搭建物")],
        personas={
            "甲方": ng.Persona(
                name="孙某", position="要求拆除并赔偿",
                bottom_line="绝不道歉" if apology else "低于两千五不接受"),
            "乙方": ng.Persona(name="赵某", position="不拆，钱可以谈",
                              bottom_line="不拆"),
        },
        max_rounds=3,
    )


def test_one_request_one_speech():
    """图要跑完整场就糟了：Java 是一次一轮调的。"""
    s = gr.run_step(FakeClient(TURN_A), _state())
    assert len(s.turns) == 1, f"一次请求出了 {len(s.turns)} 句"
    assert s.turns[0].speaker == "甲方"
    assert s.turns[0].round_no == 1
    assert s.done is False


def test_next_request_continues_with_other_party():
    """Java 把状态原样发回来，图接着让乙方说 —— 状态不留在 Python 里。"""
    s = _state()
    s = gr.run_step(FakeClient(TURN_A), s)
    s = gr.run_step(FakeClient(TURN_B), s)
    assert [t.speaker for t in s.turns] == ["甲方", "乙方"]
    assert s.round_no == 1, "双方各说一句才算一轮"


def test_audit_node_is_code_and_runs():
    """模型让出底线里的东西 → 图上那个没有模型的节点必须标红。"""
    s = gr.run_step(FakeClient(TURN_APOLOGY), _state(apology=True))
    assert s.turns[0].concession_risk == "道歉"
    assert any("与底线冲突" not in w and "绝不让" in w for w in s.warnings), s.warnings


def test_finalize_path():
    s = _state()
    s = gr.run_step(FakeClient(TURN_A), s)
    s = gr.run_finalize(FakeClient(REC), s)
    assert s.recommendation is not None
    assert s.recommendation.caution == [] or isinstance(s.recommendation.caution, list)


def test_mermaid_labels_and_model_marker():
    text = gr.mermaid(FakeClient())
    for node, label in gr.NODE_LABELS.items():
        assert f'{node}["{label}' in text, f"图里没有节点 {node} 的中文标签"
    assert "__interrupt = after" in text, "图上应标出停在哪"
    # 有模型 / 无模型两个集合必须覆盖全部节点且不重叠
    assert gr.MODEL_NODES | gr.CODE_NODES == set(gr.NODE_LABELS)
    assert not (gr.MODEL_NODES & gr.CODE_NODES)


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
