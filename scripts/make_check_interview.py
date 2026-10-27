"""生成「方案体检」的访谈材料。

## 为什么要生成而不是直接给界面

如果一上来就让他看着红框评，他八成会顺着说"这个提示挺准的"——
那是**锚定**，问不出真话。

正确顺序是：**先让他自己标哪条会打回，再亮工具的结果，最后对照**。
所以材料要分两页：第一页只有方案和空白，第二页才是工具标了什么。

## 挑这三个案子的理由

- **防水**：工具会标「一次不合格付全额 + 违约金」—— 这是他盲评里亲手指出的
- **隔断门**：工具会标「居委会须 2 小时到场」，**但同一句他也夸过**
  （夸的是"渐进式违约分层"）—— 专门测「标到好设计旁边的坏细节」他烦不烦
- **练琴**：工具会标「书面说明深感抱歉」，而**这条他明确表扬过** ——
  这是已知的误报风险，专门测会不会误伤

三个案子一个真阳性、一个半对、一个已知误报。比例够真实。

跑法：python scripts/make_check_interview.py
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

# 默认是**第一轮**用的三个案子（2026-10-27）。
# 第二轮换 `--src` + `--pick`，别改这里。
PICKS = [
    ("防水修复", "B", "工具会标『一次不合格付全额 + 违约金』——他盲评里亲手指过"),
    ("隔断门与门锁", "B", "工具会标『居委会须 2 小时到场』——同一句他还夸过『渐进式违约分层』"),
    ("练琴噪音", "A+", "工具会标『书面说明深感抱歉』——而他明确表扬过这条"),
]


def load_personas() -> dict[str, dict[str, Persona]]:
    out: dict[str, dict[str, Persona]] = {}
    for p in (ROOT / "server/src/main/resources/seed/cases.json",
              ROOT / "ai/cases/ab_extra_cases.json"):
        for c in json.loads(p.read_text(encoding="utf-8"))["cases"]:
            out[c["title"]] = {
                x["role"]: Persona(name=x["name"], position=x.get("position", ""),
                                   bottom_line=x.get("bottom_line", ""))
                for x in c["parties"]
            }
    return out


def main() -> None:
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default="docs/AB对照.json", help="AB 对照结果 JSON")
    ap.add_argument("--pick", help='换案子时用，格式 "标题:B,标题:A+,..."')
    ap.add_argument("--out", default="docs/体检访谈材料.md")
    args = ap.parse_args()

    picks = PICKS
    if args.pick:
        # 换案子时的统一说明：这一批规则没见过，所以是真正的留出测试
        picks = [(t.split(":")[0], t.split(":")[1], "全新的案子 —— 规则从没见过它")
                 for t in args.pick.split(",")]

    data = {c["title"]: c for c in
            json.loads((ROOT / args.src).read_text(encoding="utf-8"))}
    ppl = load_personas()

    page1 = [
        "# 方案体检 · 访谈材料（第一页：只给方案，别给提示）",
        "",
        "> 给他看这一页。**先别说是哪个 AI 写的、更别说工具有没有标。**",
        "",
        "每个案子下面：请在您觉得**摆上桌会被打回**的条款前面打 ✗，",
        "在您觉得特别漂亮、一般人想不到的条款前面打 ★。",
        "",
        "---",
        "",
    ]
    page2 = [
        "# 工具标了什么（第二页：等他标完再看）",
        "",
        "> 他先把自己标的报出来，再翻到这页对照。**顺序不能反。**",
        "",
        "---",
        "",
    ]

    for title, arm, why in picks:
        case = data[title]
        plan = (case["A_plus"]["chosen"]["plan"] if arm == "A+"
                else case[arm]["plan"])

        page1 += [f"## {title}", ""]
        for c in plan:
            page1.append(f"　{c['clause_id']}. {c['text']}")
            page1.append("")
        page1 += ["　✗ 哪几条：______________________", "",
                  "　★ 哪几条：______________________", "",
                  "---", ""]

        findings = check_plan(
            [Clause(clause_id=c["clause_id"], text=c["text"]) for c in plan],
            ppl.get(title, {}))

        page2 += [f"## {title}", "", f"*（挑它的原因：{why}）*", ""]
        if findings:
            for f in findings:
                page2.append(f"- 【{f.kind}】{f.message}")
        else:
            page2.append("- （工具没标出问题）")
        page2.append("")

    page2 += [
        "---",
        "",
        "## 他标完之后问这四个问题",
        "",
        "1. **工具标的这几条，你同意吗？** 哪条同意、哪条不同意，为什么。",
        "2. **你标的 ✗ 里，工具没标的有哪几条？** —— 这是漏报，比误报更值得记。",
        "3. **工具标到的，有没有恰好是你觉得写得好的那条？** —— 这是误伤，最要命。",
        "4. **手上就这一份方案的话，看到这个提示你会不会改？改哪一条？** —— 行为，不是评价。",
        "5. **警告分成三类：会被打回 / 写了也没用 / 要先确认。这个分法符合你的直觉吗？**",
        "   有没有哪一种问题不属于这三类、应该另开一类？",
        "",
        "> 第 4 题最重要。前面三题问的是他**怎么看**，这一题问的是他**会不会用**。",
        "> 第 5 题是这一版新加的：上一轮他把两类问题混着答，才逼出这个分类。",
        "> 如果他又说了第四类，那就是下一版要补的。",
        "",
        "## 记录要点",
        "",
        "- 他打 ✗ 的条款号，和工具标的条款号，列出来对一下",
        "- 误报 / 漏报各几条",
        "- 第 4 题他说的具体动作（改了哪条、怎么改）",
        "- 他有没有主动说「这个我也知道」（说明这条没信息量）",
    ]

    (ROOT / args.out).write_text("\n".join(page1) + "\n\n\n"
                                            + "\n".join(page2), encoding="utf-8")
    print(f"已生成 {args.out}")
    print("第一页给调解员看，第二页等他标完再翻。")


if __name__ == "__main__":
    main()
