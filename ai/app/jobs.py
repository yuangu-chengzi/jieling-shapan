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

- worker 崩溃时，Stream 里的消息会留在 pending 列表；当前**不自动认领**
  （重新点一次「下一轮」即可）。要更稳可以加 XAUTOCLAIM。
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
_client_ready = False


def client():
    global _client, _client_ready
    if _client_ready:
        return _client
    _client_ready = True
    try:
        from .llm import load_env
        from .redisconn import connect
        # ⚠️ socket 超时必须**大于** XREADGROUP 的 block（5 秒），
        #    否则 worker 空闲 5 秒就会抛 TimeoutError 退出（实测踩过）
        _client = connect(load_env(), timeout=15.0)
    except Exception as exc:  # noqa: BLE001
        log.warning("任务队列不可用（Redis 连不上）：%s", exc)
        _client = None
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


def enqueue(kind: str, state: dict, neg_id: str) -> str:
    """丢一个任务进队列，返回 job_id；Redis 不可用返回空串。"""
    c = client()
    if c is None or not neg_id:
        return ""
    ensure_group()
    job_id = "j_" + uuid.uuid4().hex[:12]
    payload = json.dumps({
        "job_id": job_id, "kind": kind, "neg_id": neg_id, "state": state,
    }, ensure_ascii=False)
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
