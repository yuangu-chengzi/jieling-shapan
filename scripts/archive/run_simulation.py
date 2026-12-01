# -*- coding: utf-8 -*-
"""
跑方案预演。

用法：
    D:/python/python.exe -I ai/run_simulation.py            # 全部
    D:/python/python.exe -I ai/run_simulation.py P3_piano_noise   # 只跑一个
"""

from __future__ import annotations

import io
import json
import sys
import time
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.llm import MaaSClient
from app.simulate import SimulationCase, render_run, simulate

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    only = sys.argv[1] if len(sys.argv) > 1 else None
    data = json.loads((ROOT / "ai/cases/plans.json").read_text(encoding="utf-8"))
    cases = [c for c in data["cases"] if not only or c["case_id"] == only]

    client = MaaSClient.from_env(ROOT / ".env")
    t0 = time.time()
    results = []

    for raw in cases:
        case = SimulationCase.model_validate(raw)
        print(f"\n{'=' * 70}\n预演 {case.case_id}（{len(case.plan)} 条）\n{'=' * 70}")
        t = time.time()
        run = simulate(client, case)
        el = time.time() - t
        text = render_run(case, run)
        print(text)
        print(f"\n[{case.case_id}] 用时 {el:.0f}s")
        results.append({
            "case_id": case.case_id, "elapsed": round(el), "rendered": text,
            "a": run.a_reaction.model_dump() if run.a_reaction else None,
            "b": run.b_reaction.model_dump() if run.b_reaction else None,
            "result": run.result.model_dump() if run.result else None,
            "warnings": run.warnings, "errors": run.errors,
        })

    out = ROOT / "experiments/runs" / f"simulation_{time.strftime('%Y%m%d-%H%M%S')}.json"
    out.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n总耗时 {round(time.time() - t0)}s，调用 {client.calls} 次，429 {client.retries} 次")
    print(f"结果: {out}")

    # 可读版
    md = io.open(ROOT / "experiments/runs/simulation_readable.md", "w",
                 encoding="utf-8", newline="\n")
    for r in results:
        md.write(r["rendered"] + "\n\n---\n\n")
    md.close()
    print(f"可读版: {ROOT / 'experiments/runs/simulation_readable.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
