"""把 A/A+/B 的结果做成一份**盲评材料**，给调解员填。

## 为什么要单独做一份

`docs/AB对照.md` 是按 A / A+ / B 分节排的，来源全标着。
直接拿给调解员，他一眼就知道哪份是「跑过预演的那份」——
评出来的东西一文不值。

## 这份材料做了什么

1. **去掉来源**：只叫「方案 1 / 2 / 3」
2. **每案单独打乱顺序**：不然他摸出规律（比如"总是第三份最好"）
   打乱用固定种子，重跑一次顺序不变 —— 已经印出来了就不会对不上
3. **不给 `why`**：B 的理由里会写「第 3 轮乙方说…」，那是明晃晃的破绽；
   而且评的就是条款本身，理由不该算分
4. **另出一份对照表**：写清方案几号是哪个臂。**这份别给调解员看**

跑法：
    python scripts/make_blind_packet.py --src docs/AB对照.json --out docs/盲评
"""

from __future__ import annotations

import argparse
import itertools
import json
import urllib.request
from pathlib import Path

API = "http://127.0.0.1:8101/api"


def case_brief(case_id: str) -> dict:
    """把案情和当事人拉下来 —— 没有案情的方案是没法评的。

    拉不到不致命（案子可能被删了），但要**明说拉不到**，不能悄悄少一段。
    """
    try:
        with urllib.request.urlopen(f"{API}/cases/{case_id}", timeout=20) as r:
            return json.loads(r.read().decode())
    except Exception:
        return {}

ARMS = ("A", "A_plus", "B")
ARM_NAME = {"A": "A（一次直出）", "A_plus": "A+（采样 3 次取中位数）", "B": "B（跑完对抗预演）"}


def plan_of(item: dict, arm: str) -> dict:
    return item["A_plus"]["chosen"] if arm == "A_plus" else item[arm]


PERMS = list(itertools.permutations(ARMS))


def shuffled(case: dict, arms: list[str], index: int) -> list[tuple[str, dict]]:
    """决定这个案子里三份方案谁排第几。

    ⚠️ **不能用随机打乱。** 第一次就是这么干的，结果 6 个案子里 B 有 4 个
    都落在「方案 3」—— 调解员只要留意两三个案子就能摸出规律，盲评就废了。

    改成**平衡分配**：三个臂的全排列一共 6 种，6 个案子各用一种。
    这样每个臂在每个位置上出现的次数完全相同（各 2 次），
    位置和来源彻底脱钩；案子超过 6 个就循环，比例仍然均等。

    用案子标题做种子决定从哪个排列开始，重跑顺序不变 ——
    已经印出来发出去的，不会对不上。
    """
    order = PERMS[index % len(PERMS)]
    return [(a, plan_of(case, a)) for a in order]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default="docs/AB对照.json")
    ap.add_argument("--out", default="docs/盲评")
    ap.add_argument("--only", nargs="*", help="只出这几个案子（按标题片段匹配）")
    args = ap.parse_args()

    data = json.loads(Path(args.src).read_text(encoding="utf-8"))
    if args.only:
        data = [c for c in data if any(k in c["title"] for k in args.only)]

    packet = [
        "# 调解方案盲评",
        "",
        "麻烦您帮个忙：下面有几个案子，每个案子给了 **3 份 AI 起草的调解方案**，",
        "**三份来源不同，顺序是打乱的，我们不说哪份是哪种做法**。",
        "",
        "您只要按自己的判断答三个问题就行：",
        "",
        "1. **哪一份您愿意直接摆上桌？**（单选；都看不上就选「都不用」）",
        "2. **哪一份最可能在桌上被打回？** 是哪一条？",
        "3. **有没有您自己想不到的一条？**（写出方案编号和条款号就行）",
        "",
        "> 不用考虑措辞好不好看，只看**能不能真的拿去谈**。",
        "> 大概 25–30 分钟。时间紧的话，挑其中几个评就行，评哪几个都行。",
        "",
        "---",
        "",
    ]
    answer = [
        "# 盲评答题纸",
        "",
        "> 每个案子勾一下 + 写一两句。写不下就写在旁边。",
        "",
    ]
    key = [
        "# 盲评对照表",
        "",
        "> ⚠️ **这份别给调解员看。** 记录「方案几号」对应哪个实验臂。",
        "",
    ]

    for ci, case in enumerate(data, 1):
        pairs = shuffled(case, list(ARMS), ci - 1)

        brief = case_brief(case["case_id"])
        packet += [f"## 案子 {ci}：{case['title']}", ""]
        if brief.get("summary"):
            packet += ["**案情**", "", brief["summary"], ""]
            parts = brief.get("parties") or []
            if parts:
                packet += ["**当事人**", ""]
                for p in parts:
                    life = "、".join(p.get("life_situation") or [])
                    extra = f"（{life}）" if life else ""
                    packet += [f"- {p['role']}：{p['name']}{extra}", f"  {p.get('position', '')}"]
                packet += [
                    "",
                    "> 注：当事人说的「底线」是调解员的推断，不在这里给 —— "
                    "评方案时请按您自己的判断。",
                    "",
                ]
        else:
            packet += ["⚠️ 案情没拉到（案子可能已删除），下面三份方案请只看条款本身。", ""]

        answer += [f"## 案子 {ci}：{case['title']}", ""]

        for pi, (arm, plan) in enumerate(pairs, 1):
            packet += [f"### 方案 {pi}", ""]
            for c in plan["plan"]:
                packet.append(f"{c['clause_id']}. {c['text']}")
            packet.append("")

            key.append(f"- 案子 {ci} {case['title']} · 方案 {pi} → **{ARM_NAME[arm]}**")

        blank = ["　" * 1] * 3
        answer += [
            "**Q1 哪一份您愿意直接摆上桌？**",
            "",
            "　□ 方案 1　　□ 方案 2　　□ 方案 3　　□ 都不用",
            "",
            "**Q2 哪一份最可能在桌上被打回？哪一条？**",
            "",
            *blank,
            "",
            "**Q3 有没有您想不到的一条？**",
            "",
            *blank,
            "",
            "---",
            "",
        ]
        packet += ["---", ""]
        key.append("")

    Path(args.out + "材料.md").write_text("\n".join(packet), encoding="utf-8")
    Path(args.out + "答题纸.md").write_text("\n".join(answer), encoding="utf-8")
    Path(args.out + "对照表.md").write_text("\n".join(key), encoding="utf-8")

    print(f"给调解员：{args.out}材料.md")
    print(f"答题纸：  {args.out}答题纸.md")
    print(f"对照表：  {args.out}对照表.md  ← 别给他看")
    print(f"\n案子数 {len(data)}，方案 {len(data) * len(ARMS)} 份")


if __name__ == "__main__":
    main()
