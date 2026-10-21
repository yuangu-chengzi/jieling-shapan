# -*- coding: utf-8 -*-
"""Scan downloaded public judgment datasets for five-section structure and neighbor keywords.

Usage:
  D:/python/python.exe -I scan_judgments.py pandalla <jsonl>
  D:/python/python.exe -I scan_judgments.py mnbvc <jsonl.gz>

Read-only over files we downloaded; writes nothing.
"""
import gzip
import json
import sys
import collections

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

KEYWORDS = ["相邻关系", "相邻通行", "相邻采光", "相邻排水", "通风", "采光", "噪音", "噪声", "宅基地", "排除妨害"]
SECTIONS = {
    "诉称": ["诉称", "起诉称", "向本院提出诉讼请求", "诉讼请求"],
    "辩称": ["辩称", "答辩称", "答辩意见"],
    "经审理查明": ["经审理查明", "本院经审理认定事实", "本院审理查明", "本院另查明", "本院认定的事实如下", "本院认定如下", "经审理认定", "认定如下事实"],
    "本院认为": ["本院认为"],
    "判决如下": ["判决如下", "裁定如下"],
}


def read_pandalla(path):
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                yield json.loads(line)


def read_mnbvc(path):
    with gzip.open(path, "rt", encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                continue


def mnbvc_text(obj):
    parts = []
    for seg in obj.get("段落") or []:
        if isinstance(seg, dict):
            parts.append(seg.get("内容") or "")
    return "\n".join(parts)


def main():
    kind, path = sys.argv[1], sys.argv[2]
    reader = read_pandalla if kind == "pandalla" else read_mnbvc
    total = 0
    kw_hits = collections.Counter()
    sec_hits = collections.Counter()
    full5 = 0
    cause_counter = collections.Counter()
    samples = {k: [] for k in KEYWORDS}
    for obj in reader(path):
        total += 1
        if kind == "pandalla":
            text = obj.get("文书内容") or ""
            cause = obj.get("案由") or ""
            cause_counter[cause] += 1
        else:
            text = mnbvc_text(obj)
        for kw in KEYWORDS:
            if kw in text:
                kw_hits[kw] += 1
                if len(samples[kw]) < 3:
                    name = obj.get("标题") or obj.get("文件名") or ""
                    samples[kw].append((name, text[:120].replace("\n", " ")))
        ok = 0
        for sec, pats in SECTIONS.items():
            if any(p in text for p in pats):
                sec_hits[sec] += 1
                ok += 1
        if ok == 5:
            full5 += 1
    print(f"file: {path}")
    print(f"records: {total}")
    print(f"all-five-sections: {full5}")
    print("section coverage:", dict(sec_hits))
    print("keyword hits:", dict(kw_hits))
    if kind == "pandalla":
        print("top causes:", cause_counter.most_common(12))
    for kw, ss in samples.items():
        if ss:
            print(f"-- sample for {kw}:")
            for name, snippet in ss:
                print("   ", name[:60], "|", snippet[:100])


if __name__ == "__main__":
    main()
