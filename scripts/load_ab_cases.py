"""把 A/A+ 对照实验用的三个补充案子灌进库（已存在就跳过）。

案子在 `ai/cases/ab_extra_cases.json`，来源与取舍理由都写在那份文件的 `_note` 里。

⚠️ 单独一个文件、单独一个脚本，**不并进 ai/cases/plans.json**：
   那三个是产品自带的演示案子，这三个只是实验材料，混在一起以后分不清。
"""

from __future__ import annotations

import json
import pathlib
import sys
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]
BASE = "http://127.0.0.1:8101/api"


def call(method: str, path: str, body=None):
    data = json.dumps(body, ensure_ascii=False).encode() if body is not None else None
    req = urllib.request.Request(
        BASE + path, data=data, method=method,
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            raw = r.read().decode()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        raise SystemExit(f"{method} {path} -> HTTP {e.code}: "
                         + e.read()[:400].decode("utf-8", "replace"))


def main() -> None:
    src = ROOT / "ai/cases/ab_extra_cases.json"
    if len(sys.argv) > 1:
        src = ROOT / sys.argv[1]
    spec = json.loads(src.read_text(encoding="utf-8"))
    # ⚠️ 服务端会自己生成 case_id，所以这里只能按**标题**去重
    existing = {c["title"] for c in call("GET", "/cases")["cases"]}

    for c in spec["cases"]:
        if c["title"] in existing:
            print(f"跳过（已存在）：{c['title']}")
            continue
        # ⚠️ case_id 由服务端生成，不是文件里那个 —— 建完要按标题找回来
        call("POST", "/cases", {
            "title": c["title"], "summary": c["summary"], "parties": c["parties"],
        })
        print(f"已建：{c['title']}")

    print("\n现有案子：")
    ids = {}
    for x in call("GET", "/cases")["cases"]:
        ids[x["title"]] = x["case_id"]
        print(f"  {x['case_id']:24s} {x['title']}")

    print("\n跑对照用这条：")
    print("  python scripts/ab_compare.py " + " ".join(
        f"--case {ids[c['title']]}" for c in spec["cases"] if c["title"] in ids))


if __name__ == "__main__":
    main()
