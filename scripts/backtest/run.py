# -*- coding: utf-8 -*-
"""
判决书回测：系统识别的争点，和法院实际处理的争点对不对得上。

## 设计

    输入（诉前可得）    诉称 + 辩称
    金标（法院认定）    本院认为 + 判决如下
    ⚠️ 经审理查明 **不用** —— 那是法院认定的事实，调解员诉前拿不到。
       用了它系统会显得比真实强，这个必须严格分开。

## 三个臂

    sys   我们这套流水线（逐句抽取 + 红队）
    base  直接问模型"这案子的争议焦点是什么" —— **基线**
    gold  法院实际处理的

没有 base，sys 赢不赢都不知道；没有 gold，两边都是自说自话。

## 指标

逐案算集合的 F1（7 个争点码），再平均。

用法：
    D:/python/python.exe -I scripts/backtest/run.py [限制条数]
"""

from __future__ import annotations

import io
import json
import pathlib
import sys
import time

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "ai"))

from app.llm import MaaSClient, parse_json  # noqa: E402
from app.schema import CaseContext  # noqa: E402
from app.translate import analyse  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parents[2]
PARSED = ROOT / "corpus" / "parsed" / "judgments.jsonl"

CODES = ["daylight", "structure", "money", "apology", "process", "relocation", "other"]
CODE_DESC = {
    "daylight": "采光/通风/日照/滴水/排水/噪音等相邻妨害",
    "structure": "拆除/搭建/改建/恢复原状/排除妨碍",
    "money": "赔偿/损失/费用/鉴定费",
    "apology": "道歉/赔礼道歉/精神损害抚慰",
    "process": "程序/报修/协商/通知/物业责任",
    "relocation": "搬迁/安置/居住",
    "other": "以上都不是",
}

SYS_GOLD = """你是在给判决书做结构化标注。给你一段法院的「本院认为」和「判决如下」。

任务：列出**法院实际处理了的**争点，并逐个映射到下面的词表。
{desc}

规则：
- 只列法院在说理里真正回应了的。原告提了但法院没回应的，不算。
- 一个争点一个码，可以多个。
- 只输出 JSON：{{"issues": ["码1", "码2"]}}"""

SYS_BASE = """你是人民调解的辅助系统。给你一个案子的原告陈述和被告答辩。

任务：列出这个案子的**争议焦点**，映射到下面的词表。
{desc}

只输出 JSON：{{"issues": ["码1", "码2"]}}"""


def f1(pred: set[str], gold: set[str]) -> float:
    if not pred and not gold:
        return 1.0
    if not pred or not gold:
        return 0.0
    tp = len(pred & gold)
    if tp == 0:
        return 0.0
    p, r = tp / len(pred), tp / len(gold)
    return 2 * p * r / (p + r)


def ask_codes(client: MaaSClient, system: str, user: str) -> set[str]:
    """问一次模型，拿一组争点码。"""
    raw = client.chat(system, user, temperature=0.0, max_tokens=200)
    try:
        obj = parse_json(raw)
        got = obj.get("issues") or []
    except Exception:
        return set()
    return {c for c in got if c in CODES}


def main() -> int:
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 999
    rows = [json.loads(line) for line in PARSED.read_text(encoding="utf-8").splitlines()]
    rows = rows[:limit]

    client = MaaSClient.from_env(ROOT / ".env")
    desc = "\n".join(f"- {c}：{d}" for c, d in CODE_DESC.items())
    sys_gold_prompt = SYS_GOLD.format(desc=desc)
    sys_base_prompt = SYS_BASE.format(desc=desc)

    results = []
    t0 = time.time()

    for i, r in enumerate(rows, 1):
        case_no = r["case_no"]

        # 金标：法院实际处理的争点
        gold_text = (r["reasoning"] + "\n" + r["judgment"])[:2500]
        gold = ask_codes(client, sys_gold_prompt, gold_text)

        # 基线：直接问模型
        base = ask_codes(client, sys_base_prompt,
                         f"原告：{r['claim'][:1200]}\n\n被告：{r['defense'][:1200]}")

        # 系统：我们的流水线逐句跑
        ctx = CaseContext(
            case_id=case_no, summary=f"{r['court']} 相邻关系纠纷",
            payer="被告", receiver="原告", parties=["原告", "被告"],
        )
        sys_codes: set[str] = set()
        for role, text in (("原告", r["claim"]), ("被告", r["defense"])):
            res = analyse(client, ctx, role, text[:1500])
            if res.analysis:
                sys_codes |= {x.issue_code for x in res.analysis.issues}

        results.append({
            "case_no": case_no, "gold": sorted(gold),
            "base": sorted(base), "sys": sorted(sys_codes),
            "f1_base": round(f1(base, gold), 3),
            "f1_sys": round(f1(sys_codes, gold), 3),
        })
        print(f"[{i}/{len(rows)}] {case_no[:20]:<22} "
              f"gold={len(gold)} base={len(base)} sys={len(sys_codes)}  "
              f"F1 base={results[-1]['f1_base']:.2f} sys={results[-1]['f1_sys']:.2f}")

    out = ROOT / "experiments" / "runs" / f"backtest_{time.strftime('%Y%m%d-%H%M%S')}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")

    n = len(results)
    mb = sum(r["f1_base"] for r in results) / n
    ms = sum(r["f1_sys"] for r in results) / n

    print("\n" + "=" * 60)
    print(f"平均 F1  基线 {mb:.3f}   系统 {ms:.3f}   差 {ms - mb:+.3f}")
    win = sum(1 for r in results if r["f1_sys"] > r["f1_base"])
    lose = sum(1 for r in results if r["f1_sys"] < r["f1_base"])
    tie = n - win - lose
    print(f"逐案胜负：系统赢 {win} / 输 {lose} / 平 {tie}（共 {n}）")
    print(f"耗时 {round(time.time() - t0)}s，调用 {client.calls} 次")
    print(f"结果：{out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
