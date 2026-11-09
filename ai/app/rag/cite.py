# -*- coding: utf-8 -*-
"""法条引用校验：把「模型说它引用了第 288 条」变成「第 288 条真的这么写」。

## 为什么这一步不能省

模型最擅长的事之一，是**编一个条号配一段很像法条的措辞**。
不校验的话，界面上会大大方方显示：

    依据《民法典》第二百八十八条：「相邻权利人应当为对方通行提供便利。」

而第 288 条讲的是**处理相邻关系的原则**（有利生产、方便生活、团结互助、公平合理），
「提供通行便利」是第 291 条。调解员当着当事人的面念错一次，这功能就废了。
**一条编造的引用，比没有引用更糟 —— 因为它看起来很可信。**

所以引用要过三关：

1. `article_no` 必须**真的在本次检索结果里** —— 防止模型凭空报一个条号；
2. `article_label` / 法名必须与库里一致 —— 防止张冠李戴（把第 291 条写成 288 条）；
3. `quote` 必须能在该条原文里**逐字命中** —— 只做空白归一，不改一个字。

任一不过 → 丢弃并记原因。一条有效引用都没有 → 明确说「未找到依据」，**不硬答**。
这和项目里「数值必须能在原文找到」是同一条原则。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Sequence

from .statutes import Statute

LAW_NAME = "中华人民共和国民法典"


def normalize(s: str) -> str:
    """只做空白归一。**不动任何字**。

    一旦开始「模糊匹配」，校验就从「原文如此」退化成了「看起来像」——
    那还不如不校验。
    """
    return re.sub(r"[\s　 ]+", "", s or "")


@dataclass(frozen=True)
class Citation:
    """一条引用。`quote` 必须是原文切片，不能是模型的转述。"""

    article_no: int
    article_label: str
    quote: str
    law: str = LAW_NAME

    def as_dict(self) -> dict:
        return {
            "law": self.law,
            "article_no": self.article_no,
            "article_label": self.article_label,
            "quote": self.quote,
        }

    def display(self) -> str:
        """给人看的一行：`《民法典》第二百八十八条：……`"""
        return f"《{_short_law(self.law)}》{self.article_label}：{self.quote}"


def _short_law(law: str) -> str:
    return "民法典" if law == LAW_NAME else law


def from_statute(s: Statute, *, max_chars: int = 200) -> Citation:
    """从法条造一条引用。引文取开头一段，**是原文切片，不是改写**。

    取开头而不是整条：第 1254 条有四百多字，全贴出来没人看。
    但切开的地方如果是顿号/分号中间，读起来会断 —— 所以优先切在句号处。
    """
    text = s.text
    if len(text) <= max_chars:
        quote = text
    else:
        head = text[:max_chars]
        cut = max(head.rfind("。"), head.rfind("；"))
        quote = head[: cut + 1] if cut > max_chars // 3 else head
    return Citation(article_no=s.article_no, article_label=s.article_label,
                    quote=quote, law=s.law)


@dataclass
class CheckResult:
    ok: bool
    reason: str = ""
    statute: Statute | None = None


def verify(cit: Citation | dict, allowed: Sequence[Statute]) -> CheckResult:
    """校验一条引用。`allowed` 是本次检索返回的法条 —— 引用必须从中来。"""
    if isinstance(cit, dict):
        no = cit.get("article_no")
        label = cit.get("article_label", "")
        quote = cit.get("quote", "")
        law = cit.get("law", LAW_NAME)
    else:
        no, label, quote, law = cit.article_no, cit.article_label, cit.quote, cit.law

    by_no = {s.article_no: s for s in allowed}
    s = by_no.get(no)  # type: ignore[arg-type]
    if s is None:
        return CheckResult(False, f"条号 {no} 不在本次检索结果内，疑似凭空引用")

    # ⚠️ 和**这一条自己的法名**比，不是和常量「民法典」比 ——
    # 库里现在还有消防法、人民调解法，拿常量比会把它们的引用全判成错。
    if law and normalize(law) != normalize(s.law):
        return CheckResult(False, f"法名不符：引用写「{law}」，库里是「{s.law}」")

    if label and normalize(label) != normalize(s.article_label):
        return CheckResult(
            False, f"条号与标签不符：引用写 {label}，实际是 {s.article_label}")

    if not normalize(quote):
        return CheckResult(False, "引文为空")

    if normalize(quote) not in normalize(s.text):
        return CheckResult(False, "引文与原文不符（逐字比对未命中）")

    return CheckResult(True, "", s)


@dataclass
class Verification:
    valid: list[Citation] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def has_basis(self) -> bool:
        return bool(self.valid)


def verify_all(cits: Sequence[Citation | dict], allowed: Sequence[Statute]) -> Verification:
    """批量校验。**通过的引用用库里的真值重建**，避免模型把标签写错却蒙混过关。"""
    out = Verification()
    for cit in cits:
        r = verify(cit, allowed)
        if r.ok and r.statute is not None:
            out.valid.append(Citation(
                article_no=r.statute.article_no,
                article_label=r.statute.article_label,
                quote=(cit.quote if isinstance(cit, Citation) else cit.get("quote", "")),
            ))
        else:
            out.warnings.append(r.reason)
    return out
