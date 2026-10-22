# -*- coding: utf-8 -*-
"""
两个视图。

⚠️ 关键（D10）：**速览不是第二次推理，是研判的投影。**

上一版的错误是两次独立调用，导致同一句话两个模式给出不同答案，
调解员的策略取决于他按了哪个按钮。

这一版：只跑一次分析，速览由代码从 Analysis 里取字段，
**判断和数字逐字继承，一个字都不改写**。
"""

from __future__ import annotations

from .schema import Analysis, BriefView, Finding

_CONF_ORDER = {"高": 0, "中": 1, "低": 2}


def _main_hypothesis(analysis: Analysis) -> str:
    """取置信度最高的主假设。注意：相反假设不参与竞争。"""
    if not analysis.hypotheses:
        return ""
    best = min(analysis.hypotheses, key=lambda h: _CONF_ORDER.get(h.confidence, 9))
    return best.hypothesis


def _warning(findings: list[Finding]) -> str | None:
    high = [f for f in findings if f.severity == "high"]
    if not high:
        return None
    return f"⚠️ 本句有 {len(high)} 处高风险问题，结论仅供参考，不要照读"


def project_brief(analysis: Analysis, findings: list[Finding]) -> BriefView:
    """把完整分析压成 4 行。只做取舍，不做改写。"""
    main = _main_hypothesis(analysis)
    # 红队说"找不到"是合法且诚实的结果，要显示出来，不能留白让人以为是漏了
    contrary = (analysis.contrary.hypothesis if analysis.contrary
                else "（红队没找到真正相反的可能，这条不是漏了）")
    verdict = analysis.solvability  # 逐字继承

    say = None
    w = analysis.suggested_wording
    # 只有明确标了"适合直接说"才给话；其余一律不给，避免"照读"。
    if w and w.suitability == "适合直接说":
        say = w.text

    # 判了"原则性对立"就不该再给一句"咱们想想办法" —— 判断和动作不能打架。
    if verdict == "原则性对立":
        say = None

    # 有高风险问题时，不给话——宁可少给，也不能给一句会炸的
    warning = _warning(findings)
    if warning:
        say = None

    return BriefView(main=main, contrary=contrary, verdict=verdict,
                     say=say, warning=warning)


def render_brief_md(view: BriefView) -> str:
    lines = [
        f"- **主假设**：{view.main}",
        f"- **相反的可能**：{view.contrary}",
        f"- **判断**：{view.verdict}",
    ]
    if view.say:
        lines.append(f"- **可以说**：{view.say}")
        lines.append("  （只供参考，不要照读）")
    if view.warning:
        lines.append(f"- {view.warning}")
    return "\n".join(lines)
