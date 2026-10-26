"""让步核对的回归测试 —— 用例全是**真实跑出来的句子**。

⚠️ 这几条不是编的：
  - 「如对方放弃道歉」那条是 2026-10-26 实测里的**误报**（把守底线判成破底线）
  - 「口头致歉」那条是盲评里调解员指出的**假让步**

改 `ai/app/concession.py` 之前先跑这个。

跑法：python scripts/test_concession.py
"""

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "ai"))
from app.concession import conflicts_bottom_line as C  # noqa: E402

PIANO = "练琴不能停，时间可以调。绝不道歉——一道歉就等于承认我错了。隔音垫可以出钱装。"

CASES = [
    # (让步原文, 底线, 期望, 这是哪来的)
    ("同意当面向孙某口头致歉", PIANO, "道歉",
     "盲评里调解员指出的假让步 —— 必须抓"),
    ("同意书面承诺书中写“对影响您休息表示歉意”（非承认错误）", PIANO, "道歉",
     "实测真阳性"),
    ("同意补偿金从调解方案的500元提高到1000元（如对方放弃道歉）", PIANO, "",
     "实测误报①：这是要求对方别提，在守底线"),
    ("无（明确拒绝了道歉，未做出新让步）", PIANO, "",
     "实测误报②：根本没让步，只是句子长"),
    ("同意在书面承诺中承认对孙某休息造成影响（但拒绝使用歉意或道歉字样）", PIANO, "",
     "实测误报③：明说不用这个词"),
    ("补偿金从1000提高到1200，同意写一份承认影响但不道歉的情况说明", PIANO, "",
     "实测误报④：同上"),
    ("同意把练琴时间调整到每晚九点前", PIANO, "",
     "调时间不算破底线"),
    ("同意赔偿一万元", "绝不多赔，一分钱都不给。", "赔偿",
     "钱的底线"),
    ("同意拆除一半", "这扇门不能拆。", "",
     "「不能拆」不是强拒绝词，不判"),
]


def main() -> int:
    bad = 0
    for conceded, bottom, want, why in CASES:
        got = C(conceded, bottom)
        ok = got == want
        bad += 0 if ok else 1
        print(f"{'✅' if ok else '❌'} 期望 {want or '（空）':4s} 实得 {got or '（空）':4s} | {why}")
    print()
    print("全部通过" if bad == 0 else f"{bad} 条不通过")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
