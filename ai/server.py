# -*- coding: utf-8 -*-
"""
HTTP 接口。形状严格按 docs/API契约.md。

⚠️ 前端是纯静态的（Vue 打包成 dist/），这里只负责：
   1. 提供 /api/*
   2. 把 dist/ 当静态目录 serve

以后换 Java 实现时，只要照契约实现 /api/*，前端那一坨原样放过去就行。

跑法：
    D:/python/python.exe -m uvicorn server:app --reload --port 8100
（在 ai/ 目录下）
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.llm import LLMError, MaaSClient
from app.simulate import SimulationCase, simulate
from app.translate import analyse

ROOT = Path(__file__).resolve().parent
DIST = ROOT.parent / "web" / "dist"

app = FastAPI(title="解铃沙盘 API", version="0.1.0")

# 开发时 Vite 跑在 5173，需要跨域
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)

_executor = ThreadPoolExecutor(max_workers=2)
_jobs: dict[str, dict] = {}
_lock = threading.Lock()


# ── 数据 ────────────────────────────────────────────────────────────

def _load_plans() -> dict:
    data = json.loads((ROOT / "cases/plans.json").read_text(encoding="utf-8"))
    return {c["case_id"]: c for c in data["cases"]}


PLANS = _load_plans()


def _client() -> MaaSClient:
    return MaaSClient.from_env(ROOT.parent / ".env")


# ── 案子 ────────────────────────────────────────────────────────────

@app.get("/api/health")
def health():
    try:
        client = _client()
        model = client.model
    except Exception:  # noqa: BLE001
        model = "未配置"
    return {"status": "ok", "llm": model, "version": "0.1.0"}


@app.get("/api/cases")
def list_cases():
    out = []
    for c in PLANS.values():
        out.append({
            "case_id": c["case_id"],
            "title": c.get("title", c["case_id"]),
            "summary": c["summary"],
            "clause_count": len(c["plan"]),
            "parties": [p["name"] for p in c["parties"].values()],
        })
    return {"cases": out}


@app.get("/api/cases/{case_id}")
def get_case(case_id: str):
    c = PLANS.get(case_id)
    if not c:
        raise HTTPException(404, detail={"error": {"code": "case_not_found",
                                                   "message": f"没有这个案子：{case_id}"}})
    return {
        "case_id": c["case_id"],
        "title": c.get("title", c["case_id"]),
        "summary": c["summary"],
        # ⚠️ 只返回公开立场，bottom_line 是私密的，绝不下发
        "parties": [{"role": k, "name": v["name"], "position": v["position"]}
                    for k, v in c["parties"].items()],
        "plan": c["plan"],
    }


# ── 预演（异步）─────────────────────────────────────────────────────

class ClauseIn(BaseModel):
    clause_id: str
    text: str


class SimulateIn(BaseModel):
    case_id: str
    plan: list[ClauseIn] = Field(min_length=1, max_length=12)


STEP_LABELS = {"party_a": "甲方正在逐条反应",
               "party_b": "乙方正在逐条反应",
               "judge": "裁判正在汇总打回点",
               "done": "完成"}


PROGRESS = {"party_a": 0.35, "party_b": 0.70, "judge": 0.95, "done": 1.0}


def _run_job(job_id: str, case: SimulationCase) -> None:
    try:
        client = _client()

        def on_step(step: str, payload: dict) -> None:
            """每完成一步就把部分结果推给前端，别让人干等 60 秒。"""
            with _lock:
                job = _jobs[job_id]
                if not job.get("result"):
                    job["result"] = {}
                job["result"].update(payload)
                job.update({"step": step, "step_label": STEP_LABELS[step],
                            "progress": PROGRESS.get(step, 0.5)})

        with _lock:
            _jobs[job_id].update({"step": "party_a",
                                  "step_label": STEP_LABELS["party_a"],
                                  "progress": 0.05})

        run = simulate(client, case, on_step=on_step)

        if run.errors or not run.result:
            with _lock:
                _jobs[job_id].update({
                    "status": "failed",
                    "error": {"code": "simulate_failed",
                              "message": "；".join(run.errors) or "预演没有产出结果"},
                })
            return

        with _lock:
            _jobs[job_id].update({
                "status": "done",
                "step": "done",
                "step_label": STEP_LABELS["done"],
                "progress": 1.0,
                # 部分结果已经在 on_step 里推过了，这里补上 warnings
                "result": {**(_jobs[job_id].get("result") or {}),
                           "warnings": run.warnings},
            })
    except LLMError as exc:
        with _lock:
            _jobs[job_id].update({"status": "failed",
                                  "error": {"code": "llm_error", "message": str(exc)}})
    except Exception as exc:  # noqa: BLE001
        with _lock:
            _jobs[job_id].update({"status": "failed",
                                  "error": {"code": "internal", "message": f"{type(exc).__name__}: {exc}"}})


@app.post("/api/simulate", status_code=202)
def start_simulation(body: SimulateIn):
    c = PLANS.get(body.case_id)
    if not c:
        raise HTTPException(404, detail={"error": {"code": "case_not_found",
                                                   "message": f"没有这个案子：{body.case_id}"}})

    raw = dict(c)
    raw["plan"] = [cl.model_dump() for cl in body.plan]
    case = SimulationCase.model_validate(raw)

    job_id = f"j_{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:4]}"
    with _lock:
        _jobs[job_id] = {"job_id": job_id, "status": "running", "step": "party_a",
                         "step_label": STEP_LABELS["party_a"], "progress": 0.05,
                         "result": None, "error": None}
    _executor.submit(_run_job, job_id, case)
    return {"job_id": job_id}


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str):
    with _lock:
        job = _jobs.get(job_id)
        if not job:
            raise HTTPException(404, detail={"error": {"code": "job_not_found",
                                                       "message": "没有这个作业"}})
        return dict(job)


# ── 单句分析（同步）─────────────────────────────────────────────────

class AnalyzeIn(BaseModel):
    case_id: str
    party: str
    text: str


@app.post("/api/analyze")
def analyze(body: AnalyzeIn):
    c = PLANS.get(body.case_id)
    if not c:
        raise HTTPException(404, detail={"error": {"code": "case_not_found",
                                                   "message": f"没有这个案子：{body.case_id}"}})
    from app.schema import CaseContext, ISSUE_LABEL

    keys = list(c["parties"])
    ctx = CaseContext(
        case_id=c["case_id"], summary=c["summary"],
        payer=c["parties"][keys[1]]["name"], receiver=c["parties"][keys[0]]["name"],
        parties=[v["name"] for v in c["parties"].values()],
        allowed_appellations={},
        party_gender={},
    )
    try:
        r = analyse(_client(), ctx, body.party, body.text)
    except LLMError as exc:
        raise HTTPException(502, detail={"error": {"code": "llm_error",
                                                   "message": str(exc)}}) from exc
    if not r.analysis:
        raise HTTPException(502, detail={"error": {"code": "analyse_failed",
                                                   "message": "；".join(r.errors) or "分析失败"}})

    a = r.analysis
    return {
        "surface_demand": a.surface_demand.model_dump(),
        "issues": [{**x.model_dump(), "label": ISSUE_LABEL.get(x.issue_code, x.issue_code)}
                   for x in a.issues],
        "hypotheses": [h.model_dump() for h in a.hypotheses],
        "contrary": a.contrary.model_dump() if a.contrary else None,
        "suggested_wording": a.suggested_wording.model_dump() if a.suggested_wording else None,
        "findings": [f.model_dump() for f in r.findings],
    }


# ── 静态前端 ────────────────────────────────────────────────────────

if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{rest:path}")
    def spa(rest: str):
        """SPA 兜底：不是 /api 的路径都交给前端路由。"""
        if rest.startswith("api/"):
            raise HTTPException(404)
        idx = DIST / "index.html"
        if not idx.exists():
            raise HTTPException(404, detail="前端还没构建：cd web && npm run build")
        return FileResponse(idx)
