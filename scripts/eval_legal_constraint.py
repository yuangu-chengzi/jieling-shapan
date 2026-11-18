"""新加的「撞法律强制规定」规则，拿去扫它没参与拟定的案子 —— 只看会不会误报。

## 为什么单独跑这一份

`scripts/test_concession.py` 里那 8 条用例是**我自己照着规则写的**：
规则要求「明说违建」，用例就写「未取得规划许可的搭建物予以保留」；
规则要求「通道类对象 + 占用类动作 + 许可类词」，用例就照这个拼。
**那是循环论证，只能证明代码没写错，证明不了它不会被误伤。**

真正有信息量的问题是：拿一份**别人写的、正常人的方案**扫一遍，
它会不会指着一条好条款说「这违法」。

## 三组材料

| 组 | 从哪来 | 为什么用它 |
|---|---|---|
| 留出案子 | `docs/AB对照-新案子.json` 里调解员看过的那 3 个 | 洗衣机 / 天井 / 空调外机 —— 规则拟定时看的是调解员的批评，不是这三份方案 |
| 盲评方案 | `docs/AB对照.json` 6 案 × 3 份 = 18 份 | 量够，且每份都有人工评过 |
| 他夸过的条款 | 盲评 Q3 的 6 条 | **误标一条就是实打实的伤害**，这是最干净的反例 |

## 看什么

**命中数，而不是召回。** 这三组材料里没有一条是「约定占用消防通道」或
「约定保留违建」，所以新规则**命中任何一条都是误报**。

## 已知漏报（不是 bug，写在这里免得每次都要重新解释）

天井那个案子，现实里大概率就是违法搭建，但**方案条款里没有出现
「违建 / 未取得规划许可」**，规则判不出来 —— 它只认明说的写法。
要判那种得看案情上下文，`check_plan()` 只拿得到条款。
**宁可漏，也别把合法的雨棚、防盗窗一律当违建。**

跑法：python scripts/eval_legal_constraint.py
"""

from __future__ import annotations

import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ai"))

from app.negotiate import Clause, Persona  # noqa: E402
from app.plan_check import check_legal_constraint, check_plan  # noqa: E402

# 访谈材料用的是这三份（`--pick` 里写的），别改
PICKS = {"楼上加的洗衣机": "B", "天井里的搭建": "A_plus", "外墙上的空调外机": "A_plus"}

ARMS = ("A", "A_plus", "B")


def plan_of(case: dict, arm: str) -> list[dict]:
    return case["A_plus"]["chosen"]["plan"] if arm == "A_plus" else case[arm]["plan"]


def load_personas() -> dict[str, dict[str, Persona]]:
    out: dict[str, dict[str, Persona]] = {}
    for path in (ROOT / "server/src/main/resources/seed/cases.json",
                 ROOT / "ai/cases/ab_extra_cases.json"):
        for c in json.loads(path.read_text(encoding="utf-8"))["cases"]:
            out[c["title"]] = {
                p["role"]: Persona(name=p["name"], position=p.get("position", ""),
                                   bottom_line=p.get("bottom_line", ""))
                for p in c["parties"]
            }
    return out


def scan(clauses: list[dict]) -> list:
    """只跑新规则，返回命中列表。"""
    out = []
    for c in clauses:
        f = check_legal_constraint(c["clause_id"], c["text"])
        if f:
            out.append(f)
    return out


def show(title: str, arm: str, clauses: list[dict], hits: list) -> int:
    tag = f"{title} · {arm}（{len(clauses)} 条）"
    if not hits:
        print(f"  ✅ {tag}：零命中")
        return 0
    print(f"  ❌ {tag}：命中 {len(hits)} 条")
    for c in clauses:
        for h in hits:
            if h.clause_id == c["clause_id"]:
                print(f"       第{h.clause_id}条原文：{c['text'][:60]}")
                print(f"       　└ 【{h.kind}】{h.message[:70]}")
    return len(hits)


def main() -> int:
    total = 0

    # ── 一、留出案子：访谈材料给调解员看的那三份 ────────────────────
    extra = json.loads((ROOT / "docs/AB对照-新案子.json").read_text(encoding="utf-8"))
    extra = extra["cases"] if isinstance(extra, dict) else extra
    by_title = {c["title"]: c for c in extra}

    print("=" * 64)
    print("一、留出案子（调解员看过的那三份）")
    print("=" * 64)
    for title, arm in PICKS.items():
        clauses = plan_of(by_title[title], arm)
        total += show(title, arm, clauses, scan(clauses))

    print("\n  其余六份（同案不同写法，材料里没给他看）：")
    for c in extra:
        for arm in ARMS:
            if arm == PICKS.get(c["title"]):
                continue
            clauses = plan_of(c, arm)
            total += show(c["title"], arm, clauses, scan(clauses))

    # ── 二、盲评那 18 份方案 ────────────────────────────────────────
    blind = json.loads((ROOT / "docs/AB对照.json").read_text(encoding="utf-8"))
    print("\n" + "=" * 64)
    print(f"二、盲评的 {len(blind)} 案 × 3 份（他逐条评过对错的）")
    print("=" * 64)
    for case in blind:
        for arm in ARMS:
            clauses = plan_of(case, arm)
            total += show(case["title"], arm, clauses, scan(clauses))

    # ── 三、他表扬过的 6 条 ────────────────────────────────────────
    # 直接复用 eval_plan_check 里的 Q3 和他的选案对照，免得两处各写一份又对不上
    from eval_plan_check import Q3  # noqa: E402
    import re
    key_txt = (ROOT / "docs/盲评对照表.md").read_text(encoding="utf-8")
    which = {(int(a), int(b)): c
             for a, b, c in re.findall(r"案子 (\d+) .*?方案 (\d) → \*\*(.+?)（", key_txt)}

    print("\n" + "=" * 64)
    print("三、他 Q3 明确表扬过的 6 条 ★（误标一条就是真伤害）")
    print("=" * 64)
    for ci, (pn, cl, why) in Q3.items():
        case = blind[ci - 1]
        arm = which[(ci, pn)]
        arm = "A_plus" if arm == "A+" else arm
        text = next(c["text"] for c in plan_of(case, arm) if c["clause_id"] == cl)
        hits = scan([{"clause_id": cl, "text": text}])
        total += len(hits)
        print(f"  {'❌ 误标' if hits else '✅ 没标'}  案子{ci} {case['title']} 第{cl}条"
              f" —— 他夸的是：{why}")
        print(f"        {text[:60]}")
        for h in hits:
            print(f"        └ 【{h.kind}】{h.message[:70]}")

    # ── 汇总 ──────────────────────────────────────────────────────
    print("\n" + "=" * 64)
    n_clauses = sum(len(plan_of(c, a)) for c in extra for a in ARMS)
    n_clauses += sum(len(plan_of(c, a)) for c in blind for a in ARMS) + len(Q3)
    print(f"扫了 {n_clauses} 条别人写的条款，新规则命中 {total} 条。")
    if total:
        print("⚠️ 上面每一处都要人看一眼：是真违法，还是把好条款当成了违法。")
        print("   这三组材料里本来就不该有「约定占用消防通道 / 约定保留违建」，")
        print("   所以默认按误报算。")
    else:
        print("✅ 零误报。规则按要求只认「明说违法」的写法，")
        print("   代价是漏报（见文件头「已知漏报」）。")

    # ── 附：这三份方案的完整体检结果，能不能复现访谈材料第二页 ──────
    print("\n" + "=" * 64)
    print("附：留出案子的完整体检（对照 docs/体检访谈材料-第二轮.md 第二页）")
    print("=" * 64)
    print("期望：洗衣机第2条【会被打回】/ 天井第4条【法律表述瑕疵】、")
    print("      第5条【写了也没用】/ 空调第1条【写了也没用】——共 4 条")
    ppl = load_personas()
    for title, arm in PICKS.items():
        clauses = [Clause(clause_id=c["clause_id"], text=c["text"])
                   for c in plan_of(by_title[title], arm)]
        found = check_plan(clauses, ppl.get(title, {}))
        print(f"\n  {title}（{arm}）：{len(found)} 条")
        for f in found:
            print(f"    【{f.kind}】第{f.clause_id}条 {f.message[:56]}")
    return 1 if total else 0


if __name__ == "__main__":
    sys.exit(main())
