# -*- coding: utf-8 -*-
"""抓**民法典以外**的法律。

## 为什么要单独一个脚本

`fetch_statutes.py` 是为「一部法、1260 条、五个来源」写死的，逻辑很紧。
硬改成多部法，等于把一条已经验证过的管线拆了重装。

这里复用它的解析器和比对函数，只换数据源清单 —— **民法典那条管线一个字不动**。

## 为什么是这几部

调解员的批评第 ③ 条（`docs/五案子复评.md`）：
「忽略法律强制性约束：有些事项表面看双方可以商量，但法律不允许协商折中
（消防通道、违建），系统只看当事人话术，对法律红线的权重不足。」

民法典里补不了这个洞 —— 消防通道根本不在民法典里。所以：

| 法 | 补什么洞 |
|---|---|
| **消防法** | 疏散通道、安全出口、消防车通道**不得占用堵塞封闭** |
| **人民调解法** | 调解协议的效力、**司法确认**（方案体检里「缺司法确认」那条规则的法源） |

`curated` 是**进检索集**的条号；其余只进全库，供按条号直查。
挑不准全收 —— 消防法 74 条里大部分是处罚程序，跟调解无关。

跑法：
    python scripts/fetch_other_laws.py            # 联网
    python scripts/fetch_other_laws.py --reuse    # 用本地快照
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from fetch_statutes import (RAW_DIR, UA, cmp_norm, parse,  # noqa: E402
                            strip_hints)

OUT = ROOT / "corpus" / "statutes" / "other_laws.jsonl"
REPORT = ROOT / "corpus" / "statutes" / "other_laws_report.json"

#: 每部法：来源清单 + 进检索集的条号。
#:
#: **来源必须 ≥2 个互相独立的站点** —— 和民法典同一套规矩：
#: 不一致的条直接丢弃，多数派留正解。
LAWS: list[dict] = [
    {
        "name": "中华人民共和国消防法",
        "sources": [
            ("xiaofang_gz119",
             "https://gz.119.gov.cn/xxgk/zfxxgk/fdzdgknr/lzyj/flfg/202503/t20250303_86974482.html"),
            ("xiaofang_yiwu",
             "http://www.yw.gov.cn/art/2022/10/9/art_1229458048_1774141.html"),
            ("xiaofang_gd",
             "https://yjgl.gd.gov.cn/gkmlpt/content/3/3668/mpost_3668648.html"),
            ("xiaofang_wuhan",
             "https://gaj.wuhan.gov.cn/zwgk_12/zcfg/flfg/202001/t20200108_659550.html"),
        ],
        # 16 单位消防安全职责 / 28 不得占用堵塞消防通道 / 60 罚则
        #
        # ⚠️ curated 现在**不控制进不进 BM25**，见文件末尾说明。
        "curated": {16, 28, 60},
        # ⚠️ 必须按条给标签。全标成 process 的话，「消防通道被防盗门堵了」
        # 推断出 structure 一筛，第 28 条就被筛掉了 —— 实测踩过。
        "tags": {16: ["structure", "process"], 28: ["structure"],
                 60: ["process", "money"]},
        "why": "消防通道、疏散通道不能协商保留 —— 批评③",
    },
    {
        "name": "中华人民共和国城乡规划法",
        "sources": [
            # 前两个是 2019 修正版全文；第三个是 2007 原版。
            # 混版本是**故意的**：被 2019 改过的条会出现 2:1，多数票留下修正版；
            # 没改过的条三票一致，等于多一层校验。
            ("guihua_gd",
             "https://nr.gd.gov.cn/ztzlnew/bxqzwcgzlfz/zchb/yb/content/mpost_4481677.html"),
            ("guihua_npc",
             "http://www.npc.gov.cn/c2/c30834/201906/t20190608_298039.html"),
            ("guihua_gov2007",
             "https://www.gov.cn/gongbao/content/2007/content_823771.htm"),
        ],
        # 40 建设工程规划许可证 / 64 未取得许可的处理（改正、拆除、没收）
        "curated": {40, 64},
        "tags": {40: ["structure", "process"], 64: ["structure"]},
        "why": "违建 —— 批评③的另一半（消防通道已由消防法覆盖）",
    },
    {
        "name": "中华人民共和国人民调解法",
        "sources": [
            ("tiaojie_sc",
             "https://www.sc.gov.cn/10462/10464/10683/10685/2010/9/6/10143621.shtml"),
            ("tiaojie_shfgw",
             "https://fgw.sh.gov.cn/ys-gjmy-1.2.3.2.5/20240314/284a1ad312ca4f47a7629e2aff1014e0.html"),
            ("tiaojie_ah",
             "https://sft.ah.gov.cn/zhzx/pfxc/18579710.html"),
        ],
        # 28-33 协议形式、生效、效力、司法确认、争议
        "curated": {28, 29, 30, 31, 32, 33},
        "tags": {n: ["process"] for n in (28, 29, 30, 31, 32, 33)},
        "why": "调解协议怎么才有效、司法确认怎么走",
    },
]

#: 争点标签：这些条文都跟「程序/能不能这么写」有关，不按具体争点分。
ISSUE_TAGS_DEFAULT = ["process", "other"]

#: 为什么这些法条**暂时不进 BM25 检索**。
#:
#: 2026-11-09 实测：把消防法 3 条 + 人民调解法 6 条并进检索集（60 → 69 条），
#: 判决回测的 recall@5 从 **0.115 掉到 0.058** —— 加法条把原来能命中的挤掉了。
#: 而且「消防通道被防盗门堵了」检索出来的是民法典第 179 条，不是消防法第 28 条：
#: 查询改写加进去的都是民法典的词（排除妨害、恢复原状），自然把民法典的条顶上来。
#:
#: 结论：**这几部法不该靠检索到达，该靠确定性规则引用。**
#: 方案体检里「缺司法确认」那条已经知道自己在说什么，直接挂第 33 条就行，
#: 不需要 BM25 去猜。检索留给「当事人用大白话描述一个争点」这种场景。
WHY_NOT_RETRIEVAL = """
  这几部法只进全库，**不进 BM25 检索集**。
  原因：实测并进检索集会把 recall@5 从 0.115 打到 0.058，
  而且查询改写用的都是民法典的词，新法条根本顶不上来。
  它们的正确用法是**确定性规则直接引用**（如方案体检的「缺司法确认」→ 人民调解法第 33 条），
  不是让检索去猜。按条号直查（statutes.lookup）随时可用。"""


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


def build_law(law: dict, *, reuse: bool) -> tuple[list[dict], dict]:
    parsed: dict[str, dict[int, str]] = {}
    meta: dict[str, dict] = {}

    for name, url in law["sources"]:
        try:
            raw = fetch(name, url, reuse=reuse)
        except Exception as e:  # noqa: BLE001
            print(f"    ✗ {name:16s} 抓取失败：{type(e).__name__}")
            continue
        arts, _ = parse(raw)
        if not arts:
            print(f"    ✗ {name:16s} 解析出 0 条")
            continue
        parsed[name] = arts
        meta[name] = {
            "url": url,
            "sha256": hashlib.sha256(raw.encode("utf-8")).hexdigest(),
            "articles": len(arts),
            "range": [min(arts), max(arts)],
        }
        print(f"    ✓ {name:16s} {len(arts):>3} 条  范围 {min(arts)}-{max(arts)}")

    if len(parsed) < 2:
        print(f"    ⚠️ 可交叉校验的来源不足 2 个，{law['name']} 跳过")
        return [], meta

    wanted = range(1, max(max(a) for a in parsed.values()) + 1)
    rows, disputed = [], []

    for no in wanted:
        texts = {n: a[no] for n, a in parsed.items() if no in a}
        if len(texts) < 2:
            continue                      # 单来源的条不收 —— 没得比就不敢用
        groups: dict[str, list[str]] = {}
        for n, t in texts.items():
            groups.setdefault(cmp_norm(t), []).append(n)
        ranked = sorted(groups.values(), key=len, reverse=True)
        if len(ranked[0]) == 1 and len(ranked) > 1:
            disputed.append(no)           # 一对一，谁也说服不了谁
            continue
        # 多个来源一致时，优先取**标点规范**的那个：法律法规正文用全角标点，
        # 有的站点 CMS 会把它转成半角（实测城乡规划法第 64 条的 `；` 变 `;`）。
        # 只影响格式，不影响字 —— 内容已经比过了。
        body_src = min(ranked[0],
                       key=lambda n: sum(texts[n].count(c) for c in ",;:()"))
        rows.append({
            "law": law["name"],
            "article_no": no,
            "article_label": f"第{_int_to_cn(no)}条",
            "chapter": "",
            "text": texts[body_src],
            "issue_tags": law.get("tags", {}).get(no, ISSUE_TAGS_DEFAULT),
            "text_source": body_src,
            "sources": sorted(texts),
            #: 进不进 BM25 检索集。其余只进全库、供按条号直查。
            # 不进 BM25：实测放回去对语义评测没帮助，判决回测还掉了
            # （同样是那 2 个案子的噪声），收益为零就别多一条路径。
            "retrieval": False,
        })

    return rows, {"sources": meta, "disputed": disputed}


def _int_to_cn(n: int) -> str:
    digits = "零一二三四五六七八九"
    units = ["", "十", "百", "千"]
    s = str(n)
    out, zero = [], False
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


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--reuse", action="store_true")
    args = ap.parse_args()

    all_rows: list[dict] = []
    report: dict[str, dict] = {}

    for law in LAWS:
        print(f"  {law['name']}（{law['why']}）")
        rows, meta = build_law(law, reuse=args.reuse)
        rows.sort(key=lambda r: r["article_no"])
        all_rows.extend(rows)
        report[law["name"]] = {**meta, "built": len(rows),
                               "curated": sorted(law["curated"])}
        if meta.get("disputed"):
            print(f"    ⚠️ 两源不一致、已丢弃：{meta['disputed']}")

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", encoding="utf-8", newline="\n") as f:
        for r in all_rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2),
                      encoding="utf-8")

    n_ret = sum(1 for r in all_rows if r["retrieval"])
    print(f"\n写入 {OUT.relative_to(ROOT)}：{len(all_rows)} 条"
          f"（其中进检索集 {n_ret} 条）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
