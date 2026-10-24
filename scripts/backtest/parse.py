# -*- coding: utf-8 -*-
"""
把判决书拆成结构化段落。

要拆成五段，但用途不同：

    诉称 / 辩称      → **输入**（调解员诉前能拿到的东西）
    经审理查明        → ⚠️ **不能用**，这是法院认定的事实，诉前拿不到
    本院认为          → 金标（法院认定了哪些争点）
    判决如下          → 金标（结果倾向）

用法：
    D:/python/python.exe -I scripts/backtest/parse.py
输出：
    corpus/parsed/judgments.jsonl
"""

from __future__ import annotations

import glob
import io
import json
import pathlib
import re
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

ROOT = pathlib.Path(__file__).resolve().parents[2]
SOURCES = [
    ROOT / "corpus/raw/probe/court-sites/shanghai-court",
    ROOT / "corpus/raw/probe/wenshu",
]

# 段落标记。上海那批写法不统一，同一段有多种标记，都收进来。
# 顺序很重要：先找"本院认为""判决如下"这种唯一的，再用它们切前面的。
MARK = {
    "claim": re.compile(r"(?:原告[^。\n]{0,24})?(?:向本院提出诉讼请求|向本院提起诉讼请求|起诉称|诉称)[：:,，]"),
    "defense": re.compile(r"(?:被告[^。\n]{0,24})?(?:答辩称|辩称|答辩意见)[：:,，]"),
    "found": re.compile(r"(?:本院)?经审理查明[：:,，]|本院经审理认定事实如下[：:,，]|"
                        r"本院认定事实如下[：:,，]"),
    "reasoning": re.compile(r"本院认为[：:,，]"),
    "judgment": re.compile(r"(?:判决如下|裁定如下)[：:,，]"),
}


def cut(text: str) -> dict[str, str]:
    """按标记切段。找不到的段留空，由调用方判断。"""
    hits: list[tuple[str, int, int]] = []
    for name, pat in MARK.items():
        m = pat.search(text)
        if m:
            hits.append((name, m.start(), m.end()))
    hits.sort(key=lambda x: x[1])

    out = {"claim": "", "defense": "", "found": "", "reasoning": "", "judgment": ""}
    for i, (name, start, end) in enumerate(hits):
        stop = hits[i + 1][1] if i + 1 < len(hits) else len(text)
        # 同一段只取第一次出现（三个被告会重复"辩称"）
        if out[name]:
            continue
        out[name] = text[end:stop].strip()
    return out


def case_no_of(text: str, fallback: str) -> str:
    m = re.search(r"案号[：:]\s*([（(][^）)]+[）)][^\s，。,]*号)", text)
    return m.group(1) if m else fallback


def court_of(text: str) -> str:
    m = re.match(r"^\s*(\S{2,20}?人民法院)", text)
    return m.group(1) if m else ""


def files() -> list[pathlib.Path]:
    out = []
    for d in SOURCES:
        out.extend(sorted(pathlib.Path(d).glob("*.txt")))
    return out


def main() -> int:
    rows = []
    bad = []
    for f in files():
        text = f.read_text(encoding="utf-8")
        seg = cut(text)
        # 至少要能切出诉称/辩称/本院认为/判决，否则这条没法用
        need = ["claim", "defense", "reasoning", "judgment"]
        missing = [k for k in need if not seg[k]]
        if missing:
            bad.append((f.name, missing))
            continue
        rows.append({
            "case_no": case_no_of(text, f.stem.split("_")[0]),
            "court": court_of(text),
            "file": f.name,
            **seg,
        })

    out_dir = ROOT / "corpus" / "parsed"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / "judgments.jsonl"
    with io.open(out, "w", encoding="utf-8", newline="\n") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")

    print(f"解析成功 {len(rows)} 份，失败 {len(bad)} 份")
    for name, miss in bad:
        print(f"  ✗ {name}  缺 {miss}")
    print(f"\n写入 {out}")
    print("\n字数抽样：")
    for r in rows[:6]:
        print(f"  {r['case_no'][:22]:<24} 诉称{len(r['claim']):>4} "
              f"辩称{len(r['defense']):>4} 查明{len(r['found']):>4} "
              f"认为{len(r['reasoning']):>4} 判决{len(r['judgment']):>4}")
    return 0 if rows else 1


if __name__ == "__main__":
    sys.exit(main())
