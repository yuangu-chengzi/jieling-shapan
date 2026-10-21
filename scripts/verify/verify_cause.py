# -*- coding: utf-8 -*-
import os, re, gzip, json, zlib

BASE = r"D:/agent-project/jieling-shapan/corpus/raw/probe/datasets"
OUT = []
def w(s=""): OUT.append(str(s))

def read_text(p):
    b = open(p, "rb").read()
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return b.decode(enc)
        except UnicodeDecodeError:
            pass
    return b.decode("utf-8", "replace")

SIG = re.compile(r"审\s*判\s*(?:长|员)|人\s*民\s*陪\s*审\s*员")
CLERK = re.compile(r"书\s*记\s*员|法\s*官\s*助\s*理")

def ctx(text, needle, width=60, maxn=3):
    out = []
    start = 0
    while len(out) < maxn:
        i = text.find(needle, start)
        if i < 0:
            break
        out.append(text[max(0, i-width):i+len(needle)+width].replace("\n", " "))
        start = i + len(needle)
    return out

def scan(path, label):
    text = read_text(path)
    w(f"### {label} ({len(text)} chars)")
    w(f"  starts_with_court_judgment={'民事判决书' in text[:120] or '民 事 判 决 书' in text[:120]}")
    w(f"  exact_相邻关系纠纷_count={text.count('相邻关系纠纷')}")
    for c in ctx(text, "相邻关系纠纷"):
        w(f"    相邻关系纠纷 ctx: {c}")
    for term in ("相邻通行", "相邻排水", "相邻采光", "排除妨害", "建筑物区分所有权", "宅基地"):
        n = text.count(term)
        if n:
            w(f"    term {term} x{n}: {ctx(text, term, 45, 1)}")
    w(f"  signature_regex={bool(SIG.search(text))} clerk_or_assistant_regex={bool(CLERK.search(text))}")
    w(f"  last_400={text[-400:].replace(chr(10),' ')}")

d10 = os.path.join(BASE, "neighbor_cases_10")
for p in sorted(x for x in os.listdir(d10) if x.endswith(".txt")):
    scan(os.path.join(d10, p), p)

w("")
w("=== signature status of all 16 extracted ===")
for sub in ("mnbvc_judgment/extracted", "pandalla_verdicts/extracted"):
    d = os.path.join(BASE, sub)
    for p in sorted(x for x in os.listdir(d) if x.endswith(".txt")):
        t = read_text(os.path.join(d, p))
        w(f"{p}: sig={bool(SIG.search(t))} clerk={bool(CLERK.search(t))} tail_120={t[-120:].replace(chr(10),' ')}")

# unique cases whose body has exact cause phrase AND judgment, per shard
def uniq_cause(path, partial=False):
    if partial:
        raw = open(path, "rb").read()
        data = zlib.decompressobj(31).decompress(raw)
        lines = data.split(b"\n")[:-1]
    else:
        lines = gzip.open(path, "rb").read().split(b"\n")
    res = set()
    for ln in lines:
        ln = ln.strip()
        if not ln: continue
        d = json.loads(ln.decode("utf-8"))
        body = "\n".join(str(p.get("内容","")) for p in d.get("段落",[]) if isinstance(p,dict))
        if "判决如下" in body and "相邻关系纠纷" in body:
            res.add(str(d.get("文件名")))
    return res

a = uniq_cause(os.path.join(BASE, "mnbvc_judgment", "008.jsonl.gz"))
b = uniq_cause(os.path.join(BASE, "mnbvc_judgment", "009_head.jsonl.gz"), True)
c = uniq_cause(os.path.join(BASE, "mnbvc_judgment", "010_head.jsonl.gz"), True)
w("")
w("=== exact 相邻关系纠纷 + 判决如下 unique cases ===")
for name, s in (("008", a), ("009_head", b), ("010_head", c)):
    w(f"{name}: n={len(s)}")
    for x in sorted(s): w(f"   {x}")
u = a | b | c
w(f"union: n={len(u)}")
for x in sorted(u): w(f"   {x}")

with open(r"D:/agent-project/jieling-shapan/scripts/verify/cause_report.txt", "w", encoding="utf-8") as f:
    f.write("\n".join(OUT))
