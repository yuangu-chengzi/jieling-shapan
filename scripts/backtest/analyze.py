# -*- coding: utf-8 -*-
"""把回测结果摊开看：精确率 / 召回率 / 逐案差异。"""

import glob
import json
import pathlib
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
ROOT = pathlib.Path(__file__).resolve().parents[2]


def prf(pred: set, gold: set):
    tp = len(pred & gold)
    p = tp / len(pred) if pred else 0.0
    r = tp / len(gold) if gold else 0.0
    f = 2 * p * r / (p + r) if p + r else 0.0
    return p, r, f


f = sorted(glob.glob(str(ROOT / "experiments/runs/backtest_*.json")))[-1]
rows = json.load(open(f, encoding="utf-8"))

print(f"来源：{pathlib.Path(f).name}  共 {len(rows)} 案\n")
print(f"{'案号':<24}{'金标':<26}{'基线':<26}{'系统':<26}")
print("-" * 104)
for r in rows:
    g = ",".join(r["gold"]) or "-"
    b = ",".join(r["base"]) or "-"
    s = ",".join(r["sys"]) or "-"
    print(f"{r['case_no'][:22]:<24}{g[:24]:<26}{b[:24]:<26}{s[:24]:<26}")

print()
for name, key in (("基线", "base"), ("系统", "sys")):
    ps = rs = fs = 0.0
    for r in rows:
        p, rc, f1 = prf(set(r[key]), set(r["gold"]))
        ps += p
        rs += rc
        fs += f1
    n = len(rows)
    print(f"{name}：精确率 {ps/n:.3f}  召回率 {rs/n:.3f}  F1 {fs/n:.3f}")

# 多标/漏标统计
from collections import Counter
extra_c, miss_c = Counter(), Counter()
for r in rows:
    extra_c.update(set(r["sys"]) - set(r["gold"]))
    miss_c.update(set(r["gold"]) - set(r["sys"]))
print(f"\n系统多标最多的：{extra_c.most_common(4)}")
print(f"系统漏标最多的：{miss_c.most_common(4)}")

win = sum(1 for r in rows if r["f1_sys"] > r["f1_base"])
lose = sum(1 for r in rows if r["f1_sys"] < r["f1_base"])
print(f"\n逐案：系统赢 {win} / 输 {lose} / 平 {len(rows)-win-lose}")
