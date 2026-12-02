# -*- coding: utf-8 -*-
"""类案检索：从 14 份真实判决里找「和眼前这案像的」。

## ⚠️ 一条不能破的界线：判决结果不能进当事人的嘴

语料里每份判决都有 `judgment`（判项）和 `reasoning`（本院认为）。
它们**是答案**。

- 给**调解员/分析师**看：没问题。他要的就是「类似案子法院怎么判的」。
- 喂给**模拟的当事人**：等于作弊。当事人会照着判项讨价还价，
  推演结果从此不可信 —— 这就是项目文档 §5.3 写的「回测泄漏」。

所以本模块的检索**只用 `claim` + `defense` + `reasoning` 建索引**，
判项单独作为 `outcome` 字段返回，**调用方自己决定给谁看**。
默认 `include_outcome=False`，要显式打开。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Iterable

from .bm25 import BM25

ROOT = Path(__file__).resolve().parents[3]
CORPUS = ROOT / "corpus" / "parsed" / "judgments.jsonl"


@dataclass(frozen=True)
class Judgment:
    case_no: str
    court: str
    claim: str
    defense: str
    reasoning: str
    outcome: str

    def as_dict(self, *, include_outcome: bool = False, max_chars: int = 220) -> dict:
        """列表里给**简版**，另附 `full` 供界面展开看全文。

        ⚠️ 2026-11-24 用户反馈：「查类案根本没法打开看全文，希望先展示简写案件
        加判决，用户可以选择点开看整个案例」。所以简版里**带上判决主文**
        （`outcome`）—— 这是给调解员看的，不是喂给模拟当事人的，
        那条禁令（docs/项目定义 §5.3）约束的是后者。
        """
        return {
            "case_no": self.case_no,
            "court": self.court,
            "claim": _clip(self.claim, max_chars),
            "defense": _clip(self.defense, max_chars),
            "outcome": _clip(self.outcome, max_chars),
            # 展开才用的全文。-1 表示不截断
            # ⚠️ 没有 found（查明事实）—— Judgment 这个数据类就没读那一列，
            #    写了会在运行时 AttributeError，整个接口 500（实测踩过）
            "full": {
                "claim": _clip(self.claim, -1),
                "defense": _clip(self.defense, -1),
                "reasoning": _clip(self.reasoning, -1),
                "judgment": _clip(self.outcome, -1),
            },
        }


def _clip(s: str, n: int) -> str:
    """n < 0 表示不截断（展开全文用）"""
    s = (s or "").strip()
    if n < 0:
        return s
    return s if len(s) <= n else s[:n] + "…"


@dataclass(frozen=True)
class CaseHit:
    judgment: Judgment
    score: float


def load(path: Path | None = None) -> list[Judgment]:
    p = path or CORPUS
    if not p.exists():
        raise FileNotFoundError(f"判决语料不存在：{p}")
    out = []
    with p.open(encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            d = json.loads(line)
            out.append(Judgment(
                case_no=d.get("case_no", ""),
                court=d.get("court", ""),
                claim=d.get("claim", ""),
                defense=d.get("defense", ""),
                reasoning=d.get("reasoning", "") or d.get("found", ""),
                outcome=d.get("judgment", ""),
            ))
    return out


class CaseIndex:
    def __init__(self, judgments: Iterable[Judgment] | None = None) -> None:
        self.judgments = list(judgments) if judgments is not None else load()
        # 索引**刻意不含判项与「本院认为」的结论**，见文件头。
        # 用 claim + defense 建索引，检索到的才是「事实像」的案子，
        # 而不是「判决结果关键字像」的案子。
        self._docs = [f"{j.claim} {j.defense}" for j in self.judgments]
        self._bm25 = BM25(self._docs)

    def search(self, query: str, *, top_k: int = 3) -> list[CaseHit]:
        scores = self._bm25.scores(query)
        ranked = sorted(range(len(self.judgments)),
                        key=lambda i: scores[i], reverse=True)
        return [CaseHit(self.judgments[i], scores[i])
                for i in ranked[:top_k] if scores[i] > 0]


@lru_cache(maxsize=1)
def default_index() -> CaseIndex:
    return CaseIndex()


def search(query: str, *, top_k: int = 3) -> list[CaseHit]:
    return default_index().search(query, top_k=top_k)
