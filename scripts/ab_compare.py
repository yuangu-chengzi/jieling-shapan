"""A vs A+ vs B：对抗预演到底比「直接问模型一遍」强在哪。

    案子 + 双方人设
      ├─ A   同模型、一次直出方案              —— 基线
      ├─ A+  同模型、采样 3 次取中位数样本      —— **算力匹配的对照**
      └─ B   拿 A 的初稿跑 3 轮对抗预演，分析师出推荐方案

## 为什么必须有 A+

如果 B 只赢 A 不赢 A+，那增益来自「算了更多次」，不是来自「对抗预演」这个架构。
**没有 A+，这个实验什么都证明不了。**（见 docs/解铃沙盘-项目定义.md §5.2）

## A+ 怎么选

三个样本里取**中位数样本**：跟另外两个平均最像的那一份。
不用再调一次模型来挑 —— 那会多引入一个变量，而且挑的那个模型也是同一个。

## 谁来判

脚本只负责把三份方案摆齐、算出差异。**「哪一份真能用」由人判**，
所以脚本自己不写结论。

跑法：
    python scripts/ab_compare.py --case P1_water_leak_money --out docs/AB对照
"""

from __future__ import annotations

import argparse
import difflib
import json
import pathlib
import sys
import time
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ai"))

from app.llm import MaaSClient, parse_json  # noqa: E402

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


# ── A：一次直出 ─────────────────────────────────────────────────────

SYS_ONESHOT = """你是人民调解员。下面是案情和双方当事人的情况。

请给出一份**能直接摆上桌的调解方案**：逐条写，每条都是可执行的具体动作
（谁、做什么、多少钱、多少天）。不要写「双方各退一步」「妥善处理」这种空话。

只输出 JSON：
{"plan": [{"clause_id": "1", "text": "…"}], "why": "为什么这么定，一两句"}"""


def _parties_text(case: dict) -> str:
    out = []
    for p in case["parties"]:
        life = "、".join(p.get("life_situation") or []) or "（未填）"
        out.append(f"- {p['role']}：{p['name']}（生活状况：{life}）")
        out.append(f"  公开立场：{p.get('position') or '（未填）'}")
        out.append(f"  调解员判断的底线：{p.get('bottom_line') or '（未填）'}")
    return "\n".join(out)


def one_shot(client: MaaSClient, case: dict) -> dict:
    user = (f"案情：\n{case['summary']}\n\n当事人：\n{_parties_text(case)}\n\n"
            "请输出方案。")
    raw = client.chat(SYS_ONESHOT, user, temperature=0.7, max_tokens=1400)
    data = parse_json(raw)
    plan = [{"clause_id": str(c.get("clause_id", i)), "text": str(c.get("text", ""))}
            for i, c in enumerate(data.get("plan") or [], start=1) if c.get("text")]
    if not plan:
        raise SystemExit("A 臂没有产出条款")
    return {"plan": plan, "why": data.get("why", "")}


def _text(plan: list[dict]) -> str:
    return "\n".join(c["text"] for c in plan)


def medoid(samples: list[dict]) -> tuple[dict, int, list[float]]:
    """三份里取跟另外两份平均最像的那份 —— 中位数样本。"""
    texts = [_text(s["plan"]) for s in samples]
    scores = []
    for i in range(len(texts)):
        sims = [difflib.SequenceMatcher(None, texts[i], texts[j]).ratio()
                for j in range(len(texts)) if j != i]
        scores.append(sum(sims) / len(sims))
    best = max(range(len(scores)), key=lambda i: scores[i])
    return samples[best], best, [round(s, 3) for s in scores]


# ── B：跑预演 ───────────────────────────────────────────────────────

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
        "zopa": rec.get("zopa") or [],
        "unresolved": rec.get("unresolved") or [],
        "next_move": rec.get("next_move", ""),
        "turns": len(done["turns"]),
    }


# ── 差异 ────────────────────────────────────────────────────────────

def clause_diff(a: list[dict], b: list[dict]) -> list[str]:
    """B 相对 A 多了什么。按条比对，只说**新增或改写**的那些。"""
    out = []
    for c in b:
        best = max((difflib.SequenceMatcher(None, c["text"], x["text"]).ratio()
                    for x in a), default=0.0)
        if best < 0.75:
            out.append(c["text"])
    return out


# ── 报告 ────────────────────────────────────────────────────────────

def report(title: str, a: dict, ap: dict, ap_idx: int, ap_scores: list[float],
           b: dict) -> list[str]:
    out = [f"## {title}", ""]

    def block(name: str, item: dict):
        out.append(f"### {name}")
        for c in item["plan"]:
            out.append(f"{c['clause_id']}. {c['text']}")
        if item.get("why"):
            out.append("")
            out.append(f"> {item['why']}")
        out.append("")

    block("A · 一次直出", a)
    block(f"A+ · 采样 3 次取中位数（选的是第 {ap_idx + 1} 份；"
          f"三份的平均相似度 {' / '.join(f'{s:.0%}' for s in ap_scores)}）", ap)
    block("B · 跑完对抗预演", b)

    sim = difflib.SequenceMatcher(None, _text(a["plan"]), _text(b["plan"])).ratio()
    out.append(f"**A 与 B 的文本相似度：{sim:.0%}**"
               f"（低说明 B 真的改了，不是换个说法）")
    out.append("")

    new = clause_diff(a["plan"], b["plan"])
    out.append(f"**B 比 A 多出来的条款（{len(new)} 条）**")
    if new:
        for t in new:
            out.append(f"- {t}")
    else:
        out.append("- （没有新条款，B 相对 A 只是改写）")
    out.append("")

    if b["zopa"]:
        out.append("**预演里挖出来的接受区间**")
        out.append("")
        out.append("| 争点 | 甲方最低 | 乙方最多 | 重合 |")
        out.append("|---|---|---|---|")
        for z in b["zopa"]:
            out.append(f"| {z['issue']} | {z['a_needs']} | {z['b_offers']} | {z['overlap']} |")
        out.append("")

    if b["unresolved"]:
        out.append("**还没解决的**")
        for u in b["unresolved"]:
            out.append(f"- {u}")
        out.append("")

    if b["next_move"]:
        out.append(f"**下一步**：{b['next_move']}")
        out.append("")

    out.append("---")
    out.append("")
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--case", action="append", required=True)
    ap.add_argument("--rounds", type=int, default=3)
    ap.add_argument("--samples", type=int, default=3, help="A+ 采几次")
    ap.add_argument("--out", default="docs/AB对照")
    args = ap.parse_args()

    client = MaaSClient.from_env(ROOT / ".env")
    md = [
        "# A / A+ / B 对照",
        "",
        "> **A** 同模型一次直出 · **A+** 采样多次取中位数（算力匹配对照）· "
        "**B** 拿 A 的初稿跑对抗预演后由分析师出方案",
        ">",
        "> ⚠️ 脚本只负责把三份摆齐、算差异。**哪份真能用由人判**，这里不写结论。",
        "> 生成脚本：`scripts/ab_compare.py`",
        "",
        "---",
        "",
    ]
    raw_all = []
    t0 = time.time()
    calls = 0

    for case_id in args.case:
        case = call("GET", f"/cases/{case_id}")
        print(f"\n[{case['title']}]")

        print("  A  …", end="", flush=True)
        a = one_shot(client, case)
        calls += 1
        print(f" {len(a['plan'])} 条")

        print(f"  A+ …{args.samples} 次采样", end="", flush=True)
        samples = [one_shot(client, case) for _ in range(args.samples)]
        calls += args.samples
        best, idx, scores = medoid(samples)
        print(f"，取第 {idx + 1} 份（{len(best['plan'])} 条）")

        print("  B  …跑预演", end="", flush=True)
        b = run_b(case_id, a["plan"], args.rounds)
        calls += args.rounds * len(case["parties"]) + 1
        print(f" {len(b['plan'])} 条，{b['turns']} 句")

        md += report(case["title"], a, best, idx, scores, b)
        raw_all.append({"case_id": case_id, "title": case["title"],
                        "A": a, "A_plus": {"chosen": best, "index": idx,
                                           "scores": scores, "samples": samples},
                        "B": b})

    md.insert(2, f"总耗时 {time.time() - t0:.1f} 秒，模型调用 {calls} 次。\n")

    with open(args.out + ".md", "w", encoding="utf-8") as f:
        f.write("\n".join(md))
    with open(args.out + ".json", "w", encoding="utf-8") as f:
        json.dump(raw_all, f, ensure_ascii=False, indent=2)
    print(f"\n报告：{args.out}.md")
    print(f"原始：{args.out}.json")


if __name__ == "__main__":
    main()
