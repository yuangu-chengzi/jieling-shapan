# -*- coding: utf-8 -*-
"""Copy 10 five-section neighboring-related judgments into a flat folder for Phase 0.

All source texts were extracted from public datasets downloaded by our own scripts.
Usage: D:/python/python.exe -I curate_cases.py
"""
import json
import os
import shutil
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

BASE = r"D:/agent-project/jieling-shapan/corpus/raw/probe/datasets"
OUT = os.path.join(BASE, "neighbor_cases_10")

# (relative source path, cause as stated in the judgment's intro)
CASES = [
    ("mnbvc_judgment/extracted/（2019）豫1725民初1399号.txt", "相邻关系纠纷"),
    ("mnbvc_judgment/extracted/（2019）陕0826民初956号.txt", "相邻关系纠纷"),
    ("mnbvc_judgment/extracted/（2019）京0113民初25840号.txt", "相邻关系纠纷"),
    ("mnbvc_judgment/extracted/（2020）湘1003民初2131号.txt", "相邻关系纠纷"),
    ("pandalla_verdicts/extracted/（2021）晋0426民初416号.txt", "相邻关系纠纷"),
    ("mnbvc_judgment/extracted/（2019）苏0508民初5721号.txt", "相邻采光、日照纠纷"),
    ("mnbvc_judgment/extracted/（2020）京0113民初18109号.txt", "排除妨害纠纷（相邻）"),
    ("mnbvc_judgment/extracted/（2020）川1024民初1265号.txt", "排除妨害纠纷（相邻）"),
    ("mnbvc_judgment/extracted/（2019）津0112民初1545号.txt", "建筑物区分所有权纠纷（相邻通行）"),
    ("mnbvc_judgment/extracted/（2019）津0112民初1548号.txt", "建筑物区分所有权纠纷（相邻通行）"),
]

SECTIONS = [
    ("诉称", ["诉称", "起诉称", "向本院提出诉讼请求", "诉讼请求"]),
    ("辩称", ["辩称", "答辩称", "答辩意见"]),
    ("经审理查明", [
        "经审理查明", "本院经审理查明", "本院审理查明", "本院查明", "本院另查明",
        "认定事实如下", "本院认定的事实如下", "本院认定如下", "经审理认定事实如下", "经审理认定", "认定如下事实",
    ]),
    ("本院认为", ["本院认为"]),
    ("判决如下", ["判决如下"]),
]


def main():
    os.makedirs(OUT, exist_ok=True)
    rows = []
    for rel, cause in CASES:
        src = os.path.join(BASE, rel)
        name = os.path.basename(src)
        dst = os.path.join(OUT, name)
        shutil.copyfile(src, dst)
        text = open(dst, encoding="utf-8").read()
        found = []
        for label, pats in SECTIONS:
            hit = next((p for p in pats if p in text), None)
            found.append({"section": label, "marker": hit})
        rows.append({
            "file": dst,
            "source": rel,
            "cause": cause,
            "chars": len(text),
            "court_line": text.split("\n", 1)[0][:80],
            "sections": found,
            "all_five": all(x["marker"] for x in found),
        })
    with open(os.path.join(OUT, "selection.json"), "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False, indent=2)
    print(f"copied {len(rows)} cases to {OUT}")
    for r in rows:
        print(("5/5 " if r["all_five"] else "MISS"), r["cause"], "|", os.path.basename(r["file"]))


if __name__ == "__main__":
    main()
