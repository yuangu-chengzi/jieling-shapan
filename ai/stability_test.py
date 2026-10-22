# -*- coding: utf-8 -*-
"""
稳定性测试：同一句话重复跑，看关键判断稳不稳。

为什么要先测这个（而不是先找调解员打分）：
    连续三次跑同样输入，红队 found 的结果是 3/6、3/6、0/6，而且哪几句能找到也在变。
    如果这一版的输出自己都不稳定，打出来的分也不稳，评了也白评。

测什么：
    1. 红队 found 稳不稳（能不能稳定地判"有没有相反的可能"）
    2. solvability 稳不稳（有没有解）
    3. 主假设（置信度最高的那条）文字会不会每次都变
    4. 高危校验发现的数量

跑法：
    D:/python/python.exe -I ai/stability_test.py
"""

from __future__ import annotations

import collections
import io
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.llm import MaaSClient
from app.render import project_brief
from app.schema import CaseContext
from app.translate import analyse

ROOT = Path(__file__).resolve().parents[1]

# 用法：stability_test.py [轮数] [主分析温度] [红队温度]
# 例如：stability_test.py 3 0.0 0.0
RUNS = int(sys.argv[1]) if len(sys.argv) > 1 else 5
TEMP_MAIN = float(sys.argv[2]) if len(sys.argv) > 2 else 0.3
TEMP_RED = float(sys.argv[3]) if len(sys.argv) > 3 else 0.6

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
    rows = []
    t_start = time.time()

    for idx, (who, said) in enumerate(STATEMENTS, 1):
        runs = []
        for k in range(RUNS):
            r = analyse(client, CTX, who, said,
                        temp_main=TEMP_MAIN, temp_red=TEMP_RED)
            if r.analysis is None:
                runs.append({"ok": False, "errors": r.errors})
                print(f"  [{idx}/{len(STATEMENTS)}] 第{k+1}次 失败")
                continue
            brief = project_brief(r.analysis, r.findings)
            runs.append({
                "ok": True,
                "found": bool(r.redteam and r.redteam.found),
                "solvability": r.analysis.solvability,
                "n_hypotheses": len(r.analysis.hypotheses),
                "high": sum(1 for f in r.findings if f.severity == "high"),
                "main": brief.main,
                "contrary": brief.contrary,
                "say_present": brief.say is not None,
            })
            print(f"  [{idx}/{len(STATEMENTS)}] 第{k+1}次  "
                  f"found={runs[-1]['found']}  {r.analysis.solvability}  "
                  f"{round(time.time() - t_start)}s")
        rows.append({"who": who, "said": said, "runs": runs})

    # ── 汇总 ──
    print("\n" + "=" * 78)
    print(f"{'#':<3}{'found':<16}{'solvability':<34}{'主假设不同写法'}")
    print("-" * 78)
    summary = []
    for idx, row in enumerate(rows, 1):
        ok = [x for x in row["runs"] if x["ok"]]
        if not ok:
            print(f"{idx:<3}{'全部失败':<16}")
            summary.append({"no": idx, "failed": True})
            continue
        found_vals = [x["found"] for x in ok]
        solv_vals = [x["solvability"] for x in ok]
        mains = {x["main"] for x in ok}
        f_cnt = collections.Counter(found_vals)
        s_cnt = collections.Counter(solv_vals)
        f_str = "/".join(f"{'是' if k else '否'}{v}" for k, v in sorted(f_cnt.items()))
        s_str = " | ".join(f"{k}×{v}" for k, v in s_cnt.most_common())
        print(f"{idx:<3}{f_str:<16}{s_str:<34}{len(mains)}")
        summary.append({
            "no": idx, "who": row["who"],
            "found_dist": {str(k): v for k, v in f_cnt.items()},
            "solv_dist": dict(s_cnt),
            "distinct_mains": len(mains),
            "found_stable": len(f_cnt) == 1,
            "solv_stable": len(s_cnt) == 1,
        })

    stable_f = sum(1 for s in summary if s.get("found_stable"))
    stable_s = sum(1 for s in summary if s.get("solv_stable"))
    print("-" * 78)
    print(f"found 稳定：{stable_f}/6    solvability 稳定：{stable_s}/6")
    print(f"总耗时 {round(time.time() - t_start)}s，调用 {client.calls} 次，429 {client.retries} 次")

    out = ROOT / "experiments" / "runs" / f"stability_{time.strftime('%Y%m%d-%H%M%S')}.json"
    out.write_text(json.dumps({"runs": RUNS, "results": rows, "summary": summary},
                              ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n结果: {out}")

    md = io.open(ROOT / "experiments" / "runs" / ("stability_readable_t%s_%s.md" % (TEMP_MAIN, TEMP_RED)), "w",
                 encoding="utf-8", newline="\n")
    md.write(f"# 稳定性测试（每句 {RUNS} 次）\n\n")
    for idx, row in enumerate(rows, 1):
        md.write(f"\n## 第 {idx} 句 · {row['who']}\n\n> {row['said']}\n\n")
        for k, x in enumerate(row["runs"], 1):
            if not x["ok"]:
                md.write(f"- 第{k}次：失败 {x.get('errors')}\n")
                continue
            md.write(f"- 第{k}次：found={x['found']} / {x['solvability']} / "
                     f"高危{x['high']} / 给话={x['say_present']}\n")
            md.write(f"  - 主假设：{x['main']}\n")
        md.write("\n")
    md.close()
    print("可读版: " + str(ROOT / "experiments" / "runs" / ("stability_readable_t%s_%s.md" % (TEMP_MAIN, TEMP_RED))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
