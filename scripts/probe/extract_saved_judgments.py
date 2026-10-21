"""Turn the probed HTML pages into clean .txt + metadata for the corpus.

Inputs are files this session downloaded itself (no third-party code).
Outputs go to D:/agent-project/jieling-shapan/corpus/raw/probe/wenshu/.
"""
import html
import json
import os
import re
import shutil
import sys
import datetime

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PROBE = r"D:\agent-project\jieling-shapan\scripts\probe"
OUT = r"D:\agent-project\jieling-shapan\corpus\raw\probe\wenshu"
os.makedirs(OUT, exist_ok=True)


def strip_tags(fragment: str) -> str:
    fragment = re.sub(r"<br\s*/?>", "\n", fragment, flags=re.I)
    fragment = re.sub(r"</p\s*>", "\n", fragment, flags=re.I)
    fragment = re.sub(r"</div\s*>", "\n", fragment, flags=re.I)
    fragment = re.sub(r"<script[\s\S]*?</script>", "", fragment, flags=re.I)
    fragment = re.sub(r"<style[\s\S]*?</style>", "", fragment, flags=re.I)
    fragment = re.sub(r"<[^>]+>", "", fragment)
    fragment = html.unescape(fragment).replace("\xa0", " ")
    fragment = fragment.replace("\u3000", " ")
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in fragment.splitlines()]
    lines = [ln for ln in lines if ln]
    return "\n".join(lines)


def extract_zyyj(path):
    s = open(path, encoding="utf-8").read()
    start_marker = '<span id="lbl_content">'
    start = s.index(start_marker) + len(start_marker)
    end = s.index("</span>\n </div>", start)
    body_html = s[start:end]
    body = strip_tags(body_html)
    title_m = re.search(r'<span id="lbl_title">(.*?)</span>', s, re.S)
    time_m = re.search(r'<span id="lbl_time">(.*?)</span>', s, re.S)
    title = strip_tags(title_m.group(1)) if title_m else ""
    return title, (time_m.group(1).strip() if time_m else ""), body


def extract_hshfy(path):
    s = open(path, "rb").read().decode("gb18030", "replace")
    m = re.search(r'<P class="nrtxt">([\s\S]*?)</P>', s, re.I)
    body = strip_tags(m.group(1)) if m else ""
    # court + case number + title from the table headers
    court = ""
    case_no = ""
    cm = re.search(r'<div align="center" class="style2">([\s\S]*?)</div>', s)
    if cm:
        court = strip_tags(cm.group(1))
    nm = re.search(r"案号：([^<\r\n]+)", s)
    if nm:
        case_no = nm.group(1).strip()
    return court, case_no, body


def markers(text):
    return {k: text.count(k) for k in
            ["诉称", "辩称", "经审理查明", "本院认为", "判决如下",
             "上诉请求", "诉讼请求", "认定事实"]}


def save(name, raw_src, body, meta):
    txt_path = os.path.join(OUT, name + ".txt")
    html_path = os.path.join(OUT, name + ".html")
    meta_path = os.path.join(OUT, name + ".meta.json")
    shutil.copyfile(raw_src, html_path)
    with open(txt_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(body + "\n")
    meta["files"] = [html_path, txt_path, meta_path]
    meta["markers"] = markers(body)
    meta["chars"] = len(body)
    meta["extracted_at"] = datetime.datetime.now().isoformat(timespec="seconds")
    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    print(f"saved {txt_path} ({len(body)} chars) markers={meta['markers']}")
    return [html_path, txt_path, meta_path]


saved = []

# 1) Ziyang Yanjiang District Court: literal 诉称/辩称/经审理查明/本院认为/判决如下
title, entered, body = extract_zyyj(os.path.join(PROBE, "zyyj_doc.html"))
saved += save(
    "zyyj_2014_雁江民初2170号_王文林与陈艳都玉英相邻关系纠纷一审民事判决书",
    os.path.join(PROBE, "zyyj_doc.html"), body,
    {
        "source": "资阳市雁江区人民法院官网（裁判文书公开）",
        "domain": "www.zyyjcourt.gov.cn",
        "url": "http://www.zyyjcourt.gov.cn/details.aspx?id=804",
        "page_title": title,
        "entered_at": entered,
        "case_no": "（2014）雁江民初2170号",
        "court": "四川省资阳市雁江区人民法院",
        "cause": "相邻关系纠纷",
        "procedure": "一审",
        "access": "anonymous GET, no login/cookie required",
    },
)

# 2) Shanghai No.2 Intermediate Court, second instance
court, case_no, body = extract_hshfy(os.path.join(PROBE, "hshfy_doc1.html"))
saved += save(
    "hshfy_2025_沪02民终10404号_王某与苏某戴某相邻关系纠纷二审民事判决书",
    os.path.join(PROBE, "hshfy_doc1.html"), body,
    {
        "source": "上海法院网（裁判文书公开）",
        "domain": "www.hshfy.sh.cn",
        "url": ("https://www.hshfy.sh.cn/shfy/gweb2017/flws_view.jsp?pa="
                "adGFoPaOoMjAyNaOpu6YwMsPx1tUxMDQwNLrFJndzeGg9MQPdcssPdcssz"),
        "court": court,
        "case_no": case_no,
        "cause": "相邻关系纠纷",
        "procedure": "二审",
        "access": "anonymous GET, no login/cookie required",
    },
)

# 3) Shanghai Jinshan District Court, first instance (modern wording variant)
court, case_no, body = extract_hshfy(os.path.join(PROBE, "hshfy_doc2.html"))
saved += save(
    "hshfy_2025_沪0116民初12005号_俞某与廖某相邻关系纠纷一审民事判决书",
    os.path.join(PROBE, "hshfy_doc2.html"), body,
    {
        "source": "上海法院网（裁判文书公开）",
        "domain": "www.hshfy.sh.cn",
        "url": ("https://www.hshfy.sh.cn/shfy/gweb2017/flws_view.jsp?pa="
                "adGFoPaOoMjAyNaOpu6YwMTE2w/Gz9TEyMDA1usUmd3N4aD0yz"),
        "court": court,
        "case_no": case_no,
        "cause": "相邻关系纠纷",
        "procedure": "一审",
        "access": "anonymous GET, no login/cookie required",
    },
)

print("\nALL FILES:")
for p in saved:
    print(p)
