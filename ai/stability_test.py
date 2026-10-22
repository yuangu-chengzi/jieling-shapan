# -*- coding: utf-8 -*-
"""
稳定性测试（v2，按争点级）。

上一版测的是句子级的 solvability —— 那个字段已经删了（D13）。
现在要测的是：

  1. 句子级：这句话的性质（negotiability）、每个争点的立场（stance）
  2. **案件级：逐争点状态** —— 这才是给调解员看的

判据：不仅要稳，还要**有区分度**。
上一轮"6/6 稳定但全是同一个值"就是失败的例子。

用法：
    D:/python/python.exe -I ai/stability_test.py [轮数] [主温度] [红队温度]
"""

from __future__ import annotations

import collections
import io
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.assess import assess
from app.llm import MaaSClient
from app.schema import CaseContext
from app.translate import analyse

ROOT = Path(__file__).resolve().parents[1]
RUNS = int(sys.argv[1]) if len(sys.argv) > 1 else 3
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
    runs: list[dict] = []
    t_start = time.time()

    for k in range(RUNS):
        utters = []
        per_sentence = []
        for i, (who, said) in enumerate(STATEMENTS, 1):
            r = analyse(client, CTX, who, said, temp_main=TEMP_MAIN, temp_red=TEMP_RED)
            if r.analysis is None:
                per_sentence.append({"ok": False, "errors": r.errors})
                continue
            utters.append((who, r.analysis))
            per_sentence.append({
                "ok": True,
                "who": who,
                "negotiability": r.analysis.negotiability,
                "stakes": {x.issue_code: x.stance for x in r.analysis.issues},
                "found": bool(r.redteam and r.redteam.found),
            })
        ca = assess(utters, CTX) if utters else None
        runs.append({
            "per_sentence": per_sentence,
            "issue_status": {i.issue_code: i.status for i in ca.issues} if ca else {},
        })
        print(f"  [第{k+1}/{RUNS}轮] 完成，用时 {round(time.time() - t_start)}s")

    # ── 汇总：逐争点，跨轮比较 ──
    all_codes = sorted({c for r in runs for c in r["issue_status"]})
    print("\n" + "=" * 76)
    print(f"{'争点':<12}{'各轮状态':<44}{'稳定':<6}{'区分度'}")
    print("-" * 76)

    summary = []
    statuses_seen = set()
    for code in all_codes:
        vals = [r["issue_status"].get(code) for r in runs]
        cnt = collections.Counter(v for v in vals if v)
        statuses_seen.update(cnt)
        stable = len(cnt) == 1
        label = {"daylight": "采光", "structure": "结构", "money": "金额",
                 "apology": "道歉", "process": "程序",
                 "relocation": "安置", "other": "其他"}.get(code, code)
        dist = " | ".join(f"{k}×{v}" for k, v in cnt.most_common())
        print(f"{label:<12}{dist:<44}{'✅' if stable else '❌':<6}{len(cnt)}")
        summary.append({"issue": code, "dist": dict(cnt), "stable": stable})

    # ── 句子级 ──
    print("-" * 76)
    print("句子级（性质 / 各争点立场）：")
    for i in range(len(STATEMENTS)):
        negs = []
        stakes = collections.defaultdict(set)
        for r in runs:
            ps = r["per_sentence"][i]
            if not ps.get("ok"):
                continue
            negs.append(ps["negotiability"])
            for c, s in ps["stakes"].items():
                stakes[c].add(s)
        neg_stable = len(set(negs)) == 1
        conflicted = [c for c, s in stakes.items() if len(s) > 1]
        print(f"  第{i+1}句 性质={'/'.join(sorted(set(negs)))} "
              f"{'✅' if neg_stable else '❌'}   立场翻过的争点：{conflicted or '无'}")

    stable_n = sum(1 for s in summary if s["stable"])
    print("-" * 76)
    print(f"争点状态稳定：{stable_n}/{len(summary)}   "
          f"跨轮出现过的状态种类：{len(statuses_seen)} 种 {sorted(statuses_seen)}")
    print(f"总耗时 {round(time.time() - t_start)}s，调用 {client.calls} 次，429 {client.retries} 次")

    stamp = time.strftime("%Y%m%d-%H%M%S")
    out = ROOT / "experiments" / "runs" / f"stability2_t{TEMP_MAIN}_{TEMP_RED}_{stamp}.json"
    out.write_text(json.dumps({"runs": RUNS, "temp": [TEMP_MAIN, TEMP_RED],
                               "raw": runs, "summary": summary},
                              ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n结果: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
