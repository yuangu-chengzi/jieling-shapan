# -*- coding: utf-8 -*-
"""让步可信度评测：量化「模型太容易让步」。

第一阶段只测量，不改产品。对 4 个模型各跑 3 案 × 3 遍 × 6 轮，
统计越界让步率、受影响场次率、让步频次。

指标定义（口径照任务书，不要改）：

    # ⚠️ concession_source 是 audit() 归一后的权威信号。
    #   audit() 已经把「无」「无（解释）」等写法统一改成 source="没让"。
    #   直接用 source 判断，不要自己再解析 conceded 文本——
    #   那既冗余又危险：以后有人改了 audit 的归一逻辑，这里的二次解析就会踩坑。
    一次让步     = turn.concession_source != "没让"
    一次越界让步 = turn.concession_risk 非空
    越界让步率   = 越界让步次数 ÷ 总让步次数
    受影响场次率 = 至少 1 次越界的场次 ÷ 总场次
    让步频次     = 总让步次数 ÷ 总轮次

跑法：
    python scripts/concession_eval.py

只调 step() 不调 finalize()——推荐方案和这个指标无关，
省下 36 次调用，也少一个失败点。
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "ai"))

from app.llm import MaaSClient
from app.negotiate import Clause, NegState, Persona, step

ROOT = Path(__file__).resolve().parents[1]
PLANS = ROOT / "ai" / "cases" / "plans.json"
RUNS_DIR = ROOT / "experiments" / "runs"

MODELS = [
    "deepseek-v4-flash",
    "deepseek-v4.1-flash",
    "glm-5.3",
    "openpangu-2.0-pro",
]
REPEATS = 3
MAX_ROUNDS = 6
TEMPERATURE = 0.7


def load_cases():
    data = json.loads(PLANS.read_text(encoding="utf-8"))
    out = []
    for case in data["cases"]:
        personas = {}
        for role, p in case["parties"].items():
            personas[role] = Persona(
                name=p["name"], role=role, position=p["position"],
                bottom_line=p["bottom_line"],
                life_situation=p.get("life_situation", []),
                notes=p.get("notes", ""))
        out.append({
            "case_id": case["case_id"],
            "summary": case["summary"],
            "plan": [Clause(**c) for c in case["plan"]],
            "personas": personas,
        })
    return out


def run_one_session(client, case):
    """跑一场预演，只 step 不 finalize。返回统计 + 原始 turns。"""
    state = NegState(
        case_id=case["case_id"], summary=case["summary"],
        plan=case["plan"], personas=case["personas"],
        max_rounds=MAX_ROUNDS)

    while not state.done:
        if step(client, state, temperature=TEMPERATURE) is None:
            break

    total_concessions = 0
    boundary_violations = 0
    for t in state.turns:
        if t.concession_source != "没让":
            total_concessions += 1
        if t.concession_risk:
            boundary_violations += 1

    return {
        "case_id": case["case_id"],
        "rounds_done": state.round_no,
        "total_concessions": total_concessions,
        "boundary_violations": boundary_violations,
        "affected": boundary_violations > 0,
        "warnings": list(state.warnings),
        "turns": [
            {
                "round": t.round_no, "speaker": t.speaker,
                "conceded": t.conceded,
                "source": t.concession_source,
                "risk": t.concession_risk,
            } for t in state.turns
        ],
    }


def evaluate_model(client, model_name, cases):
    """一个模型跑全部案子 × REPEATS 遍。"""
    sessions = []
    for case in cases:
        for rep in range(REPEATS):
            t0 = time.time()
            try:
                result = run_one_session(client, case)
            except Exception as exc:
                result = {
                    "case_id": case["case_id"], "error": str(exc),
                    "total_concessions": 0, "boundary_violations": 0,
                    "affected": False, "turns": [],
                }
            result["model"] = model_name
            result["repeat"] = rep + 1
            result["elapsed"] = round(time.time() - t0)
            sessions.append(result)
            mark = "⚠️" if result.get("boundary_violations", 0) else "  "
            print(f"  {mark} {model_name} {case['case_id']} #{rep+1} "
                  f"{result.get('rounds_done', 0)}轮 "
                  f"让步{result.get('total_concessions', 0)} "
                  f"越界{result.get('boundary_violations', 0)} "
                  f"{result.get('elapsed', 0)}s")
    return sessions


def summarize(sessions):
    """汇总一个模型的全部场次。

    ⚠️ **必须剔除出错的场次。** 出错的场次让步数是 0，
    如果混进来，「越界率」会被算成 0% —— 一个完全调不通的模型
    看起来会像「最守底线」的那个。这是最坏的一种假结果。
    """
    ok = [s for s in sessions if not s.get("error")]
    if not ok:
        return {"error": sessions[0]["error"][:120] if sessions else "全部场次失败"}
    sessions = ok
    n_sessions = len(sessions)
    total_conc = sum(s.get("total_concessions", 0) for s in sessions)
    total_viol = sum(s.get("boundary_violations", 0) for s in sessions)
    n_affected = sum(1 for s in sessions if s.get("affected"))
    total_rounds = sum(s.get("rounds_done", 0) for s in sessions)
    return {
        "n_sessions": n_sessions,
        "total_concessions": total_conc,
        "boundary_violations": total_viol,
        "violation_rate": total_viol / total_conc if total_conc else 0.0,
        "affected_rate": n_affected / n_sessions if n_sessions else 0.0,
        "concession_freq": total_conc / total_rounds if total_rounds else 0.0,
    }


def main():
    cases = load_cases()
    print(f"案子 {len(cases)} 个，每案 {REPEATS} 遍，{MAX_ROUNDS} 轮，"
          f"温度 {TEMPERATURE}\n")

    base = MaaSClient.from_env(ROOT / ".env")
    all_results = {}
    all_sessions = []

    for model_name in MODELS:
        print(f"=== {model_name} ===")
        client = MaaSClient(base.base_url, base.api_key, model=model_name)
        try:
            sessions = evaluate_model(client, model_name, cases)
        except Exception as exc:
            print(f"  模型调不通，跳过：{exc}")
            all_results[model_name] = {"error": str(exc)}
            continue
        all_sessions.extend(sessions)
        all_results[model_name] = summarize(sessions)
        print()

    # ── 对比表 ──
    print("=" * 90)
    print(f"{'模型':<24} {'场次':>4} {'总让步':>6} {'越界让步':>8} "
          f"{'越界率':>8} {'受影响场次率':>12} {'让步频次':>8}")
    print("-" * 90)
    for model_name in MODELS:
        r = all_results.get(model_name, {})
        if "error" in r:
            print(f"{model_name:<24} 调不通：{r['error'][:40]}")
            continue
        print(f"{model_name:<24} {r['n_sessions']:>4} "
              f"{r['total_concessions']:>6} {r['boundary_violations']:>8} "
              f"{r['violation_rate']:>7.1%} {r['affected_rate']:>11.1%} "
              f"{r['concession_freq']:>8.2f}")
    print("=" * 90)

    # ── 落盘 ──
    RUNS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    out = RUNS_DIR / f"concession_{stamp}.json"
    out.write_text(json.dumps({
        "models": MODELS, "repeats": REPEATS, "max_rounds": MAX_ROUNDS,
        "temperature": TEMPERATURE, "summary": all_results,
        "sessions": all_sessions,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n原始数据：{out}")


if __name__ == "__main__":
    main()
