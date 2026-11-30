# -*- coding: utf-8 -*-
"""预演任务队列（P4 完整版）—— Java 把 step / finalize 丢进 Redis，独立 worker 执行。

## 和同步调用的区别

同步：Java ──HTTP──► Python 算完才返回。Java 中途重启，请求断了，结果丢。
队列：Java ──XADD──► Redis Stream ◄──XREADGROUP── worker 进程
      Java 立刻拿到 job_id 去轮询；worker 算完写 job hash + outbox。
      **Java 重启不影响 worker 把这一步跑完**，结果在 Redis 里等着。

## 数据

    jieling:jobs:attend        Stream，待执行的任务（一个 job 一条）
    jieling:job:{job_id}       Hash，status / kind / neg_id / result / message
    jieling:progress:{neg_id}  复用（进度广播）
    jieling:outbox:{neg_id}    复用（结果自愈）

## 一次任务的生命周期

    queued → running → done / interrupted / error

- `done`：结果在 `result`，Java 轮询时落库
- `interrupted`：越界让步，结果里有 pending，Java 存进 pendingJson
- `error`：message 里有原因；前端提示，不落库

## 边界

- worker 崩溃时，消息留在 pending 列表；worker 空闲时会用 **XAUTOCLAIM**
  认领超过阈值（默认 60 秒）的任务。认领前先看 job hash：已经处理过的只 ack，
  不重跑（防止原 worker 其实已经跑完、只是没来得及 ack）。
- Java 仍然是唯一写者：这里只写执行痕迹，不碰业务表。
"""

from __future__ import annotations

import json
import logging
import time
import uuid

log = logging.getLogger(__name__)

STREAM = "jieling:jobs:attend"
GROUP = "jieling-workers"
JOB_KEY = "jieling:job:{job_id}"
TTL_SECONDS = 3600

_client = None
#: 上次连接失败的时间点。Redis 晚于 Python 启动时，别把失败缓存一辈子。
_next_retry = 0.0
_RETRY_SECONDS = 30.0


def client():
    global _client, _next_retry
    if _client is not None:
        return _client
    now = time.time()
    if now < _next_retry:
        return None
    try:
        from .llm import load_env
        from .redisconn import connect
        # ⚠️ socket 超时必须**大于** XREADGROUP 的 block（5 秒），
        #    否则 worker 空闲 5 秒就会抛 TimeoutError 退出（实测踩过）
        _client = connect(load_env(), timeout=15.0)
    except Exception as exc:  # noqa: BLE001
        log.warning("任务队列不可用（Redis 连不上）：%s", exc)
        _client = None
        _next_retry = now + _RETRY_SECONDS
    return _client


def _job_key(job_id: str) -> str:
    return JOB_KEY.format(job_id=job_id)


def ensure_group() -> None:
    c = client()
    if c is None:
        return
    try:
        c.xgroup_create(STREAM, GROUP, id="0", mkstream=True)
    except Exception as exc:  # noqa: BLE001
        if "BUSYGROUP" not in str(exc):
            raise


def enqueue(kind: str, state: dict, neg_id: str,
            params: dict | None = None) -> str:
    """丢一个任务进队列，返回 job_id；Redis 不可用返回空串。

    `params` 给「一步」之外的任务用（敏感度扫描要带 party / values）。
    和 `state` 分开，免得把扫描参数混进预演快照。
    """
    c = client()
    if c is None or not neg_id:
        return ""
    ensure_group()
    job_id = "j_" + uuid.uuid4().hex[:12]
    message: dict = {
        "job_id": job_id, "kind": kind, "neg_id": neg_id, "state": state,
    }
    if params:
        message["params"] = params
    payload = json.dumps(message, ensure_ascii=False)
    c.hset(_job_key(job_id), mapping={
        "status": "queued", "kind": kind, "neg_id": neg_id,
        "created_at": f"{time.time():.3f}", "result": "", "message": "",
    })
    c.expire(_job_key(job_id), TTL_SECONDS)
    c.xadd(STREAM, {"job": payload}, maxlen=1000, approximate=True)
    return job_id


def status(job_id: str) -> dict | None:
    c = client()
    if c is None:
        return None
    data = c.hgetall(_job_key(job_id))
    return data or None


def set_status(job_id: str, **fields) -> None:
    c = client()
    if c is None:
        return
    data = {k: str(v) for k, v in fields.items() if v is not None}
    data["updated_at"] = f"{time.time():.3f}"
    try:
        c.hset(_job_key(job_id), mapping=data)
        c.expire(_job_key(job_id), TTL_SECONDS)
    except Exception as exc:  # noqa: BLE001
        log.debug("写任务状态失败：%s", exc)


def touch(job_id: str) -> None:
    """给正在跑的长任务发心跳（只改 updated_at，不动 status）。

    ⚠️ `XAUTOCLAIM` 的 idle 时间是「消息被读走之后多久没 ack」，
       **跟 worker 是否还在干活完全无关**。敏感度扫描一条底线就要
       15–25 秒，四条两分钟 —— 超过认领阈值就会被另一个 worker
       当成「原 worker 崩了」抢走，从头再跑一遍，模型调用白烧一倍。

    `worker.handle` 在跑任务期间每 `认领阈值/4` 秒（2–15 秒）调一次这里；
    `claim_stale` 认领前先看 updated_at 新不新。
    """
    if not job_id:
        return
    c = client()
    if c is None:
        return
    key = _job_key(job_id)
    try:
        # 只给**已经存在**的任务续命；任务 hash 过期后别造一个只有时间戳的僵尸
        if not c.exists(key):
            return
        c.hset(key, mapping={"updated_at": f"{time.time():.3f}"})
        c.expire(key, TTL_SECONDS)
    except Exception as exc:  # noqa: BLE001
        log.debug("任务心跳失败：%s", exc)


def _recently_updated(job: dict, alive_ms: int) -> bool:
    """这个任务是不是还活着（心跳在 alive_ms 之内）。"""
    job_id = job.get("job_id", "")
    st = status(job_id) if job_id else None
    if not st:
        return False
    # 已经结束的任务要让 handle 去 ack，不能当「活着」跳过
    if st.get("status") in ("done", "interrupted", "error"):
        return False
    # `updated_at` 正常都有；只有「刚入队、还没人 set_status 就被读走」的
    # 极小窗口才用它兜底 —— 宁可多等一会儿，也别在刚入队时抢走
    raw = st.get("updated_at") or st.get("created_at") or ""
    try:
        ts = float(raw)
    except (TypeError, ValueError):
        return False
    return (time.time() - ts) * 1000 < alive_ms


def finish(job_id: str, result: dict | None, *, status: str,
           message: str = "") -> None:
    payload = json.dumps(result, ensure_ascii=False) if result is not None else ""
    set_status(job_id, status=status, result=payload, message=message)


def read_job(worker: str, block_ms: int = 5000):
    """从队列取一条。返回 (entry_id, job_dict) 或 None。"""
    c = client()
    if c is None:
        return None
    rows = c.xreadgroup(GROUP, worker, {STREAM: ">"}, count=1,
                        block=block_ms)
    if not rows:
        return None
    _stream, entries = rows[0]
    if not entries:
        return None
    entry_id, fields = entries[0]
    try:
        job = json.loads(fields["job"])
    except Exception:  # noqa: BLE001
        log.warning("跳过一条坏的任务：%s", fields)
        c.xack(STREAM, GROUP, entry_id)
        return None
    return entry_id, job


def ack(entry_id: str) -> None:
    c = client()
    if c is None:
        return
    try:
        c.xack(STREAM, GROUP, entry_id)
    except Exception:  # noqa: BLE001
        pass


def claim_stale(worker: str, min_idle_ms: int = 60_000,
                count: int = 10, alive_ms: int | None = None
                ) -> list[tuple[str, dict]]:
    """认领**别的 worker 读了但没 ack** 的任务（那个 worker 多半崩了）。

    ⚠️ 光看消息 idle 不够：worker 正在跑一个两分钟的扫描时，消息同样
       两分钟没 ack —— 会被误判成「崩了」。所以认领到之后再看一眼
       job hash 的心跳（`updated_at`）：心跳还新就**跳过**，不 ack，
       留给原 worker；心跳过期才真的接手。

    `alive_ms` 默认等于 `min_idle_ms`（认领阈值）。测试可以单独给。
    """
    c = client()
    if c is None:
        return []
    ensure_group()
    window = min_idle_ms if alive_ms is None else alive_ms
    try:
        res = c.xautoclaim(STREAM, GROUP, worker, min_idle_ms,
                           start_id="0-0", count=count)
    except Exception as exc:  # noqa: BLE001
        log.warning("认领超时任务失败：%s", exc)
        return []
    # Redis 7 返回 [next_id, entries, deleted_ids]；老版本可能只有两段
    messages = res[1] if len(res) > 1 else []
    out: list[tuple[str, dict]] = []
    for entry_id, fields in messages or []:
        try:
            job = json.loads(fields["job"])
        except Exception:  # noqa: BLE001
            log.warning("认领到一条坏任务，直接 ack：%s", fields)
            c.xack(STREAM, GROUP, entry_id)
            continue
        if _recently_updated(job, window):
            # 原 worker 还活着。**不 ack**：它跑完会自己 ack；
            # 如果它其实挂了，心跳会过期，下一轮再认领。
            log.info("任务 %s 心跳还在（< %.0f 秒），不认领",
                     job.get("job_id"), window / 1000)
            continue
        out.append((entry_id, job))
    return out
