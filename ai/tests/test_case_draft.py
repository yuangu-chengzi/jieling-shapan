# -*- coding: utf-8 -*-
"""助手建案子：把模型输出规整成「能落库」的样子。

这里**不调模型** —— `_norm` 是纯函数，专门对付模型的三类毛病：

1. 说 `ready: true`，可字段根本不全（两方没名字、摘要就一句话）
2. 把当事人的**私下底线**替调解员编出来（这是最危险的，见模块说明）
3. 一次列七条问题，用户不想填

跑法：python ai/tests/test_case_draft.py
"""

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from app.case_draft import DraftOut, DraftParty, _norm  # noqa: E402


def _d(**kw) -> DraftOut:
    base = dict(ready=True, questions=[], title="楼上漏水", summary="",
                parties=[DraftParty(role="甲方", name="张某", position="要求修"),
                         DraftParty(role="乙方", name="李某", position="愿修")])
    base.update(kw)
    return DraftOut(**base)


def main() -> int:
    bad = 0

    def check(name, got, want):
        nonlocal bad
        ok = got == want
        bad += 0 if ok else 1
        print(f"{'✅' if ok else '❌'} {name}"
              + ("" if ok else f" —— 期望 {want!r}，实得 {got!r}"))

    long_summary = "张某和李某是上下楼邻居，李家卫生间渗水把张家天花板泡了，" \
                   "两家就修复费用谈了几次没谈拢，现在张某要求修复并赔偿。"

    # ① 信息齐了：模型说 ready，就让它 ready
    d = _norm(_d(summary=long_summary))
    check("信息齐 → ready", d.ready, True)
    check("信息齐 → 没有多余问题", d.questions, [])

    # ② 模型说 ready 但两方缺名字 → **不信它**，按字段重判
    d = _norm(_d(summary=long_summary,
                 parties=[DraftParty(role="甲方", name="张某"),
                          DraftParty(role="乙方", name="")]))
    check("缺一方名字 → 不算 ready", d.ready, False)
    check("缺名字 → 问称呼", any("称呼" in q for q in d.questions), True)

    # ③ 摘要太短 → 追问事情经过
    d = _norm(_d(summary="楼上漏水"))
    check("摘要太短 → 不算 ready", d.ready, False)
    check("摘要太短 → 问经过", any("经过" in q for q in d.questions), True)

    # ④ 一次最多问两个 —— 列七条没人填
    d = _norm(_d(summary="", title="", parties=[],
                 questions=["问题一", "问题二", "问题三"]))
    check("问题上限 2 条", len(d.questions) <= 2, True)

    # ⑤ 底线永远是空 —— 模型编了也要抹掉
    d = _norm(_d(summary=long_summary,
                 parties=[DraftParty(role="甲方", name="张某", bottom_line="至少 5000"),
                          DraftParty(role="乙方", name="李某", bottom_line="最多 1000")]))
    check("底线被清空", [p.bottom_line for p in d.parties], ["", ""])

    # ⑥ 字段齐了但模型说 ready=false → 给用户一个能点的下一步
    d = _norm(_d(ready=False, summary=long_summary))
    check("字段齐 → 仍然放行", d.ready, True)

    # ⑦ 占位草稿：用户只说「我想调解个纠纷」，模型很诚实地填了「待补充」
    #    —— 那种不能当 ready，否则会建出一个叫「待补充」的案子（实测）
    d = _norm(_d(title="待补充：纠纷基本情况",
                 summary="调解员表示想调解一个纠纷，但尚未说明双方是谁、因何事争议。",
                 parties=[DraftParty(role="甲方", name="待补充"),
                          DraftParty(role="乙方", name="待补充")]))
    check("占位草稿 → 不算 ready", d.ready, False)
    check("占位草稿 → 标题清空", d.title, "")

    # ⑧ 标题空但摘要够 → 用摘要开头兜一个
    d = _norm(_d(title="", summary=long_summary))
    check("标题兜底", bool(d.title), True)

    print()
    print("全部通过" if bad == 0 else f"{bad} 条不通过")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
