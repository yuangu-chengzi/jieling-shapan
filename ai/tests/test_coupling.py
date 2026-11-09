# -*- coding: utf-8 -*-
"""争点绑定：检测对不对，以及**生成的文字会不会把 markdown 星号漏给用户**。

第二条是这次复评才发现的：`coupling_note` 里原来写着 `**疑似绑定**`，
而这个字符串是直接显示给调解员的 —— 界面上不渲染 markdown，
星号会原样露出来。这个坑项目已经踩过五次（模板、弹窗、Python 各一次），
所以这里用**运行时**跑一遍，不只扫源码。

跑法：python ai/tests/test_coupling.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.coupling import apply_couplings, detect
from app.schema import (Analysis, CaseContext, IssueRef, IssueStatus,
                        SurfaceDemand)

CTX = CaseContext(case_id="t_coupling", summary="楼上练琴噪声",
                  payer="赵某", receiver="孙某", parties=["孙某", "赵某"])

#: 案子 5 的口语版：一方「道歉必须做到 / 钱好说」，另一方「道歉不可能 / 钱没问题」
SUN = Analysis(
    surface_demand=SurfaceDemand(literal_demand="要当面道歉", axis="情绪轴",
                                 evidence="我要他当面道歉"),
    issues=[
        IssueRef(issue_code="apology", stance="要", negotiability="红线",
                 quote="我要他当面道歉，这个必须做到", surface="道歉"),
        IssueRef(issue_code="money", stance="要", negotiability="开价",
                 quote="赔偿我只要两千，这个好说", surface="两千"),
    ])
ZHAO = Analysis(
    surface_demand=SurfaceDemand(literal_demand="不道歉", axis="情绪轴",
                                 evidence="道歉？不可能"),
    issues=[
        IssueRef(issue_code="apology", stance="不要", negotiability="红线",
                 quote="道歉？不可能", surface="不道歉"),
        IssueRef(issue_code="money", stance="不要", negotiability="开价",
                 quote="赔偿两千我可以给，这个没问题", surface="两千"),
    ])


def _run():
    couplings = detect([("孙某", SUN), ("赵某", ZHAO)], CTX)
    issues = [
        IssueStatus(issue_code="apology", label="道歉/尊重", status="原则性对立",
                    reason="两边都划了红线"),
        IssueStatus(issue_code="money", label="金额/补偿", status="有解",
                    reason="两边都是两千"),
    ]
    apply_couplings(issues, couplings, CTX)
    return couplings, {i.issue_code: i for i in issues}


def test_detects_money_depends_on_apology():
    """案子 5：一边对道歉划红线、一边对钱给可谈姿态 → 应报 money<-apology。"""
    couplings, _ = _run()
    pairs = {(c.blocker, c.dependent) for c in couplings}
    assert ("apology", "money") in pairs, f"没检测到绑定：{pairs}"


def test_status_is_not_downgraded():
    """**绑定不改状态。**

    调解员对「金额=有解」勾了同意；降级等于作废他的判断。
    只标出来 + 给一句要问的话，才是不越权。
    """
    _, by = _run()
    assert by["money"].status == "有解"


def test_confirm_question_never_says_bound():
    """**问句里一个字都不许提「绑定」。**

    2026-11-09 调解员否掉了第一版：「现场不能用这么干、像问卷式的提问……
    直白的绑定提问容易让当事人立刻警觉、把原本可松动的立场锁死。」

    所以只能用假设句：「如果最后 A 谈不成，B 还按现在说的算吗？」
    """
    _, by = _run()
    q = by["money"].confirm_question
    assert q.rstrip().endswith(("？", "?")), q
    for bad in ("绑在一起", "绑定", "是不是绑"):
        assert bad not in q, f"问句里出现了「{bad}」：{q}"
    assert "如果" in q, "必须是假设句，不是选择题"


def test_ask_caution_warns_about_side_effect():
    """提问本身会把「可以绑死」这个念头递给当事人 —— 必须提醒。

    调解员原话：「提问本身就有『提醒当事人可以把两件事绑死』的副作用，
    所以话术一定要轻量化，不要强化绑定思维。」
    """
    _, by = _run()
    c = by["money"].ask_caution or ""
    assert "别照念" in c or "轻" in c, c
    assert "绑" in c, "得说清是哪来的副作用"


def test_no_markdown_in_generated_text():
    """生成给用户看的字段里，不许出现 markdown 记号。

    真事：`coupling_note` 原写「**疑似绑定**」，界面上会原样显示星号。
    """
    _, by = _run()
    for code, issue in by.items():
        for field in ("coupling_note", "impact", "confirm_question",
                      "when_to_ask", "ask_caution"):
            v = getattr(issue, field, None) or ""
            assert "**" not in v, f"{code}.{field} 里有 markdown：{v[:60]}"
            assert "`" not in v, f"{code}.{field} 里有反引号：{v[:60]}"


# ── 简单 runner ─────────────────────────────────────────────────────

def _run_all() -> int:
    tests = [(n, f) for n, f in sorted(globals().items())
             if n.startswith("test_") and callable(f)]
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print(f"  PASS  {name}")
        except AssertionError as exc:
            failed += 1
            print(f"  FAIL  {name}  {exc}")
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print(f"  ERROR {name}  {type(exc).__name__}: {exc}")
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(_run_all())
