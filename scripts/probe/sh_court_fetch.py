# -*- coding: utf-8 -*-
"""Probe Shanghai High Court public judgment database (hshfy.sh.cn).

Search endpoint and params reverse-engineered from the public page's own
JavaScript (flws_list_new.jsp). The site double-URL-encodes filter values.

Only public pages, serial requests, 1.5 s apart, at most 3 documents.
"""
import http.cookiejar
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from html import unescape

sys.stdout.reconfigure(encoding="utf-8")

BASE = "https://www.hshfy.sh.cn/shfy/gweb2017"
OUT_DIR = r"D:\agent-project\jieling-shapan\corpus\raw\probe\court-sites\shanghai-court"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")
REFERER = BASE + "/flws_list_new.jsp?ajlb=aYWpsYj3D8crCz"
DELAY = 4.0          # 该站连续请求过快会 404（1s 内第 4 次），保守 4 秒
MAX_DOCS = 12        # Phase 0 需要 10 份，留 2 份缓冲
MAX_PAGES = 12


def dq(s):
    """encodeURI(encodeURI(x)) as done by the page's JS."""
    return urllib.parse.quote(urllib.parse.quote(s, safe=""), safe="")


def build_opener():
    jar = http.cookiejar.CookieJar()
    return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))


def request(opener, url, data=None, referer=REFERER, timeout=40):
    headers = {
        "User-Agent": UA,
        "Referer": referer,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    }
    if data is not None:
        headers["X-Requested-With"] = "XMLHttpRequest"
        headers["Content-Type"] = "application/x-www-form-urlencoded"
        data = data.encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=headers)
    with opener.open(req, timeout=timeout) as resp:
        return resp.geturl(), resp.read()


def decode(raw):
    for enc in ("utf-8", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "ignore")


def search(opener, ay="相邻关系纠纷", wslb="判决书", page=1):
    payload = "&".join([
        "fydm=",
        "ah=",
        "ay=" + dq(ay),
        "ajlb=" + dq("民事"),
        "wslb=" + dq(wslb),
        "title=",
        "jarqks=",
        "jarqjs=",
        "qwjs=",
        "wssj=",
        "yg=",
        "bg=",
        "spzz=",
        "flyj=",
        "pagesnum=" + str(page),
        "zbah=",
    ])
    _, raw = request(opener, BASE + "/flws_list_content_c.jsp", data=payload)
    return decode(raw)


def parse_rows(html):
    rows = []
    pattern = re.compile(
        r'<tr[^>]*onclick="showone\(\'([^\']+)\'\)"[^>]*>(.*?)</tr>', re.S)
    for m in pattern.finditer(html):
        pa, body = m.group(1), m.group(2)
        cells = [unescape(re.sub(r"<[^>]+>", "", c)).replace("\xa0", " ").strip()
                 for c in re.findall(r"<td[^>]*>(.*?)</td>", body, re.S)]
        if len(cells) >= 7:
            rows.append({
                "pa": pa,
                "case_no": cells[0],
                "title": cells[1],
                "doc_type": cells[2],
                "cause": cells[3],
                "department": cells[4],
                "level": cells[5],
                "closed": cells[6],
            })
    total = re.search(r"共有[^<]{0,8}<strong>(\d+)</strong>\s*条", html)
    return rows, (int(total.group(1)) if total else None)


def extract_text(html):
    i = html.find('id="wsTable"')
    if i < 0:
        return ""
    start = html.find(">", i) + 1
    j = html.find("</table>", start)
    chunk = html[start: j + 8 if j > 0 else len(html)]
    chunk = re.sub(r"(?i)<br\s*/?>", "\n", chunk)
    chunk = re.sub(r"(?i)</p\s*>", "\n", chunk)
    chunk = re.sub(r"(?i)</tr\s*>", "\n", chunk)
    chunk = re.sub(r"(?i)</div\s*>", "\n", chunk)
    chunk = re.sub(r"<[^>]+>", "", chunk)
    text = unescape(chunk)
    text = text.replace("\xa0", " ")
    text = re.sub(r"[ \t\r]+", "", text)
    text = re.sub(r"\n\s*\n+", "\n", text)
    return text.strip()


# ⚠️ 上海这批文书的段落标记和传统写法不一样，实测 12/12 都没有"诉称"三个字。
# 真实写法是「刘某向本院提出诉讼请求：」——主语是人名，不是"原告"。
# 所以这里**不能给主语加限定**，否则整批漏掉。
SECTIONS = [
    ("诉称", [r"诉称", r"向本院提出诉讼请求", r"向本院提起诉讼请求",
              r"提出诉讼请求", r"起诉称", r"上诉请求"]),
    ("辩称", [r"辩称", r"答辩称", r"答辩状称"]),
    ("经审理查明", [r"经审理查明", r"本院经审理认定事实",
                 r"认定事实如下", r"一审法院认定事实", r"审理认定"]),
    ("本院认为", [r"本院认为", r"一审法院认为", r"本院经审查认为"]),
    ("判决如下", [r"判决如下", r"裁定如下"]),
]


def check_sections(text):
    found, detail = [], {}
    for name, pats in SECTIONS:
        hit = False
        for p in pats:
            if re.search(p, text):
                hit = True
                break
        if hit:
            found.append(name)
        detail[name] = hit
    return found, detail


def safe_name(s):
    s = re.sub(r'[\\/:*?"<>|\r\n]', "_", s)
    return s[:150]


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    opener = build_opener()
    print("[search] cause=相邻关系纠纷 doc_type=判决书")

    # 翻页收集列表。第 1 页只有 3 条一审，必须翻页才能凑够 10 份。
    rows, total = [], None
    for page in range(1, MAX_PAGES + 1):
        html = search(opener, page=page)
        rs, t = parse_rows(html)
        total = total or t
        search_path = os.path.join(OUT_DIR, f"search_相邻关系纠纷_判决书_p{page}.html")
        with open(search_path, "wb") as f:
            f.write(html.encode("gb18030", "ignore"))
        rows.extend(rs)
        n_first = len([r for r in rows if "民初" in r["case_no"]])
        print(f"[search] page={page} total={total} rows={len(rs)} "
              f"cum={len(rows)} first_instance={n_first}")
        if n_first >= MAX_DOCS + 4:
            break
        if not rs:
            break
        time.sleep(DELAY)

    # 去重（翻页边界可能重复）
    seen, uniq = set(), []
    for r in rows:
        if r["case_no"] in seen:
            continue
        seen.add(r["case_no"])
        uniq.append(r)
    rows = uniq

    picked = [r for r in rows if "民初" in r["case_no"] or "一审" in r["title"]]
    print(f"[pick] unique={len(rows)} first_instance={len(picked)}")
    manifest = {"source": "上海市高级人民法院网 裁判文书", "search_url": REFERER,
                "total_reported": total, "docs": []}

    saved = 0
    for row in picked:
        if saved >= MAX_DOCS:
            break
        stem = safe_name(row["case_no"] + "_" + row["title"])
        html_path = os.path.join(OUT_DIR, stem + ".html")
        txt_path = os.path.join(OUT_DIR, stem + ".txt")
        if os.path.exists(html_path) and os.path.getsize(html_path) > 0:
            text = extract_text(decode(open(html_path, "rb").read()))
            with open(txt_path, "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
            sections, detail = check_sections(text)
            print(f"[cached] {row['case_no']} sections={sections}")
            manifest["docs"].append({
                **row, "html": html_path, "txt": txt_path,
                "text_chars": len(text), "sections": sections,
                "section_detail": detail, "text_head": text[:120],
            })
            saved += 1
            continue
        if saved:
            time.sleep(DELAY)
        url = BASE + "/flws_view.jsp?pa=" + urllib.parse.quote(row["pa"], safe="")
        print(f"[fetch {saved + 1}] {row['case_no']} {row['title']}")
        try:
            final_url, raw = request(opener, url)
        except Exception as exc:  # noqa: BLE001
            print(f"  ERROR {exc}")
            manifest.setdefault("skipped", []).append(
                {"case_no": row["case_no"], "pa": row["pa"], "error": str(exc)})
            continue
        html_doc = decode(raw)
        text = extract_text(html_doc)
        if len(text) < 500:
            print(f"  SKIP too short ({len(text)} chars)")
            manifest.setdefault("skipped", []).append(
                {"case_no": row["case_no"], "pa": row["pa"], "error": "too short"})
            continue
        sections, detail = check_sections(text)
        with open(html_path, "wb") as f:
            f.write(raw)
        with open(txt_path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        print(f"  saved {html_path} ({len(raw)} bytes)")
        print(f"  saved {txt_path} ({len(text)} chars)")
        print(f"  sections={sections}")
        manifest["docs"].append({
            **row, "final_url": final_url, "html": html_path, "txt": txt_path,
            "text_chars": len(text), "sections": sections, "section_detail": detail,
            "text_head": text[:120],
        })
        saved += 1

    manifest_path = os.path.join(OUT_DIR, "manifest.json")
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    print("[manifest]", manifest_path)


if __name__ == "__main__":
    main()
