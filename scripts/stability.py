"""同一份方案跑 N 次，量化「结论到底稳不稳」。

## 为什么要做这个

设计文档里一直写着两条警告：
  1. 「情景频率 ≠ 概率」—— N 次模拟不是从真实当事人里抽样
  2. 「同一案子跑两次，推荐方案不一样」

第 2 条是**真的会发生的**，但一直只凭印象。评委必问：
「你这个预演，跑两次结果一样吗？」

现在给出数：哪些结论每次都出现（可以当结论用），
哪些每次都飘（只能当参考，必须标出来）。

## 怎么算

同一案子、同一份方案、同样轮数，跑 N 次，比对三样东西：

  A. **争点集合**      N 次里都出现的争点 —— 这些是案子本身的结构，最稳
  B. **重合判断**      同一个争点，N 次判「有/没有/需要新变量」是否一致
  C. **推荐条款**      两两文本相似度（0-1），以及百分比数值的极差

⚠️ 争点名要**归并**再比：模型会同一件事一次写「修复工期与验收」、
   另一次写「修复方案及验收」。不归并的话会把它们当成两个争点，
   算出来的「稳定度」是假的。归并规则和前端一致（二字片段重复度 ≥ 0.3）。

跑法：
    python scripts/stability.py --case P1_water_leak_money --case P3_piano_noise \
        --runs 3 --rounds 3 --out docs/稳定性实验
"""

from __future__ import annotations

import argparse
import difflib
import json
import time
import urllib.error
import urllib.request

BASE = "http://127.0.0.1:8101/api"


# ── HTTP ────────────────────────────────────────────────────────────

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


# ── 一次完整预演 ────────────────────────────────────────────────────

def run_once(case_id: str, plan: dict, rounds: int, tag: str) -> dict:
    """开一场、跑满 rounds 轮（每轮双方各一句）、出推荐方案。"""
    t0 = time.time()
    neg = call("POST", "/negotiations", {
        "case_id": case_id, "plan_id": plan["plan_id"],
        "plan": plan["clauses"], "max_rounds": rounds,
    })
    parties = len(neg["personas"])

    for r in range(rounds):
        for _ in range(parties):
            before = len(neg["turns"])
            neg = call("POST", f"/negotiations/{neg['neg_id']}/step")
            if len(neg["turns"]) == before:
                # 这一句没产出（schema 没过两次）。跟用户再点一次「下一轮」一样，
                # 补一次；还不行就记下来，别让它变成一场「少半回合」的脏数据。
                neg = call("POST", f"/negotiations/{neg['neg_id']}/step")
                if len(neg["turns"]) == before:
                    print(f"    ⚠️ 第{r + 1}轮有一句没产出，该场少半回合")

    done = call("POST", f"/negotiations/{neg['neg_id']}/finish")
    rec = done["recommendation"]
    elapsed = time.time() - t0
    print(f"  {tag}: {done['neg_id']}  {len(done['turns'])} 句 / {rounds} 轮  "
          f"{elapsed:.0f}s  争点 {len(rec['zopa'])}")
    return {
        "neg_id": done["neg_id"],
        "plan_label": done.get("plan_label"),
        "rounds": rounds,
        "turns": done["turns"],
        "recommendation": rec,
        "seconds": round(elapsed, 1),
        "calls": rounds * parties + 1,
    }


# ── 归并争点名（和前端同一套规则）────────────────────────────────────

def _canon(s: str) -> str:
    """同一件事的不同叫法先归一，再做二字片段比较。

    模型会写「书面致歉 / 道歉形式」「补偿款金额 / 赔偿金额」——
    字面差一个字，二字片段可能一个都不重合，不归一就会算成两个争点。
    """
    for old, new in (("致歉", "道歉"), ("歉意", "道歉"), ("认错", "道歉"),
                     ("赔礼", "道歉"), ("抱歉", "道歉"),
                     ("补偿", "赔偿"), ("赔款", "赔偿"), ("赔付", "赔偿"),
                     ("维修", "修复"), ("修好", "修复")):
        s = s.replace(old, new)
    return s


def similar(a: str, b: str) -> bool:
    a, b = _canon(a or ""), _canon(b or "")
    if a == b:
        return True
    def grams(s):
        return {s[i:i + 2] for i in range(len(s) - 1)}
    A, B = grams(a), grams(b)
    if not A or not B:
        return False
    return len(A & B) / min(len(A), len(B)) >= 0.3


def group_issues(runs: list[dict]) -> list[dict]:
    groups: list[dict] = []
    for run in runs:
        for z in run["recommendation"].get("zopa") or []:
            g = next((x for x in groups if similar(x["label"], z["issue"])), None)
            if g is None:
                g = {"label": z["issue"], "names": [z["issue"]]}
                groups.append(g)
            elif z["issue"] not in g["names"]:
                g["names"].append(z["issue"])
    return groups


def cell(run: dict, group: dict) -> dict | None:
    for z in run["recommendation"].get("zopa") or []:
        if z["issue"] in group["names"]:
            return z
    return None


# ── 三项指标 ────────────────────────────────────────────────────────

def _pairs(items: list[str]) -> list[float]:
    out = []
    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            out.append(round(difflib.SequenceMatcher(None, items[i], items[j]).ratio(), 3))
    return out


def analyse(runs: list[dict]) -> dict:
    n = len(runs)
    groups = group_issues(runs)

    issues = []
    for g in groups:
        hits = [cell(r, g) for r in runs]
        present = [h for h in hits if h]
        labels = [h["overlap"] for h in present]
        # 同一个标签在几次里出现 —— 一致率按「出现次数最多的那个标签」算
        top = max(set(labels), key=labels.count) if labels else None
        issues.append({
            "label": g["label"],
            "names": g["names"],
            "hit": len(present),
            "of": n,
            "overlaps": labels,
            "mode": top,
            "agree": round(labels.count(top) / len(labels), 2) if labels else None,
        })

    # 推荐条款两两相似度
    texts = ["\n".join(c["text"] for c in r["recommendation"]["plan"]) for r in runs]

    # ⭐ 对话本身的相似度 —— 这是整个实验的**对照**。
    # 如果对话每次都一模一样，那"结论一致"不说明任何事，只是模型没在随机。
    dialogues = ["|".join(t["speech"] for t in r["turns"]) for r in runs]
    turn_counts = [len(r["turns"]) for r in runs]
    expected = [r["rounds"] * 2 for r in runs]   # 一轮两句

    # 「还没解决的」条目数
    unresolved = [len(r["recommendation"].get("unresolved") or []) for r in runs]

    return {
        "issues": issues,
        "clause_similarity": _pairs(texts),
        "dialogue_similarity": _pairs(dialogues),
        "turn_counts": turn_counts,
        "expected_turns": expected,
        "unresolved_counts": unresolved,
    }


# ── 报告 ────────────────────────────────────────────────────────────

def report(case_title: str, runs: list[dict], stats: dict) -> list[str]:
    n = len(runs)
    out = [f"## {case_title}", ""]
    out.append(f"方案：{runs[0]['plan_label']} · 每场 {runs[0]['rounds']} 轮 · 共 {n} 次")
    out.append("")
    out.append("| 争点 | 出现次数 | 各次判断 | 一致率 |")
    out.append("|---|---|---|---|")
    for it in stats["issues"]:
        name = it["label"]
        if len(it["names"]) > 1:
            name += f"（各次叫法：{' / '.join(it['names'])}）"
        judge = " / ".join(it["overlaps"]) if it["overlaps"] else "—"
        agree = f"{it['agree']:.0%}" if it["agree"] is not None else "—"
        flag = " ✅" if it["hit"] == n and it["agree"] == 1.0 else ""
        out.append(f"| {name} | {it['hit']}/{it['of']} | {judge} | {agree}{flag} |")
    out.append("")
    sim = stats["clause_similarity"]
    dlg = stats["dialogue_similarity"]
    out.append(f"- **对话**两两相似度：{' / '.join(f'{x:.0%}' for x in dlg)}"
               "  ← 对照组：这个数低才说明每场是真的重新谈过")
    out.append(f"- **推荐条款**两两相似度：{' / '.join(f'{x:.0%}' for x in sim)}")
    out.append(f"- 「还没解决的」条数：{' / '.join(map(str, stats['unresolved_counts']))}")
    counts = stats["turn_counts"]
    expected = stats["expected_turns"]
    if counts != expected:
        out.append(f"- ⚠️ 发言句数：{' / '.join(map(str, counts))}"
                   f"（应为 {' / '.join(map(str, expected))}）—— 有场次掉了一句，"
                   "该次对话少了半个回合，比对时要知道")
    out.append("")
    return out


def rebuild(src: str, out: str) -> None:
    """拿上次的 JSON 重出报告。**统计口径改了的时候用**，不用再花一遍模型调用。"""
    with open(src, encoding="utf-8") as f:
        data = json.load(f)

    md = [
        "# 预演稳定性实验",
        "",
        "> 同一份方案、同样的轮数，跑多次，看哪些结论每次都出现。",
        "> 生成脚本：`scripts/stability.py`（`--reuse` 可重出本报告，不花模型调用）",
        "",
        "---",
        "",
    ]
    for c in data:
        stats = analyse(c["runs"])          # 重算，不吃旧 stats
        c["stats"] = stats
        md += report(c["title"], c["runs"], stats)
        md.append("---")
        md.append("")
    total = sum(r["calls"] for c in data for r in c["runs"])
    secs = sum(r["seconds"] for c in data for r in c["runs"])
    md += [f"总耗时约 {secs / 60:.1f} 分钟，模型调用 {total} 次。", ""]

    with open(out + ".md", "w", encoding="utf-8") as f:
        f.write("\n".join(md))
    with open(out + ".json", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"报告：{out}.md（从 {src} 重出，没花模型调用）")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", action="append", help="案子 id，可重复（--reuse 时可省）")
    ap.add_argument("--runs", type=int, default=3, help="每个案子跑几次")
    ap.add_argument("--rounds", type=int, default=3, help="每次跑几轮")
    ap.add_argument("--out", default="docs/稳定性实验", help="输出路径前缀")
    ap.add_argument("--reuse", metavar="JSON",
                    help="不跑模型，直接拿上次的 JSON 重出报告（改了统计口径时用）")
    args = ap.parse_args()

    if args.reuse:
        rebuild(args.reuse, args.out)
        return
    if not args.case:
        raise SystemExit("要么给 --case，要么给 --reuse")

    all_raw = []
    md = [
        "# 预演稳定性实验",
        "",
        "> 同一份方案、同样的轮数，跑多次，看哪些结论每次都出现。",
        "> 生成脚本：`scripts/stability.py`",
        "",
        f"设置：每个案子 {args.runs} 次 × 每次 {args.rounds} 轮"
        f"（每轮双方各一句）。",
        "",
        "---",
        "",
    ]

    t0 = time.time()
    total_calls = 0

    def flush():
        """每跑完一个案子就落盘一次。

        ⚠️ 必须这样：上一次跑到第 5 场时模型输出了三态以外的词，
        整条命令直接退出，**前面两个案子的结果全丢了**，只能从头再来。
        """
        body = md + [f"总耗时 {(time.time() - t0) / 60:.1f} 分钟（跑到这里为止），"
                     f"模型调用 {total_calls} 次。", ""]
        with open(args.out + ".md", "w", encoding="utf-8") as f:
            f.write("\n".join(body))
        with open(args.out + ".json", "w", encoding="utf-8") as f:
            json.dump(all_raw, f, ensure_ascii=False, indent=2)

    for case_id in args.case:
        case = call("GET", f"/cases/{case_id}")
        plan = case["plans"][-1]
        print(f"\n[{case['title']}] 方案 {plan['plan_id']} v{plan['version']}")
        runs = []
        for i in range(args.runs):
            runs.append(run_once(case_id, plan, args.rounds, f"第{i + 1}次"))
            total_calls += runs[-1]["calls"]
        stats = analyse(runs)
        md += report(case["title"], runs, stats)
        md.append("---")
        md.append("")
        all_raw.append({"case_id": case_id, "title": case["title"],
                        "plan": plan, "runs": runs, "stats": stats})
        flush()

    print(f"\n报告：{args.out}.md")
    print(f"原始：{args.out}.json")


if __name__ == "__main__":
    main()
