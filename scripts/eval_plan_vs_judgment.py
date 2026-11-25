# -*- coding: utf-8 -*-
"""拿真实判决的**主文**当参照，看 AI 起草的方案偏多远。

## 这个评测想回答什么

调解员看过我们的方案之后说：「给的方案感觉不那么完美，现实里接受度难说」。
这话没法用「模型觉得好不好」来验 —— 那还是模型自己说了算。

判决主文是个**外部锚点**：法院最后判了什么，是白纸黑字、可核对的东西。

## ⚠️ 但它不是标准答案，别读错

**判决 ≠ 调解。** 判决是「谁对谁错」，调解是「双方都能接受」。
写得越像判决主文**不等于越好** —— 有时恰恰相反，判决往往是撕破脸的结果。

所以这里只算两种**偏离**，不打好坏分：

1. **义务项覆盖**：法院判了「拆除 / 修复 / 停止侵害 / 付款 / 道歉」里的哪几项，
   AI 方案写到了哪几项。**漏项**说明方案不完整。
2. **金额量级**：主文里的赔偿额 vs 方案里的钱。
   差一个数量级（10 倍或 1/10）说明离谱，差 20% 是正常的调解折中。

## 结论怎么用

能说：「在 N 份真实判决上，AI 方案覆盖了法院判定的义务项的 X%，
金额落在判决额 ±50% 内的占 Y%」。
**不能说**：「AI 方案质量达到法院判决水平」。

跑法：
    python scripts/eval_plan_vs_judgment.py --limit 5      # 小试
    python scripts/eval_plan_vs_judgment.py --limit 20     # 正式跑
"""

from __future__ import annotations

import argparse
import json
import pathlib
import re
import statistics
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ai"))

from app.llm import MaaSClient  # noqa: E402
from app.negotiate import Persona  # noqa: E402
from app import plan_gen  # noqa: E402

CORPUS = ROOT / "corpus" / "eval" / "judgments_bulk.jsonl"

#: 判决主文里的义务类型。顺序无所谓，命中就算覆盖。
#: ⚠️ 「受理费」「鉴定费」不参与比较 —— 那是程序费用，不是纠纷内容。
DUTIES = {
    "拆除": ("拆除", "拆掉", "清除"),
    "修复": ("修复", "恢复原状", "修缮", "补漏", "防水处理"),
    "停止侵害": ("停止", "排除妨碍", "不得", "禁止"),
    "付款": ("支付", "赔偿", "给付", "返还", "补偿"),
    "赔礼道歉": ("道歉", "赔礼道歉", "书面致歉"),
}

#: 主文里跟钱有关但不是赔偿的，抽金额时先剔掉
#: 整句剔掉 —— 曾经只剔 20 个字，把「负担 40 元」剩下来当成赔偿额（实测）
_NOT_MONEY = re.compile(r"[^。；]*?(?:案件受理费|受理费|诉讼费)[^。；]*")

_MONEY = re.compile(r"(\d[\d,]*\.?\d*)\s*(万元|元)")


def obligations(text: str) -> set[str]:
    # ⚠️ 先剔程序费用那一句：「案件受理费 80 元由被告负担」不是纠纷内容，
    #    留着会把「付款」这条义务凭空加进去（2026-11-24 实测）
    cleaned = _NOT_MONEY.sub("", text)
    return {k for k, words in DUTIES.items() if any(w in cleaned for w in words)}


def amounts(text: str) -> list[float]:
    """主文里的金额（元）。剔掉受理费那一句再说。"""
    cleaned = _NOT_MONEY.sub("", text)
    out = []
    for num, unit in _MONEY.findall(cleaned):
        try:
            v = float(num.replace(",", ""))
        except ValueError:
            continue
        out.append(v * 10000 if unit == "万元" else v)
    return [v for v in out if v > 0]


def plan_money(clauses: list) -> float:
    """方案里最大的那笔钱（元）。方案的钱通常只有一笔。"""
    got = []
    for c in clauses:
        got += amounts(c.text)
    return max(got) if got else 0.0


def case_input(row: dict) -> tuple[str, dict]:
    """把判决书的事实部分拼成一个「案情摘要」，再编两方当事人。

    ⚠️ 人设是**空的** —— 真实使用时要调解员自己填底线。
    这里不填，是为了让方案反映「只有案情时模型能写出什么」，
    而不是偷偷把答案喂给它。主文绝对不能进 prompt。
    """
    summary = (f"【原告主张】{row['claim'][:300]}\n"
               f"【被告答辩】{row['defense'][:300]}\n"
               f"【查明事实】{row['found'][:600]}")
    personas = {
        "甲方": Persona(name="原告", position="", bottom_line="", life_situation=[]),
        "乙方": Persona(name="被告", position="", bottom_line="", life_situation=[]),
    }
    return summary, personas


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=5)
    ap.add_argument("--lean", default="balanced")
    ap.add_argument("--out", default="experiments/runs/plan_vs_judgment.json",
                    help="结果落盘，免得为了改统计口径重跑一遍模型")
    args = ap.parse_args()

    rows = [json.loads(l) for l in CORPUS.read_text(encoding="utf-8").splitlines() if l.strip()]
    # 只取主文有实质内容的（二审「驳回上诉、维持原判」这种没有可比的东西）
    rows = [r for r in rows
            if "驳回上诉" not in r["judgment"] or "维持原判" not in r["judgment"]]
    rows = rows[:args.limit]
    print(f"取 {len(rows)} 份有实质主文的判决\n")

    client = MaaSClient.from_env()
    covered = total = 0
    ratios: list[float] = []
    records: list[dict] = []
    #: 义务类型 → [判了几次, 方案覆盖几次]
    by_duty: dict[str, list[int]] = {}
    over_reach = 0

    for i, row in enumerate(rows, 1):
        want = obligations(row["judgment"])
        if not want:
            print(f"{i:2d}. {row['case_no']}  主文没识别出义务项，跳过")
            continue
        summary, personas = case_input(row)
        system = plan_gen.SYS_ONE.format(
            lean="落在你判断的双方都可能接住的区间里。")
        user = plan_gen.USER_ONE.format(summary=summary, parties=plan_gen._parties_text(personas),
                                        label="折中")
        out, err = plan_gen._call(client, system, user, plan_gen.PlanOne,
                                  temperature=0.7, max_tokens=1600)
        if out is None:
            print(f"{i:2d}. {row['case_no']}  起草失败：{err}")
            continue

        got = obligations(" ".join(c.text for c in out.clauses))
        hit = want & got
        covered += len(hit)
        total += len(want)
        for k in want:
            by_duty.setdefault(k, [0, 0])[0] += 1
            if k in hit:
                by_duty[k][1] += 1
        if len(got - want) >= 2:
            over_reach += 1

        judged = max(amounts(row["judgment"]), default=0.0)
        planned = plan_money(out.clauses)
        ratio = (planned / judged) if judged and planned else 0.0
        if ratio:
            ratios.append(ratio)
        records.append({"case_no": row["case_no"], "judged_duties": sorted(want),
                        "plan_duties": sorted(got), "judged_money": judged,
                        "plan_money": planned,
                        "clauses": [c.text for c in out.clauses]})
        print(f"{i:2d}. {row['case_no']}")
        print(f"    法院判：{'/'.join(sorted(want))}"
              f"   方案写：{'/'.join(sorted(got)) or '（无）'}")
        print(f"    漏项：{'/'.join(sorted(want - got)) or '无'}")
        if judged:
            print(f"    金额：判决 {judged:,.0f} 元 / 方案 {planned:,.0f} 元"
                  f"（{ratio:.0%}）")

    print("\n" + "=" * 56)
    print(f"可比案子 {len(records)} 个")
    print(f"义务项覆盖：{covered}/{total}（{covered / total:.0%}）" if total
          else "没有可比的项")
    print("\n按义务类型：")
    for k, (seen, hitn) in sorted(by_duty.items(), key=lambda kv: -kv[1][0]):
        print(f"  {k:5s} 判了 {seen:2d} 次，方案写到 {hitn:2d} 次（{hitn / seen:.0%}）")
    print(f"\n方案多写了 2 项以上判决没有的义务：{over_reach}/{len(records)} 份")
    if ratios:
        print(f"金额比（方案/判决）中位数：{statistics.median(ratios):.0%}"
              f"，范围 {min(ratios):.0%}–{max(ratios):.0%}")
    out_path = ROOT / args.out
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(records, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\n逐案结果已存：{args.out}")

    print("\n⚠️ 判决 ≠ 调解。这个数字只说明「偏不偏」，不说明「好不好」。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
