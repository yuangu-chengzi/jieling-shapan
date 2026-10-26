"""只重跑 B 臂，跟修之前对比。

## 为什么只跑 B

A（一次直出）和 A+（采样取中位数）的提示词这一轮**一个字没改**，
重跑它们纯属浪费调用，而且还会引入新的随机差异，把对比搅浑。

变的只有 B —— 因为引擎加了「让步可信度」：
逐轮审计 + 结论层扫描。这个改动只会体现在 B 的推荐方案上。

## 判什么

1. B 的方案变了没有（文本相似度）
2. 变了的地方，是**不再逼当事人做他底线里写着"绝不"的事**了吗
3. 有多少条被 `caution` 标出来（标出来 ≠ 修好了，但至少不再是暗雷）

⏱️ 6 个案子 × 7 次调用 ≈ 8 分钟。

跑法：
    python scripts/rerun_b.py --src docs/AB对照.json --out docs/AB对照-修复后
"""

from __future__ import annotations

import argparse
import difflib
import json
import urllib.error
import urllib.request
from pathlib import Path

BASE = "http://127.0.0.1:8101/api"


def call(method: str, path: str, body=None, timeout: int = 300):
    data = json.dumps(body, ensure_ascii=False).encode() if body is not None else None
    req = urllib.request.Request(
        BASE + path, data=data, method=method,
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        raise SystemExit(f"{method} {path} -> HTTP {e.code}: "
                         + e.read()[:400].decode("utf-8", "replace"))


def resolve_case_id(title: str, fallback: str) -> str:
    """按标题找案子，别信 JSON 里存的 id。

    ⚠️ 踩过：H2 是内存库，**Java 每次重启就清空**。种子案子会被 DataSeeder
    重新播回来，但实验补的那三个不在种子里 —— 重启后没了，重建又换了新 id。
    存下来的 case_id 只要经过一次重启就失效。
    """
    try:
        cases = call("GET", "/cases")["cases"]
    except Exception:
        return fallback
    for c in cases:
        if c.get("title") == title:
            return c["case_id"]
    raise SystemExit(
        f"库里没有「{title}」这个案子。先跑：python scripts/load_ab_cases.py")


def run_b(case_id: str, plan: list[dict], rounds: int) -> dict:
    neg = call("POST", "/negotiations", {
        "case_id": case_id, "plan": plan, "max_rounds": rounds,
    })
    parties = len(neg["personas"])
    for _ in range(rounds):
        for _ in range(parties):
            before = len(neg["turns"])
            neg = call("POST", f"/negotiations/{neg['neg_id']}/step")
            if len(neg["turns"]) == before:
                neg = call("POST", f"/negotiations/{neg['neg_id']}/step")
    done = call("POST", f"/negotiations/{neg['neg_id']}/finish")
    rec = done["recommendation"]
    return {
        "neg_id": done["neg_id"],
        "plan": rec["plan"], "why": rec.get("why", ""),
        "caution": rec.get("caution") or [],
        "zopa": rec.get("zopa") or [],
        "unresolved": rec.get("unresolved") or [],
        "turns": [
            {"round_no": t["round_no"], "speaker": t["speaker"],
             "conceded": t.get("conceded", ""),
             "source": t.get("concession_source", ""),
             "risk": t.get("concession_risk", "")}
            for t in done["turns"]
        ],
    }


def text(plan: list[dict]) -> str:
    return "\n".join(c["text"] for c in plan)


def compare(case: dict, old: dict, new: dict) -> list[str]:
    out = [f"## {case['title']}", ""]

    sim = difflib.SequenceMatcher(None, text(old["plan"]), text(new["plan"])).ratio()
    out.append(f"**修前 / 修后 文本相似度：{sim:.0%}**")
    out.append("")

    if new["caution"]:
        out.append("**新方案被 `caution` 标出的地方：**")
        for c in new["caution"]:
            out.append(f"- {c}")
        out.append("")

    flagged = [t for t in new["turns"] if t["risk"]]
    out.append(f"**这一场里被标红（与底线冲突）的让步：{len(flagged)} 处**")
    for t in flagged:
        out.append(f"- 第{t['round_no']}轮 {t['speaker']}：{t['conceded'][:60]} → {t['risk']}")
    out.append("")

    out.append("### 修前的方案")
    for c in old["plan"]:
        out.append(f"{c['clause_id']}. {c['text']}")
    out.append("")
    out.append("### 修后的方案")
    for c in new["plan"]:
        out.append(f"{c['clause_id']}. {c['text']}")
    out.append("")

    # 只看条款层面的增减，不评判好坏 —— 好坏要人判
    old_texts = [c["text"] for c in old["plan"]]
    added = [c["text"] for c in new["plan"]
             if max((difflib.SequenceMatcher(None, c["text"], o).ratio()
                     for o in old_texts), default=0) < 0.75]
    if added:
        out.append(f"**修后新增/改写的条款（{len(added)} 条）**")
        for t in added:
            out.append(f"- {t}")
    else:
        out.append("（修后没有新增或改写的条款）")
    out += ["", "---", ""]
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default="docs/AB对照.json")
    ap.add_argument("--out", default="docs/AB对照-修复后")
    ap.add_argument("--rounds", type=int, default=3)
    args = ap.parse_args()

    data = json.loads(Path(args.src).read_text(encoding="utf-8"))
    md = [
        "# B 臂重跑：加了「让步可信度」之后",
        "",
        "> A / A+ 的提示词这一轮没动，**只重跑 B**。",
        "> 判的是：推荐方案还会不会逼当事人做他底线里写着「绝不」的事。",
        ">",
        "> ⚠️ 脚本只摆事实、算差异。**哪份更好要人判**，这里不下结论。",
        "> 生成脚本：`scripts/rerun_b.py`",
        "",
        "---",
        "",
    ]
    raw = []
    for c in data:
        cid = resolve_case_id(c["title"], c["case_id"])
        print(f"[{c['title']}] 重跑 B …", flush=True)
        new_b = run_b(cid, c["A"]["plan"], args.rounds)
        mark = len(new_b["caution"])
        print(f"  完成：{len(new_b['plan'])} 条，caution {mark} 条")
        md += compare(c, c["B"], new_b)
        raw.append({"case_id": cid, "title": c["title"],
                    "old_B": c["B"], "new_B": new_b})
        # 每场都落盘，中途挂了不丢前面的
        Path(args.out + ".json").write_text(
            json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
        Path(args.out + ".md").write_text("\n".join(md), encoding="utf-8")

    print(f"\n报告：{args.out}.md")
    print(f"原始：{args.out}.json")


if __name__ == "__main__":
    main()
