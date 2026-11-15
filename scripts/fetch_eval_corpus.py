# -*- coding: utf-8 -*-
"""抓取评测语料：从上海法院网批量下载相邻关系纠纷判决书，提取五段，输出 jsonl。

照抄 scripts/probe/sh_court_fetch.py 的请求格式（已逆向好的），不重新逆向。
请求格式见 docs/Phase0-发现记录.md D4 节。

跑法：
    python scripts/fetch_eval_corpus.py

输出：
    corpus/eval/judgments_bulk.jsonl  — 五段齐全的判决（不进库）
    corpus/eval/manifest.jsonl        — 案号/URL/sha256/抓取日期（进库）
    corpus/eval/raw/                  — 原始 HTML（不进库）

跑完会打印：
    总计 N 份，去重丢弃 D 份，五段齐全 M 份，可解析条号 K 份
    → K 是这次任务成不成的唯一标准（不是 N）

幂等：已有 manifest 里的案号会跳过，连续跑两次不会重复下载。
"""
import hashlib
import http.cookiejar
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from html import unescape
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8")

ROOT = Path(__file__).resolve().parents[1]
EVAL_DIR = ROOT / "corpus" / "eval"
RAW_DIR = EVAL_DIR / "raw"
BULK_PATH = EVAL_DIR / "judgments_bulk.jsonl"
MANIFEST_PATH = EVAL_DIR / "manifest.jsonl"

# ── 上海法院网请求参数（照抄 sh_court_fetch.py，不重新逆向）──
BASE = "https://www.hshfy.sh.cn/shfy/gweb2017"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")
REFERER = BASE + "/flws_list_new.jsp?ajlb=aYWpsYj3D8crCz"
DELAY = 4.0
#: ⚠️ 停止条件挂在**可评测份数**上，不是「五段齐全」。
#: 一份判决如果判项里没援引任何法条，对评测的贡献是 0 ——
#: 抓够 100 份五段齐全、其中只有 40 份能解析出条号，等于白抓 60 份。
TARGET_CITE = 100     # 目标：可解析出条号的份数
MAX_FIVE = 250        # 五段齐全的硬上限，防止无限翻页
MAX_PAGES = 60        # 最多翻这么多页


def dq(s):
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


def search(opener, page=1):
    payload = "&".join([
        "fydm=", "ah=",
        "ay=" + dq("相邻关系纠纷"),
        "ajlb=" + dq("民事"),
        "wslb=" + dq("判决书"),
        "title=", "jarqks=", "jarqjs=", "qwjs=", "wssj=",
        "yg=", "bg=", "spzz=", "flyj=",
        "pagesnum=" + str(page),
        "zbah=",
    ])
    _, raw = request(opener, BASE + "/flws_list_content_c.jsp", data=payload)
    return decode(raw)


def parse_rows(html_text):
    rows = []
    pattern = re.compile(
        r'<tr[^>]*onclick="showone\(\'([^\']+)\'\)"[^>]*>(.*?)</tr>', re.S)
    for m in pattern.finditer(html_text):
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
    total = re.search(r"共有[^<]{0,8}<strong>(\d+)</strong>\s*条", html_text)
    return rows, (int(total.group(1)) if total else None)


def extract_text(html_text):
    i = html_text.find('id="wsTable"')
    if i < 0:
        return ""
    start = html_text.find(">", i) + 1
    j = html_text.find("</table>", start)
    chunk = html_text[start: j + 8 if j > 0 else len(html_text)]
    chunk = re.sub(r"(?i)<br\s*/?>", "\n", chunk)
    chunk = re.sub(r"(?i)</p\s*>", "\n", chunk)
    chunk = re.sub(r"(?i)</tr\s*>", "\n", chunk)
    chunk = re.sub(r"(?i)</div\s*>", "\n", chunk)
    chunk = re.sub(r"<[^>]+>", "", chunk)
    text = unescape(chunk).replace("\xa0", " ")
    text = re.sub(r"[ \t\r]+", "", text)
    text = re.sub(r"\n\s*\n+", "\n", text)
    return text.strip()


# ── 五段提取 ──
# 殀测标记照抄 sh_court_fetch.py 的 SECTIONS，不自己发明。
SECTION_PATTERNS = {
    "claim": [r"诉称", r"向本院提出诉讼请求", r"向本院提起诉讼请求",
              r"提出诉讼请求", r"起诉称", r"上诉请求"],
    "defense": [r"辩称", r"答辩称", r"答辩状称"],
    "found": [r"经审理查明", r"本院经审理认定事实",
              r"认定事实如下", r"一审法院认定事实", r"审理认定"],
    "reasoning": [r"本院认为", r"一审法院认为", r"本院经审查认为"],
    "judgment": [r"判决如下", r"裁定如下"],
}
SECTION_ORDER = ["claim", "defense", "found", "reasoning", "judgment"]


def extract_sections(text):
    """按段落标记切分全文，返回 {claim, defense, found, reasoning, judgment}。

    判决书结构固定：诉称 → 辩称 → 经审理查明 → 本院认为 → 判决如下。
    找每个段落第一个出现的标记位置，按位置切分。
    """
    positions = {}
    for name, pats in SECTION_PATTERNS.items():
        best = -1
        for p in pats:
            m = re.search(p, text)
            if m and (best < 0 or m.start() < best):
                best = m.start()
        if best < 0:
            return None
        positions[name] = best

    # 按出现顺序切分
    ordered = sorted(positions.items(), key=lambda x: x[1])
    names_in_order = [n for n, _ in ordered]
    if names_in_order != SECTION_ORDER:
        return None

    out = {}
    for idx, (name, pos) in enumerate(ordered):
        next_pos = ordered[idx + 1][1] if idx + 1 < len(ordered) else len(text)
        out[name] = text[pos:next_pos].strip()
    return out


# ── 条号检测（和 eval_statutes.py 同一套）──
# 判决书里两种写法都有：「第二百八十八条」和「第288条」。
# eval_statutes.py 已经两种都认，这里不跟上就会漏算。
_CITE = re.compile(r"第([0-9]{1,4}|[一二三四五六七八九十百零千]{1,8})条")
_CN_DIGIT = "零一二三四五六七八九"
_CN_UNIT = {"十": 10, "百": 100, "千": 1000}


def cn_to_int(s):
    if s.isdigit():
        return int(s)
    total = cur = 0
    seen = False
    for ch in s:
        if ch in _CN_DIGIT:
            cur = _CN_DIGIT.index(ch)
            seen = True
        elif ch in _CN_UNIT:
            total += (cur or 1) * _CN_UNIT[ch]
            cur = 0
            seen = True
        else:
            return None
    return total + cur if seen else None


def cited_articles(sections):
    text = sections.get("reasoning", "") + sections.get("judgment", "")
    return {cn_to_int(m.group(1)) for m in _CITE.finditer(text) if cn_to_int(m.group(1))}


def court_of(html_text: str) -> str:
    """从文书正文里找受理法院。

    ⚠️ 页面里「人民法院」出现好几次，位置有讲究：
      · 开头和结尾各有一次「上海市高级人民法院」—— 那是站名和页脚，**不是法院**
      · 中间才是真正作出判决的法院
      · 一审判决书里还有一句「上诉于上海市第二中级人民法院」
    所以规则是：**先排除高级/最高人民法院，再取第一个**。
    """
    raw = re.findall(r"[一-龥]{2,12}人民法院", html_text)
    cleaned = []
    for h in raw:
        h = re.sub(r"^(?:上诉于|向|由|经)", "", h)
        if "高级人民法院" in h or "最高人民法院" in h:
            continue
        cleaned.append(h)
    return cleaned[0] if cleaned else ""


def safe_name(s):
    return re.sub(r'[\\/:*?"<>|\r\n]', "_", s)[:150]


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


def load_existing_manifest():
    """幂等：读已有清单，返回已抓案号集合。"""
    done = set()
    if MANIFEST_PATH.exists():
        for line in MANIFEST_PATH.open(encoding="utf-8"):
            if line.strip():
                done.add(json.loads(line)["case_no"])
    return done


def main():
    EVAL_DIR.mkdir(parents=True, exist_ok=True)
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    opener = build_opener()

    done = load_existing_manifest()
    print(f"[幂等] 已有清单 {len(done)} 份，将跳过这些案号")

    # 翻页收集列表
    all_rows, total_reported = [], None
    for page in range(1, MAX_PAGES + 1):
        html_text = search(opener, page=page)
        rs, t = parse_rows(html_text)
        total_reported = total_reported or t
        all_rows.extend(rs)
        n_first = len([r for r in all_rows if "民初" in r["case_no"]])
        print(f"[search] page={page} total={total_reported} "
              f"rows={len(rs)} cum={len(all_rows)} first_instance={n_first}")
        if len(all_rows) - len(done) >= MAX_FIVE + 20:
            break
        if not rs:
            break
        time.sleep(DELAY)

    # 按案号去重
    seen = set(done)
    deduped = []
    dup_count = 0
    for r in all_rows:
        if r["case_no"] in seen:
            dup_count += 1
            continue
        seen.add(r["case_no"])
        deduped.append(r)
    print(f"[去重] 列表 {len(all_rows)} 条，去重丢弃 {dup_count} 条，"
          f"新增候选 {len(deduped)} 条")

    # 逐份下载 + 解析
    five_ok = 0
    has_cite = 0
    skipped_short = 0
    skipped_sections = 0
    fetched = 0

    manifest_fp = MANIFEST_PATH.open("a", encoding="utf-8")
    bulk_fp = BULK_PATH.open("a", encoding="utf-8")

    try:
        for row in deduped:
            if has_cite >= TARGET_CITE or five_ok >= MAX_FIVE:
                break
            case_no = row["case_no"]
            stem = safe_name(case_no + "_" + row["title"])
            html_path = RAW_DIR / (stem + ".html")

            if html_path.exists() and html_path.stat().st_size > 0:
                raw = html_path.read_bytes()
            else:
                if fetched:
                    time.sleep(DELAY)
                url = BASE + "/flws_view.jsp?pa=" + urllib.parse.quote(row["pa"], safe="")
                print(f"[fetch {fetched + 1}] {case_no}")
                try:
                    final_url, raw = request(opener, url)
                except Exception as exc:
                    print(f"  ERROR {exc}")
                    continue
                html_path.write_bytes(raw)
                fetched += 1

            html_text = decode(raw)
            text = extract_text(html_text)
            if len(text) < 500:
                skipped_short += 1
                continue

            sections = extract_sections(text)
            if not sections:
                skipped_sections += 1
                continue

            five_ok += 1
            articles = cited_articles(sections)
            if articles:
                has_cite += 1

            record = {
                "case_no": case_no,
                # ⚠️ 列表页那一列是「审判庭」，不是法院 —— 填进去会显示成
                # 「民事审判庭（环境资源审判庭…）」。法院名要从文书正文里抠。
                "court": court_of(html_text) or row.get("department", ""),
                "file": row.get("title", ""),
                "claim": sections["claim"],
                "defense": sections["defense"],
                "found": sections["found"],
                "reasoning": sections["reasoning"],
                "judgment": sections["judgment"],
            }
            bulk_fp.write(json.dumps(record, ensure_ascii=False) + "\n")
            bulk_fp.flush()

            manifest_fp.write(json.dumps({
                "case_no": case_no,
                "url": BASE + "/flws_view.jsp?pa=" + urllib.parse.quote(row["pa"], safe=""),
                "sha256": sha256_of(html_path),
                "fetched_at": time.strftime("%Y-%m-%d"),
                "cause": row.get("cause", ""),
                "has_cite": bool(articles),
                "n_cite": len(articles),
            }, ensure_ascii=False) + "\n")
            manifest_fp.flush()

            mark = "✅" if articles else "⚠️"
            print(f"  {mark} 五段齐全 {len(text)}字 条号{sorted(articles)[:5]}")
    finally:
        manifest_fp.close()
        bulk_fp.close()

    # ── 统计（第 8 条：成败的唯一标准）──
    print("\n" + "=" * 60)
    print(f"总计下载 {fetched} 份（跳过已有 {len(done)} 份）")
    print(f"去重丢弃 {dup_count} 份")
    print(f"正文太短丢弃 {skipped_short} 份")
    print(f"五段不全丢弃 {skipped_sections} 份")
    print(f"五段齐全 {five_ok} 份")
    print(f"可解析出条号 {has_cite} 份  ← 这才是能用来评测的数")
    print("=" * 60)
    if has_cite < 50:
        print(f"⚠️ 可评测样本只有 {has_cite} 份，不够，需要继续抓")
    else:
        print(f"✅ 可评测样本 {has_cite} 份，达标")


if __name__ == "__main__":
    main()
