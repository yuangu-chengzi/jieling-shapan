"""把调解员的盲评答案换算成各实验臂的成绩。

⚠️ 手数容易错：要先按对照表把「方案几号」翻回 A/A+/B，再分题统计。
   这一步写死成代码，改答案只要改下面的 ANSWERS。

跑法：python scripts/score_blind.py
"""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

# 调解员 2026-10-26 的原始答案：案子号 → (Q1 选了几号, Q2 几号, Q3 几号)
# 0 表示「都不用」或没答
ANSWERS = {
    1: (1, 2, 3),
    2: (2, 3, 2),
    3: (3, 1, 3),
    4: (3, 2, 1),
    5: (3, 1, 3),
    6: (3, 1, 1),
}

GATE_N = 5      # 闸门：至少 5 个案子参与
GATE_WIN = 3    # 其中至少 3 个案子选 B


def load_key(path: str = "docs/盲评对照表.md") -> dict[tuple[int, int], str]:
    txt = Path(path).read_text(encoding="utf-8")
    return {(int(m.group(1)), int(m.group(2))): m.group(3)
            for m in re.finditer(r"案子 (\d+) .*?方案 (\d) → \*\*(.+?)（", txt)}


def main() -> None:
    key = load_key()

    print("## 逐案换算\n")
    print("| 案子 | Q1 能上桌 | Q2 会打回 | Q3 想不到 |")
    print("|---|---|---|---|")
    q = {1: [], 2: [], 3: []}
    for ci in sorted(ANSWERS):
        cells = []
        for qi in (1, 2, 3):
            n = ANSWERS[ci][qi - 1]
            arm = key.get((ci, n), "—") if n else "都不用"
            q[qi].append(arm)
            cells.append(arm)
        print(f"| {ci} | {cells[0]} | {cells[1]} | {cells[2]} |")

    print("\n## 汇总\n")
    names = {"A": "A 一次直出", "A+": "A+ 采样取中位数", "B": "B 跑完预演"}
    for qi, label in ((1, "Q1 愿意直接摆上桌"), (2, "Q2 最可能被打回"),
                      (3, "Q3 有想不到的一条")):
        c = Counter(q[qi])
        detail = " / ".join(f"{names[a]} {c[a]}" for a in ("A", "A+", "B") if c[a])
        print(f"- **{label}**：{detail}")

    print("\n## 闸门\n")
    wins = Counter(q[1]).get("B", 0)
    n = len(ANSWERS)
    print(f"B 被选为「能直接上桌」：**{wins}/{n} 案**"
          f"（闸门：{GATE_N} 案里至少 {GATE_WIN} 案）")
    print("\n**通过**" if wins >= GATE_WIN and n >= GATE_N else "\n**未通过**")


if __name__ == "__main__":
    main()
