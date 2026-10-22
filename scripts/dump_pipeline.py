# -*- coding: utf-8 -*-
"""把最新一次流水线结果摊平成可读 md，方便人眼逐条核对。开发用。"""
import glob
import io
import json
import pathlib

ROOT = pathlib.Path(r"D:\agent-project\jieling-shapan")
f = sorted(glob.glob(str(ROOT / "experiments/runs/pipeline_*.json")))[-1]
data = json.load(open(f, encoding="utf-8"))

out = io.open(ROOT / "experiments/runs/pipeline_detail.md", "w",
              encoding="utf-8", newline="\n")
out.write("# 流水线明细\n\n")
for i, r in enumerate(data["results"], 1):
    a = r["analysis"]
    out.write("## 第 %d 句 · %s\n\n" % (i, r["who"]))
    out.write("> %s\n\n" % r["said"])
    if not a:
        out.write("（分析失败）\n\n")
        continue
    out.write("**表面诉求**：%s（%s）\n\n" % (
        a["surface_demand"]["literal_demand"], a["surface_demand"]["axis"]))
    out.write("**依据**：%s\n\n" % a["surface_demand"]["evidence"])
    for j, h in enumerate(a["hypotheses"]):
        out.write("- H%d [%s] %s\n  - evidence: %s\n" % (
            j, h["confidence"], h["hypothesis"], h["evidence"]))
    c = a.get("contrary")
    if c:
        out.write("\n**相反假设**：%s\n\n- 否定的是：%s\n- 依据：%s\n"
                  "- 若成立动作变化：%s\n- 推翻它：%s\n" % (
                      c["hypothesis"], c["negates"], c["evidence"],
                      c["if_true_changes"], c["falsifier"]))
    else:
        rt = r.get("redteam") or {}
        out.write("\n**相反假设**：无（红队 found=false）\n\n- 理由：%s\n" % rt.get("why_not", ""))
    out.write("\n**底线**：%s\n\n**可解性**：%s —— %s\n\n" % (
        a["conditional_position"], a["solvability"], a["solvability_reason"]))
    w = a.get("suggested_wording")
    if w:
        out.write("**措辞**：%s\n\n- suitability：%s\n- why：%s\n" % (
            w["text"] or "（空）", w["suitability"], w["why"]))
    fs = r.get("findings") or []
    if fs:
        out.write("\n**校验发现**：\n")
        for x in fs:
            out.write("- [%s] %s —— %s\n" % (x["severity"], x["code"], x["message"]))
            if x.get("evidence"):
                out.write("  - 证据：%s\n" % x["evidence"][:120])
    out.write("\n---\n\n")
out.close()
print("ok ->", ROOT / "experiments/runs/pipeline_detail.md")
