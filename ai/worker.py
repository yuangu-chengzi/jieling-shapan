# -*- coding: utf-8 -*-
"""预演 worker —— 从 Redis 队列抢 step / finalize 任务，独立执行（P4 完整版）。

跑法（在 ai/ 目录下，和 uvicorn 分开起）：

    python worker.py

它和 HTTP worker 共用同一把 MaaS 令牌桶（Redis），所以开几个都不会打爆。
结果写 `jieling:job:{job_id}` + `jieling:outbox:{neg_id}`；
**Java 重启不影响这里把当前这一步跑完**。
"""

from __future__ import annotations

import logging
import os
import socket
import time

from app import graph as gr
from app import jobs, outbox as ob, progress as prog
from app.llm import MaaSClient
from app.negotiate import Clause, NegState, Persona, Turn

log = logging.getLogger("jieling.worker")


def _state(data: dict) -> NegState:
    return NegState(
        case_id=data["case_id"],
        summary=data["summary"],
        plan=[Clause(**c) for c in data.get("plan") or []],
        personas={k: Persona(**v)
                  for k, v in (data.get("personas") or {}).items()},
        turns=[Turn(**t) for t in data.get("turns") or []],
        max_rounds=int(data.get("max_rounds") or 6),
    )


def _fail(job_id: str, neg_id: str, msg: str) -> None:
    prog.publish(neg_id, status="error", message=msg)
    jobs.finish(job_id, {"message": msg}, status="error", message=msg)


def run_step(client: MaaSClient, job: dict) -> None:
    job_id, neg_id = job["job_id"], job["neg_id"]
    state = _state(job["state"])
    before = len(state.turns)
    who = state.speaker()
    rnd = state.round_no + 1

    jobs.set_status(job_id, status="running")
    prog.publish(neg_id, status="running", speaker=who, round=rnd, speech="")

    last = [0.0]

    def on_speech(text: str) -> None:
        now = time.time()
        if now - last[0] >= 0.4:
            last[0] = now
            prog.publish(neg_id, status="running", speaker=who,
                         round=rnd, speech=text)

    try:
        state2, pending = gr.run_step(client, state, on_speech=on_speech)
    except Exception as exc:  # noqa: BLE001
        _fail(job_id, neg_id, f"{type(exc).__name__}: {exc}")
        return

    if pending is not None:
        prog.publish(neg_id, status="interrupted", speaker=pending.speaker,
                     round=rnd, speech=pending.turn.get("speech", ""))
        jobs.finish(job_id, {
            "interrupted": True, "pending": pending.as_dict(),
            "warnings": state2.warnings,
        }, status="interrupted")
        return

    turn = state2.turns[-1] if len(state2.turns) > before else None
    if turn is None:
        msg = state2.warnings[-1] if state2.warnings else "这一轮没产出结果"
        _fail(job_id, neg_id, msg)
        return

    prog.publish(neg_id, status="done", speaker=turn.speaker,
                 round=turn.round_no, speech=turn.speech)
    outbox_id = ob.put(neg_id, {
        "kind": "step", "turn_index": before,
        "turn": turn.model_dump(), "warnings": state2.warnings,
    })
    jobs.finish(job_id, {
        "turn": turn.model_dump(), "turn_index": before,
        "warnings": state2.warnings, "done": state2.done,
        "outbox_id": outbox_id,
    }, status="done")


def run_finalize(client: MaaSClient, job: dict) -> None:
    job_id, neg_id = job["job_id"], job["neg_id"]
    state = _state(job["state"])
    jobs.set_status(job_id, status="running")
    prog.publish(neg_id, status="running", stage="analyst",
                 speech="正在读整场对话，出推荐方案…")
    try:
        state2 = gr.run_finalize(client, state)
    except Exception as exc:  # noqa: BLE001
        _fail(job_id, neg_id, f"{type(exc).__name__}: {exc}")
        return
    rec = state2.recommendation
    if rec is None:
        msg = state2.warnings[-1] if state2.warnings else "分析师没有产出结果"
        _fail(job_id, neg_id, msg)
        return
    prog.publish(neg_id, status="done", stage="analyst", speech="")
    outbox_id = ob.put(neg_id, {
        "kind": "finalize", "recommendation": rec.model_dump(),
        "warnings": state2.warnings,
    })
    jobs.finish(job_id, {
        "recommendation": rec.model_dump(), "warnings": state2.warnings,
        "outbox_id": outbox_id,
    }, status="done")


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s")
    client = MaaSClient.from_env()
    jobs.ensure_group()
    worker_id = f"w-{socket.gethostname()}-{os.getpid()}"
    log.info("worker %s 起来了，等任务", worker_id)
    try:
        while True:
            try:
                item = jobs.read_job(worker_id)
            except Exception as exc:  # noqa: BLE001
                # Redis 抖一下不能让 worker 退出 —— 进度/队列都是加分项
                log.warning("读队列失败，1 秒后重试：%s", exc)
                time.sleep(1)
                continue
            if item is None:
                continue
            entry_id, job = item
            log.info("接单 %s（%s / %s）", job.get("job_id"),
                     job.get("kind"), job.get("neg_id"))
            try:
                if job.get("kind") == "step":
                    run_step(client, job)
                elif job.get("kind") == "finalize":
                    run_finalize(client, job)
                else:
                    _fail(job.get("job_id", ""), job.get("neg_id", ""),
                          f"未知任务类型：{job.get('kind')}")
            finally:
                jobs.ack(entry_id)
    except KeyboardInterrupt:
        log.info("worker 停了")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
