# -*- coding: utf-8 -*-
"""把最近一次流水线的 6 句话 + 速览视图打印成一页，方便对照。开发用。"""
import glob
import io
import json
import pathlib

ROOT = pathlib.Path(r"D:\agent-project\jieling-shapan")
f = sorted(glob.glob(str(ROOT / "experiments/runs/pipeline_*.json")))[-1]
data = json.load(open(f, encoding="utf-8"))

out = io.open(ROOT / "experiments/runs/brief_views.md", "w",
              encoding="utf-8", newline="\n")
out.write("# 六句话与速览视图\n\n")
out.write("（源：%s）\n\n" % pathlib.Path(f).name)

for i, r in enumerate(data["results"], 1):
    b = r["brief"]
    out.write("---\n\n## 第 %d 句 · %s\n\n" % (i, r["who"]))
    out.write("**原话**\n\n> %s\n\n" % r["said"])
    if not b:
        out.write("（本轮分析失败）\n\n")
        continue
    out.write("**速览**\n\n")
    out.write("- 主假设：%s\n" % b["main"])
    out.write("- 相反：%s\n" % b["contrary"])
    out.write("- 判断：%s\n" % b["verdict"])
    out.write("- 可以说：%s\n" % (b["say"] or "（不给话）"))
    if b.get("warning"):
        out.write("- %s\n" % b["warning"])
    out.write("\n")
out.close()
print("ok ->", ROOT / "experiments/runs/brief_views.md")
