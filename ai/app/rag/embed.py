# -*- coding: utf-8 -*-
"""华为云 MaaS 的 bge-m3 向量服务。

## 为什么现在才接

之前一直没上向量，理由是「语料只有 60 条，BM25 够用」，
而且当时的判断是「MaaS 没有 embedding 接口」。**后半句当时就不严谨** ——
准确的说是「我们这个端点上开通的 9 个对话模型里没有 embedding」。

2026-11-09 在华为云控制台开了 bge-m3，实测可用：
1024 维，批量可传，路径和对话模型**不是一个**。

    ！对话模型  https://api.modelarts-maas.com/openai/v1/chat/completions
    ！向量服务  https://api.modelarts-maas.com/v1/embeddings      ← 没有 /openai

这两个路径差一个 `/openai`，照着对话模型那个地址拼必然 404。

## ⚠️ 网络会断

实测同一条链路，前一脚 200、后一脚 `ConnectionReset (10054)`。
所以这里**必须重试**，而且调用方要能断点续传（见 scripts/build_embeddings.py）。
"""

from __future__ import annotations

from functools import lru_cache

import sys
import time
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.llm import load_env  # noqa: E402

#: 和对话模型分开的路径。少写这个 `/openai` 就会 404，报错是
#: 「The API does not exist or has not been published in the environment」，
#: 看起来像服务没开，其实只是地址拼错了。
EMBED_URL = "https://api.modelarts-maas.com/v1/embeddings"
MODEL = "bge-m3"
DIM = 1024


class EmbedError(RuntimeError):
    pass


def _key() -> str:
    return load_env()["JIELING_LLM_API_KEY"]


#: ⚠️ **复用连接，别每次新建**。实测：每次新建 Session 第一次 0.56s，
#: 复用同一个 0.31s —— 差的是 TCP + TLS 握手。
#: 这也解释了为什么编码一个问题会"时快时慢"（0.29~0.70s）。
_SESSION = requests.Session()
_SESSION.trust_env = False     # 绕开系统代理（实测走代理慢 8 倍且会断）


def _session() -> requests.Session:
    return _SESSION


@lru_cache(maxsize=256)
def _embed_cached(text: str) -> tuple[float, ...]:
    """同一句话只编一次。

    调解员会反复点同一个条款 chip、反复开面板 —— 同一个 query 重复编码
    纯属浪费，而且每次要 0.3~0.7 秒。
    """
    return tuple(embed_one_uncached(text))


def embed_one_uncached(text: str) -> list[float]:
    return embed([text], use_cache=False)[0]


def embed(texts: list[str], *, retries: int = 4, timeout: int = 120,
          use_cache: bool = True) -> list[list[float]]:
    """编码一批文本，**按输入顺序**返回向量。

    ⚠️ 返回顺序靠响应里的 `index` 重排，不靠数组顺序 ——
    服务端不保证按序返回，直接拿 data[i] 用会错位。
    """
    if not texts:
        return []
    last = ""
    session = _session()
    for attempt in range(retries):
        try:
            r = session.post(
                EMBED_URL,
                headers={"Authorization": "Bearer " + _key(),
                         "Content-Type": "application/json"},
                json={"model": MODEL, "input": texts},
                timeout=timeout, verify=False, proxies={"http": None, "https": None})
            if r.status_code != 200:
                last = f"HTTP {r.status_code}: {r.text[:160]}"
                raise EmbedError(last)
            data = r.json()["data"]
            data = sorted(data, key=lambda x: x.get("index", 0))
            vecs = [d["embedding"] for d in data]
            if len(vecs) != len(texts):
                raise EmbedError(f"返回 {len(vecs)} 条，传了 {len(texts)} 条")
            return vecs
        except Exception as exc:  # noqa: BLE001
            last = f"{type(exc).__name__}: {exc}"
            if attempt < retries - 1:
                # 网络重置是常态，退避后再试 —— 实测第二次就成了
                time.sleep(2 * (attempt + 1))
    raise EmbedError(last)


def embed_one(text: str) -> list[float]:
    """单个查询的编码，**带缓存**。建索引时请用 `embed()`（批量，不该走缓存）。"""
    return list(_embed_cached(text))
