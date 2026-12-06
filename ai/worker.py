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
import threading
import time

from app import graph as gr
from app import jobs, outbox as ob, progress as prog
from app import sensitivity as sens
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
        # 0.2 秒一写：前端 200ms 轮询一次，配合客户端打字机才能「一个字一个字」；
        # 0.4 秒会让气泡每半秒蹦一段（2026-12-06 录视频时反馈）。
        if now - last[0] >= 0.2:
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
        # pending 也写 outbox：Java 连「有一句在等」都没收到时，GET 能拉回来
        ob.put(neg_id, {
            "kind": "pending", "turn_index": before,
            "pending": pending.as_dict(), "warnings": state2.warnings,
        })
        jobs.finish(job_id, {
            "interrupted": True, "pending": pending.as_dict(),
            "warnings": state2.warnings,
        }, status="interrupted")
        return

    turn = state2.turns[-1] if len(state2.turns) > before else None
    if turn is None:
        msg = state2.warnings[-1] if state2.warnings else "这一轮 AI 没答上来（不是你的问题）"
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


def run_sensitivity(client: MaaSClient, job: dict) -> None:
    """敏感度扫描（P6）：换 N 条底线，各跑一场短预演 + 出一次推荐方案。

    ⚠️ 扫描要跑 N × (2 轮 × 2 句 + 1 次分析师) 次模型调用，
       一条底线约 15–25 秒。**期间这个 worker 不再接其他任务** ——
       扫描期间点「下一轮」会排队，前端要提示。宁可慢，不要并发打爆 MaaS。
    """
    job_id, neg_id = job["job_id"], job["neg_id"]
    params = job.get("params") or {}
    state = _state(job["state"])
    party = str(params.get("party") or "")
    values = list(params.get("values") or [])
    rounds = int(params.get("rounds") or sens.DEFAULT_ROUNDS)

    jobs.set_status(job_id, status="running")
    prog.publish(neg_id, scan=True, status="running", stage="sensitivity",
                 done=0, total=len(values), value="", step=0,
                 steps=rounds * max(1, state.party_count),
                 speaker="", round=0, message="")

    def on_progress(ev: dict) -> None:
        prog.publish(neg_id, scan=True, status="running", stage="sensitivity",
                     **ev)

    try:
        result = sens.run_scan(client, state, party, values,
                               rounds=rounds, on_progress=on_progress)
    except Exception as exc:  # noqa: BLE001
        msg = f"{type(exc).__name__}: {exc}"
        log.warning("敏感度扫描失败 %s：%s", job_id, msg)
        prog.publish(neg_id, scan=True, status="error", stage="sensitivity",
                     message=msg)
        jobs.finish(job_id, {"message": msg}, status="error", message=msg)
        return

    prog.publish(neg_id, scan=True, status="done", stage="sensitivity",
                 done=len(values), total=len(values), value="", speaker="",
                 message="")
    # ⚠️ 不写 outbox：扫描不改这一场的任何业务状态，Java 拿到结果自己决定存哪
    jobs.finish(job_id, result, status="done")


def _heartbeat(job_id: str, stop: threading.Event, every: float = 15.0) -> None:
    """跑任务期间定期写一次心跳。

    ⚠️ 没有它，超过认领阈值（默认 60 秒）还没 ack 的任务会被别的 worker
       抢走重跑 —— 敏感度扫描一条底线 15–25 秒，四条两分钟，必踩。
       心跳间隔必须**明显小于**认领阈值（main 里按阈值算）。
    """
    # 下限 0.5 秒：测试里误传 0 会变成忙等，一直打 Redis
    every = max(0.5, float(every))
    while not stop.wait(every):
        jobs.touch(job_id)


def handle(client: MaaSClient, entry_id: str, job: dict,
           heartbeat_every: float | None = None) -> None:
    """执行一条任务；已经处理过的只 ack，不再跑一遍。

    `heartbeat_every` 不传用 15 秒；`main` 会按认领阈值传更短的值。
    """
    job_id = job.get("job_id", "")
    neg_id = job.get("neg_id", "")
    if not job_id:
        # 没有 job_id 就没法写结果、也没法心跳 —— 直接 ack，别让它卡在队列里
        log.warning("任务没有 job_id，直接 ack（kind=%s / neg=%s）",
                    job.get("kind"), job.get("neg_id"))
        jobs.ack(entry_id)
        return
    st = jobs.status(job_id)
    if st and st.get("status") in ("done", "interrupted", "error"):
        log.info("任务 %s 已经处理过（%s），只 ack", job_id, st.get("status"))
        jobs.ack(entry_id)
        return
    every = 15.0 if heartbeat_every is None else heartbeat_every
    stop = threading.Event()
    hb = threading.Thread(target=_heartbeat, args=(job_id, stop, every),
                          daemon=True)
    try:
        hb.start()
    except RuntimeError as exc:  # 线程起不来时至少要说出来，不能静默失效
        log.warning("心跳线程起不来（任务 %s）：%s；长任务可能被误认领",
                    job_id, exc)
        hb = None
    try:
        if job.get("kind") == "step":
            run_step(client, job)
        elif job.get("kind") == "finalize":
            run_finalize(client, job)
        elif job.get("kind") == "sensitivity":
            run_sensitivity(client, job)
        else:
            _fail(job_id, neg_id, f"未知任务类型：{job.get('kind')}")
    except Exception as exc:  # noqa: BLE001
        _fail(job_id, neg_id, f"{type(exc).__name__}: {exc}")
    finally:
        stop.set()
        if hb is not None:
            # 让心跳线程先退干净再 ack —— 日志顺序清楚，也不会多写一次
            hb.join(timeout=1.0)
        jobs.ack(entry_id)


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s")
    client = MaaSClient.from_env()
    jobs.ensure_group()
    worker_id = f"w-{socket.gethostname()}-{os.getpid()}"
    # 认领阈值（秒）：必须大于一步最长耗时，默认 60；配置写错了用默认值。
    # ⚠️ 多 worker 必须用**同一个**阈值 —— 心跳间隔是按它算的，
    #    一个 worker 按 5 秒、另一个按 60 秒，5 秒的那个会把长任务抢走。
    #    下限 5 秒：心跳最快 2 秒，窗口再小就说不清「还活着」。
    from app.redisconn import env_int
    claim_idle = max(5, env_int(os.environ, "JIELING_JOB_CLAIM_IDLE", 60)) * 1000
    # 心跳要明显快于认领阈值，否则「我还活着」说不清（阈值的 1/4，2–15 秒）
    heartbeat = max(2.0, min(15.0, claim_idle / 1000 / 4))
    if os.environ.get("JIELING_JOB_CLAIM_IDLE", "").strip() and claim_idle < 10_000:
        log.warning("认领阈值只有 %d 秒：一次模型调用就要 3–10 秒，"
                    "只建议测试用；演示/生产别低于 10 秒",
                    claim_idle // 1000)
    log.info("worker %s 起来了，等任务（认领阈值 %d 秒，心跳 %.1f 秒）",
             worker_id, claim_idle // 1000, heartbeat)
    try:
        while True:
            try:
                item = jobs.read_job(worker_id)
            except Exception as exc:  # noqa: BLE001
                # Redis 抖一下不能让 worker 退出 —— 进度/队列都是加分项
                log.warning("读队列失败，1 秒后重试：%s", exc)
                time.sleep(1)
                continue

            if item is not None:
                entry_id, job = item
                log.info("接单 %s（%s / %s）", job.get("job_id"),
                         job.get("kind"), job.get("neg_id"))
                handle(client, entry_id, job, heartbeat)
                continue

            # 空闲时认领别的 worker 留下、超过阈值还没 ack 的任务
            for entry_id, job in jobs.claim_stale(worker_id,
                                                  min_idle_ms=claim_idle):
                log.info("认领超时任务 %s（原 worker 可能崩了）",
                         job.get("job_id"))
                handle(client, entry_id, job, heartbeat)
    except KeyboardInterrupt:
        log.info("worker 停了")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
