# -*- coding: utf-8 -*-
"""直接从 stability JSON 重算分布，防止我照着乱码的控制台输出瞎写。"""
import collections
import glob
import io
import json
import pathlib

ROOT = pathlib.Path(r"D:\agent-project\jieling-shapan")
files = sorted(glob.glob(str(ROOT / "experiments/runs/stability_*.json")))
files = [f for f in files if "readable" not in f]

out = io.open(ROOT / "experiments/runs/stability_verified.md", "w",
              encoding="utf-8", newline="\n")
out.write("# 稳定性测试 · 从 JSON 重算的分布\n\n")

for f in files:
    d = json.load(open(f, encoding="utf-8"))
    out.write("## %s（每句 %s 次）\n\n" % (pathlib.Path(f).name, d.get("runs")))
    out.write("| # | 有效次数 | found 分布 | solvability 分布 |\n|---|---|---|---|\n")
    for i, row in enumerate(d["results"], 1):
        ok = [x for x in row["runs"] if x.get("ok")]
        fc = collections.Counter("是" if x["found"] else "否" for x in ok)
        sc = collections.Counter(x["solvability"] for x in ok)
        out.write("| %d | %d | %s | %s |\n" % (
            i, len(ok),
            " / ".join("%s×%d" % (k, v) for k, v in sorted(fc.items())),
            " / ".join("%s×%d" % (k, v) for k, v in sc.most_common())))
    out.write("\n")

out.close()
print("ok ->", ROOT / "experiments/runs/stability_verified.md")
