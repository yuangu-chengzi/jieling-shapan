"""
Phase 0 · 第 1 项验收：逐份检查已落盘的判决书，并生成可提交的语料清单。

不联网。只做三件事：
  1. 打开每一份 .txt，确认真有五段（用兼容两套写法的正则）
  2. 算 .html 原件的 sha256（证明"能按索引重新获取"）
  3. 写 corpus/manifest.jsonl —— 进版本库；原始文件不进

用法：D:/python/python.exe -I scripts/probe/verify_corpus.py
"""

import glob
import hashlib
import io
import json
import os
import re
import sys
from datetime import datetime, timezone

sys.stdout.reconfigure(encoding="utf-8")

ROOT = r"D:\agent-project\jieling-shapan"
SRC_DIRS = [
    (os.path.join(ROOT, "corpus", "raw", "probe", "court-sites", "shanghai-court"),
     "上海市高级人民法院网", "https://www.hshfy.sh.cn/shfy/web/cpws.html"),
    (os.path.join(ROOT, "corpus", "raw", "probe", "wenshu"),
     "资阳雁江法院 / 上海法院网（工作流探测留存）", ""),
]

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
    found = []
    for name, pats in SECTIONS:
        if any(re.search(p, text) for p in pats):
            found.append(name)
    return found


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    records = []
    print(f"{'案号':<24}{'字数':>7}  {'五段':<8} 判定")
    print("-" * 78)

    for src_dir, source_name, source_url in SRC_DIRS:
        if not os.path.isdir(src_dir):
            continue
        for txt in sorted(glob.glob(os.path.join(src_dir, "*.txt"))):
            text = io.open(txt, encoding="utf-8").read()
            sections = check_sections(text)
            ok = len(sections) == 5
            stem = os.path.splitext(os.path.basename(txt))[0]
            case_no = stem.split("_")[0]
            html = txt[:-4] + ".html"

            rec = {
                "case_no": case_no,
                "title": stem,
                "source": source_name,
                "source_url": source_url,
                "txt_path": os.path.relpath(txt, ROOT).replace("\\", "/"),
                "text_chars": len(text.strip()),
                "sections": sections,
                "complete_five_sections": ok,
                "fetched_at_utc": datetime.fromtimestamp(
                    os.path.getmtime(txt), tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            }
            if os.path.exists(html):
                rec["html_sha256"] = sha256_of(html)
                rec["html_bytes"] = os.path.getsize(html)

            records.append(rec)
            flag = "✅" if ok else "❌ 缺 " + str(
                [s for s, _ in SECTIONS if s not in sections])
            print(f"{case_no:<24}{len(text.strip()):>7}  {len(sections)}/5      {flag}")

    good = [r for r in records if r["complete_five_sections"]]
    print("-" * 78)
    print(f"合计 {len(records)} 份，五段齐全 {len(good)} 份")

    out = os.path.join(ROOT, "corpus", "manifest.jsonl")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with io.open(out, "w", encoding="utf-8", newline="\n") as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"\n语料清单写入: {out}")

    summary = os.path.join(ROOT, "corpus", "manifest_summary.json")
    with io.open(summary, "w", encoding="utf-8") as f:
        json.dump({
            "total": len(records),
            "complete_five_sections": len(good),
            "by_source": {},
            "as_of": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }, f, ensure_ascii=False, indent=2)

    return 0 if len(good) >= 10 else 1


if __name__ == "__main__":
    sys.exit(main())
