# -*- coding: utf-8 -*-
"""法条库：加载 + 检索。

库在 `corpus/statutes/statutes.jsonl`，由 `scripts/fetch_statutes.py` 生成。
**不要手改那个文件** —— 它每一行都是从政府网站抄下来、并经多来源逐字比对过的；
手改一个标点，引用校验就会开始报「与原文不符」，而你会以为是校验写错了。
要加条，改脚本里的 `RANGES` 再重跑。

这个模块**只负责把可能相关的法条找出来**，不判断引用成立与否 ——
那是 `cite.py` 的事。检索排名高 ≠ 引用有效。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from .bm25 import BM25
from .query import expand, infer_issues

ROOT = Path(__file__).resolve().parents[3]
LIBRARY = ROOT / "corpus" / "statutes" / "statutes.jsonl"


@dataclass(frozen=True)
class Statute:
    article_no: int
    article_label: str
    chapter: str
    text: str
    issue_tags: tuple[str, ...] = ()

    @property
    def law(self) -> str:
        return "中华人民共和国民法典"

    def as_dict(self) -> dict:
        return {
            "law": self.law,
            "article_no": self.article_no,
            "article_label": self.article_label,
            "chapter": self.chapter,
            "text": self.text,
            "issue_tags": list(self.issue_tags),
        }


@dataclass(frozen=True)
class Hit:
    statute: Statute
    score: float


def load(path: Path | None = None) -> list[Statute]:
    p = path or LIBRARY
    if not p.exists():
        raise FileNotFoundError(
            f"法条库不存在：{p}\n"
            "先跑 `python scripts/fetch_statutes.py` 建库。"
        )
    out: list[Statute] = []
    with p.open(encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            d = json.loads(line)
            out.append(Statute(
                article_no=int(d["article_no"]),
                article_label=d["article_label"],
                chapter=d.get("chapter", ""),
                text=d["text"],
                issue_tags=tuple(d.get("issue_tags", ())),
            ))
    return out


class StatuteIndex:
    """建一次，反复查。语料固定，不需要增量更新。"""

    def __init__(self, statutes: list[Statute] | None = None) -> None:
        self.statutes = statutes if statutes is not None else load()
        # 检索用的文档 = 正文 + 章节名。章节名带「相邻关系」「建筑物和物件损害责任」
        # 这种**上级概念**，当事人说「邻居」时靠它命中，光看正文是命中不了的。
        self._docs = [f"{s.chapter} {s.text}" for s in self.statutes]
        self._bm25 = BM25(self._docs)

    def get(self, article_no: int) -> Statute | None:
        return next((s for s in self.statutes if s.article_no == article_no), None)

    def search(
        self,
        query: str,
        *,
        issue_codes: list[str] | None = None,
        top_k: int = 5,
    ) -> list[Hit]:
        """检索法条。

        `issue_codes` 只用来**缩小范围**，不用来打分：
        一个争点可能横跨好几条（噪声既是相邻关系 294，也是私人生活安宁 1033），
        按码过滤只是把明显无关的剔掉（比如谈采光的案子别给我端上物业费条款）。

        过滤后一条都不剩时**退回全库** —— 宁可给得宽一点，也别因为争点码标错了
        就什么都不给。
        """
        # 调用方没给争点码时自己从文本里推 —— 实测能把 recall@10 从 0.154 提到 0.192。
        # 提升不大，但白给的。
        codes = issue_codes if issue_codes is not None else infer_issues(query)
        q = expand(query, codes)
        scores = self._bm25.scores(q)

        idx = list(range(len(self.statutes)))
        if codes:
            narrowed = [
                i for i, s in enumerate(self.statutes)
                if set(s.issue_tags) & set(codes)
            ]
            if narrowed:
                idx = narrowed

        ranked = sorted(idx, key=lambda i: scores[i], reverse=True)
        return [Hit(self.statutes[i], scores[i]) for i in ranked[:top_k] if scores[i] > 0]

    def by_issue(self, code: str) -> list[Statute]:
        return [s for s in self.statutes if code in s.issue_tags]


@lru_cache(maxsize=1)
def default_index() -> StatuteIndex:
    """进程内单例。库文件固定，重载没有意义，还平白多一次 IO。"""
    return StatuteIndex()


def search(query: str, *, issue_codes: list[str] | None = None,
           top_k: int = 5) -> list[Hit]:
    return default_index().search(query, issue_codes=issue_codes, top_k=top_k)
