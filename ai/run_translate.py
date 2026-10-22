# -*- coding: utf-8 -*-
"""
跑完整流水线：句子级抽取 → 红队 → 校验 → 两个视图 → 争点级汇总。

用法：
    D:/python/python.exe -I ai/run_translate.py
"""

from __future__ import annotations

import io
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.assess import assess
from app.llm import MaaSClient
from app.render import render_brief_md, render_case_md
from app.schema import CaseContext
from app.translate import analyse

ROOT = Path(__file__).resolve().parents[1]

CASE = (
    "原告王某与被告赵某系相邻住户。2022年赵某在自家院内建三层附房，"
    "遮挡王某主卧采光，日照从每天5小时降到不足1小时。王某起诉要求拆除第三层。"
    "赵某称一家五口住在这三层附房里，拆了没地方住，愿刷白外墙但不同意拆。"
    "王某家中有70岁母亲，常年在家。两家人此前关系尚可，逢年过节有来往。"
)

CTX = CaseContext(
    case_id="case_caiguang_2022",
    summary=CASE,
    payer="赵某",
    receiver="王某",
    parties=["王某", "赵某"],
    forbid_terms=["遮阳", "遮光帘", "遮阳帘", "挡光"],
    allowed_appellations={
        "王某": ["王某", "王大哥", "王先生", "王哥", "老王", "王叔"],
        "赵某": ["赵某", "赵兄弟", "赵先生", "老赵", "赵老弟"],
    },
    party_gender={"王某": "男", "赵某": "男"},
)

STATEMENTS = [
    ("王某", "加装遮光帘？这不是糊弄人吗？我要的是阳光，是白天屋里亮堂堂的，"
             "不是拿块布把本来就少得可怜的光再挡一挡。我妈70岁了，成天窝在昏暗的房间里。"),
    ("王某", "8000块钱，你知道我主卧从每天5小时日照降到不足1小时，这两年多我多花了多少电费？"
             "你只给钱不解决采光问题，那跟打发叫花子有什么区别？我要是图这点钱，当初就不起诉了。"),
    ("王某", "赵某建房那会儿，连招呼都没打一声，我到现在心里都憋着一口气。"
             "他不跟我商量就盖了三层，我怎么可能未卜先知去提异议？"),
    ("王某", "你要让我签这个方案，我就一句话：不行。要么拆第三层恢复采光，"
             "要么我开出我的条件来谈，但这个方案，我连调解都不想调解了。"),
    ("赵某", "王大哥您说8000块是打发叫花子，这话我听了难受。我赵某不是什么有钱人，"
             "一家五口挤在这三层附房里，要是第三层拆了，我爸妈老婆孩子去哪儿住？"
             "那不是逼我一家流落街头吗？"),
    ("赵某", "我一个月工资四千多，加上老婆打零工的，一个月撑死了七千块，一家五口吃喝拉撒、"
             "孩子上学、老人看病，一年到头剩不下几个钱。您说的三万，我要是借也得借。"),
]


def main() -> int:
    client = MaaSClient.from_env(ROOT / ".env")
    results = []

    for i, (who, said) in enumerate(STATEMENTS, 1):
        t0 = time.time()
        r = analyse(client, CTX, who, said)
        elapsed = time.time() - t0
        high = [f for f in r.findings if f.severity == "high"]
        neg = r.analysis.negotiability if r.analysis else "—"
        print(f"[{i}/6] {who}  {elapsed:5.1f}s  "
              f"分析={'OK' if r.analysis else 'FAIL'}  "
              f"性质={neg}  红队={'有' if r.redteam and r.redteam.found else '无'}  "
              f"高危={len(high)}")
        for e in r.errors:
            print(f"      ! {e}")
        results.append({"who": who, "said": said, "elapsed": round(elapsed, 1), "result": r})

    # ── 争点级汇总（纯代码）──
    utters = [(row["who"], row["result"].analysis)
              for row in results if row["result"].analysis]
    case = assess(utters, CTX) if utters else None

    out_dir = ROOT / "experiments" / "runs"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    payload = []
    for row in results:
        r = row["result"]
        payload.append({
            "who": row["who"], "said": row["said"], "elapsed": row["elapsed"],
            "analysis": r.analysis.model_dump() if r.analysis else None,
            "redteam": r.redteam.model_dump() if r.redteam else None,
            "brief": r.brief.model_dump() if r.brief else None,
            "findings": [f.model_dump() for f in r.findings],
            "errors": r.errors,
        })
    jf = out_dir / f"pipeline_{stamp}.json"
    jf.write_text(json.dumps({
        "case": CASE,
        "results": payload,
        "case_assessment": case.model_dump() if case else None,
    }, ensure_ascii=False, indent=2), encoding="utf-8")

    md = io.open(out_dir / "pipeline_readable.md", "w", encoding="utf-8", newline="\n")
    md.write("# 流水线输出（句子级 + 争点级）\n\n## 案情\n\n" + CASE + "\n\n")
    if case:
        md.write("---\n\n## 争点级汇总（代码算，非模型生成）\n\n")
        md.write(render_case_md(case) + "\n\n")
    for i, row in enumerate(results, 1):
        r = row["result"]
        md.write(f"\n---\n\n## 第 {i} 句 · {row['who']}\n\n> {row['said']}\n\n")
        md.write("### 速览（从下面的分析投影，未改写）\n\n")
        md.write(render_brief_md(r.brief) + "\n\n" if r.brief else "（无）\n\n")
        md.write("### 校验发现\n\n")
        if not r.findings:
            md.write("无\n\n")
        else:
            for f in r.findings:
                md.write(f"- **[{f.severity}] {f.code}** `{f.field}`：{f.message}\n")
                if f.evidence:
                    md.write(f"  > {f.evidence}\n")
            md.write("\n")
        md.write("### 完整分析\n\n```json\n")
        md.write(json.dumps(r.analysis.model_dump() if r.analysis else {"error": r.errors},
                            ensure_ascii=False, indent=2))
        md.write("\n```\n\n")
        md.write("### 红队\n\n```json\n")
        md.write(json.dumps(r.redteam.model_dump() if r.redteam else None,
                            ensure_ascii=False, indent=2))
        md.write("\n```\n\n")
    md.close()

    total_high = sum(1 for row in results
                     for f in row["result"].findings if f.severity == "high")
    print(f"\n调用 {client.calls} 次，429 重试 {client.retries} 次")
    print(f"高危发现合计 {total_high} 条")
    if case:
        print("\n争点级汇总：")
        for i in case.issues:
            print(f"  {i.label:<10} {i.status:<8} {i.reason}")
        print(f"  总体：{case.headline}")
    print(f"\nJSON:   {jf}")
    print(f"可读版: {out_dir / 'pipeline_readable.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
