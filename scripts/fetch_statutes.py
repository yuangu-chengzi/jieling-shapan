# -*- coding: utf-8 -*-
"""抓《中华人民共和国民法典》原文，建本项目的法条库。

## 为什么要抓、不能凭记忆写

项目有一条硬约束：**引用必须逐字可校验**（`ai/app/rag/cite.py` 的来历）。
法条库如果由模型/人凭印象敲，就会出现「第二百八十八条讲的是排水」这种
看着很像、实际记串了的错 —— 调解员当场念给当事人听，念错一次就再也别想让他用了。

所以这份脚本只做一件事：**从政府网站上把原文抄下来，一个字都不改。**

## 为什么要两个来源交叉比对

单一来源没法自证。两个互不相关的站点（一个省级政府门户、一个市级政府门户）
如果对同一条的正文**逐字一致**，那么抄错的概率极低；不一致的条**直接丢弃并报警**，
宁可少一条，也不留一条存疑的。

## 解析的防噪技巧

政府页面里有大量导航、侧栏、相关文件链接，里面也会出现「第X条」。
用一条简单但很有效的规则过滤：**条号必须连续递增**。
正文里的「依照本法第二百八十八条的规定」是交叉引用，不在行首，天然不会被当成条目。

跑法：
    python scripts/fetch_statutes.py            # 抓取 + 建库
    python scripts/fetch_statutes.py --reuse    # 不联网，用本地快照重建
"""

from __future__ import annotations

import argparse
import hashlib
import html as htmllib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RAW_DIR = ROOT / "corpus" / "statutes" / "raw"
OUT = ROOT / "corpus" / "statutes" / "statutes.jsonl"
REPORT = ROOT / "corpus" / "statutes" / "build_report.json"

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")

#: 来源清单。**必须至少两个互相独立的站点**才能建库 —— 见文件头。
SOURCES = [
    ("longling", "https://www.longling.gov.cn/info/15244/2578159.htm"),
    ("tltg", "https://www.tltg.gov.cn/openness/OpennessContent/show/461404.html"),
    # 最高法公报是官方权威版本，但它只登了物权编+合同编（205–656）。
    # 用它给这一段做第三重校验。
    ("gongbao", "http://gongbao.court.gov.cn/Details/dfe439fb9450f0525bd7e7b50a6242.html"),
    # 三亚这个页面只登了相邻关系这一章，正好用来给最核心的 9 条做第三重校验。
    ("sanya", "https://zgj.sanya.gov.cn/zgjsite/flfgbdc/202508/cde93f471b304cf7a09a5a4c39ecb5cb.shtml"),
    # 最高检登的侵权责任编（1164–1260）。**这一条是必需的**：
    # 实测发现 longling 在第 1254 条漏了一个「由」字
    #（「由可能加害的建筑物使用人给予补偿」写成「有可能加害的…」）。
    # 只有两个来源时这种错只能靠丢弃来回避；有第三个来源才能用**多数票**留下正确的版本。
    ("spp", "https://www.spp.gov.cn/spp/ssmfdyflvdtpgz/202008/t20200831_478419.shtml"),
]

# ── 收哪些条 ────────────────────────────────────────────────────────
#
# 只收**邻里纠纷真的会用到**的。收全 1260 条没意义：检索会给调解员端上一堆
# 婚姻家庭、继承的条款，反而稀释掉有用的那几条。
#
# 每一段都写清楚为什么收 —— 以后要加，得先说服这段注释。
RANGES: list[tuple[int, int, str]] = [
    (3, 10, "总则编·基本原则（第3条民事权益保护、第7条诚信、第9条绿色原则、"
            "第10条习惯可以补充）—— 噪声、采光这类没有具体条文的争点全靠第10条兜底"),
    (132, 132, "总则编·禁止权利滥用 —— 一方把自家卫生间改到别人卧室正上方时用得上"),
    (179, 179, "总则编·承担民事责任的方式 —— 「停止侵害 / 排除妨碍 / 恢复原状 / 赔偿损失」"
               "这些调解方案里的选项，法源就是这一条。"
               "**语料里有判决真的援引了它**，不是我们猜的"),
    (233, 239, "物权编·物权的保护 —— 排除妨害、恢复原状请求权的基础，"
               "相邻纠纷调解方案里「拆除」「恢复原状」的法源都在这"),
    (271, 287, "物权编·业主的建筑物区分所有权 —— 公共部位安装、楼顶/外墙使用、"
               "物业职责，社区邻里纠纷用得最多的一段"),
    (288, 296, "物权编·相邻关系 —— **核心中的核心**，9 条覆盖排水、通行、"
               "管线、通风采光、污染、施工安全"),
    (937, 945, "合同编·物业服务合同 —— 争议牵涉物业时，「物业该不该管」的依据"),
    (1032, 1033, "人格权编·隐私权与私人生活安宁 —— 摄像头对门、深夜噪声这类"
                 "「没碰到你家东西，但日子过不下去」的纠纷，相邻关系条款管不住，"
                 "得靠「私人生活安宁」这一条"),
    (1165, 1167, "侵权责任编·过错责任 + 停止侵害/排除妨碍 —— "
                 "调解谈不拢时的底线依据"),
    (1184, 1184, "侵权责任编·财产损失计算 —— 赔偿金额怎么算，调解里最常被追问的一句"),
    (1253, 1254, "侵权责任编·搁置物坠落 / 高空抛物 —— "
                 "老旧小区外墙、阳台物件掉落类纠纷"),
]

# ── 条 → 争点码 ─────────────────────────────────────────────────────
#
# 争点码取自 `ai/app/schema.py` 的 IssueCode：
#   daylight 采光通风噪声 / structure 结构搭建 / money 钱 /
#   apology 道歉 / process 程序 / relocation 位置 / other
#
# ⚠️ 这张表是**人写的、写死的**，不由模型生成 —— 和项目「结论由代码算，
#    模型只负责写句子」是同一条原则。改它要跟测试一起改。
ISSUE_TAGS: dict[int, list[str]] = {
    # 总则
    3: ["other"], 4: ["other"], 5: ["other"], 6: ["other"], 7: ["other"],
    8: ["other"], 9: ["other"], 10: ["other"],
    132: ["structure", "other"],
    179: ["structure", "money", "relocation"],

    # 物权的保护
    233: ["other"], 234: ["other"], 235: ["structure"],
    236: ["structure", "relocation"],   # 排除妨害、消除危险
    237: ["structure"],                 # 修理、重作、更换、恢复原状
    238: ["money"],                     # 损害赔偿
    239: ["other"],

    # 业主的建筑物区分所有权
    271: ["structure"], 272: ["structure"], 273: ["money", "process"],
    274: ["structure"], 275: ["relocation"], 276: ["relocation"],
    277: ["process"], 278: ["process"], 279: ["structure"],
    280: ["money", "process"], 281: ["money"], 282: ["money"],
    283: ["money"], 284: ["process"], 285: ["process", "money"],
    286: ["process"], 287: ["process"],

    # 相邻关系（核心）
    288: ["daylight", "structure", "relocation", "other"],   # 原则条款，兜底
    289: ["other"],        # 当地习惯
    290: ["structure"],    # 用水、排水
    291: ["structure"],    # 通行
    292: ["structure"],    # 管线
    293: ["daylight"],     # 通风、采光、日照
    294: ["daylight"],     # 噪声、光、热等污染
    295: ["structure"],    # 挖掘、施工安全
    296: ["structure", "relocation"],

    # 物业服务合同
    937: ["process"], 938: ["process"], 939: ["process"], 940: ["process"],
    941: ["process"], 942: ["process"], 943: ["process"], 944: ["process", "money"],
    945: ["process"],

    # 隐私权 / 私人生活安宁
    1032: ["daylight", "other"],   # 隐私权；噪声扰民、窥视拍摄
    1033: ["daylight", "other"],   # 侵害隐私权的具体行为

    # 侵权
    1165: ["money", "structure"], 1167: ["structure", "relocation"],
    1184: ["money"],
    1253: ["structure", "money"], 1254: ["structure", "money"],
}

# 章标题规范：有的站点写「第七章　相邻关系」，有的写「第七章 相邻关系」
_CN_DIGIT = "零一二三四五六七八九"
_CN_UNIT = {"十": 10, "百": 100, "千": 1000}

#: 页面尾部的办文信息。**最后一条法条会把它们一起吞进正文**（三亚那页实测如此），
#: 于是第 296 条凭空多出「版权所有@三亚市自然资源和规划局」。
#: 见到这些行就停笔，别往法条里塞。
_TAIL_MARKERS = (
    "相关稿件", "扫一扫", "版权所有", "ICP备", "政府网站标识码", "主办单位",
    "版权声明", "打印本页", "关闭窗口", "站点地图", "联系我们", "返回手机版",
    "上一篇", "下一篇", "责任编辑", "分享到", "移动版", "电脑版",
)

#: 条号后面可能有空白，也可能直接跟一个冒号/顿号 ——
#: 三亚那个页面写的是「第二百八十八条：不动产的…」，不吃掉这个冒号，
#: 正文就会多出一个「：」，引用校验立刻报「与原文不符」。
_ARTICLE_RE = re.compile(r"^第([一二三四五六七八九十百零千]{1,8})条[\s　：:、]*")
_HEADING_RE = re.compile(
    r"^第[一二三四五六七八九十百零千]+(?:分编|编|章|节)[\s　]+(.{0,40})$")
_BLOCK_TAG = re.compile(
    r"</?(?:p|div|br|tr|td|li|h[1-6]|section|article|table|ul|ol)\b[^>]*>", re.I)


def cn_to_int(s: str) -> int | None:
    """中文数字转整数。法条编号最多到千位，用不着通用库。"""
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


def html_to_lines(raw: str) -> list[str]:
    """把 HTML 压成一行行的纯文本，保留块边界。

    ⚠️ 只做「去标签 + 实体反转义」，**不做任何文字替换** ——
    这个脚本的产出会直接进法条库，任何一个"顺手修正"都会让引用对不上原文。
    """
    raw = re.sub(r"<!--.*?-->", "", raw, flags=re.S)
    raw = re.sub(r"<(script|style)\b.*?</\1>", "", raw, flags=re.S | re.I)
    raw = _BLOCK_TAG.sub("\n", raw)
    raw = re.sub(r"<[^>]+>", "", raw)
    raw = htmllib.unescape(raw)
    return [ln.strip() for ln in raw.split("\n")]


def parse(raw: str) -> tuple[dict[int, str], dict[int, str]]:
    """解析成一册法条：{条号: 正文}、{条号: 所在章节}。

    **条号必须连续递增**才收 —— 这是滤掉导航栏噪声的关键（见文件头）。
    """
    articles: dict[int, str] = {}
    chapters: dict[int, str] = {}
    # 编 / 分编 / 章 / 节 分开存，遇到上一级就清空下一级 —— 章节名要能拼成
    # 「第二编 物权 / 第二分编 所有权 / 第七章 相邻关系」这种能直接给人看的路径。
    book = sub = chapter = section = ""

    def heading() -> str:
        return " / ".join(x for x in (book, sub, chapter, section) if x)

    #: 从哪条开始算「连续」。**不能写死 1** —— 最高法公报那一页是从第 205 条开始的，
    #: 写死 1 会把它整页判成噪声。第一次命中时定基准，之后必须严格 +1。
    expected: int | None = None
    cur_no: int | None = None
    buf: list[str] = []

    def flush():
        nonlocal cur_no, buf
        if cur_no is not None and buf:
            text = "\n".join(buf).strip()
            if text:
                articles[cur_no] = text
                chapters[cur_no] = heading()
        cur_no, buf = None, []

    for line in html_to_lines(raw):
        if not line:
            continue
        if any(line.startswith(t) for t in _TAIL_MARKERS):
            flush()
            continue
        m = _HEADING_RE.match(line)
        if m:
            flush()
            # 有的站点为了排版把标题撑开成「第一章 基 本 规 定」，
            # 标题是给我们看的元数据，折回去才认得出；**正文一个字都不动**。
            hm = re.match(r"^(第[一二三四五六七八九十百零千]+(?:分编|编|章|节))\s*(.*)$",
                          re.sub(r"[\s　]+", " ", line).strip())
            clean = f"{hm.group(1)} {re.sub(r' ', '', hm.group(2))}" if hm else line.strip()
            if "分编" in line:
                sub, chapter, section = clean, "", ""
            elif re.match(r"^第[一二三四五六七八九十百零千]+编", line):
                book, sub, chapter, section = clean, "", "", ""
            elif "章" in line:
                chapter, section = clean, ""
            else:
                section = clean
            continue
        m = _ARTICLE_RE.match(line)
        if m:
            no = cn_to_int(m.group(1))
            if expected is None or no == expected:
                flush()
                cur_no = no
                expected = no + 1
                rest = _TITLE_HINT_RE.sub("", line[m.end():]).strip()
                if rest:
                    buf.append(rest)
                continue
            # 条号不连续 → 不是正文（导航、相关文件、别的法规），忽略
        if cur_no is not None:
            buf.append(line)
    flush()
    return articles, chapters


def norm(s: str) -> str:
    """比对用：去掉所有空白。**不改任何一个字**。"""
    return re.sub(r"[\s　 ]+", "", s)


#: 有的站点在每条前面加了「【处理相邻关系的原则】」这种**条文主旨**标签。
#: 它是编辑加的，不在法条原文里 —— 必须切掉，否则引用校验会天天报「与原文不符」。
_TITLE_HINT_RE = re.compile(r"^\s*【[^】]{0,30}】\s*")

#: 比对用的标点归一：有的站点把全角逗号换成了半角（CMS 转码造成的）。
#: ⚠️ **只用于判断「两个来源是不是同一条」**，不写进库里 ——
#: 库里存的永远是优先级最高那个来源的原始字符。
_ASCII_TO_FW = str.maketrans({",": "，", ";": "；", ":": "：",
                              "!": "！", "?": "？", "(": "（", ")": "）"})


def cmp_norm(s: str) -> str:
    """比对用（比 `norm` 再宽松一层）：去空白 + 半角标点折成全角。

    仍然**不动任何一个汉字和数字** —— 两个来源要是说的事不一样，这里一定报得出来。
    """
    return norm(s).translate(_ASCII_TO_FW)


def fetch(name: str, url: str, *, reuse: bool) -> str:
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    path = RAW_DIR / f"{name}.html"
    if reuse and path.exists():
        return path.read_text(encoding="utf-8")
    import requests
    import urllib3

    urllib3.disable_warnings()
    r = requests.get(url, headers={"User-Agent": UA}, timeout=40, verify=False)
    r.raise_for_status()
    r.encoding = r.apparent_encoding or "utf-8"
    path.write_text(r.text, encoding="utf-8")
    return r.text


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--reuse", action="store_true", help="用本地快照，不联网")
    args = ap.parse_args()

    parsed: dict[str, dict[int, str]] = {}
    chapters: dict[str, dict[int, str]] = {}
    meta: dict[str, dict] = {}

    for name, url in SOURCES:
        try:
            raw = fetch(name, url, reuse=args.reuse)
        except Exception as e:
            print(f"  ✗ {name:9s} 抓取失败：{type(e).__name__}: {e}")
            continue
        arts, chs = parse(raw)
        parsed[name] = arts
        chapters[name] = chs
        meta[name] = {
            "url": url,
            "sha256": hashlib.sha256(raw.encode("utf-8")).hexdigest(),
            "articles": len(arts),
            "range": [min(arts), max(arts)] if arts else None,
        }
        rng = meta[name]["range"]
        print(f"  ✓ {name:9s} 解析出 {len(arts):>4} 条  范围 {rng}")

    if len(parsed) < 2:
        print("\n✗ 可用的来源不足两个，无法交叉校验。中止。")
        return 2

    # ── 选出目标条，并交叉校验 ──
    wanted: list[int] = []
    for lo, hi, _why in RANGES:
        wanted.extend(range(lo, hi + 1))

    rows: list[dict] = []
    disputed: list[dict] = []
    absent: list[dict] = []
    dissent_log: list[dict] = []

    for no in wanted:
        texts = {name: arts[no] for name, arts in parsed.items() if no in arts}
        if not texts:
            absent.append({"article_no": no, "why": "所有来源都没有这一条"})
            continue
        if len(texts) < 2:
            absent.append({"article_no": no,
                           "why": f"只有 {list(texts)} 一个来源，无法交叉校验"})
            continue
        # 按「归一后的正文」分组，做多数票。
        groups: dict[str, list[str]] = {}
        for n, t in texts.items():
            groups.setdefault(cmp_norm(t), []).append(n)
        ranked = sorted(groups.values(), key=len, reverse=True)
        if len(ranked[0]) == 1 and len(ranked) > 1:
            # 一对一，谁也说服不了谁 —— **丢弃**。宁可少一条，不留存疑的一条。
            disputed.append({
                "article_no": no,
                "variants": {n: t[:200] for n, t in texts.items()},
            })
            continue
        winners = ranked[0]          # 多数派（或全体一致）
        dissent = {n: texts[n][:200] for n in texts if n not in winners}
        # 正文取**优先级最高**的来源：官方公报 > 最高检 > 三亚专章 > 地方门户。
        # 理由：公文格式（全角标点、分段断法）以官方版本为准，
        # 地方门户的 CMS 转码不值得信。
        body_src = next((n for n in ("gongbao", "spp", "sanya", "tltg", "longling")
                         if n in winners), winners[0])
        body = texts[body_src]
        if dissent:
            dissent_log.append({"article_no": no, "kept": body_src,
                                "outvoted": dissent})
        # 章节名优先用 gongbao（官方版本），没有就用最全的来源
        ch = ""
        for name in ("gongbao", "longling", "tltg", "sanya"):
            if chapters.get(name, {}).get(no):
                ch = chapters[name][no]
                break
        rows.append({
            "law": "中华人民共和国民法典",
            "article_no": no,
            "article_label": f"第{_int_to_cn(no)}条",
            "chapter": ch,
            "text": body,
            "issue_tags": ISSUE_TAGS.get(no, ["other"]),
            "text_source": body_src,
            "sources": sorted(texts),
        })

    rows.sort(key=lambda r: r["article_no"])

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", encoding="utf-8", newline="\n") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    report = {
        "sources": meta,
        "wanted": len(wanted),
        "built": len(rows),
        "disputed": disputed,
        "absent": absent,
        "outvoted": dissent_log,
    }
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2),
                      encoding="utf-8")

    print(f"\n写入 {OUT.relative_to(ROOT)}：{len(rows)}/{len(wanted)} 条")
    if disputed:
        print(f"\n⚠️ {len(disputed)} 条**来源之间不一致，已丢弃**：")
        for d in disputed:
            print(f"   第{d['article_no']}条  来源：{list(d['variants'])}")
    if absent:
        print(f"\n⚠️ {len(absent)} 条缺失/单源：")
        for a in absent:
            print(f"   第{a['article_no']}条  {a['why']}")
    return 0 if not disputed else 1


def _int_to_cn(n: int) -> str:
    """1234 → 一千二百三十四。只为生成「第X条」的标签。"""
    if n <= 0:
        return str(n)
    digits = "零一二三四五六七八九"
    units = ["", "十", "百", "千"]
    s = str(n)
    out = []
    zero = False
    for i, ch in enumerate(s):
        d = int(ch)
        pos = len(s) - i - 1
        if d == 0:
            zero = True
            continue
        if zero and out:
            out.append("零")
        zero = False
        out.append(digits[d] + units[pos])
    txt = "".join(out)
    return txt[1:] if txt.startswith("一十") else txt


if __name__ == "__main__":
    sys.exit(main())
