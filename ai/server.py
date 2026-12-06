# -*- coding: utf-8 -*-
"""
内部 HTTP 接口。**Java 是唯一写者，这里不持久化任何业务状态。**

⚠️ 只有 `/internal/*` 是给 Java 调的接口；Python 不再对外提供 `/api/*`，
   也不再 serve 前端静态文件（前端由 Java 的 `web/dist` 提供）。

跑法（在 ai/ 目录下）：
    D:/python/python.exe -m uvicorn server:app --port 8100
"""

from __future__ import annotations

import json
import logging
import queue
import threading
import time
from functools import lru_cache
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse, StreamingResponse
from pydantic import BaseModel, Field

from app.llm import MaaSClient
from app import cache as rcache
from app import graph as gr
from app import jobs
from app import outbox as ob
from app import progress as prog
from app import negotiate as ng
from app import sensitivity as sens
from app import plan_check as pc
from app import plan_gen as pg
from app import assistant
from app import persona_check as pcheck
from app import bottom_line as bl
from app import case_draft as cd
from app.rag import cases, cite, statutes

ROOT = Path(__file__).resolve().parent
log = logging.getLogger("jieling.server")

app = FastAPI(title="解铃沙盘 API", version="0.2.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"], allow_headers=["*"],
)

NEWLINE = chr(10)   # NDJSON 的行分隔符。用常量，避免转义问题。


@app.on_event("startup")
def _startup() -> None:
    # 只预热模型连接；不建表、不播种 —— 业务数据全在 Java 那边。
    threading.Thread(target=_warm_up, daemon=True).start()


def _warm_up() -> None:
    """启动时先把连接热起来。

    ⚠️ 不热的话，**第一个真实请求**要付一次冷启动：
    实测编码一个问题 1.43 秒，热起来之后 0.2 秒 —— 差的是 TCP + TLS 握手。
    放在后台线程里跑，不挡服务启动；失败了也不影响任何功能。

    只发一个 1 token 的对话请求，成本可以忽略。
    """
    try:
        from app.rag.embed import embed_one
        embed_one("预热")
    except Exception:      # noqa: BLE001
        pass
    try:
        _client().chat("你是助手", "回一个字", max_tokens=1)
    except Exception:      # noqa: BLE001
        pass


# ── 工具 ────────────────────────────────────────────────────────────

@lru_cache(maxsize=1)
def _client() -> MaaSClient:
    """进程内单例。

    ⚠️ 原来是每次请求都 `MaaSClient.from_env(...)`：
    1. 每次都重读一遍 .env（磁盘 IO）；
    2. **节流状态存在实例上**（`_last`），每次新建等于节流从没生效过 ——
       MaaS 限流 1 请求/秒，撞上就 429 重试，白白多等 1.5 秒。
    单例之后两个问题一起没了。
    """
    return MaaSClient.from_env(ROOT.parent / ".env")


def _err(status: int, code: str, message: str):
    raise HTTPException(status, detail={"error": {"code": code, "message": message}})


# ── 共用的条款形状 ──────────────────────────────────────────────────

class ClauseIn(BaseModel):
    clause_id: str
    text: str


# ── 内部接口：多轮对抗推演（给 Java 调）────────────────────────────

class NegPersona(BaseModel):
    name: str
    role: str = ""
    position: str = ""
    bottom_line: str = ""
    life_situation: list[str] = Field(default_factory=list)
    notes: str = ""


class NegTurn(BaseModel):
    round_no: int = 0
    speaker: str = ""
    speech: str = ""
    position: str = ""
    acceptable_if: str = ""
    conceded: str = ""
    probing: str = ""
    # ⚠️ 这三项是**代码判定**的结果，Java 原样存着（turnsJson 里就是完整 turn），
    #    回传时必须接着传 —— 漏了的话，分析师看到的每一轮都变成「没让」，
    #    「← 换来的」这个标记在推荐方案阶段会凭空消失。
    concession_source: str = "没让"
    concession_trigger: str = ""
    concession_risk: str = ""


class NegStateIn(BaseModel):
    case_id: str
    summary: str
    plan: list[ClauseIn]
    personas: dict[str, NegPersona]
    turns: list[NegTurn] = Field(default_factory=list)
    max_rounds: int = 6
    #: 这一场推演的 id —— 只用于进度广播（P4），不参与推演
    neg_id: str = ""


def _to_state(body: NegStateIn) -> ng.NegState:
    # 状态层按人数泛化，但编排图只画了两方 —— 多出来的当场说清楚
    if len(body.personas) != 2:
        _err(400, "two_parties_only",
             f"编排层目前只支持两方当事人（收到 {len(body.personas)} 方）")
    return ng.NegState(
        case_id=body.case_id, summary=body.summary,
        plan=[ng.Clause(**c.model_dump()) for c in body.plan],
        personas={k: ng.Persona(**v.model_dump()) for k, v in body.personas.items()},
        turns=[ng.Turn(**t.model_dump()) for t in body.turns],
        max_rounds=body.max_rounds,
    )


@app.post("/internal/negotiate/step")
def internal_negotiate_step(body: NegStateIn):
    """跑一轮，返回这一轮 + 是否已到轮数上限。

    Java 持有全部状态，这里只负责「根据当前状态算出下一轮」。
    内部走 `graph.run_step`：图从 intake 走到 audit 就停（interrupt_after），
    **一次请求仍然只出一句**。
    """
    state = _to_state(body)
    if state.done:
        return {"done": True, "turn": None, "warning": "已经到轮数上限"}
    who = state.speaker()
    rnd = state.round_no + 1
    prog.publish(body.neg_id, status="running", speaker=who, round=rnd, speech="")
    before = len(state.turns)
    try:
        state, pending = gr.run_step(_client(), state)
    except Exception as exc:  # noqa: BLE001
        # 友好返回给界面，但完整堆栈必须进日志 —— 否则图里的真 bug
        # 会被包装成「这一轮失败」，永远查不到。
        log.exception("negotiate step 失败（neg=%s）", body.neg_id)
        prog.publish(body.neg_id, status="error", speaker=who, round=rnd,
                     message=f"{type(exc).__name__}: {exc}")
        return {"done": False, "turn": None, "warning": f"{type(exc).__name__}: {exc}"}
    if pending is not None:
        # ⚠️ 这一句**没有 commit**。Java 拿到 pending 后不能把它写进 turnsJson，
        #    要等调解员决定，再调 /internal/negotiate/resume。
        prog.publish(body.neg_id, status="interrupted", speaker=pending.speaker,
                     round=rnd, speech=pending.turn.get("speech", ""))
        # pending 也写 outbox：万一 Java 连「有一句在等」都没收到（重启了），
        # GET 时还能把这张卡片拉出来。turn_index 防重复。
        ob.put(body.neg_id, {
            "kind": "pending", "turn_index": before,
            "pending": pending.as_dict(), "warnings": state.warnings,
        })
        return {"interrupted": True, "pending": pending.as_dict(),
                "turn": None, "done": False, "warning": None,
                "warnings": state.warnings}
    turn = state.turns[-1] if len(state.turns) > before else None
    if turn is None:
        prog.publish(body.neg_id, status="error", speaker=who, round=rnd,
                     message=state.warnings[-1] if state.warnings else "这一轮 AI 没答上来（不是你的问题）")
        return {"done": False, "turn": None,
                "warning": state.warnings[-1] if state.warnings else "这一轮 AI 没答上来（不是你的问题）"}
    prog.publish(body.neg_id, status="done", speaker=turn.speaker,
                 round=turn.round_no, speech=turn.speech)
    # 先写 outbox 再回 Java：万一 Java 在落库前重启，这一句还能被接回来
    outbox_id = ob.put(body.neg_id, {
        "kind": "step", "turn_index": before,
        "turn": turn.model_dump(), "warnings": state.warnings,
    })
    # ⚠️ 这里会把「让步与底线冲突」之类的核对结果带回去 ——
    # 界面上要看得见，不能让分析层自己知道而调解员不知道
    return {"done": state.done, "turn": turn.model_dump(), "warning": None,
            "warnings": state.warnings, "outbox_id": outbox_id}


@app.post("/internal/negotiate/step-stream")
def internal_negotiate_step_stream(body: NegStateIn):
    """和 `/internal/negotiate/step` 一模一样，只是**边生成边吐**。

    一行一个 JSON：

        {"type":"delta","speech":"孙先生，这事儿…"}   逐字长出来的那句话
        {"type":"turn", "turn":{…}, "warnings":[…]}  最终结果，和 step 的返回相同
        {"type":"error","message":"…"}               失败

    ⚠️ `delta` 里是**到目前为止的整句话**，不是增量片段 ——
    前端直接替换气泡文字就行，丢一行也不会错位。

    ⚠️ 流出来的只是「模型正在写什么」，**不是结论**。格式校验、让步核对、
    底线冲突判定都在流结束之后；`turn` 事件里的东西才可信。
    """
    state = _to_state(body)
    if state.done:
        return {"done": True, "turn": None, "warning": "已经到轮数上限"}

    who = state.speaker()
    rnd = state.round_no + 1
    prog.publish(body.neg_id, status="running", speaker=who, round=rnd, speech="")

    q: queue.Queue = queue.Queue()
    last_pub = [0.0]

    def on_speech(text: str) -> None:
        q.put({"type": "delta", "speech": text})
        # 进度约 0.2 秒写一次 —— 每个 chunk 都写 Redis 太吵，但太稀又会一段一段蹦
        now = time.time()
        if now - last_pub[0] >= 0.2:
            last_pub[0] = now
            prog.publish(body.neg_id, status="running", speaker=who,
                         round=rnd, speech=text)

    def worker() -> None:
        try:
            before = len(state.turns)
            state2, pending = gr.run_step(_client(), state, on_speech=on_speech)
            if pending is not None:
                prog.publish(body.neg_id, status="interrupted",
                             speaker=pending.speaker, round=rnd,
                             speech=pending.turn.get("speech", ""))
                ob.put(body.neg_id, {
                    "kind": "pending", "turn_index": before,
                    "pending": pending.as_dict(),
                    "warnings": state2.warnings,
                })
                # 用 turn 事件带回去（turn=null），Java 那边按 interrupted 处理
                q.put({"type": "turn", "turn": None, "interrupted": True,
                       "pending": pending.as_dict(), "done": False,
                       "warnings": state2.warnings})
                return
            turn = state2.turns[-1] if len(state2.turns) > before else None
            if turn is None:
                msg = state2.warnings[-1] if state2.warnings else "这一轮 AI 没答上来（不是你的问题）"
                prog.publish(body.neg_id, status="error", speaker=who,
                             round=rnd, message=msg)
                q.put({"type": "error", "message": msg})
            else:
                prog.publish(body.neg_id, status="done", speaker=turn.speaker,
                             round=turn.round_no, speech=turn.speech)
                outbox_id = ob.put(body.neg_id, {
                    "kind": "step", "turn_index": before,
                    "turn": turn.model_dump(), "warnings": state2.warnings,
                })
                q.put({"type": "turn", "turn": turn.model_dump(),
                       "done": state2.done, "warnings": state2.warnings,
                       "outbox_id": outbox_id})
        except Exception as exc:  # noqa: BLE001
            log.exception("negotiate step-stream 失败（neg=%s）", body.neg_id)
            prog.publish(body.neg_id, status="error", speaker=who, round=rnd,
                         message=f"{type(exc).__name__}: {exc}")
            q.put({"type": "error", "message": f"{type(exc).__name__}: {exc}"})
        finally:
            q.put(None)

    threading.Thread(target=worker, daemon=True).start()

    def gen():
        while True:
            item = q.get()
            if item is None:
                break
            yield json.dumps(item, ensure_ascii=False) + NEWLINE

    return StreamingResponse(gen(), media_type="application/x-ndjson")


class ResumeIn(BaseModel):
    resume_token: str
    decision: str
    #: 进度广播用（P4），不参与恢复
    neg_id: str = ""


@app.post("/internal/negotiate/resume")
def internal_negotiate_resume(body: ResumeIn):
    """接着一句被「越界让步」拦下来的发言往下走。

    decision:

        accept   接受风险 —— 这一句落进对话；推荐方案里会**永久**带 ⚠️
        retry    重跑这一句 —— 回到同一方，带着「不许再让 X」的加重约束

    ⚠️ 状态还在 Java。这里只保存了「停在 audit 之前的那张图」，
       恢复完就把 token 作废（一次性）。
    """
    if body.decision not in ("accept", "retry"):
        _err(400, "invalid_decision", "decision 只能是 accept / retry")
    prog.publish(body.neg_id, status="running", speaker="", round="",
                 speech="正在处理越界让步…")
    try:
        state, pending = gr.run_resume(_client(), body.resume_token, body.decision)
    except LookupError as exc:
        prog.publish(body.neg_id, status="error", message=str(exc))
        _err(409, "resume_expired", str(exc))
    except ValueError as exc:
        prog.publish(body.neg_id, status="error", message=str(exc))
        _err(400, "invalid_decision", str(exc))
    if pending is not None:
        # 重跑出来的这一句又越界了 —— 再停一次，让调解员接着决定
        prog.publish(body.neg_id, status="interrupted", speaker=pending.speaker,
                     speech=pending.turn.get("speech", ""))
        ob.put(body.neg_id, {
            "kind": "pending", "turn_index": len(state.turns),
            "pending": pending.as_dict(), "warnings": state.warnings,
        })
        return {"interrupted": True, "pending": pending.as_dict(),
                "turn": None, "done": False, "warnings": state.warnings}
    turn = state.turns[-1] if state.turns else None
    outbox_id = ""
    if turn is not None:
        prog.publish(body.neg_id, status="done", speaker=turn.speaker,
                     round=turn.round_no, speech=turn.speech)
        outbox_id = ob.put(body.neg_id, {
            "kind": "step", "turn_index": len(state.turns) - 1,
            "turn": turn.model_dump(), "warnings": state.warnings,
        })
    return {"interrupted": False, "turn": turn.model_dump() if turn else None,
            "done": state.done, "warnings": state.warnings,
            "outbox_id": outbox_id}


@app.post("/internal/negotiate/finalize")
def internal_negotiate_finalize(body: NegStateIn):
    """对话结束，出推荐方案。

    内部走 `graph.run_finalize`：intake → analyst（有模型）→ report（无模型）。
    """
    state = _to_state(body)
    if not state.turns:
        _err(400, "no_turns", "还没有任何对话，无法生成推荐方案")
    prog.publish(body.neg_id, status="running", stage="analyst",
                 speech="正在读整场对话，出推荐方案…")
    try:
        state = gr.run_finalize(_client(), state)
    except Exception as exc:  # noqa: BLE001
        log.exception("negotiate finalize 失败（neg=%s）", body.neg_id)
        prog.publish(body.neg_id, status="error", stage="analyst",
                     message=f"{type(exc).__name__}: {exc}")
        _err(502, "finalize_failed", f"{type(exc).__name__}: {exc}")
    rec = state.recommendation
    if rec is None:
        msg = state.warnings[-1] if state.warnings else "分析师没有产出结果"
        prog.publish(body.neg_id, status="error", stage="analyst", message=msg)
        _err(502, "finalize_failed", msg)
    prog.publish(body.neg_id, status="done", stage="analyst", speech="")
    outbox_id = ob.put(body.neg_id, {
        "kind": "finalize", "recommendation": rec.model_dump(),
        "warnings": state.warnings,
    })
    return {"recommendation": rec.model_dump(), "warnings": state.warnings,
            "outbox_id": outbox_id}


@app.get("/internal/negotiate/progress/{neg_id}")
def internal_negotiate_progress(neg_id: str):
    """这一场推演现在跑到哪了（P4 进度广播）。

    `active=true` 表示还有一步在跑（或停在越界让步上等人决定）。
    Redis 里没有记录就返回 `active=false` —— 前端据此停止轮询。
    """
    data = prog.get(neg_id)
    if not data:
        return {"active": False}
    status = data.get("status", "")
    return {"active": status in ("running", "interrupted"), **data}


class OutboxClearIn(BaseModel):
    neg_id: str
    outbox_id: str = ""


@app.get("/internal/negotiate/outbox/{neg_id}")
def internal_negotiate_outbox(neg_id: str):
    """Java 重启后的自愈入口：有没有「算完了但还没落库」的结果。"""
    data = ob.get(neg_id)
    if not data:
        return {"active": False}
    # ⚠️ `active` 是给 Java 的统一判断字段；outbox 本身存的是 kind / turn_index / turn
    return {"active": True, **data}


@app.post("/internal/negotiate/outbox/clear")
def internal_negotiate_outbox_clear(body: OutboxClearIn):
    """Java 落库之后清掉。给 outbox_id 时只清匹配的那一份，不误删新结果。"""
    return {"cleared": ob.clear(body.neg_id, body.outbox_id)}


# ── 任务队列（P4 完整版）：Java 丢任务，独立 worker 执行 ────────────

@app.post("/internal/jobs/step")
def internal_jobs_step(body: NegStateIn):
    """把一个 step 丢进队列，立刻返回 job_id。Java 轮询 `/internal/jobs/{id}`。"""
    state = _to_state(body)
    if state.done:
        _err(400, "done", "已经到轮数上限")
    job_id = jobs.enqueue("step", body.model_dump(), body.neg_id)
    if not job_id:
        _err(503, "queue_unavailable", "任务队列不可用（Redis 未配置或连不上）")
    return {"job_id": job_id}


@app.post("/internal/jobs/finalize")
def internal_jobs_finalize(body: NegStateIn):
    """把「出推荐方案」丢进队列。"""
    if not body.turns:
        _err(400, "no_turns", "还没有任何对话，无法生成推荐方案")
    job_id = jobs.enqueue("finalize", body.model_dump(), body.neg_id)
    if not job_id:
        _err(503, "queue_unavailable", "任务队列不可用（Redis 未配置或连不上）")
    return {"job_id": job_id}


class SensitivityIn(NegStateIn):
    """敏感度扫描（P6）：把某一方的底线换 N 条，跑 N 场短推演。

    ⚠️ `values` 是**完整的底线文本**，不是单个数字 ——
       模型读的是整句话，改数字和改措辞都算「改底线」。
    """

    party: str
    values: list[str] = Field(default_factory=list)
    rounds: int = 2


@app.post("/internal/jobs/sensitivity")
def internal_jobs_sensitivity(body: SensitivityIn):
    """把一次敏感度扫描丢进队列。

    扫描是**实验**：从这场推演的开头重跑前 `rounds` 轮（默认 2），
    每条底线各跑一场 + 出一次推荐方案。不写业务表，结果由 Java 落库。
    """
    state = _to_state(body)
    if body.party not in state.personas:
        _err(400, "no_such_party", f"没有这个当事人：{body.party}")
    values = [v.strip() for v in body.values if str(v or "").strip()]
    deduped = list(dict.fromkeys(values))
    if len(deduped) < sens.MIN_VALUES:
        _err(400, "need_values",
             f"至少给 {sens.MIN_VALUES} 条**不同**的底线，否则没法比较")
    if len(deduped) > sens.MAX_VALUES:
        _err(400, "too_many_values",
             f"一次最多扫 {sens.MAX_VALUES} 条底线（收到 {len(deduped)} 条）")
    rounds = max(1, min(sens.MAX_ROUNDS, int(body.rounds or sens.DEFAULT_ROUNDS)))
    job_id = jobs.enqueue(
        "sensitivity", body.model_dump(), body.neg_id,
        params={"party": body.party, "values": deduped, "rounds": rounds})
    if not job_id:
        _err(503, "queue_unavailable", "任务队列不可用（Redis 未配置或连不上）")
    # 入队就写「已排队」：扫描可能要等前面的任务，这段时间前端别是一片空白。
    # TTL 也从入队开始算，不会因为排队久而丢进度。
    prog.publish(body.neg_id, scan=True, status="queued", stage="sensitivity",
                 done=0, total=len(deduped), value="", step=0,
                 steps=rounds * max(1, state.party_count), speaker="", round=0,
                 message="")
    return {"job_id": job_id, "party": body.party,
            "values": deduped, "rounds": rounds}


@app.get("/internal/jobs/{job_id}")
def internal_job_status(job_id: str):
    """任务状态：queued / running / done / interrupted / error。

    `done` / `interrupted` 时带 `result`；`running` 时带最新的 `progress`。
    **只读，不落库** —— 落库仍然由 Java 在拿到结果后做。
    """
    data = jobs.status(job_id)
    if not data:
        _err(404, "no_job", "没有这个任务")
    status = data.get("status", "")
    kind = data.get("kind", "")
    out = {
        "job_id": job_id,
        "status": status,
        "kind": kind,
        "neg_id": data.get("neg_id", ""),
        "message": data.get("message", ""),
    }
    if data.get("result"):
        try:
            out["result"] = json.loads(data["result"])
        except json.JSONDecodeError:
            out["message"] = "任务结果损坏"
    if status in ("queued", "running") and data.get("neg_id"):
        # 扫描有自己的一把进度 key —— 不能和「本场推演走到哪」混在一起
        p = prog.get(data["neg_id"], scan=(kind == "sensitivity"))
        if p:
            out["progress"] = p
    return out


@app.get("/internal/graph/mermaid", response_class=PlainTextResponse)
def internal_graph_mermaid():
    """把编排图画出来（mermaid 文本）。

    节点标签里直接标了「有模型 / 代码·无模型」——
    一页纸和演示里放这张图，比嘴上说「校验在代码里」有用。
    """
    return gr.mermaid()


# ── 内部接口：方案生成 / 方案调整（给 Java 调）──────────────────────

class PlanOptionsIn(BaseModel):
    case_id: str = ""
    summary: str
    parties: dict[str, NegPersona]
    count: int = 3


@app.post("/internal/plan-options")
def internal_plan_options(body: PlanOptionsIn):
    """起草几份倾向不同的初始方案。

    ⚠️ 结果**不落库** —— Java 那边拿到只是显示，调解员选中才存版本。
    """
    personas = {k: ng.Persona(**v.model_dump()) for k, v in body.parties.items()}
    count = max(2, min(4, body.count))
    try:
        options, warnings = pg.generate_options(
            _client(), body.case_id, body.summary, personas, count)
    except Exception as exc:  # noqa: BLE001
        _err(502, "options_failed", f"{type(exc).__name__}: {exc}")
    return {"options": [o.model_dump() for o in options], "warnings": warnings}


@app.post("/internal/plan-options-stream")
def internal_plan_options_stream(body: PlanOptionsIn):
    """起草方案的流式版：**写完一份发一份**。

    三份方案是一次模型调用写出来的（不是三次），所以「已完成 1/3」只能从流里数。
    每行一个 JSON：

        {"type":"writing","index":0}          开始写第 1 份（还没写完）
        {"type":"option","index":0,"option":{…}}  第 1 份写完了
        {"type":"done","options":[…],"warnings":[…]} 全部完成，和 /internal/plan-options 相同
        {"type":"error","message":"…"}
    """
    personas = {k: ng.Persona(**v.model_dump()) for k, v in body.parties.items()}
    count = max(2, min(4, body.count))
    q: queue.Queue = queue.Queue()

    def worker() -> None:
        try:
            options, warnings = pg.generate_options(
                _client(), body.case_id, body.summary, personas, count,
                on_event=q.put)
            q.put({"type": "done",
                   "options": [o.model_dump() for o in options],
                   "warnings": warnings})
        except Exception as exc:  # noqa: BLE001
            q.put({"type": "error", "message": f"{type(exc).__name__}: {exc}"})
        finally:
            q.put(None)

    threading.Thread(target=worker, daemon=True).start()

    def gen():
        while True:
            item = q.get()
            if item is None:
                break
            # 流里数出来的那份和最终结果里的那份是同一个对象，key 一致，
            # 所以前端可以先按 index 填位，最后再整份覆盖。
            if item.get("type") == "item":
                item = {"type": "option", "index": item["index"],
                        "option": item["value"]}
            yield json.dumps(item, ensure_ascii=False) + NEWLINE

    return StreamingResponse(gen(), media_type="application/x-ndjson")


class PersonaCheckIn(BaseModel):
    parties: dict[str, NegPersona] = Field(default_factory=dict)


@app.post("/internal/persona-check")
def internal_persona_check(body: PersonaCheckIn):
    """人设检查：底线写得太模糊时提醒一句。**不调模型**，纯规则。

    只在**开推演之前**调 —— 那时候提醒才有用。
    """
    hits = pcheck.check({k: v.model_dump() for k, v in body.parties.items()})
    return {"hints": [h.as_dict() for h in hits]}


class SuggestBottomIn(BaseModel):
    summary: str = ""
    parties: dict[str, NegPersona] = Field(default_factory=dict)
    role: str


@app.post("/internal/suggest-bottom-line")
def internal_suggest_bottom_line(body: SuggestBottomIn):
    """给一条写模糊的底线，让模型按案情补一个具体数字。

    ⚠️ 这是**建议**，不是判断。调解员点「采用」之前，界面上要能看见它在建议什么。
    """
    personas = {k: ng.Persona(**v.model_dump()) for k, v in body.parties.items()}
    out, err = bl.suggest(_client(), body.summary, personas, body.role)
    if out is None:
        _err(502, "suggest_failed", err)
    return out


class PlanCheckIn(BaseModel):
    clauses: list[ClauseIn]
    parties: dict[str, NegPersona] = Field(default_factory=dict)


@app.post("/internal/plan-check")
def internal_plan_check(body: PlanCheckIn):
    """给一份方案做「体检」—— **不调模型，几十毫秒就回来**。

    调解员手上本来就有方案，不该非得跑完一整场推演（两分钟）才看得到问题。
    这些规则是纯代码的，随时能查。
    """
    personas = {k: ng.Persona(**v.model_dump()) for k, v in body.parties.items()}
    clauses = [ng.Clause(**c.model_dump()) for c in body.clauses]
    return {
        "findings": [f.as_dict() for f in pc.check_plan(clauses, personas)],
        # 逐条「合格 / 不合格」—— 界面上是一列框，不是一个问题列表
        "checklist": pc.checklist(clauses, personas),
    }


class LawSearchIn(BaseModel):
    query: str
    #: 不传就从文本里推（`app.rag.query.infer_issues`）。
    issue_codes: list[str] | None = None
    top_k: int = 5
    #: 类案里的判项要不要一起返回。**给调解员看可以，给模拟的当事人看不行** ——
    #: 当事人照着判项讨价还价，推演结果就不可信了（项目文档 §5.3）。
    include_outcome: bool = False


@app.post("/internal/law-search")
def internal_law_search(body: LawSearchIn):
    """查法条 + 类案。**不调模型**，纯 BM25，毫秒级。

    返回的每一条 `quote` 都是原文切片，并且当场过一遍 `cite.verify` ——
    界面上凡是写着「依据」的东西，必须在这一步就证明得了，不能等出事再查。
    """
    if not body.query.strip():
        _err(400, "empty_query", "查询不能为空")

    # 检索是确定性的，可以跨 worker 缓存（P4）。缓存键含 top_k / 是否带判决结果。
    cache_key = {"q": body.query.strip(), "top_k": body.top_k,
                 "outcome": body.include_outcome}
    cached = rcache.get("law", cache_key)
    if cached is not None:
        return {**cached, "cached": True}

    # BM25 + 向量融合。语义缺口实测：纯 BM25 在「消防通道」这类说法上
    # 12 条里面只中 5 条，融合后 11 条（scripts/eval_semantic.py）。
    # 向量索引没建时 search_hybrid 会自动退回纯 BM25，不会整体失败。
    hits = statutes.search_hybrid(body.query,
                                  top_k=max(1, min(20, body.top_k)))
    allowed = [h.statute for h in hits]
    cits = cite.verify_all([cite.from_statute(h.statute) for h in hits], allowed)

    rows = []
    for h in hits:
        c = next((x for x in cits.valid if x.article_no == h.statute.article_no), None)
        rows.append({
            **h.statute.as_dict(),
            "score": round(h.score, 3),
            "quote": c.quote if c else "",
            # 校验没过的引用直接不返回引文 —— 界面上宁可空着，不能显示一条没验过的
            "verified": c is not None,
        })

    case_hits = cases.search(body.query, top_k=3)
    result = {
        "query": body.query,
        "statutes": rows,
        "warnings": cits.warnings,
        "cases": [ch.judgment.as_dict(include_outcome=body.include_outcome)
                  for ch in case_hits],
    }
    rcache.put("law", cache_key, result)
    return {**result, "cached": False}


class CaseDraftIn(BaseModel):
    messages: list[dict] = Field(default_factory=list)


@app.post("/internal/case-draft")
def internal_case_draft(body: CaseDraftIn):
    """从一段大白话里整理出案子。**只整理，不补编**；底线一律留空。"""
    if not body.messages:
        _err(400, "no_messages", "还没有描述，先让用户说说是什么事")
    try:
        return cd.draft(_client(), body.messages)
    except Exception as exc:  # noqa: BLE001
        _err(502, "draft_failed", f"{type(exc).__name__}: {exc}")


class AssistantIn(BaseModel):
    question: str
    history: list[dict] = Field(default_factory=list)
    case: dict = Field(default_factory=dict)
    plan: list[ClauseIn] = Field(default_factory=list)
    #: 分析师刚出的推荐方案（和起点方案是两份东西）。空 = 还没出
    recommendation: dict = Field(default_factory=dict)
    findings: list[dict] = Field(default_factory=list)
    #: 最近几轮的原话。给了它，助手才能说「他第四句说的『你这不叫宽限』」，
    #: 而不是「推演卡在第四句」
    turns: list[dict] = Field(default_factory=list)
    stage: str = ""


@app.post("/internal/assistant/chat")
def internal_assistant_chat(body: AssistantIn):
    """调解员的助手。流式返回**纯文本**（不是 JSON，所以不用抠字段）。

    一行一个 JSON：

        {"type":"delta","text":"这个按钮"}           逐字长出来的回答
        {"type":"done","reply":"…","sources":[…],"warnings":[…]}  最终结果
        {"type":"error","message":"…"}

    ⚠️ 法条原文由**代码**查出来附在 `sources` 里，不靠模型复述。
    模型要是自己敲了列表外的条号，`warnings` 里会明说 ——
    但**不改写它的回答**，改了就变成我们替它编。
    """
    if not body.question.strip():
        _err(400, "empty_question", "问题不能为空")

    q: queue.Queue = queue.Queue()

    def worker() -> None:
        try:
            ans = assistant.answer(
                _client(), body.question,
                history=body.history,
                case=body.case,
                plan=[c.model_dump() for c in body.plan],
                recommendation=body.recommendation,
                findings=body.findings,
                turns=body.turns,
                stage=body.stage,
                on_delta=lambda t: q.put({"type": "delta", "text": t}))
            q.put({"type": "done", "reply": ans.reply,
                   "sources": ans.sources, "warnings": ans.warnings})
        except Exception as exc:  # noqa: BLE001
            q.put({"type": "error", "message": f"{type(exc).__name__}: {exc}"})
        finally:
            q.put(None)

    threading.Thread(target=worker, daemon=True).start()

    def gen():
        while True:
            item = q.get()
            if item is None:
                break
            yield json.dumps(item, ensure_ascii=False) + NEWLINE

    return StreamingResponse(gen(), media_type="application/x-ndjson")


class ReviseIn(NegStateIn):
    lean: str = "balanced"
    note: str = ""
    #: 以谁为起点调：plan（本场那一版）/ recommendation（推荐方案）
    base: str = "plan"
    # 分析师上一轮的推荐方案。有就一起给它看，没有也能调。
    recommendation: dict | None = None


@app.post("/internal/negotiate/revise")
def internal_negotiate_revise(body: ReviseIn):
    """看完推演，把方案往某个方向调一次。

    `changed` 由 Python 这边的代码逐条 diff 出来，不是模型自述的 ——
    模型只负责写新条款和说明为什么。
    """
    if body.lean not in ("toward_a", "balanced", "toward_b"):
        _err(400, "bad_lean", f"lean 只能是 toward_a / balanced / toward_b，收到 {body.lean}")
    state = _to_state(body)
    if body.recommendation:
        state.recommendation = ng.Recommendation.model_validate(body.recommendation)
    try:
        rev, changed, warnings = pg.revise(_client(), state, body.lean, body.note)
    except Exception as exc:  # noqa: BLE001
        _err(502, "revise_failed", f"{type(exc).__name__}: {exc}")
    if rev is None:
        _err(502, "revise_failed", warnings[-1] if warnings else "没有产出结果")
    return {"clauses": [c.model_dump() for c in rev.clauses],
            "changed": changed, "why": rev.why,
            "deltas": [d.model_dump() for d in rev.deltas],
            "warnings": warnings}


# 前端静态文件由 Java 的 web/dist 提供，这里不再 serve。
