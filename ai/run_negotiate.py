# -*- coding: utf-8 -*-
"""
跑一场多轮对抗预演。

用法：
    D:/python/python.exe -I ai/run_negotiate.py P3_piano_noise
    D:/python/python.exe -I ai/run_negotiate.py P3_piano_noise 8   # 指定轮数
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
from app.negotiate import Clause, NegState, Persona, render, run

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    case_id = sys.argv[1] if len(sys.argv) > 1 else "P3_piano_noise"
    rounds = int(sys.argv[2]) if len(sys.argv) > 2 else 6

    data = json.loads((ROOT / "ai/cases/plans.json").read_text(encoding="utf-8"))
    case = next((c for c in data["cases"] if c["case_id"] == case_id), None)
    if not case:
        print("没有这个案子：", case_id)
        return 1

    personas = {}
    for role, p in case["parties"].items():
        personas[role] = Persona(
            name=p["name"], role=role, position=p["position"],
            bottom_line=p["bottom_line"],
            life_situation=p.get("life_situation", []),
            notes=p.get("notes", ""))

    state = NegState(
        case_id=case_id, summary=case["summary"],
        plan=[Clause(**c) for c in case["plan"]],
        personas=personas, max_rounds=rounds)

    client = MaaSClient.from_env(ROOT / ".env")
    t0 = time.time()
    print(f"预演 {case_id}，{rounds} 轮\n")

    state = run(client, state)

    text = render(state)
    print(text)

    out = ROOT / "experiments/runs" / f"negotiate_{time.strftime('%Y%m%d-%H%M%S')}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    io.open(out, "w", encoding="utf-8", newline="\n").write(text)
    print(f"\n用时 {round(time.time()-t0)}s，调用 {client.calls} 次")
    print(f"写入 {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
