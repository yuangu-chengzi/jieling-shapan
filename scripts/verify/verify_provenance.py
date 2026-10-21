# -*- coding: utf-8 -*-
import os, re, gzip, json, zlib

BASE = r"D:/agent-project/jieling-shapan/corpus/raw/probe/datasets"
OUT = []
def w(s=""): OUT.append(str(s))

def norm(s):
    s = s.replace("\ufeff", "")
    s = re.sub(r"\s+", "", s)
    s = s.replace("&#xa0;", "").replace("\xa0", "")
    return s

def read_text(p):
    b = open(p, "rb").read()
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            pass
    return b.decode("utf-8", "replace")

def load_shard(path, partial=False):
    if partial:
        data = zlib.decompressobj(31).decompress(open(path, "rb").read())
        lines = data.split(b"\n")[:-1]
    else:
        lines = gzip.open(path, "rb").read().split(b"\n")
    d = {}
    for ln in lines:
        ln = ln.strip()
        if not ln:
            continue
        try:
            r = json.loads(ln.decode("utf-8"))
        except Exception:
            continue
        case = str(r.get("文件名") or "")
        body = "\n".join(str(p.get("内容", "")) for p in r.get("段落", []) if isinstance(p, dict))
        # keep longest if duplicate
        if case not in d or len(body) > len(d[case]):
            d[case] = body
    return d

shards = {}
shards["008.jsonl.gz"] = load_shard(os.path.join(BASE, "mnbvc_judgment", "008.jsonl.gz"))
shards["009_head.jsonl.gz"] = load_shard(os.path.join(BASE, "mnbvc_judgment", "009_head.jsonl.gz"), True)
shards["010_head.jsonl.gz"] = load_shard(os.path.join(BASE, "mnbvc_judgment", "010_head.jsonl.gz"), True)
w("shard sizes: " + ", ".join(f"{k}={len(v)}" for k, v in shards.items()))

# extraction mapping from manifest
manifest = json.load(open(os.path.join(BASE, "manifest.json"), encoding="utf-8"))
w("manifest keys: " + str(list(manifest.keys())))
src_map = {}
for c in manifest.get("cases", []):
    base = os.path.basename(c["file"].replace("\\", "/"))
    src_map[base] = c
    w(f"manifest case {base}: source_shard={c.get('source_shard')} chars={c.get('chars')} all_five={c.get('has_all_five')}")

w("")
w("=== containment check: extracted text vs raw shard record ===")
all_extracted = {}
for sub, shardname in (("mnbvc_judgment/extracted", None),):
    d = os.path.join(BASE, sub)
    for p in sorted(x for x in os.listdir(d) if x.endswith(".txt")):
        all_extracted[p] = read_text(os.path.join(d, p))

for p, text in all_extracted.items():
    ne = norm(text)
    found = None
    best = 0
    best_case = None
    key = p[:-4] if p.endswith(".txt") else p
    for sname, records in shards.items():
        if key not in records:
            continue
        nr = norm(records[key])
        # containment either way
        if ne and ne in nr:
            found = (sname, "full_containment", len(ne), len(nr))
            break
        # overlap ratio of a 300-char slice from middle
        slice_ = ne[len(ne)//3:len(ne)//3+200]
        if slice_ and slice_ in nr:
            found = (sname, "middle_slice_found", len(ne), len(nr))
            break
        # char multiset-ish quick ratio via longest common prefix? skip
        common = sum(1 for ch in set(ne[:500]) if ch in nr)
        if common > best:
            best = common; best_case = (sname, len(nr))
    w(f"{p}: {found if found else ('NO_MATCH best_charset_overlap=' + str(best) + ' ' + str(best_case))}")

# pandalla containment
w("")
w("=== pandalla containment ===")
pd_records = {}
for line in open(os.path.join(BASE, "pandalla_verdicts", "verdicts_200.jsonl"), encoding="utf-8"):
    line = line.strip()
    if not line: continue
    r = json.loads(line)
    pd_records[str(r.get("案号") or "")] = str(r.get("文书内容") or "")
for p in sorted(x for x in os.listdir(os.path.join(BASE, "pandalla_verdicts", "extracted")) if x.endswith(".txt")):
    text = norm(read_text(os.path.join(BASE, "pandalla_verdicts", "extracted", p)))
    hit = None
    for k, v in pd_records.items():
        if text and text in norm(v):
            hit = (k, len(v)); break
        sl = text[len(text)//3:len(text)//3+200]
        if sl and sl in norm(v):
            hit = (k, len(v), "slice"); break
    w(f"{p}: {hit if hit else 'NO_MATCH'}")

# sample raw record check
w("")
w("=== sample raw record from 008 for 京0113民初25840 ===")
if "（2019）京0113民初25840号" in shards["008.jsonl.gz"]:
    body = shards["008.jsonl.gz"]["（2019）京0113民初25840号"]
    w(f"raw body len={len(body)}; prefix={body[:300]}")
else:
    w("case not found by exact 文件名 key in 008")

with open(r"D:/agent-project/jieling-shapan/scripts/verify/provenance_report.txt", "w", encoding="utf-8") as f:
    f.write("\n".join(OUT))
