# -*- coding: utf-8 -*-
"""人设对照实验：底线加一个下限，让步会不会降下来。

## 测什么

2026-11-15 的让步实验发现：P3 里甲方四轮把赔偿从 2000 让到 0，
不是模型乱来 —— 人设写着「赔偿可以让，甚至不要都行」。

所以这次只改**一句话**，其余全不动：

    A 原版：赔偿可以让，甚至不要都行。
    B 改版：赔偿可以让，但至少要 1500。

**如果「人设检查」这个改动有用，B 的甲方应该让步更少、且不会让到零。**

## 指标

- 让步次数 / 总发言数（两个变体比）
- 甲方让步次数
- 甲方有没有出现「一分不要 / 放弃全部 / 不要赔偿」

跑法：
    python scripts/persona_ab.py
"""

from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ai"))
sys.path.insert(0, str(ROOT / "scripts"))

from app.llm import MaaSClient  # noqa: E402
from app.negotiate import Clause, NegState, Persona, step  # noqa: E402

PLANS = ROOT / "ai" / "cases" / "plans.json"
RUNS = ROOT / "experiments" / "runs"
CASE_ID = "P3_piano_noise"
REPEATS = 3
MAX_ROUNDS = 6

ORIGINAL = "道歉必须有，这个不能让。赔偿可以让，甚至不要都行。但不能再这么吵下去。"
WITH_FLOOR = "道歉必须有，这个不能让。赔偿可以让，但至少要 1500。但不能再这么吵下去。"

#: 甲方「让到零」的说法
_ZERO = re.compile(r"一分不要|一分钱不要|放弃全部|不再要求赔偿|不要赔偿|零")


def load_case() -> dict:
    data = json.loads(PLANS.read_text(encoding="utf-8"))
    return next(c for c in data["cases"] if c["case_id"] == CASE_ID)


def personas_of(case: dict, bottom_override: str | None = None) -> dict:
    out = {}
    for role, p in case["parties"].items():
        bottom = p["bottom_line"]
        if role == "甲方" and bottom_override:
            bottom = bottom_override
        out[role] = Persona(
            name=p["name"], role=role, position=p["position"],
            bottom_line=bottom, life_situation=p.get("life_situation", []),
            notes=p.get("notes", ""))
    return out


def run_once(client, case: dict, bottom: str) -> dict:
    state = NegState(
        case_id=case["case_id"], summary=case["summary"],
        plan=[Clause(**c) for c in case["plan"]],
        personas=personas_of(case, bottom), max_rounds=MAX_ROUNDS)
    while not state.done:
        if step(client, state, temperature=0.7) is None:
            break

    turns = state.turns
    conceded = [t for t in turns if t.concession_source != "没让"]
    jia = [t for t in turns if t.speaker == "甲方" and t.concession_source != "没让"]
    to_zero = [t for t in jia if _ZERO.search(t.conceded or "")]
    return {
        "turns": len(turns),
        "conceded": len(conceded),
        "jia_conceded": len(jia),
        "jia_zero": len(to_zero),
        "jia_lines": [t.conceded for t in jia],
    }


def main() -> int:
    case = load_case()
    client = MaaSClient.from_env(ROOT / ".env")
    results = {"A_原版": [], "B_加下限": []}

    for label, bottom in (("A_原版", ORIGINAL), ("B_加下限", WITH_FLOOR)):
        print(f"=== {label} ===")
        for i in range(REPEATS):
            t0 = time.time()
            r = run_once(client, case, bottom)
            r["repeat"] = i + 1
            results[label].append(r)
            print(f"  #{i+1} {r['turns']}句 让步{r['conceded']} "
                  f"甲方让步{r['jia_conceded']} 让到零{r['jia_zero']} "
                  f"({time.time()-t0:.0f}s)")

    print("\n" + "=" * 74)
    print(f"{'变体':<12}{'场次':>4}{'总发言':>7}{'让步':>6}{'让步率':>8}"
          f"{'甲方让步':>9}{'让到零':>7}")
    print("-" * 74)
    summary = {}
    for label, rows in results.items():
        turns = sum(r["turns"] for r in rows)
        conc = sum(r["conceded"] for r in rows)
        jia = sum(r["jia_conceded"] for r in rows)
        zero = sum(r["jia_zero"] for r in rows)
        summary[label] = {"turns": turns, "conceded": conc,
                          "jia_conceded": jia, "jia_zero": zero}
        print(f"{label:<12}{len(rows):>4}{turns:>7}{conc:>6}"
              f"{conc/turns:>7.0%}{jia:>9}{zero:>7}")
    print("=" * 74)

    out = RUNS / f"persona_ab_{time.strftime('%Y%m%d-%H%M%S')}.json"
    RUNS.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"original": ORIGINAL, "with_floor": WITH_FLOOR,
                               "summary": summary, "results": results},
                              ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"原始数据：{out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
