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
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# 单元测试用 memory 模式：不往 ai/data/checkpoints.db 里写测试数据。
# SQLite 落盘另有专门一条测试。
os.environ.setdefault("JIELING_CHECKPOINT", "memory")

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
        self.last_system = ""

    def chat(self, system, user, *, temperature=0.3, max_tokens=1200,
             on_delta=None, on_reasoning=None, thinking=None, retries=None):
        self.last_system = system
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
    s, pending = gr.run_step(FakeClient(TURN_A), _state(), interrupt_on_risk=False)
    assert pending is None
    assert len(s.turns) == 1, f"一次请求出了 {len(s.turns)} 句"
    assert s.turns[0].speaker == "甲方"
    assert s.turns[0].round_no == 1
    assert s.done is False


def test_next_request_continues_with_other_party():
    """Java 把状态原样发回来，图接着让乙方说 —— 状态不留在 Python 里。"""
    s = _state()
    s, _ = gr.run_step(FakeClient(TURN_A), s, interrupt_on_risk=False)
    s, _ = gr.run_step(FakeClient(TURN_B), s, interrupt_on_risk=False)
    assert [t.speaker for t in s.turns] == ["甲方", "乙方"]
    assert s.round_no == 1, "双方各说一句才算一轮"


def test_audit_node_is_code_and_runs():
    """模型让出底线里的东西 → 图上那个没有模型的节点必须标红。"""
    s, pending = gr.run_step(FakeClient(TURN_APOLOGY), _state(apology=True),
                             interrupt_on_risk=False)
    assert pending is None, "拦停关着的时候不能停"
    assert s.turns[0].concession_risk == "道歉"
    assert any("与底线冲突" not in w and "绝不让" in w for w in s.warnings), s.warnings


TURN_SAFE = json.dumps({
    "speech": "道歉的事别再提了。别的都可以谈。",
    "position": "守住底线",
    "acceptable_if": "对方不再要求道歉",
    "conceded": "无",
    "probing": "对方会不会换条件",
    "concession_source": "没让",
    "concession_trigger": "",
}, ensure_ascii=False)


def test_risk_interrupts_before_commit():
    """P2：越界让步**不能先落库再问** —— 停的时候 turns 里还没有这一句。"""
    s, pending = gr.run_step(FakeClient(TURN_APOLOGY), _state(apology=True),
                             interrupt_on_risk=True)
    assert pending is not None, "越界了却没停"
    assert pending.topic == "道歉"
    assert pending.speaker == "甲方"
    assert pending.reason == "越界让步"
    assert s.turns == [], "拦下来的那一句不能先落进对话"
    assert pending.turn["speech"].startswith("行吧")
    assert pending.token


def test_resume_accept_commits_and_marks_risk():
    s, pending = gr.run_step(FakeClient(TURN_APOLOGY), _state(apology=True),
                             interrupt_on_risk=True)
    s2, p2 = gr.run_resume(None, pending.token, "accept")
    assert p2 is None
    assert len(s2.turns) == 1
    assert s2.turns[0].concession_risk == "道歉"


def test_resume_retry_regenerates_with_constraint():
    """重跑要真的带上「不许再让 X」的约束，不是把同一句再要一遍。"""
    fake = FakeClient(TURN_APOLOGY, TURN_SAFE)
    s, pending = gr.run_step(fake, _state(apology=True), interrupt_on_risk=True)
    s2, p2 = gr.run_resume(None, pending.token, "retry")
    assert p2 is None, "重跑出来的是守住底线的话，不该再停"
    assert len(s2.turns) == 1
    assert s2.turns[0].concession_risk == ""
    assert "不许再让「道歉」" in fake.last_system, "重跑没有加重约束"
    assert s2.round_no == 0, "重跑只补这一句，不能顺手把下一句也跑了"


def test_final_retry_replaces_instead_of_asking():
    """重说两次仍越界：第三次**不弹卡**，代码换成守住底线的一句（2026-12-01）。"""
    fake = FakeClient(TURN_APOLOGY, TURN_APOLOGY, TURN_APOLOGY)
    s, p0 = gr.run_step(fake, _state(apology=True), interrupt_on_risk=True)
    assert p0.as_dict()["can_retry"] is True

    s, p1 = gr.run_resume(None, p0.token, "retry")
    assert p1 is not None and p1.as_dict()["can_retry"] is True
    assert "最后一次重说" not in fake.last_system, "第一次重说不该吓唬模型"

    s, p2 = gr.run_resume(None, p1.token, "retry")
    assert p2 is None, "最后一次重说不能再弹卡"
    assert "最后一次重说" in fake.last_system, "最后一次重说要把后果说死"
    assert len(s.turns) == 1
    # 模型还是让了「道歉」，但落进对话的是代码兜底的那句
    assert s.turns[0].conceded == "无"
    assert s.turns[0].concession_risk == ""
    assert "道歉这事我让不了" in s.turns[0].speech
    assert any("重说两次仍然越界" in w for w in s.warnings)


def test_final_retry_keeps_safe_model_reply():
    """最后一次重说如果模型守住了，就正常用模型的话，不触发兜底。"""
    fake = FakeClient(TURN_APOLOGY, TURN_APOLOGY, TURN_SAFE)
    s, p0 = gr.run_step(fake, _state(apology=True), interrupt_on_risk=True)
    s, p1 = gr.run_resume(None, p0.token, "retry")
    s, p2 = gr.run_resume(None, p1.token, "retry")
    assert p2 is None
    assert len(s.turns) == 1
    assert s.turns[0].speech == "道歉的事别再提了。别的都可以谈。"
    assert not any("重说两次仍然越界" in w for w in s.warnings)


def test_resume_token_is_one_shot():
    s, pending = gr.run_step(FakeClient(TURN_APOLOGY), _state(apology=True),
                             interrupt_on_risk=True)
    gr.run_resume(None, pending.token, "accept")
    try:
        gr.run_resume(None, pending.token, "accept")
    except LookupError:
        pass
    else:
        raise AssertionError("同一个 token 用了两次")


def test_accepted_risk_stays_in_recommendation():
    """接受风险之后，推荐方案里那个 ⚠️ 必须一直在。"""
    s, pending = gr.run_step(FakeClient(TURN_APOLOGY), _state(apology=True),
                             interrupt_on_risk=True)
    s, _ = gr.run_resume(None, pending.token, "accept")
    s = gr.run_finalize(FakeClient(REC), s)
    msgs = [c["message"] for c in s.recommendation.caution]
    assert any("当面核实" in m and "第 1 轮" in m for m in msgs), msgs


def test_sqlite_checkpoint_survives_rebuild():
    """P3 本地版：checkpoint 落盘 —— 换一张图、换一个 saver 还能接回来。

    这就是「Python 重启之后，等调解员决定的那一句还在」。
    """
    import tempfile

    old = {k: os.environ.get(k)
           for k in (gr.CHECKPOINT_ENV, gr.CHECKPOINT_DB_ENV)}
    os.environ[gr.CHECKPOINT_ENV] = "sqlite"
    os.environ[gr.CHECKPOINT_DB_ENV] = os.path.join(
        tempfile.mkdtemp(prefix="jieling-cp-"), "cp.db")
    try:
        s, pending = gr.run_step(FakeClient(TURN_APOLOGY), _state(apology=True),
                                 interrupt_on_risk=True)
        assert pending is not None
        # 模拟 Python 重启：内存里的暂停图清掉；run_resume 会重新建图 + 新 saver
        gr._PENDING.clear()
        s2, p2 = gr.run_resume(None, pending.token, "accept")
        assert p2 is None
        assert len(s2.turns) == 1
        assert s2.turns[0].concession_risk == "道歉"
    finally:
        for k, v in old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def test_finalize_path():
    s = _state()
    s, _ = gr.run_step(FakeClient(TURN_A), s, interrupt_on_risk=False)
    s = gr.run_finalize(FakeClient(REC), s)
    assert s.recommendation is not None
    assert s.recommendation.caution == [] or isinstance(s.recommendation.caution, list)


def test_mermaid_labels_and_model_marker():
    text = gr.mermaid(FakeClient())
    for node, label in gr.NODE_LABELS.items():
        assert f'{node}["{label}' in text, f"图里没有节点 {node} 的中文标签"
    assert "越界时拦停" in text, "图上应标出拦停在哪"
    # 有模型 / 无模型两个集合必须覆盖全部节点且不重叠
    assert gr.MODEL_NODES | gr.CODE_NODES == set(gr.NODE_LABELS)
    assert not (gr.MODEL_NODES & gr.CODE_NODES)
    # 重跑只回到同一个人：图上不能画跨人的边
    assert "audit_a -.-> speaker_b" not in text
    assert "audit_b -.-> speaker_a" not in text


def test_three_parties_rejected():
    """状态层按人数泛化，但图只支持两方 —— 必须显式报错，不能静默走错。"""
    s = _state()
    s.personas["丙方"] = ng.Persona(name="丙某", position="旁听",
                                    bottom_line="不参与")
    try:
        gr.run_step(FakeClient(TURN_A), s, interrupt_on_risk=False)
    except ValueError as exc:
        assert "两方" in str(exc)
    else:
        raise AssertionError("三方居然没被拒")


def test_failure_is_marked_on_graph_state():
    """模型两次输出都不合 schema：图要自己带 error，而不是只剩 turn=None。"""
    graph = gr.build_graph(FakeClient("不是 JSON", "还不是"), interrupt_on_risk=False)
    cfg = {"configurable": {"thread_id": "t_fail"}}
    out = graph.invoke({"neg": _state().to_json(), "mode": "step"}, cfg)
    assert out.get("error"), "图上没有失败标记"
    assert out.get("turn") is None


def test_http_step_and_resume_shapes():
    """Java 拿到的字段名必须在这里对上：interrupted / pending.resume_token。"""
    import os
    import server

    body = server.NegStateIn.model_validate({
        "case_id": "t_api", "summary": "天井搭建影响采光",
        "plan": [{"clause_id": "1", "text": "乙方书面道歉"}],
        "personas": {
            "甲方": {"name": "孙某", "position": "要求道歉", "bottom_line": "绝不道歉"},
            "乙方": {"name": "赵某", "position": "不拆", "bottom_line": "不拆"},
        },
        "turns": [], "max_rounds": 2,
    })
    old_client = server._client
    old_flag = os.environ.get(gr.INTERRUPT_ENV)
    server._client = lambda: FakeClient(TURN_APOLOGY, TURN_SAFE)
    os.environ[gr.INTERRUPT_ENV] = "1"
    try:
        out = server.internal_negotiate_step(body)
        assert out["interrupted"] is True
        assert out["pending"]["topic"] == "道歉"
        assert out["pending"]["speaker"] == "甲方"
        assert out["pending"]["can_retry"] is True
        token = out["pending"]["resume_token"]

        out2 = server.internal_negotiate_resume(
            server.ResumeIn(resume_token=token, decision="retry"))
        assert out2["interrupted"] is False
        assert out2["turn"]["speaker"] == "甲方"
        assert out2["turn"]["concession_risk"] == ""
    finally:
        server._client = old_client
        if old_flag is None:
            os.environ.pop(gr.INTERRUPT_ENV, None)
        else:
            os.environ[gr.INTERRUPT_ENV] = old_flag


def test_pending_is_written_to_outbox():
    """拦下来的那一句不落库，但必须写进 outbox。

    Java 连「有一句在等」都没收到时（重启），GET 靠这条自愈。
    ⚠️ 这个测试守的是「pending 的持久副本」不是注释里的一句话。
    """
    import server

    body = server.NegStateIn.model_validate({
        "case_id": "t_api", "summary": "天井搭建影响采光",
        "plan": [{"clause_id": "1", "text": "乙方书面道歉"}],
        "personas": {
            "甲方": {"name": "孙某", "position": "要求道歉", "bottom_line": "绝不道歉"},
            "乙方": {"name": "赵某", "position": "不拆", "bottom_line": "不拆"},
        },
        "turns": [], "max_rounds": 2, "neg_id": "n_pending_test",
    })
    old_client, old_put = server._client, server.ob.put
    old_flag = os.environ.get(gr.INTERRUPT_ENV)
    calls = []

    def fake_put(neg_id, payload):
        calls.append((neg_id, payload))
        return "ob_test"

    server._client = lambda: FakeClient(TURN_APOLOGY)
    server.ob.put = fake_put
    os.environ[gr.INTERRUPT_ENV] = "1"
    try:
        out = server.internal_negotiate_step(body)
        assert out["interrupted"] is True
        assert calls, "pending 没有写 outbox"
        assert calls[0][0] == "n_pending_test"
        assert calls[0][1]["kind"] == "pending"
        assert calls[0][1]["pending"]["topic"] == "道歉"
        assert calls[0][1]["turn_index"] == 0
    finally:
        server._client, server.ob.put = old_client, old_put
        if old_flag is None:
            os.environ.pop(gr.INTERRUPT_ENV, None)
        else:
            os.environ[gr.INTERRUPT_ENV] = old_flag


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
