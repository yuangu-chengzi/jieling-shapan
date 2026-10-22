# -*- coding: utf-8 -*-
"""
跑金标准案子，看争点级判断对不对、稳不稳。

为什么必须有这个：单案跑多少次都回答不了"稳不稳"——
只有一个点，看不出区分度。这五个案子覆盖四态 + 混合，
每个都有从案情事实直接推出的预期状态。

用法：
    D:/python/python.exe -I ai/run_cases.py [重复轮数]
"""

from __future__ import annotations

import collections
import io
import json
import sys
import time
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.assess import assess
from app.llm import MaaSClient
from app.schema import CaseContext
from app.translate import analyse

ROOT = Path(__file__).resolve().parents[1]
REPEATS = int(sys.argv[1]) if len(sys.argv) > 1 else 1

LABEL = {"daylight": "采光", "structure": "结构", "money": "金额",
         "apology": "道歉", "process": "程序", "relocation": "安置", "other": "其他"}


def ctx_of(case: dict) -> CaseContext:
    return CaseContext(
        case_id=case["case_id"],
        summary=case["summary"],
        payer=case["payer"],
        receiver=case["receiver"],
        parties=case["parties"],
        forbid_terms=case.get("forbid_terms", []),
        allowed_appellations=case.get("allowed_appellations", {}),
        party_gender=case.get("party_gender", {}),
    )


def run_once(client: MaaSClient, case: dict) -> dict:
    ctx = ctx_of(case)
    utters = []
    for s in case["statements"]:
        r = analyse(client, ctx, s["party"], s["text"])
        if r.analysis is not None:
            utters.append((s["party"], r.analysis))
    if not utters:
        return {"status": {}, "error": "全部失败"}
    ca = assess(utters, ctx)
    return {
        "status": {i.issue_code: i.status for i in ca.issues},
        "headline": ca.headline,
        "couplings": [f"{c.dependent}<-{c.blocker}" for c in ca.couplings],
        "headline_kind": ca.headline_kind,
        # 完整记录，供生成评分表用
        "issues_full": [
            {"issue_code": i.issue_code, "label": i.label, "status": i.status,
             "reason": i.reason, "missing_variable": i.missing_variable,
             "coupled_with": i.coupled_with, "coupling_note": i.coupling_note,
             "confirm_question": i.confirm_question}
            for i in ca.issues
        ],
    }


def main() -> int:
    data = json.loads((ROOT / "ai" / "cases" / "gold_cases.json").read_text(encoding="utf-8"))
    cases = data["cases"]
    client = MaaSClient.from_env(ROOT / ".env")

    t0 = time.time()
    results = []
    for case in cases:
        runs = []
        for k in range(REPEATS):
            r = run_once(client, case)
            runs.append(r)
            got = " | ".join(f"{LABEL.get(c, c)}={s}" for c, s in sorted(r["status"].items()))
            print(f"[{case['case_id']}] 第{k + 1}轮  {got or r.get('error')}")
        results.append({"case": case["case_id"], "expected": case["expected"],
                        "purpose": case["purpose"], "runs": runs})

    # ── 先落盘 ──
    stamp = time.strftime("%Y%m%d-%H%M%S")
    out = ROOT / "experiments" / "runs" / f"gold_cases_{stamp}.json"
    out.write_text(json.dumps({"repeats": REPEATS, "results": results},
                              ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n原始数据: {out}")

    # ── 比对 ──
    print("\n" + "=" * 74)
    print(f"{'案子':<22}{'争点':<8}{'预期':<12}{'实际':<24}判定")
    print("-" * 74)

    hit = total = 0
    for row in results:
        exp = row["expected"]
        for code, want in exp.items():
            vals = [r["status"].get(code, "缺失") for r in row["runs"]]
            cnt = collections.Counter(vals)
            correct = sum(v for k, v in cnt.items() if k == want)
            total += 1
            hit += 1 if correct == len(vals) else 0
            mark = "OK" if correct == len(vals) else ("部分" if correct else "X")
            got = " | ".join(f"{k}x{v}" for k, v in cnt.most_common())
            print(f"{row['case']:<22}{LABEL.get(code, code):<8}{want:<12}{got:<24}{mark}")

    print("-" * 74)
    print(f"逐争点命中：{hit}/{total}")

    # ── 绑定检查 ──
    print()
    print("=" * 74)
    print("争点绑定检查（状态不变，只标出疑似绑定）")
    print("-" * 74)
    for row in results:
        want = next((c.get("expected_coupling", []) for c in cases
                     if c["case_id"] == row["case"]), [])
        got = sorted({x for r in row["runs"] for x in r.get("couplings", [])})
        ok = "OK" if sorted(want) == got else "X"
        print(f"{row['case']:<22}预期={want or '无'}  实际={got or '无'}  {ok}")

    # 区分度：跨案子出现过的状态种类
    seen = sorted({s for row in results for r in row["runs"] for s in r["status"].values()})
    print(f"跨案子出现过的状态：{seen}（{len(seen)} 种）")

    # 稳定性：同一争点多轮是否一致
    unstable = []
    for row in results:
        for code in row["expected"]:
            vals = {r["status"].get(code) for r in row["runs"]}
            if len(vals) > 1:
                unstable.append(f"{row['case']}/{LABEL.get(code, code)}")
    print(f"多轮之间翻过的争点：{unstable or '无'}")

    print(f"\n总耗时 {round(time.time() - t0)}s，调用 {client.calls} 次，429 {client.retries} 次")
    return 0 if hit == total else 1


if __name__ == "__main__":
    sys.exit(main())
