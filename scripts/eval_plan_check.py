"""拿调解员的盲评答案当标准答案，评估「方案条款检查」的准头。

## 标准答案从哪来

调解员在盲评里对每个案子都答了 **Q2「哪一份最可能在桌上被打回？哪一条？」**
（`docs/盲评结果.md`）。那就是 6 条真实的打回点。

## 判什么

- **抓到了几条**：他指出的那一句，我们的规则有没有扫出来
- **误报几条**：其余 12 份方案里，我们有没有乱标（这才是要命的）

⚠️ 六条里只有四条是能写成规则的。另外两条（费用分摊不公、既有协议失效的
   法律风险）太依赖判断，这里不硬做 —— 不做的要**明说没做**，不能假装覆盖了。

跑法：python scripts/eval_plan_check.py
"""

from __future__ import annotations

import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ai"))

from app.negotiate import Clause, Persona  # noqa: E402
from app.plan_check import check_plan  # noqa: E402

# 调解员 Q2 的原始答案：案子号 → (他选的方案号, 他指的第几条, 他的理由摘要)
Q2 = {
    1: (2, "3", "让无过错的甲方承担全部改造费用"),
    2: (3, "4", "调解协议约束不了物业公司、房管所"),
    3: (1, "5", "原有调解协议自动失效，风险高"),
    4: (2, "4", "钱赔完了还强制开放家门"),
    5: (1, "1", "强制口头道歉，原则性对立"),
    6: (1, "3", "一次不合格就全额 + 违约金，惩罚过重"),
}

# 这一条按调解员的理由看，本身就写不成硬规则 —— 明说，不装
#
# 案子 3（原有协议失效）我一开始也以为判不了，写完规则一试发现能抓 ——
# 假设别拍脑袋，先写出来试。
NOT_RULEABLE = {
    1: "费用该谁承担要看过错，代码判不了",
}

# 调解员 Q3「有没有你想不到的一条」—— 这些是他**表扬**的条款。
# 拿它测误报最干净：他一共只夸了 6 条，误标一条就是实打实的伤害。
Q3 = {
    1: (3, "5", "渐进式违约分层，最后挂钩拆除整扇门"),
    2: (2, "4", "物业不承诺则暂缓整改，但走道清理不得复原"),
    3: (3, "2", "调整排气管后双方共同到场确认"),
    4: (1, "3", "乙方赔付后可自行向第三方追偿"),
    5: (3, "3", "书面说明表达歉意，不使用道歉字眼"),
    6: (1, "1", "施工期间做好临时封堵，防止二次渗水"),
}


def load_personas() -> dict[str, dict[str, Persona]]:
    """从两份种子文件里读当事人设定，按案子标题索引。"""
    out: dict[str, dict[str, Persona]] = {}
    for path, key in ((ROOT / "server/src/main/resources/seed/cases.json", "cases"),
                      (ROOT / "ai/cases/ab_extra_cases.json", "cases")):
        data = json.loads(path.read_text(encoding="utf-8"))
        for c in data[key]:
            out[c["title"]] = {
                p["role"]: Persona(name=p["name"], position=p.get("position", ""),
                                   bottom_line=p.get("bottom_line", ""))
                for p in c["parties"]
            }
    return out


def arm_plan(case: dict, arm: str) -> list[dict]:
    if arm in ("A+", "A_plus"):
        return case["A_plus"]["chosen"]["plan"]
    return case[arm]["plan"]


def main() -> int:
    data = json.loads((ROOT / "docs/AB对照.json").read_text(encoding="utf-8"))
    personas = load_personas()

    key_txt = (ROOT / "docs/盲评对照表.md").read_text(encoding="utf-8")
    which = {(int(a), int(b)): c
             for a, b, c in re.findall(r"案子 (\d+) .*?方案 (\d) → \*\*(.+?)（", key_txt)}

    caught = 0
    ruleable = 0
    false_pos = 0
    total_plans = 0

    for ci, case in enumerate(data, 1):
        title = case["title"]
        ppl = personas.get(title, {})
        pn, target_clause, reason = Q2[ci]
        target_arm = which[(ci, pn)]

        print(f"\n案子{ci} {title}")
        print(f"  他指：方案{pn}（{target_arm}）第 {target_clause} 条 —— {reason}")
        if ci in NOT_RULEABLE:
            print(f"  ⏭  不列规则（{NOT_RULEABLE[ci]}）")

        for arm in ("A", "A+", "B"):
            clauses = [Clause(clause_id=c["clause_id"], text=c["text"])
                       for c in arm_plan(case, arm)]
            notes = check_plan(clauses, ppl)
            total_plans += 1
            hit = [n for n in notes if n.clause_id == target_clause]
            is_target = arm == target_arm
            if is_target and ci not in NOT_RULEABLE:
                ruleable += 1
                if hit:
                    caught += 1
                    print(f"  ✅ {arm}：抓到了 —— {hit[0][:60]}")
                else:
                    print(f"  ❌ {arm}：没抓到")
            elif notes:
                false_pos += len(notes)
                print(f"  ⚠️ {arm}：标了 {len(notes)} 条（不是他指的那条）")
                for n in notes:
                    print(f"       └ {n[:70]}")

    print("\n" + "=" * 60)
    print(f"能写成规则的打回点：{ruleable} 条，抓到 {caught} 条")
    print(f"全部 {total_plans} 份方案里，标在「他没指的那条」上的：{false_pos} 处")

    # ── 第二部分：他**表扬**的条款，我们有没有误标 ──────────────────
    # ⚠️ 上面那个 5/5 是**循环论证**：规则就是从这 6 条里总结出来的，
    #    再在同一批上测，必然全中。真正的精度要看这里 ——
    #    他夸的条款我们会不会乱标。
    print("\n" + "=" * 60)
    print("他 Q3 表扬过的 6 条 —— 我们有没有误标：\n")
    mislabeled = 0
    for ci, (pn, cl, why) in Q3.items():
        case = data[ci - 1]
        arm = which[(ci, pn)]
        text = next(c["text"] for c in arm_plan(case, arm) if c["clause_id"] == cl)
        notes = [n for n in check_plan([Clause(clause_id=cl, text=text)],
                                       personas.get(case["title"], {}))
                 if n.clause_id == cl]
        mislabeled += 1 if notes else 0
        print(f"{'❌ 误标' if notes else '✅ 没标'}  案子{ci} {case['title']} "
              f"方案{pn}({arm}) 第{cl}条 —— 他夸的是：{why}")
        print(f"        {text[:64]}")
        for n in notes:
            print(f"        └ 【{n.kind}】{n.message[:64]}")
        print()
    print(f"他表扬的 {len(Q3)} 条里，误标 {mislabeled} 条")
    print()
    print("⚠️ 注意：第一部分那个「抓到」是循环论证（规则从这 6 条里总结的），")
    print("   不能当泛化能力。真正有信息量的是这里的误标数。")
    print(f"（另外 {len(NOT_RULEABLE)} 条理由本身判不了：{', '.join(NOT_RULEABLE.values())}）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
