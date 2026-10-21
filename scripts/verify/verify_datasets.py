# -*- coding: utf-8 -*-
import sys, os, gzip, json, zlib, hashlib, re, io

BASE = r"D:/agent-project/jieling-shapan/corpus/raw/probe/datasets"
OUT = []

def w(s=""):
    OUT.append(str(s))

def read_text(p):
    with open(p, "rb") as f:
        b = f.read()
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return b.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return b.decode("utf-8", "replace"), "replace"

def body_from_record(d):
    # MNBVC structure: 段落[].内容
    if "段落" in d and isinstance(d["段落"], list):
        parts = []
        for p in d["段落"]:
            if isinstance(p, dict) and "内容" in p:
                parts.append(str(p["内容"]))
        return "\n".join(parts)
    return ""

def scan_jsonl_gz_full(path, label):
    n = 0
    keys = None
    neighbor_any = 0
    neighbor_criteria = 0
    unique_cases = set()
    cause_exact = 0
    parse_errors = 0
    first_case = None
    with gzip.open(path, "rb") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            n += 1
            try:
                d = json.loads(line.decode("utf-8"))
            except Exception:
                parse_errors += 1
                continue
            if keys is None:
                keys = list(d.keys())
                first_case = str(d.get("文件名"))
            body = body_from_record(d)
            if any(k in body for k in ("相邻关系", "相邻通行", "相邻排水", "相邻采光")):
                neighbor_any += 1
                if "判决如下" in body:
                    neighbor_criteria += 1
                    case = str(d.get("文件名") or f"__line{n}")
                    unique_cases.add(case)
                    if "相邻关系纠纷" in body:
                        cause_exact += 1
    w(f"[{label}] records={n} parse_errors={parse_errors} keys={keys}")
    w(f"[{label}] first_case={first_case}")
    w(f"[{label}] neighbor_any={neighbor_any} neighbor_and_judgment={neighbor_criteria} unique_cases={len(unique_cases)} cause_exact_phrase={cause_exact}")
    return n, unique_cases

def scan_jsonl_gz_partial(path, label):
    with open(path, "rb") as f:
        raw = f.read()
    dec = zlib.decompressobj(31)
    try:
        data = dec.decompress(raw)
    except Exception as e:
        w(f"[{label}] decompress ERROR {e}")
        return None
    lines = data.split(b"\n")
    # last element may be incomplete line; only count complete lines (those followed by newline)
    complete = lines[:-1] if lines else []
    n = 0
    neighbor_any = 0
    neighbor_criteria = 0
    unique_cases = set()
    cause_exact = 0
    keys = None
    parse_errors = 0
    for line in complete:
        line = line.strip()
        if not line:
            continue
        n += 1
        try:
            d = json.loads(line.decode("utf-8"))
        except Exception:
            parse_errors += 1
            continue
        if keys is None:
            keys = list(d.keys())
        body = body_from_record(d)
        if any(k in body for k in ("相邻关系", "相邻通行", "相邻排水", "相邻采光")):
            neighbor_any += 1
            if "判决如下" in body:
                neighbor_criteria += 1
                unique_cases.add(str(d.get("文件名") or f"__line{n}"))
                if "相邻关系纠纷" in body:
                    cause_exact += 1
    w(f"[{label}] compressed_bytes={len(raw)} decompressed_bytes={len(data)} complete_lines={n} parse_errors={parse_errors}")
    w(f"[{label}] keys={keys}")
    w(f"[{label}] neighbor_any={neighbor_any} neighbor_and_judgment={neighbor_criteria} unique_cases={len(unique_cases)} cause_exact_phrase={cause_exact}")
    return n, unique_cases

def scan_pandalla(path):
    n = 0
    keys = None
    neighbor = 0
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            n += 1
            d = json.loads(line)
            if keys is None:
                keys = list(d.keys())
            text = str(d.get("文书内容", ""))
            if any(k in text for k in ("相邻关系", "相邻通行", "相邻排水", "相邻采光")):
                neighbor += 1
    w(f"[pandalla] records={n} neighbor_records={neighbor}")
    w(f"[pandalla] keys={keys}")

MARKERS = [
    ("诉称", ["诉称", "向本院提出诉讼请求", "起诉称", "请求判令"]),
    ("辩称", ["辩称", "答辩称", "答辩意见"]),
    ("经审理查明", ["经审理查明", "本院认定的事实如下", "本院认定如下", "本院审理查明", "本院另查明", "认定如下事实", "经审理认定", "认定事实如下"]),
    ("本院认为", ["本院认为"]),
    ("判决如下", ["判决如下", "判决："]),
]

def scan_txt_dir(d, label, only=None):
    files = sorted([p for p in os.listdir(d) if p.endswith(".txt")])
    if only:
        files = [p for p in files if p in only]
    w(f"=== {label}: {len(files)} txt files ===")
    for p in files:
        fp = os.path.join(d, p)
        text, enc = read_text(fp)
        size = os.path.getsize(fp)
        found = []
        for sec, cands in MARKERS:
            hit = None
            for c in cands:
                i = text.find(c)
                if i >= 0:
                    hit = (c, i)
                    break
            if hit:
                found.append(f"{sec}@{hit[1]}({hit[0]})")
        tail = text[-160:].replace("\n", " ")
        has_judge = ("审判员" in text or "审判长" in text or "人民陪审员" in text)
        has_clerk = "书记员" in text
        neighbor_terms = [k for k in ("相邻关系", "相邻通行", "相邻排水", "相邻采光", "相邻") if k in text]
        head = text[:60].replace("\n", " ")
        w(f"--- {p}")
        w(f"    bytes={size} chars={len(text)} encoding={enc} head={head}")
        w(f"    markers_found={found if found else 'NONE'}")
        w(f"    judge={has_judge} clerk={has_clerk} neighbor_terms={neighbor_terms}")
        w(f"    tail={tail}")

def md5(p):
    h = hashlib.md5()
    with open(p, "rb") as f:
        h.update(f.read())
    return h.hexdigest()

def main():
    gz008 = os.path.join(BASE, "mnbvc_judgment", "008.jsonl.gz")
    gz009 = os.path.join(BASE, "mnbvc_judgment", "009_head.jsonl.gz")
    gz010 = os.path.join(BASE, "mnbvc_judgment", "010_head.jsonl.gz")
    pd = os.path.join(BASE, "pandalla_verdicts", "verdicts_200.jsonl")

    n8, c8 = scan_jsonl_gz_full(gz008, "008")
    n9, c9 = scan_jsonl_gz_partial(gz009, "009_head")
    n10, c10 = scan_jsonl_gz_partial(gz010, "010_head")
    w(f"[TOTAL] records={n8+n9+n10} (008 {n8} + 009 {n9} + 010 {n10})")
    w(f"[TOTAL] unique neighbor cases with judgment across three shards (union by case name): {len(c8|c9|c10)}")
    scan_pandalla(pd)

    scan_txt_dir(os.path.join(BASE, "mnbvc_judgment", "extracted"), "mnbvc extracted")
    scan_txt_dir(os.path.join(BASE, "pandalla_verdicts", "extracted"), "pandalla extracted")
    scan_txt_dir(os.path.join(BASE, "neighbor_cases_10"), "neighbor_cases_10", only=[x for x in os.listdir(os.path.join(BASE, "neighbor_cases_10")) if x.endswith(".txt")])

    # identical copies check
    w("=== copy identity (md5) between extracted and neighbor_cases_10 ===")
    for p in sorted(os.listdir(os.path.join(BASE, "neighbor_cases_10"))):
        if not p.endswith(".txt"):
            continue
        a = os.path.join(BASE, "neighbor_cases_10", p)
        src_m = os.path.join(BASE, "mnbvc_judgment", "extracted", p)
        src_p = os.path.join(BASE, "pandalla_verdicts", "extracted", p)
        src = src_m if os.path.exists(src_m) else (src_p if os.path.exists(src_p) else None)
        w(f"{p}: md5={md5(a)} source={'mnbvc' if src==src_m else ('pandalla' if src==src_p else 'MISSING')} identical={bool(src) and md5(a)==md5(src)}")

    with open(r"D:/agent-project/jieling-shapan/scripts/verify/verify_report.txt", "w", encoding="utf-8") as f:
        f.write("\n".join(OUT))

main()
