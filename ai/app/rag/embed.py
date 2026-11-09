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


def embed(texts: list[str], *, retries: int = 4, timeout: int = 120) -> list[list[float]]:
    """编码一批文本，**按输入顺序**返回向量。

    ⚠️ 返回顺序靠响应里的 `index` 重排，不靠数组顺序 ——
    服务端不保证按序返回，直接拿 data[i] 用会错位。
    """
    if not texts:
        return []
    last = ""
    # ⚠️ **绕开系统代理**。实测（2026-11-09）本机有个 127.0.0.1:33210 的代理，
    # 走代理 8 条要 7.03 秒，直连只要 0.85 秒 —— 差 8 倍。
    # 而且它还会随机把连接重置（GitHub 那边也是同一个原因）。
    session = requests.Session()
    session.trust_env = False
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
    return embed([text])[0]
