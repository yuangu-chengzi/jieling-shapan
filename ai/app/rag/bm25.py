# -*- coding: utf-8 -*-
"""BM25 —— 自己实现，不引第三方库。

## 为什么不上向量库

语料规模是 **59 条法条 + 14 份判决**。这个量级上：

- 向量检索的优势（跨措辞的语义匹配）体现不出来，却要先下一个几百 MB 的模型、
  跑一次编码，还多一个「模型没下下来就整条链路挂掉」的故障点；
- BM25 的劣势（必须字面重叠）可以用**查询改写**补回来 —— 见 `query.py`，
  把调解员的话翻成法条的话，这件事本来就得做，跟用不用向量无关。

少一个依赖，比赛现场就少一次装不上的机会。

## 为什么用字符二元组而不是分词

这个项目在上一个项目里对比过：中文在没有分词器时，**单字太碎（「采」「光」到处命中）、
整句太粗（一个字不同就匹配不上），二元组最稳**。

法条文本短、术语密度高，二元组还有个额外好处：
「通风、采光和日照」被切成 通风/风和/和采/采光/光和/和日/日照，
当事人说「挡光」时命中不了，但说「采光」时能命中 —— 这正是我们要的那一半。
"""

from __future__ import annotations

import math
import re
from collections import Counter

#: 只认两种东西：连续的汉字，或连续的字母数字。
#: 标点、空白、书名号一律当分隔符 —— 它们不携带检索信息，只会把二元组切碎。
_TOKEN_RE = re.compile(r"[0-9A-Za-z]+|[一-鿿]+")


def tokenize(text: str) -> list[str]:
    """中文按二元组、英文数字按整词切。"""
    out: list[str] = []
    for m in _TOKEN_RE.finditer(text or ""):
        s = m.group(0)
        if s[0].isascii():
            out.append(s.lower())
        elif len(s) == 1:
            out.append(s)
        else:
            out.extend(s[i:i + 2] for i in range(len(s) - 1))
    return out


class BM25:
    """标准 BM25（Okapi）。参数用通用默认值，没有调 —— 语料太小，调了也是过拟合。"""

    def __init__(self, docs: list[str], *, k1: float = 1.5, b: float = 0.75) -> None:
        self.k1 = k1
        self.b = b
        self.tokens = [tokenize(d) for d in docs]
        self.n = len(docs)
        self.avgdl = (sum(len(t) for t in self.tokens) / self.n) if self.n else 0.0

        df: Counter[str] = Counter()
        for toks in self.tokens:
            df.update(set(toks))
        # 加 1 的平滑：语料只有几十条时，未出现的词 idf 会变成负数，
        # 会让「没出现过的词」反而降低得分，看着像 bug。
        self.idf = {
            w: math.log(1 + (self.n - f + 0.5) / (f + 0.5)) for w, f in df.items()
        }
        self.tfs = [Counter(t) for t in self.tokens]

    def scores(self, query: str) -> list[float]:
        q = tokenize(query)
        out = [0.0] * self.n
        if not q:
            return out
        for w in set(q):
            idf = self.idf.get(w)
            if idf is None:
                continue
            for i, tf in enumerate(self.tfs):
                f = tf.get(w, 0)
                if not f:
                    continue
                dl = len(self.tokens[i])
                out[i] += idf * (f * (self.k1 + 1)) / (
                    f + self.k1 * (1 - self.b + self.b * dl / (self.avgdl or 1))
                )
        return out


def rrf(rankings: list[list[int]], *, k: int = 10) -> list[tuple[int, float]]:
    """倒数名次融合（RRF）。

    只在「两路检索词不一样」时才需要 —— 目前是 BM25 一路，
    留着它是为了以后加结构化那一路（争点码过滤）时不用改调用方。

    `k=10`，不是论文默认的 60：语料小、头名更值钱，k 太大等于把第一名的优势摊平。
    这个取值是从上一个项目实测带过来的。
    """
    acc: dict[int, float] = {}
    for ranking in rankings:
        for rank, idx in enumerate(ranking, start=1):
            acc[idx] = acc.get(idx, 0.0) + 1.0 / (k + rank)
    return sorted(acc.items(), key=lambda kv: kv[1], reverse=True)
