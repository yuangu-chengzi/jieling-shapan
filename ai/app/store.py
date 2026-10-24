# -*- coding: utf-8 -*-
"""
持久化。

⚠️ **这是临时实现，不是最终架构。**
   项目定的是「Java 是唯一写者，Python 无状态」。
   现在还没有 Java，所以先让 Python 用一个 SQLite 顶上。

   换 Java 时：把这个模块的实现换成 HTTP 调用即可，
   **上层（server.py / simulate.py）一行不用改** —— 接口形状保持不变。

数据模型：

    case（案子）
      └── plan（方案版本 v1 / v2 / v3…）
      └── run（预演记录）

    run 里存的是**条款快照**，不是 plan_id 的引用。
    这样以后改了方案，历史记录也不会被污染。
"""

from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DB_PATH = Path(__file__).resolve().parents[1] / "data" / "jieling.db"

_lock = threading.Lock()


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def _conn() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(DB_PATH, timeout=10)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    return c


def init() -> None:
    with _lock, _conn() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS cases (
            case_id    TEXT PRIMARY KEY,
            title      TEXT NOT NULL,
            summary    TEXT NOT NULL,
            parties    TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS plans (
            plan_id    TEXT PRIMARY KEY,
            case_id    TEXT NOT NULL,
            version    INTEGER NOT NULL,
            clauses    TEXT NOT NULL,
            note       TEXT DEFAULT '',
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS runs (
            run_id     TEXT PRIMARY KEY,
            case_id    TEXT NOT NULL,
            plan_id    TEXT,
            clauses    TEXT NOT NULL,
            result     TEXT,
            status     TEXT NOT NULL,
            error      TEXT,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_plans_case ON plans(case_id);
        CREATE INDEX IF NOT EXISTS idx_runs_case  ON runs(case_id, created_at DESC);
        """)


# ── 案子 ────────────────────────────────────────────────────────────

def list_cases() -> list[dict]:
    with _conn() as c:
        rows = c.execute("""
            SELECT c.*, (SELECT COUNT(*) FROM runs r WHERE r.case_id=c.case_id) AS run_count
            FROM cases c ORDER BY c.updated_at DESC
        """).fetchall()
    return [{
        "case_id": r["case_id"],
        "title": r["title"],
        "summary": r["summary"],
        "parties": json.loads(r["parties"]),
        "run_count": r["run_count"],
        "created_at": r["created_at"],
        "updated_at": r["updated_at"],
    } for r in rows]


def get_case(case_id: str) -> dict | None:
    with _conn() as c:
        r = c.execute("SELECT * FROM cases WHERE case_id=?", (case_id,)).fetchone()
    if not r:
        return None
    return {
        "case_id": r["case_id"],
        "title": r["title"],
        "summary": r["summary"],
        "parties": json.loads(r["parties"]),
        "created_at": r["created_at"],
        "updated_at": r["updated_at"],
    }


def create_case(title: str, summary: str, parties: list[dict],
                case_id: str | None = None) -> str:
    cid = case_id or f"c_{uuid.uuid4().hex[:10]}"
    ts = _now()
    with _lock, _conn() as c:
        c.execute("INSERT INTO cases(case_id,title,summary,parties,created_at,updated_at)"
                  " VALUES(?,?,?,?,?,?)",
                  (cid, title, summary, json.dumps(parties, ensure_ascii=False), ts, ts))
    return cid


def update_case(case_id: str, **fields: Any) -> bool:
    allowed = {"title", "summary", "parties"}
    sets, vals = [], []
    for k, v in fields.items():
        if k not in allowed or v is None:
            continue
        sets.append(f"{k}=?")
        vals.append(json.dumps(v, ensure_ascii=False) if k == "parties" else v)
    if not sets:
        return False
    sets.append("updated_at=?")
    vals.extend([_now(), case_id])
    with _lock, _conn() as c:
        cur = c.execute(f"UPDATE cases SET {', '.join(sets)} WHERE case_id=?", vals)
    return cur.rowcount > 0


def delete_case(case_id: str) -> bool:
    with _lock, _conn() as c:
        c.execute("DELETE FROM runs WHERE case_id=?", (case_id,))
        c.execute("DELETE FROM plans WHERE case_id=?", (case_id,))
        cur = c.execute("DELETE FROM cases WHERE case_id=?", (case_id,))
    return cur.rowcount > 0


# ── 方案版本 ────────────────────────────────────────────────────────

def list_plans(case_id: str) -> list[dict]:
    with _conn() as c:
        rows = c.execute("SELECT * FROM plans WHERE case_id=? ORDER BY version",
                         (case_id,)).fetchall()
    return [{"plan_id": r["plan_id"], "version": r["version"],
             "clauses": json.loads(r["clauses"]), "note": r["note"],
             "created_at": r["created_at"]} for r in rows]


def get_plan(plan_id: str) -> dict | None:
    with _conn() as c:
        r = c.execute("SELECT * FROM plans WHERE plan_id=?", (plan_id,)).fetchone()
    if not r:
        return None
    return {"plan_id": r["plan_id"], "case_id": r["case_id"], "version": r["version"],
            "clauses": json.loads(r["clauses"]), "note": r["note"],
            "created_at": r["created_at"]}


def create_plan(case_id: str, clauses: list[dict], note: str = "") -> dict:
    with _lock, _conn() as c:
        v = c.execute("SELECT COALESCE(MAX(version),0)+1 FROM plans WHERE case_id=?",
                      (case_id,)).fetchone()[0]
        pid = f"p_{uuid.uuid4().hex[:10]}"
        ts = _now()
        c.execute("INSERT INTO plans(plan_id,case_id,version,clauses,note,created_at)"
                  " VALUES(?,?,?,?,?,?)",
                  (pid, case_id, v, json.dumps(clauses, ensure_ascii=False), note, ts))
        c.execute("UPDATE cases SET updated_at=? WHERE case_id=?", (ts, case_id))
    return {"plan_id": pid, "case_id": case_id, "version": v,
            "clauses": clauses, "note": note, "created_at": ts}


# ── 预演记录 ────────────────────────────────────────────────────────

def create_run(case_id: str, clauses: list[dict], plan_id: str | None,
               run_id: str | None = None) -> str:
    rid = run_id or f"r_{uuid.uuid4().hex[:10]}"
    with _lock, _conn() as c:
        c.execute("INSERT INTO runs(run_id,case_id,plan_id,clauses,status,created_at)"
                  " VALUES(?,?,?,?,'running',?)",
                  (rid, case_id, plan_id, json.dumps(clauses, ensure_ascii=False), _now()))
    return rid


def finish_run(run_id: str, result: dict | None, error: str | None = None) -> None:
    with _lock, _conn() as c:
        c.execute("UPDATE runs SET status=?, result=?, error=? WHERE run_id=?",
                  ("done" if result else "failed",
                   json.dumps(result, ensure_ascii=False) if result else None,
                   error, run_id))


def list_runs(case_id: str, limit: int = 30) -> list[dict]:
    with _conn() as c:
        rows = c.execute(
            "SELECT run_id,plan_id,status,result,error,created_at FROM runs"
            " WHERE case_id=? ORDER BY created_at DESC LIMIT ?",
            (case_id, limit)).fetchall()
    out = []
    for r in rows:
        res = json.loads(r["result"]) if r["result"] else None
        out.append({
            "run_id": r["run_id"], "plan_id": r["plan_id"], "status": r["status"],
            "created_at": r["created_at"], "error": r["error"],
            # 列表里只要概要，不要整份结果
            "overall": (res or {}).get("judge", {}).get("overall"),
            "rejection_count": len((res or {}).get("judge", {}).get("rejection_points", [])),
        })
    return out


def get_run(run_id: str) -> dict | None:
    with _conn() as c:
        r = c.execute("SELECT * FROM runs WHERE run_id=?", (run_id,)).fetchone()
    if not r:
        return None
    return {"run_id": r["run_id"], "case_id": r["case_id"], "plan_id": r["plan_id"],
            "clauses": json.loads(r["clauses"]), "status": r["status"],
            "result": json.loads(r["result"]) if r["result"] else None,
            "error": r["error"], "created_at": r["created_at"]}
