# -*- coding: utf-8 -*-
"""LangGraph 编排层。

## 这份文件只做两件事

1. **连线**：谁说下一句、说完之后去哪里。
2. **搬状态**：图里的状态是 `NegState.to_json()` 的 dict，进出各转一次。

**一行业务判断都不写在这里。** 让步核对在 `concession.py`，方案体检在
`plan_check.py`，图上分别是 `audit_*` / `report` 节点 —— 它们**没有模型**，
模型只能产出候选，gate 只由代码关。这是整个架构里最不能破的一条。

## 一次 HTTP 请求 = 图走一步

Java 每次把完整状态发过来。图从 `intake` 开始，说完一句、`audit` 核对完
就把 `paused` 置真、走 END，把这一句交回去。**Java 仍然是唯一写者** ——
checkpoint 只是执行痕迹，业务真相永远从 Java 的表重建。

越界让步（P2）时，`audit` 会调 `interrupt()` 把图停住，等调解员决定。
暂停的图落在 **SQLite**（`ai/data/checkpoints.db`，默认）或 Postgres
（P3，同一个 `BaseCheckpointSaver` 接口），用 `thread_id = resume_token`
续跑；`memory` 模式只在测试里用。

⚠️ **这里的 `interrupt()` 是阻塞语义**：只能在同步线程里调
（`worker.py` / NDJSON 的线程）。**不许直接塞进 FastAPI 的 async 路由**，
否则会把整个事件循环卡住。将来接 Postgres 时用 `AsyncPostgresSaver` +
async 节点，别把这里的同步逻辑原样搬过去。

⚠️ 正常跑完的那一句会把 thread 删掉 —— 这个库**只存「等你决定」的那一句**，
不当代替 Java 的第二份账本。

## 画出来的图

`GET /internal/graph/mermaid` 返回的就是 `graph.get_graph().draw_mermaid()`，
节点标签在后处理里换成中文并标出**哪些节点有模型**。
"""

from __future__ import annotations

import logging
import os
import re
import sqlite3
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from . import concession as cc
from . import negotiate as ng

log = logging.getLogger(__name__)


#: checkpoint 存哪。
#:   sqlite（默认）—— 本地持久化，Python 重启后「等你决定」的那一句还在
#:   memory        —— 只在进程里，测试用
#: 换成 Postgres 时只换 saver 和连接串（P3），图的代码不动。
CHECKPOINT_ENV = "JIELING_CHECKPOINT"
CHECKPOINT_DB_ENV = "JIELING_CHECKPOINT_DB"
_DEFAULT_CP_DB = Path(__file__).resolve().parents[1] / "data" / "checkpoints.db"


def _checkpoint_mode() -> str:
    return (os.getenv(CHECKPOINT_ENV) or "sqlite").strip().lower()


def _make_saver():
    """返回 `(saver, close)`。close 为 None 表示不用关。"""
    mode = _checkpoint_mode()
    if mode == "memory":
        return InMemorySaver(), None
    if mode == "postgres":
        # 线上（RDS PostgreSQL）：连接串形如
        #   postgresql://user:password@host:5432/jieling
        # psycopg 延迟导入 —— 本地只跑 sqlite 时不用装它。
        import psycopg
        from langgraph.checkpoint.postgres import PostgresSaver

        dsn = (os.getenv(CHECKPOINT_DB_ENV) or "").strip()
        if not dsn:
            raise RuntimeError(
                "JIELING_CHECKPOINT=postgres 时必须设置 JIELING_CHECKPOINT_DB")
        conn = psycopg.connect(dsn, autocommit=True)
        saver = PostgresSaver(conn)
        saver.setup()
        return saver, conn.close
    path = Path(os.getenv(CHECKPOINT_DB_ENV) or _DEFAULT_CP_DB)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), check_same_thread=False, timeout=30)
    try:
        conn.execute("PRAGMA journal_mode=WAL")
    except sqlite3.Error:
        pass
    return SqliteSaver(conn), conn.close


#: 越界让步拦停开关。**默认开**（这是产品行为）；
#: 设成 0/false/off 就退回原来的「只标记不拦」，不用改代码。
INTERRUPT_ENV = "JIELING_INTERRUPT_ON_RISK"


def interrupt_enabled() -> bool:
    v = (os.getenv(INTERRUPT_ENV) or "").strip().lower()
    return v not in ("0", "false", "no", "off")


#: 同一句最多重说几次。
#: 模型重说也可能继续越界；没上限时调解员会一直点「重说」、
#: 一直弹同一张卡（2026-11-30 现场反馈）。
#: ⚠️ 最后一次（已经重说两次）**不再弹卡**：模型再越界就换成兜底发言，
#:    保证第三次生成绝不击穿底线（2026-12-01 用户要求）。
MAX_RETRIES = 2

#: 最后一次重说仍然越界时的兜底发言。按争点给一句自然的拒绝，
#: 由代码直接写，不再调模型 —— 这是「绝不越界」的唯一保证。
_SAFE_SPEECH = {
    "道歉": "道歉这事我让不了。你要真想谈，先说你那边能给什么。",
    "赔偿": "这个数我让不了。你要真想谈，先说你那边能给什么。",
    "拆除": "拆这事我让不了。你要真想谈，先说你那边能给什么。",
    "书面形式": "写成书面的我让不了。你要真想谈，先说你那边能给什么。",
}


def _safe_turn(turn: ng.Turn, neg: ng.NegState, topic: str) -> ng.Turn:
    """把越界的末次发言换成一句守住底线的话（纯代码，不过模型）。"""
    p = neg.personas[turn.speaker]
    turn.speech = _SAFE_SPEECH.get(
        topic, f"{topic}这事我让不了。你要真想谈，先说你那边能给什么。")
    turn.position = p.position or "守住底线"
    turn.acceptable_if = "对方先给出具体条件"
    turn.probing = "对方会不会换个条件"
    turn.conceded = "无"
    turn.concession_source = "没让"
    turn.concession_trigger = ""
    turn.concession_risk = ""
    return turn


@dataclass
class Pending:
    """一句被拦下来的发言 —— 还没落库，等调解员决定。"""

    token: str
    reason: str
    topic: str          # 撞上底线的争点，如「道歉」
    speaker: str
    conceded: str
    turn: dict
    retries: int = 0    # 这一句已经重说过几次（跨 run_resume 存在 checkpoint 里）

    def as_dict(self) -> dict:
        return {
            "resume_token": self.token,
            "reason": self.reason,
            "topic": self.topic,
            "speaker": self.speaker,
            "conceded": self.conceded,
            "turn": self.turn,
            # 已经重说过几次：前端据此提示「这是最后一次重说」
            "retries": self.retries,
            # 前端据此禁用「让他重说」；老数据没有这个字段时按 True 处理
            "can_retry": self.retries < MAX_RETRIES,
        }


#: 等待决定的暂停运行。key 是一次性的 resume_token。
#: ⚠️ 只活在这个 Python 进程里，而且**不是业务真相** —— 丢了最多重跑这一句，
#:    已经落库的轮次在 Java 那边。P3 接 PostgresSaver 之后再持久化。
_PENDING: dict[str, tuple[object, dict]] = {}
_MAX_PENDING = 32


class GraphState(TypedDict, total=False):
    """图里流动的状态。

    ⚠️ 只放**可 JSON 序列化**的东西 —— checkpoint 存的就是这个形状。
       `NegState` 对象不进图，进出都走 `to_json / from_json`。
    """

    neg: dict            # NegState.to_json()
    mode: str            # step（跑一句） / finalize（出推荐方案）
    turn: dict | None    # 这一轮刚生成的发言；audit 之后不再变
    retry_hint: str | None   # 「重跑这一句」时要守住的那个争点
    retries: int             # 这一句已经重说过几次（跟着 checkpoint 一起走）
    resumed: bool            # 这次运行是从暂停里恢复的
    paused: bool             # 恢复后已经处理完这一句，图该停了
    error: str | None        # 这一句没产出（模型输出不合 schema 等）


#: 节点说明 —— 直接进 mermaid 图，也是「校验是代码节点」这条主张的可视化。
NODE_LABELS = {
    "intake": "受理<br/>代码",
    "speaker_a": "甲方发言<br/>有模型",
    "audit_a": "让步核对<br/>代码·无模型<br/><em>越界时拦停</em>",
    "speaker_b": "乙方发言<br/>有模型",
    "audit_b": "让步核对<br/>代码·无模型<br/><em>越界时拦停</em>",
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


def build_graph(client, on_speech=None, interrupt_on_risk=None, saver=None,
                temperature=None):
    """建图。`client` 只被有模型的三个节点用到。

    `on_speech` 原样传给 `negotiate.speak`，流式接口用；
    回调里收到的仍然是**没校验过的半句话**，只配显示。

    `interrupt_on_risk` 为真时，audit 节点会在**越界让步**上调用
    LangGraph 的 `interrupt()` 把图停下来（P2）。None 表示读环境变量，
    默认开 —— 设 `JIELING_INTERRUPT_ON_RISK=0` 退回只标记不拦。

    `temperature` 只给敏感度扫描用（P6）：把发言温度压到 0.2，
    让差异尽量来自「改了一条底线」而不是模型即兴发挥。None = 推演默认 0.7。

    `saver` 不传就用 InMemorySaver（只活在这次调用里）。
    """
    if interrupt_on_risk is None:
        interrupt_on_risk = interrupt_enabled()
    b = StateGraph(GraphState)

    # ── 节点 ────────────────────────────────────────────────────
    def intake(state: GraphState) -> dict:
        """受理：把快照读一遍再写回去。读不通会抛，不会静默跳过。"""
        neg = _load(state)
        # ⚠️ 状态层是泛化的（party_count 按人数轮转），但**图只画了两方**。
        #    三方调解在实务里常见，可那要先泛化 speaker/audit 节点；
        #    在那之前把「只支持两方」变成显式契约，别静默走错人。
        if neg.party_count != 2:
            raise ValueError(
                f"编排层目前只支持两方当事人（收到 {neg.party_count} 方）；"
                "三方要先泛化 speaker/audit 节点")
        return {"neg": neg.to_json(), "turn": None, "error": None}

    def _speaker(expected: int):
        def node(state: GraphState) -> dict:
            neg = _load(state)
            idx = _party_index(neg)
            if idx != expected:
                # 路由和状态对不上 = 图的 bug，必须响，不能将错就错
                raise RuntimeError(
                    f"图上轮到 speaker_{'a' if expected == 0 else 'b'}，"
                    f"但状态里该 {neg.speaker()} 说话（第 {len(neg.turns)} 句）")
            hint = state.get("retry_hint") or ""
            retries = int(state.get("retries") or 0)
            temp = 0.7 if temperature is None else temperature
            if hint:
                # 重说压低随机性：第一次 0.35，最后一次 0.2 —— 减少「换个说法又让了」
                temp = 0.2 if retries >= MAX_RETRIES else 0.35
            turn = ng.speak(client, neg, on_speech=on_speech, retry_hint=hint,
                            last_chance=retries >= MAX_RETRIES,
                            temperature=temp)
            out = {
                "neg": neg.to_json(),
                "turn": turn.model_dump() if turn else None,
                # 约束只用一次；重跑出来的这一句要重新核对
                "retry_hint": None,
            }
            if turn is None:
                # 图自己也要知道「我是失败了」，不能只靠上层看 turn=None 推断
                out["error"] = (neg.warnings[-1] if neg.warnings
                                else "这一句没有产出")
            return out
        return node

    def _audit(expected: int):
        def node(state: GraphState) -> dict:
            """让步核对：**不调模型**。模型说「换来的」要在这里被验一遍。

            越界让步（P2）：调 `interrupt()` 把图停住，等调解员选
            「重跑这一句 / 接受风险」。**判定仍然是 `concession.conflicts_bottom_line`，
            是纯代码** —— 停下来的理由不来自模型。
            """
            neg = _load(state)
            turn = _turn_of(state)
            if turn is None:
                return {"neg": neg.to_json()}
            if _party_index(neg) != expected:
                raise RuntimeError("audit 节点拿到的发言和当前轮次对不上")

            topic = cc.conflicts_bottom_line(
                turn.conceded, neg.personas[turn.speaker].bottom_line)
            retries = int(state.get("retries") or 0)
            if interrupt_on_risk and topic:
                if retries >= MAX_RETRIES:
                    # ⚠️ 最后一次重说仍然越界：**不弹卡**，由代码换成守住底线的一句。
                    #    这是「第三次绝不击穿底线」的保证，不依赖模型听话。
                    turn = _safe_turn(turn, neg, topic)
                    neg.warnings.append(
                        f"第{turn.round_no}轮 {turn.speaker}：重说两次仍然越界，"
                        f"已自动换成守住「{topic}」底线的发言（不再询问）")
                else:
                    decision = interrupt({
                        "reason": "越界让步",
                        "topic": topic,
                        "speaker": turn.speaker,
                        "conceded": turn.conceded,
                        "speech": turn.speech,
                        # 卡片要据此决定还能不能再重说
                        "retries": retries,
                    })
                    if decision == "retry":
                        # 不 commit：这一句作废，回到同一方重新说。
                        # 次数跟着 checkpoint 走 —— 重说也是同一张图接着跑。
                        return {"neg": neg.to_json(), "turn": None,
                                "retry_hint": topic, "resumed": True,
                                "retries": retries + 1}
                    # accept 落到下面正常 commit

            ng.commit(neg, turn)
            # ⚠️ 一次请求只出一句：commit 完就标记停下。
            #    不靠静态 interrupt_after —— 实测它在「恢复出来的运行」里不触发，
            #    重跑那一句会顺手把下一个人也跑了。显式标记在哪次运行里都成立。
            return {"neg": neg.to_json(), "turn": turn.model_dump(),
                    "paused": True}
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
            if state.get("error"):
                return END           # 失败：图到此为止，原因在 state.error
            return audit if state.get("turn") else END
        return route

    def _after_audit(speaker: str):
        def route(state: GraphState) -> str:
            if state.get("paused"):
                return END           # 正常一句：交给 Java 落库
            return speaker           # 只有「重跑」会走到这里：同一个人重说
        return route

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
    # 重跑只回到**同一个人**：audit_a 不可能把话递给乙方
    b.add_conditional_edges("audit_a", _after_audit("speaker_a"),
                            {"speaker_a": "speaker_a", END: END})
    b.add_conditional_edges("audit_b", _after_audit("speaker_b"),
                            {"speaker_b": "speaker_b", END: END})
    b.add_conditional_edges("analyst", after_analyst, {
        "report": "report", END: END,
    })
    b.add_edge("report", END)

    # ⚠️ 一次请求只走一步：audit 节点 commit 后把 `paused` 置真，图在 after_audit
    #    停到 END。**不用静态 interrupt_after** —— 它在恢复出来的运行里不触发，
    #    重跑那一句会把下一个人也跑掉（实测）。
    return b.compile(checkpointer=saver if saver is not None else InMemorySaver())


def _remember(token: str, graph, cfg: dict) -> None:
    """只给 memory 模式用：记住暂停的那张图。"""
    if len(_PENDING) >= _MAX_PENDING:
        # 先进先出。这里丢掉的只是「等调解员点一下」的执行痕迹，
        # 业务数据在 Java；最坏情况是那一句要重跑。
        _PENDING.pop(next(iter(_PENDING)))
    _PENDING[token] = (graph, cfg)


def _delete_thread(saver, token: str) -> None:
    """这一句已经处理完，把执行痕迹删掉 —— checkpoint 只留「等你决定」的。"""
    try:
        saver.delete_thread(token)
    except Exception:  # noqa: BLE001
        # 删不掉只影响执行痕迹，不影响业务数据；留 debug 免得悄悄泄漏
        log.debug("删除 checkpoint 失败（token=%s）", token, exc_info=True)


def _result(out: dict, token: str) -> tuple[ng.NegState, Pending | None]:
    """把一次图的运行结果翻译成「状态 + 有没有停在越界让步上」。"""
    neg = ng.NegState.from_json(out["neg"])
    interrupts = out.get("__interrupt__") or []
    if not interrupts:
        return neg, None
    value = getattr(interrupts[0], "value", {}) or {}
    return neg, Pending(
        token=token,
        reason=str(value.get("reason") or "越界让步"),
        topic=str(value.get("topic") or ""),
        speaker=str(value.get("speaker") or ""),
        conceded=str(value.get("conceded") or ""),
        turn=out.get("turn") or {},
        retries=int(value.get("retries") or 0),
    )


def run_step(client, state: ng.NegState, *, on_speech=None,
             interrupt_on_risk=None,
             temperature=None,
             saver=None) -> tuple[ng.NegState, Pending | None]:
    """图走一步（一个人说一句 + 让步核对）。

    返回 `(状态, 暂停信息)`。暂停信息不为 None 表示这一句越界了、
    **还没 commit**，等调解员调 `run_resume` 决定。

    `thread_id` 就是 `resume_token` —— SQLite 模式下 Python 重启后还能找回这张图。
    `temperature` 仅供敏感度扫描压低随机性，推演不传。

    `saver` 也只给扫描用：扫描**永远不会暂停**（拦停是关的），没必要每一步
    开一次 SQLite 连接。传一个 `InMemorySaver` 进去，整个扫描共用一份。
    ⚠️ 传了 saver 就不能指望 `run_resume` 接回来 —— 它认的是默认的 saver。
    """
    token = uuid.uuid4().hex
    if saver is not None:
        own_saver, close = saver, None
    else:
        own_saver, close = _make_saver()
    graph = build_graph(client, on_speech=on_speech,
                        interrupt_on_risk=interrupt_on_risk, saver=own_saver,
                        temperature=temperature)
    cfg = {"configurable": {"thread_id": token}}
    try:
        out = graph.invoke({"neg": state.to_json(), "mode": "step"}, cfg)
        neg, pending = _result(out, token)
        if pending is not None:
            # memory 模式（没传 saver）：得把图对象留着，run_resume 才能接
            if saver is None and close is None:
                _remember(token, graph, cfg)
        else:
            _delete_thread(own_saver, token)  # 正常一句，痕迹不留
        return neg, pending
    finally:
        if close:
            close()


def run_resume(client, token: str,
               decision: str) -> tuple[ng.NegState, Pending | None]:
    """接着一句被拦下来的发言往下走。

    decision:
        accept  接受风险 → 这一句落进对话，推荐方案里永久带 ⚠️
        retry   重跑这一句 → 回到同一方，带着「不许再让 X」的加重约束

    SQLite 模式下这里会**重新建一张图** —— checkpoint 在磁盘上，
    所以 Python 重启过也能接回来。
    """
    if decision not in ("accept", "retry"):
        raise ValueError(f"不认识的决定：{decision!r}")

    # ⚠️ 重说必须封顶：模型重说也未必守得住底线，没上限时调解员会一直点、
    #    一直弹同一张卡。检查放在 pop / invoke 之前 —— 被拒之后这张卡还要能用
    #    「就这样用」处理掉，不能连等待状态一起丢掉。
    def _guard_retry(values: dict) -> None:
        if decision == "retry" and int(values.get("retries") or 0) >= MAX_RETRIES:
            raise ValueError(
                f"这句已经重说过 {MAX_RETRIES} 次了 —— 只能就这样用，"
                "或者点「重来」再开一场")

    if _checkpoint_mode() == "memory":
        entry = _PENDING.get(token)
        if entry is None:
            raise LookupError("这一句的等待已经过期，请重新跑这一轮")
        graph, cfg = entry
        _guard_retry(graph.get_state(cfg).values)
        _PENDING.pop(token, None)
        out = graph.invoke(Command(resume=decision), cfg)
        neg, pending = _result(out, token)
        if pending is not None:               # 重跑又越界：同一张图继续等
            _remember(token, graph, cfg)
        return neg, pending

    saver, close = _make_saver()
    graph = build_graph(client, saver=saver)
    cfg = {"configurable": {"thread_id": token}}
    try:
        values = graph.get_state(cfg).values
        if not values:
            raise LookupError("这一句的等待已经过期，请重新跑这一轮")
        _guard_retry(values)
        out = graph.invoke(Command(resume=decision), cfg)
        neg, pending = _result(out, token)
        if pending is None:
            _delete_thread(saver, token)
        return neg, pending
    finally:
        if close:
            close()


def run_finalize(client, state: ng.NegState) -> ng.NegState:
    """图走到终点（分析师 + 方案体检），返回更新后的状态。"""
    graph = build_graph(client)
    cfg = {"configurable": {"thread_id": uuid.uuid4().hex}}
    out = graph.invoke({"neg": state.to_json(), "mode": "finalize"}, cfg)
    return ng.NegState.from_json(out["neg"])


def mermaid(client=None) -> str:
    """画出整张图。节点名换成中文，并标出哪些节点有模型。"""
    graph = build_graph(client).get_graph().draw_mermaid()
    for node, label in NODE_LABELS.items():
        # 原样： \tspeaker_a(speaker_a)  或  \taudit_a(audit_a<hr/>…)
        graph = re.sub(rf"(?m)^\t{node}\({node}(.*)\)$",
                       rf'\t{node}["{label}\1"]', graph)
    return graph
