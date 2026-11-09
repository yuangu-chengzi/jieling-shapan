# -*- coding: utf-8 -*-
"""把法条库编码成向量，存盘。

## 为什么要能断点续传

实测这条链路**会随机断**（同一分钟内一脚 200、一脚 ConnectionReset）。
1365 条按批发，跑到一半断掉，重头再来就是十几分钟白费。

所以每编完一批就**立刻落盘**，下次启动先读已完成的条数，从断的地方接着编。

## 产物

    corpus/statutes/embeddings.npy      float32, N×1024
    corpus/statutes/embeddings.json     每条的顺序与指纹（用来判断缓存还能不能用）

⚠️ `.npy` 在 .gitignore 里（`*.npy`）—— 它是可重建的派生物，不进版本库。
别人克隆下来要跑一次 `python scripts/build_embeddings.py` 才有。

跑法：
    python scripts/build_embeddings.py            # 断点续传
    python scripts/build_embeddings.py --force    # 全部重编
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ai"))

from app.rag import statutes  # noqa: E402
from app.rag.embed import DIM, MODEL, embed  # noqa: E402

OUT = ROOT / "corpus" / "statutes" / "embeddings.npy"
INDEX = ROOT / "corpus" / "statutes" / "embeddings.json"

BATCH = 16          # 一批 16 条：再大容易撞超时，再小则请求数太多
SAVE_EVERY = 8      # 每 8 批落一次盘


def corpus() -> list[dict]:
    """编码的全集 = 民法典全库 + 民法典以外所有法。

    ⚠️ **用全库，不是精选的 60 条。** 向量要解决的正是「库里有的法条
    检索不到」——只编 60 条等于把问题原样留着。
    """
    rows: list[dict] = []
    for path in (ROOT / "corpus" / "statutes" / "statutes_full.jsonl",
                 ROOT / "corpus" / "statutes" / "other_laws.jsonl"):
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
                        # 编码时把法名和章节也带上 —— 光有条文正文，
                        # 「消防法」这类词在文里不出现，检索时对不上
                        "doc": f"{d.get('chapter','')} {d['text']}".strip(),
                    })
    return rows


def fingerprint(row: dict) -> str:
    return hashlib.sha1((row["law"] + "|" + row["doc"]).encode("utf-8")).hexdigest()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true", help="忽略缓存，全部重编")
    args = ap.parse_args()

    import numpy as np

    rows = corpus()
    prints = [fingerprint(r) for r in rows]
    print(f"语料 {len(rows)} 条（{MODEL}，{DIM} 维）")

    done = 0
    mat = None
    if not args.force and OUT.exists() and INDEX.exists():
        meta = json.loads(INDEX.read_text(encoding="utf-8"))
        if meta.get("fingerprints") == prints and meta.get("model") == MODEL:
            done = meta.get("done", 0)
            mat = np.load(OUT)
            print(f"  续跑：已有 {done} 条")
        else:
            print("  缓存与当前语料不一致，重编")

    if mat is None:
        mat = np.zeros((len(rows), DIM), dtype="float32")

    t0 = time.time()
    since_save = 0
    i = done
    while i < len(rows):
        chunk = rows[i:i + BATCH]
        vecs = embed([c["doc"] for c in chunk])
        mat[i:i + len(chunk)] = np.asarray(vecs, dtype="float32")
        i += len(chunk)
        since_save += 1
        if since_save >= SAVE_EVERY or i >= len(rows):
            np.save(OUT, mat)
            INDEX.write_text(json.dumps({
                "model": MODEL, "dim": DIM, "done": i,
                "fingerprints": prints,
            }, ensure_ascii=False), encoding="utf-8")
            since_save = 0
            rate = (i - done) / max(1e-6, time.time() - t0)
            print(f"  {i}/{len(rows)}  {rate:.1f} 条/秒", flush=True)

    np.save(OUT, mat)
    INDEX.write_text(json.dumps({"model": MODEL, "dim": DIM, "done": len(rows),
                                 "fingerprints": prints}, ensure_ascii=False),
                     encoding="utf-8")
    print(f"完成：{OUT.relative_to(ROOT)}  {mat.shape}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
