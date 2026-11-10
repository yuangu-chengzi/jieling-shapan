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

#: 全库（民法典 1257 条）。**只用来按条号直查，不做 BM25 检索。**
#:
#: 2026-11-09 实测：拿全库做检索，recall@5 从 0.115 掉到 0 ——
#: 法官援引的兜底条款（第 288 条）在 1257 条里排不进前五。
#: 所以检索仍走精选的 60 条，全库只回答「第 X 条怎么说的」。
FULL_LIBRARY = ROOT / "corpus" / "statutes" / "statutes_full.jsonl"

#: 民法典以外的法（消防法、人民调解法）。由 scripts/fetch_other_laws.py 生成。
#: 只有标了 `retrieval` 的条进检索集，其余只进全库供按条号直查。
OTHER_LAWS = ROOT / "corpus" / "statutes" / "other_laws.jsonl"


@dataclass(frozen=True)
class Statute:
    article_no: int
    article_label: str
    chapter: str
    text: str
    issue_tags: tuple[str, ...] = ()
    #: ⚠️ 法名是**字段**，不是常量。民法典之外还有消防法、人民调解法，
    #: 而且不同法律的条号会重复（消防法第 28 条 ≠ 民法典第 28 条），
    #: 所以「第几条」永远得连着法名一起说。
    law: str = "中华人民共和国民法典"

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
            if line.strip():
                out.append(_parse_row(json.loads(line)))

    # 民法典以外的法：只把标了 retrieval 的并进检索集。
    # 不并会被检索不到（消防法第 28 条就白收了）；全并会把 74 条处罚程序
    # 塞进来稀释 —— 详见 fetch_other_laws.py 的说明。
    if p == LIBRARY and OTHER_LAWS.exists():
        with OTHER_LAWS.open(encoding="utf-8") as f:
            for line in f:
                if not line.strip():
                    continue
                d = json.loads(line)
                if d.get("retrieval"):
                    out.append(_parse_row(d))
    return out


def _parse_row(d: dict) -> Statute:
    return Statute(
        article_no=int(d["article_no"]),
        article_label=d["article_label"],
        chapter=d.get("chapter", ""),
        text=d["text"],
        issue_tags=tuple(d.get("issue_tags", ())),
        law=d.get("law", "中华人民共和国民法典"),
    )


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


@lru_cache(maxsize=1)
def _full_by_no() -> dict[int, Statute]:
    """全库的条号索引。**不建 BM25** —— 它只用来按条号取，不参与检索。"""
    out: dict[tuple[str, int], Statute] = {}
    for path in (FULL_LIBRARY, OTHER_LAWS):
        if not path.exists():
            continue
        with path.open(encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    s = _parse_row(json.loads(line))
                    out[(s.law, s.article_no)] = s
    return out


def lookup(article_no: int, law: str = "中华人民共和国民法典") -> Statute | None:
    """按「法名 + 条号」取一条。**先查全库**，没有再回落到精选集。

    调解员问「第 942 条怎么说的」，不该因为 942 不在精选的 60 条里就答不上来。

    ⚠️ 法名不能省：消防法第 28 条和民法典第 28 条是两条完全不同的规定。
    """
    s = _full_by_no().get((law, article_no))
    if s is not None:
        return s
    return None if law != "中华人民共和国民法典" else default_index().get(article_no)


def search(query: str, *, issue_codes: list[str] | None = None,
           top_k: int = 5) -> list[Hit]:
    return default_index().search(query, issue_codes=issue_codes, top_k=top_k)


# ── 向量检索（2026-11-09 接华为云 bge-m3）───────────────────────────
#
# 为什么现在才接：之前语料只有 60 条，BM25 + 手写同义词够用。
# 扩到 1365 条之后，字面不重合的问题压不住了 ——
# 「消防通道」和法条里的「疏散通道、消防车通道」一个字都不沾，
# BM25 永远抓不到。这是**语义缺口**，不是排序问题。

EMB_FILE = ROOT / "corpus" / "statutes" / "embeddings.npy"
EMB_META = ROOT / "corpus" / "statutes" / "embeddings.json"


def full_corpus() -> list[dict]:
    """向量编码的全集，**顺序必须和 scripts/build_embeddings.py 一致**。

    改了这里就要重跑编码，否则向量和法条会对错位 ——
    比检索不到更糟：会一本正经地引错条。
    """
    rows: list[dict] = []
    for path in (FULL_LIBRARY, OTHER_LAWS):
        if not path.exists():
            continue
        with path.open(encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    d = json.loads(line)
                    rows.append({
                        "law": d.get("law", "中华人民共和国民法典"),
                        "article_no": int(d["article_no"]),
                        "text": d["text"],
                        "doc": f"{d.get('chapter', '')} {d['text']}".strip(),
                    })
    return rows


class DenseIndex:
    """向量检索。索引是离线编好的，这里只做「编码 query + 算余弦」。"""

    def __init__(self) -> None:
        import numpy as np

        if not (EMB_FILE.exists() and EMB_META.exists()):
            raise FileNotFoundError(
                f"向量索引不存在：{EMB_FILE.name}\n"
                "先跑 `python scripts/build_embeddings.py` 建索引（约 10 分钟）。")
        self.meta = json.loads(EMB_META.read_text(encoding="utf-8"))
        self.mat = np.load(EMB_FILE)
        self.rows = full_corpus()
        if len(self.rows) != self.mat.shape[0]:
            raise RuntimeError(
                f"向量有 {self.mat.shape[0]} 行，语料有 {len(self.rows)} 条 —— "
                "对不上，重跑 scripts/build_embeddings.py")
        # 归一化一次，之后点积就是余弦
        norms = np.linalg.norm(self.mat, axis=1, keepdims=True)
        self.mat = self.mat / np.clip(norms, 1e-8, None)

    def search(self, query: str, *, top_k: int = 10) -> list[tuple[Statute, float]]:
        import numpy as np

        from .embed import embed_one

        q = np.asarray(embed_one(query), dtype="float32")
        q = q / max(float(np.linalg.norm(q)), 1e-8)
        sims = self.mat @ q
        order = np.argsort(-sims)[:top_k]
        out: list[tuple[Statute, float]] = []
        for i in order:
            r = self.rows[int(i)]
            s = lookup(r["article_no"], r["law"])
            if s is not None:
                out.append((s, float(sims[int(i)])))
        return out


@lru_cache(maxsize=1)
def dense_index() -> DenseIndex:
    return DenseIndex()


def search_hybrid(query: str, *, top_k: int = 5, recall_k: int = 20,
                  use_dense: bool = True, use_rerank: bool = False) -> list[Hit]:
    """BM25（精选集）+ 向量（全库）融合。

    ⚠️ 两边**索引的不是同一批文档**：BM25 只跑精选的 60 条，
    向量跑全库 1365 条。这是故意的 ——
    BM25 在精确术语上准且快，向量负责补语义缺口；
    让 BM25 去扫 1365 条只会把精确性稀释掉（实测 recall 归零）。

    融合用 RRF（只看名次）。两边的分数量纲不可比，加权要调参，RRF 不用。
    """
    bm = default_index().search(query, top_k=recall_k)
    if not use_dense:
        return bm[:top_k]
    try:
        de = dense_index().search(query, top_k=recall_k)
    except Exception:      # 向量索引没建 / 网络断了 → 退回纯 BM25，不整体失败
        return bm[:top_k]

    acc: dict[tuple[str, int], float] = {}
    keep: dict[tuple[str, int], Statute] = {}
    for rank, h in enumerate(bm, start=1):
        key = (h.statute.law, h.statute.article_no)
        acc[key] = acc.get(key, 0.0) + 1.0 / (10 + rank)
        keep[key] = h.statute
    for rank, (s, _) in enumerate(de, start=1):
        key = (s.law, s.article_no)
        acc[key] = acc.get(key, 0.0) + 1.0 / (10 + rank)
        keep.setdefault(key, s)
    fused = sorted(acc.items(), key=lambda kv: kv[1], reverse=True)

    if use_rerank:
        # 重排只重排**已经召回的**那些，不负责召回。
        # 拿 recall_k 条去重排，比直接 top_k 更合理：给交叉编码器留出纠错余地。
        # 池子就是 recall_k。**别为了省 token 把它砍小** ——
        # 砍到 10 条时，原本排 11~20 的正确答案直接被扔掉，召回跟着掉
        # （实测命中@5 从 12 掉到 11）。限流靠节流解决，不是靠少给候选。
        pool = fused[:recall_k]
        # 只送条文正文：法名和「第X条」这种东西对交叉编码器是噪声
        docs = [keep[k].text for k, _ in pool]
        from .rerank import rerank

        order = rerank(query, docs)
        if order is not None:
            return [Hit(keep[pool[i][0]], score) for i, score in order[:top_k]]
        # 重排挂了 → 保持融合顺序，不让它的故障变成检索的故障

    return [Hit(keep[k], v) for k, v in fused[:top_k]]
