# -*- coding: utf-8 -*-
"""Extract neighboring-relation civil judgments from downloaded public datasets.

Inputs are files we downloaded ourselves (MNBVC-judgment shards, pandalla verdict sample).
Outputs plain-text judgments + manifest.json under corpus/raw/probe/datasets/<src>/extracted/.

Usage:
  D:/python/python.exe -I extract_cases.py
"""
import gzip
import hashlib
import json
import os
import re
import sys
import zlib

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

BASE = r"D:/agent-project/jieling-shapan/corpus/raw/probe/datasets"
MNBVC_DIR = os.path.join(BASE, "mnbvc_judgment")
OUT_MNBVC = os.path.join(MNBVC_DIR, "extracted")
PANDALLA = os.path.join(BASE, "pandalla_verdicts", "verdicts_200.jsonl")
OUT_PANDALLA = os.path.join(BASE, "pandalla_verdicts", "extracted")

KEYWORD_RE = re.compile(r"相邻关系|相邻通行|相邻排水|相邻采光")

SECTION_PATTERNS = [
    ("诉称", ["诉称", "起诉称", "向本院提出诉讼请求", "诉讼请求"]),
    ("辩称", ["辩称", "答辩称", "答辩意见"]),
    ("经审理查明", [
        "经审理查明", "本院经审理查明", "本院审理查明", "本院查明", "本院另查明",
        "认定事实如下", "本院认定的事实如下", "本院认定如下", "经审理认定事实如下", "经审理认定", "认定如下事实",
    ]),
    ("本院认为", ["本院认为"]),
    ("判决如下", ["判决如下"]),
]


def clean(text):
    text = text.replace("&#xa0;", " ").replace("\u00a0", " ")
    if text.startswith("文书内容"):
        text = text[len("文书内容"):]
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def sections(text):
    found = {}
    for name, pats in SECTION_PATTERNS:
        pos = -1
        marker = None
        for p in pats:
            i = text.find(p)
            if i != -1 and (pos == -1 or i < pos):
                pos, marker = i, p
        if pos != -1:
            found[name] = {"offset": pos, "marker": marker}
    return found


def iter_gz_full(path):
    with gzip.open(path, "rt", encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    yield json.loads(line)
                except json.JSONDecodeError:
                    continue


def iter_gz_partial(path):
    raw = open(path, "rb").read()
    d = zlib.decompressobj(31)
    txt = d.decompress(raw) + d.flush()
    for lb in txt.split(b"\n")[:-1]:
        try:
            yield json.loads(lb.decode("utf-8", "replace"))
        except json.JSONDecodeError:
            continue


def mnbvc_text(obj):
    return clean("\n".join((s.get("内容") or "") for s in (obj.get("段落") or []) if isinstance(s, dict)))


def safe_name(s):
    s = re.sub(r"[\\/:*?\"<>|\s]+", "_", s)
    return s[:120]


def main():
    os.makedirs(OUT_MNBVC, exist_ok=True)
    os.makedirs(OUT_PANDALLA, exist_ok=True)
    manifest = {"datasets": []}

    # ---------- MNBVC-judgment ----------
    sources = [
        ("008.jsonl.gz", iter_gz_full(os.path.join(MNBVC_DIR, "008.jsonl.gz"))),
        ("009_head.jsonl.gz", iter_gz_partial(os.path.join(MNBVC_DIR, "009_head.jsonl.gz"))),
        ("010_head.jsonl.gz", iter_gz_partial(os.path.join(MNBVC_DIR, "010_head.jsonl.gz"))),
    ]
    by_case = {}
    scanned = 0
    for shard, it in sources:
        for obj in it:
            scanned += 1
            text = mnbvc_text(obj)
            if not KEYWORD_RE.search(text):
                continue
            if "判决如下" not in text:
                continue
            case_no = (obj.get("文件名") or "").strip()
            key = safe_name(case_no) if case_no else hashlib.md5(text[:200].encode()).hexdigest()[:12]
            prev = by_case.get(key)
            if prev is None or len(text) > len(prev["text"]):
                by_case[key] = {"case_no": case_no, "text": text, "shard": shard}
    saved = []
    for key, rec in by_case.items():
        fn = os.path.join(OUT_MNBVC, key + ".txt")
        with open(fn, "w", encoding="utf-8", newline="\n") as f:
            f.write(rec["text"] + "\n")
        sec = sections(rec["text"])
        saved.append({
            "file": fn,
            "case_no": rec["case_no"],
            "source_shard": rec["shard"],
            "chars": len(rec["text"]),
            "sections_found": list(sec.keys()),
            "section_offsets": sec,
            "has_all_five": len(sec) == 5,
        })
    saved.sort(key=lambda x: (-len(x["sections_found"]), x["case_no"]))
    print(f"MNBVC: scanned {scanned} records, extracted {len(saved)} unique neighboring-relation judgments")
    for s in saved:
        print(f"  {len(s['sections_found'])}/5 {s['case_no'][:45]:<45} {s['chars']:>6} chars  {s['sections_found']}")
    manifest["datasets"].append({
        "dataset": "wormtooth/MNBVC-judgment",
        "license": "MIT (per HF dataset card)",
        "source_url": "https://hf-mirror.com/datasets/wormtooth/MNBVC-judgment",
        "files_fetched": ["data/008.jsonl.gz (full, 10.4MB)", "data/009.jsonl.gz (range 0-6MB of 122.6MB)", "data/010.jsonl.gz (range 0-6MB of 122.3MB)"],
        "records_scanned": scanned,
        "neighbor_judgments_extracted": len(saved),
        "cases": saved,
    })

    # ---------- pandalla / Chinese verdict examples ----------
    saved2 = []
    with open(PANDALLA, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            obj = json.loads(line)
            text = clean(obj.get("文书内容") or "")
            if not KEYWORD_RE.search(text):
                continue
            case_no = (obj.get("案号") or "").strip()
            fn = os.path.join(OUT_PANDALLA, safe_name(case_no) + ".txt")
            with open(fn, "w", encoding="utf-8", newline="\n") as out:
                out.write(text + "\n")
            sec = sections(text)
            saved2.append({
                "file": fn,
                "case_no": case_no,
                "title": obj.get("标题"),
                "cause": obj.get("案由"),
                "court": obj.get("审理法院"),
                "sections_found": list(sec.keys()),
                "chars": len(text),
            })
            print(f"pandalla: {obj.get('案由')} {case_no} {len(text)} chars {list(sec.keys())}")
    manifest["datasets"].append({
        "dataset": "pandalla/chinese_verdict_examples",
        "license": "apache-2.0 (per HF dataset card)",
        "source_url": "https://hf-mirror.com/datasets/pandalla/chinese_verdict_examples",
        "files_fetched": ["verdicts_200.jsonl (full, 3.9MB, 200 records)"],
        "neighbor_judgments_extracted": len(saved2),
        "cases": saved2,
    })

    with open(os.path.join(BASE, "manifest.json"), "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    print("manifest written:", os.path.join(BASE, "manifest.json"))


if __name__ == "__main__":
    main()
