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
#: 收哪些条。**2026-11-09 改成全收 1260 条。**
#:
#: 原来是只收 60 条精挑的（相邻关系、物业、侵权……），理由是「收全了会稀释」。
#: 改主意的原因：调解员指着《消防法》那类问题说我们「忽略法律强制性约束」，
#: 而只收 60 条永远补不上这个洞 —— 谁也不知道下一个案子会撞到哪一章。
#:
#: ⚠️ 全收之后**干扰项变多**，检索质量不一定更好。改完必须重跑
#: `scripts/eval_statutes.py` 看数字，不能假设「数据多 = 效果好」。
RANGES: list[tuple[int, int, str]] = [
    (1, 1260, "民法典全文"),
]

#: **检索用的精选集**。BM25 只在这 60 条上跑。
#:
#: 为什么不全库检索：2026-11-09 实测，全库 recall@5 = 0.000，
#: 精选集 0.115 —— 数据变多，检索反而变差，见写文件那段注释。
CURATED: set[int] = (
    set(range(3, 11)) | {132, 179} | set(range(233, 240)) | set(range(271, 297))
    | set(range(937, 946)) | {1032, 1033} | {1165, 1166, 1167, 1184, 1253, 1254}
)

#: 以前精挑的那 60 条 —— 留着当「哪些章最常用」的备忘，不再用来限范围。
#: 相邻关系(288-296) 仍然是最核心的 9 条，任何改动都别把它们弄丢。
CURATED_NOTE = """
    总则·基本原则(3-10) / 禁止权利滥用(132) / 承担民事责任的方式(179)
    物权·物权的保护(233-239) / 业主的建筑物区分所有权(271-287) / 相邻关系(288-296)
    合同·物业服务合同(937-945)
    人格权·隐私权和个人信息保护(1032-1033)
    侵权·过错责任与排除妨碍(1165-1167) / 财产损失计算(1184) / 高空抛物(1253-1254)
"""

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
    # 页码尾巴：实测 tltg 的最后一条后面挂着这串，把第 1260 条污染了
    "用微信", "分享至", "扫描二维码", "长按识别",
    # 第 1260 条后面挂着的两坨：主席令，和最高检的「相关新闻」导航
    "中华人民共和国主席令", "相关新闻", "相关链接",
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
        # 页脚可能带括号前缀（「[责任编辑：…]」），先把括号和空白剥掉再比
        if any(line.lstrip(" [【（(").startswith(t) for t in _TAIL_MARKERS):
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
                rest = strip_hints(line[m.end():])
                if rest:
                    buf.append(rest)
                continue
            # 条号不连续 → 不是正文（导航、相关文件、别的法规），忽略
        if cur_no is not None:
            # 标签也可能**单独成段**（条号那一行只有「第X条」，下一行才是【…】）。
            # 所以正文第一行也要切一次，否则那句编辑注记会被当成法条原文。
            if not buf:
                line = strip_hints(line)
                if not line:
                    continue
            buf.append(line)
    flush()
    return articles, chapters


#: 按**章名**推争点标签。
#:
#: 全收 1260 条之后，手写的 ISSUE_TAGS 只覆盖 60 条；
#: 而检索时是按标签筛的 —— 不补这张表，剩下 1200 条永远筛不进来。
#:
#: 用章名而不是逐条手写：章名是官方目录，稳定、可核查，而且**不会随条文内容变**。
#: 只给明显相关的章打标，拿不准的一律 `other` —— 宁可漏，不要乱标。
CHAPTER_TAGS: dict[str, tuple[str, ...]] = {
    "相邻关系": ("daylight", "structure", "relocation"),
    "业主的建筑物区分所有权": ("structure", "process"),
    "物权的保护": ("structure", "money"),
    "物业服务合同": ("process", "money"),
    "损害赔偿": ("money",),
    "建筑物和物件损害责任": ("structure", "money"),
    "环境污染和生态破坏责任": ("daylight",),
    "隐私权和个人信息保护": ("daylight",),
    "饲养动物损害责任": ("daylight", "money"),
    "租赁合同": ("money", "process"),
    "民事责任": ("money", "structure"),
}


def tags_for(no: int, chapter: str) -> list[str]:
    """一条法条的争点标签：手写的优先，没手写的按章推。"""
    if no in ISSUE_TAGS:
        return ISSUE_TAGS[no]
    tail = (chapter or "").split(" / ")[-1]
    for key, tags in CHAPTER_TAGS.items():
        if key in tail:
            return list(tags)
    return ["other"]


def norm(s: str) -> str:
    """比对用：去掉所有空白。**不改任何一个字**。"""
    return re.sub(r"[\s　 ]+", "", s)


#: 有的站点在每条前面加了「【处理相邻关系的原则】」这种**条文主旨**标签。
#: 它是编辑加的，不在法条原文里 —— 必须切掉，否则引用校验会天天报「与原文不符」。
#: 两种括号都要认：有的站点用【处理相邻关系的原则】，
#: 另一个用 `[ 条文主旨为编者所加，仅供参考]` —— 后者是编辑自己的免责声明，
#: 更不该混进法条正文。
_TITLE_HINT_RE = re.compile(r"^\s*(?:【[^】]{0,60}】|\[[^\]]{0,40}\])\s*")


def strip_hints(s: str) -> str:
    """把开头的编辑注记**全部**切掉（可能连着好几个）。

    实测：longling 的第 1 条开头是「第一条 【立法目的】[ 条文主旨为编者所加，仅供参考]为了…」，
    两个标签挨着。只切一次，剩下那个 `[条文主旨…]` 就混进正文了 ——
    而它是编辑的免责声明，不是法条。
    """
    prev = None
    while prev != s:
        prev = s
        s = _TITLE_HINT_RE.sub("", s)
    return s.strip()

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
            "issue_tags": tags_for(no, ch),
            "text_source": body_src,
            "sources": sorted(texts),
        })

    rows.sort(key=lambda r: r["article_no"])

    OUT.parent.mkdir(parents=True, exist_ok=True)

    # ── 两个文件，各干各的 ──
    #
    # 2026-11-09 实测：全库（1257 条）拿去做 BM25 检索，recall@5 从 0.115 **掉到 0**。
    # 原因不是检索坏了 —— 是法官援引的第 288 条那种兜底条款，
    # 在 1257 条里排不进前五。**数据变多，检索反而变差。**
    #
    # 所以分工：
    #   statutes_full.jsonl  —— 全库，**按条号直查**用（「第 942 条怎么说的」）
    #   statutes.jsonl       —— 精选集，**检索**用（BM25 在这 60 条上量过）
    with OUT.with_name("statutes_full.jsonl").open("w", encoding="utf-8", newline="\n") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    with OUT.open("w", encoding="utf-8", newline="\n") as f:
        for r in rows:
            if r["article_no"] in CURATED:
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
