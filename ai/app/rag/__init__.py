# -*- coding: utf-8 -*-
"""检索层：法条 + 类案。

三层职责，**不要混**：

| 层 | 模块 | 只做什么 |
|---|---|---|
| 改写 | `query.py` | 把口语翻成法条用语 |
| 检索 | `statutes.py` / `cases.py` | 把可能相关的找出来（宁滥勿缺） |
| 校验 | `cite.py` | 判断一条引用成不成立（宁缺勿滥） |

检索排名高 ≠ 引用成立。凡是模型产出的引用，**必须过 `cite.verify`**。

用法：

    from app.rag import search_laws, search_cases, cite

    hits = search_laws("楼上空调外机滴水，墙面渗水", issue_codes=["structure"])
    cit  = cite.from_statute(hits[0].statute)
    ok   = cite.verify(cit, [h.statute for h in hits])
"""

from __future__ import annotations

from . import cases, cite, statutes
from .cases import CaseHit, CaseIndex, Judgment
from .statutes import Hit, Statute, StatuteIndex, default_index

__all__ = [
    "Hit", "Statute", "StatuteIndex", "default_index",
    "CaseHit", "CaseIndex", "Judgment",
    "search_laws", "search_cases", "cite", "statutes", "cases",
]


def search_laws(query: str, *, issue_codes: list[str] | None = None,
                top_k: int = 5) -> list[Hit]:
    return statutes.search(query, issue_codes=issue_codes, top_k=top_k)


def search_cases(query: str, *, top_k: int = 3) -> list[CaseHit]:
    return cases.search(query, top_k=top_k)
