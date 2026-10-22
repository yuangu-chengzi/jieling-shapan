# -*- coding: utf-8 -*-
"""
两个视图。

⚠️ 关键（D13）：**速览不是第二次推理，是研判的投影。**
只跑一次分析，速览由代码从 Analysis 里取字段，**一个字都不改写**。

⚠️ 另一条（D13）：**句子级不再显示"有没有解"。**
   那是争点级的判断，句子级没有资格说。
   句子级能给的最有用的一句话是：**这句话是什么性质**（开价？条件？红线？）。
"""

from __future__ import annotations

from .schema import Analysis, BriefView, CaseAssessment, Finding, IssueStatus

_CONF_ORDER = {"高": 0, "中": 1, "低": 2}

# 把"可谈性"翻成调解员看得懂的一句话
_NEGOTIABILITY_HINT = {
    "开价": "这是在开价 —— 数字可以谈，别急着还价",
    "条件": "这是在提条件 —— 找他要的那个「如果」",
    "红线": "这是红线 —— 别在这上面劝，绕过去找替代",
    "情绪表达": "这是情绪 —— 先接住，别急着谈方案",
    "已让步": "这是让步 —— 值得点出来，帮他确认自己的善意",
}


def _main_hypothesis(analysis: Analysis) -> str:
    if not analysis.hypotheses:
        return ""
    best = min(analysis.hypotheses, key=lambda h: _CONF_ORDER.get(h.confidence, 9))
    return best.hypothesis


def _warning(findings: list[Finding]) -> str | None:
    high = [f for f in findings if f.severity == "high"]
    if not high:
        return None
    return f"⚠️ 本句有 {len(high)} 处高风险问题，结论仅供参考，不要照读"


_HINT_ORDER = ["红线", "条件", "开价", "已让步", "情绪表达"]


def _sentence_hint(analysis: Analysis) -> str | None:
    """整句话给一句提示。

    这句话可能同时碰到多个争点、性质不同（比如「道歉必须，钱好说」）。
    取最需要提醒调解员的那一个 —— 红线优先，因为踩了它当场就崩。
    """
    negs = {r.negotiability for r in analysis.issues}
    for key in _HINT_ORDER:
        if key in negs:
            return _NEGOTIABILITY_HINT.get(key)
    return None


def project_brief(analysis: Analysis, findings: list[Finding]) -> BriefView:
    """把完整分析压成几行。只做取舍，不做改写。"""
    main = _main_hypothesis(analysis)
    contrary = (analysis.contrary.hypothesis if analysis.contrary
                else "（红队没找到真正相反的可能，这条不是漏了）")

    say = None
    w = analysis.suggested_wording
    if w and w.suitability == "适合直接说":
        say = w.text

    # 有高风险问题时，不给话——宁可少给，也不能给一句会炸的
    warning = _warning(findings)
    if warning:
        say = None

    return BriefView(
        main=main,
        contrary=contrary,
        say=say,
        negotiate_hint=_sentence_hint(analysis),
        warning=warning,
    )


def render_brief_md(view: BriefView) -> str:
    lines = [
        f"- **主假设**：{view.main}",
        f"- **相反的可能**：{view.contrary}",
    ]
    if view.negotiate_hint:
        lines.append(f"- **这句话的性质**：{view.negotiate_hint}")
    if view.say:
        lines.append(f"- **可以说**：{view.say}")
        lines.append("  （只供参考，不要照读）")
    if view.warning:
        lines.append(f"- {view.warning}")
    return "\n".join(lines)


def render_case_md(assessment: CaseAssessment) -> str:
    """案件视图 —— 逐争点列，不压成一个判决。"""
    lines = [f"**总体**：{assessment.headline}", ""]
    for i in assessment.issues:
        suffix = f"（{i.coupling_note}）" if i.coupling_note else ""
        lines.append(f"- **{i.label}**：{i.status}{suffix}")
        lines.append(f"  - 为什么：{i.reason}")
        if i.missing_variable:
            lines.append(f"  - 缺什么：{i.missing_variable}")
        # 只显示状态不显示这句，等于这次修复没做
        if i.confirm_question:
            lines.append(f"  - **先问一句**：{i.confirm_question}")
            if i.when_to_ask:
                lines.append(f"  - **什么时候问**：{i.when_to_ask}")
            if i.impact:
                lines.append(f"  - **这意味着**：{i.impact}")
        for party, cell in i.cells.items():
            if cell.spoken:
                neg = "、".join(sorted(set(cell.negotiabilities)))
                lines.append(f"  - {party}：说过（{neg}）")
    return "\n".join(lines)


def status_of(assessment: CaseAssessment, code: str) -> IssueStatus | None:
    return next((i for i in assessment.issues if i.issue_code == code), None)
