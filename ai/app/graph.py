# -*- coding: utf-8 -*-
"""LangGraph 编排层。

## 这份文件只做两件事

1. **连线**：谁说下一句、说完之后去哪里。
2. **搬状态**：图里的状态是 `NegState.to_json()` 的 dict，进出各转一次。

**一行业务判断都不写在这里。** 让步核对在 `concession.py`，方案体检在
`plan_check.py`，图上分别是 `audit_*` / `report` 节点 —— 它们**没有模型**，
模型只能产出候选，gate 只由代码关。这是整个架构里最不能破的一条。

## 一次 HTTP 请求 = 图走一步

Java 每次把完整状态发过来。图从 `intake` 开始，走到 `audit` 后面就停住
（`interrupt_after`），把这一轮的发言交回去。**Java 仍然是唯一写者** ——
P1 阶段 Python 连持久化都不做，`InMemorySaver` 只活在这一个请求里。

P3 接上 PostgresSaver 之后，同一个 thread_id 可以跨请求续跑，那时才有
真正的 checkpoint；业务真相仍然要从 Java 的表重建。

## 画出来的图

`GET /internal/graph/mermaid` 返回的就是 `graph.get_graph().draw_mermaid()`，
节点标签在后处理里换成中文并标出**哪些节点有模型**。
"""

from __future__ import annotations

import re
import uuid
from typing import TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph

from . import negotiate as ng


class GraphState(TypedDict, total=False):
    """图里流动的状态。

    ⚠️ 只放**可 JSON 序列化**的东西 —— checkpoint 存的就是这个形状。
       `NegState` 对象不进图，进出都走 `to_json / from_json`。
    """

    neg: dict            # NegState.to_json()
    mode: str            # step（跑一句） / finalize（出推荐方案）
    turn: dict | None    # 这一轮刚生成的发言；audit 之后不再变


#: 节点说明 —— 直接进 mermaid 图，也是「校验是代码节点」这条主张的可视化。
NODE_LABELS = {
    "intake": "受理<br/>代码",
    "speaker_a": "甲方发言<br/>有模型",
    "audit_a": "让步核对<br/>代码·无模型",
    "speaker_b": "乙方发言<br/>有模型",
    "audit_b": "让步核对<br/>代码·无模型",
    "analyst": "分析师出方案<br/>有模型",
    "report": "方案体检<br/>代码·无模型",
}

#: 有模型的节点。测试会核对它和实际实现一致。
MODEL_NODES = frozenset({"speaker_a", "speaker_b", "analyst"})
CODE_NODES = frozenset(NODE_LABELS) - MODEL_NODES


def _load(state: GraphState) -> ng.NegState:
    return ng.NegState.from_json(state["neg"])


def _turn_of(state: GraphState) -> ng.Turn | None:
    data = state.get("turn")
    return ng.Turn(**data) if data else None


def _party_index(neg: ng.NegState) -> int:
    return len(neg.turns) % neg.party_count


def build_graph(client, on_speech=None):
    """建图。`client` 只被有模型的三个节点用到。

    `on_speech` 原样传给 `negotiate.speak`，流式接口用；
    回调里收到的仍然是**没校验过的半句话**，只配显示。
    """
    b = StateGraph(GraphState)

    # ── 节点 ────────────────────────────────────────────────────
    def intake(state: GraphState) -> dict:
        """受理：把快照读一遍再写回去。读不通会抛，不会静默跳过。"""
        neg = _load(state)
        return {"neg": neg.to_json(), "turn": None}

    def _speaker(expected: int):
        def node(state: GraphState) -> dict:
            neg = _load(state)
            idx = _party_index(neg)
            if idx != expected:
                # 路由和状态对不上 = 图的 bug，必须响，不能将错就错
                raise RuntimeError(
                    f"图上轮到 speaker_{'a' if expected == 0 else 'b'}，"
                    f"但状态里该 {neg.speaker()} 说话（第 {len(neg.turns)} 句）")
            turn = ng.speak(client, neg, on_speech=on_speech)
            return {
                "neg": neg.to_json(),
                "turn": turn.model_dump() if turn else None,
            }
        return node

    def _audit(expected: int):
        def node(state: GraphState) -> dict:
            """让步核对：**不调模型**。模型说「换来的」要在这里被验一遍。"""
            neg = _load(state)
            turn = _turn_of(state)
            if turn is None:
                return {"neg": neg.to_json()}
            if _party_index(neg) != expected:
                raise RuntimeError("audit 节点拿到的发言和当前轮次对不上")
            ng.commit(neg, turn)
            return {"neg": neg.to_json(), "turn": turn.model_dump()}
        return node

    def analyst(state: GraphState) -> dict:
        """分析师出推荐方案 —— 有模型，但只产出候选。"""
        neg = _load(state)
        ng.analyze(client, neg)
        return {"neg": neg.to_json()}

    def report(state: GraphState) -> dict:
        """方案体检收口 —— **不调模型**。分析师编出来的折中在这里被拦。"""
        neg = _load(state)
        ng.attach_caution(neg)
        return {"neg": neg.to_json()}

    b.add_node("intake", intake)
    b.add_node("speaker_a", _speaker(0))
    b.add_node("speaker_b", _speaker(1))
    b.add_node("audit_a", _audit(0))
    b.add_node("audit_b", _audit(1))
    b.add_node("analyst", analyst)
    b.add_node("report", report)

    # ── 路由（只由代码判断，没有模型参与）───────────────────────
    def after_intake(state: GraphState) -> str:
        if state.get("mode") == "finalize":
            return "analyst"
        neg = _load(state)
        if neg.done:
            return END
        return "speaker_a" if _party_index(neg) == 0 else "speaker_b"

    def _after_speaker(audit: str):
        def route(state: GraphState) -> str:
            return audit if state.get("turn") else END
        return route

    def after_audit(state: GraphState) -> str:
        neg = _load(state)
        if neg.done:
            return "analyst"          # 到轮数上限 → 直接出推荐方案
        return "speaker_a" if _party_index(neg) == 0 else "speaker_b"

    def after_analyst(state: GraphState) -> str:
        neg = _load(state)
        return "report" if neg.recommendation is not None else END

    # ── 连线 ────────────────────────────────────────────────────
    b.add_edge(START, "intake")
    b.add_conditional_edges("intake", after_intake, {
        "speaker_a": "speaker_a", "speaker_b": "speaker_b",
        "analyst": "analyst", END: END,
    })
    b.add_conditional_edges("speaker_a", _after_speaker("audit_a"),
                            {"audit_a": "audit_a", END: END})
    b.add_conditional_edges("speaker_b", _after_speaker("audit_b"),
                            {"audit_b": "audit_b", END: END})
    for name in ("audit_a", "audit_b"):
        b.add_conditional_edges(name, after_audit, {
            "speaker_a": "speaker_a", "speaker_b": "speaker_b",
            "analyst": "analyst",
        })
    b.add_conditional_edges("analyst", after_analyst, {
        "report": "report", END: END,
    })
    b.add_edge("report", END)

    # ⚠️ 一次请求只走一步：说完核对完就停，发言交给 Java 落库。
    #    P2 的越界让步中断会挂在这里；P3 换成 PostgresSaver 之后才能跨请求续跑。
    return b.compile(checkpointer=InMemorySaver(),
                     interrupt_after=["audit_a", "audit_b"])


def _invoke(client, state: ng.NegState, mode: str, on_speech=None) -> ng.NegState:
    graph = build_graph(client, on_speech=on_speech)
    cfg = {"configurable": {"thread_id": uuid.uuid4().hex}}
    out = graph.invoke({"neg": state.to_json(), "mode": mode}, cfg)
    return ng.NegState.from_json(out["neg"])


def run_step(client, state: ng.NegState, *, on_speech=None) -> ng.NegState:
    """图走一步（一个人说一句 + 让步核对），返回更新后的状态。"""
    return _invoke(client, state, "step", on_speech=on_speech)


def run_finalize(client, state: ng.NegState) -> ng.NegState:
    """图走到终点（分析师 + 方案体检），返回更新后的状态。"""
    return _invoke(client, state, "finalize")


def mermaid(client=None) -> str:
    """画出整张图。节点名换成中文，并标出哪些节点有模型。"""
    graph = build_graph(client).get_graph().draw_mermaid()
    for node, label in NODE_LABELS.items():
        # 原样： \tspeaker_a(speaker_a)  或  \taudit_a(audit_a<hr/>…)
        graph = re.sub(rf"(?m)^\t{node}\({node}(.*)\)$",
                       rf'\t{node}["{label}\1"]', graph)
    return graph
