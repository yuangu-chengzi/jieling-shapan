# -*- coding: utf-8 -*-
"""语义检索的评测：**当事人怎么说 → 该查到哪一条**。

## 为什么另起一份评测

`eval_statutes.py` 的标答是法官在判项里援引的法条 —— 但那些几乎全是
民法典的兜底条款（第 288 条一类）。**它看不见「消防通道」这种语义缺口**：
消防法第 28 条压根不在标答里，所以查到查不到，那个评测都不会动。

实测印证：13 个判决上，纯 BM25 和「BM25+向量」**11 个案子一个数都没变**，
只有 2 个各丢一条 —— 那个尺子分辨不出两者的差别。

## 这份评测是手写的，只用来做回归

用例是调解员/当事人的**口语说法**，标答是我按条文内容挑的。
⚠️ **它是手写的，不是留出集**，所以只能回答「某次改动有没有把已知能力弄坏」，
**不能拿它宣称「比 X 更好」**。

跑法：
    python scripts/eval_semantic.py            # 纯 BM25
    python scripts/eval_semantic.py --dense    # BM25 + 向量
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ai"))

from app.rag.statutes import default_index, search_hybrid  # noqa: E402

CODE = "中华人民共和国民法典"
FIRE = "中华人民共和国消防法"
MED = "中华人民共和国人民调解法"
PLAN = "中华人民共和国城乡规划法"

#: (口语说法, 期望命中的 (法名, 条号) 集合)
#:
#: 挑用例的原则：每一句都必须是**当事人真会说的话**，
#: 而不是把法条术语倒过来说一遍 —— 后者 BM25 天然会中，测不出东西。
CASES: list[tuple[str, set[tuple[str, int]]]] = [
    ("消防通道被防盗门堵了", {(FIRE, 28)}),
    ("楼道堆满杂物，着火了跑不出去", {(FIRE, 28)}),
    ("防盗门把消防车通道挡死了", {(FIRE, 28)}),
    ("调解协议签完，对方不认，能直接申请强制执行吗", {(MED, 33)}),
    ("调解书要不要去法院确认一下才作数", {(MED, 33)}),
    ("邻居在公共过道装了扇铁门，过不去", {(CODE, 288), (CODE, 271), (CODE, 274)}),
    ("楼上空调外机滴水，把墙泡了", {(CODE, 290), (CODE, 296)}),
    ("他家天天晚上吵得人睡不着", {(CODE, 294), (CODE, 1032)}),
    ("门口装了个摄像头，正对着我家门", {(CODE, 1032), (CODE, 1033)}),
    ("外墙搭了雨棚，挡我家光", {(CODE, 293)}),
    ("楼上漏水泡了我家天花板", {(CODE, 290), (CODE, 296)}),
    ("阳台花盆掉下来砸了车", {(CODE, 1253), (CODE, 1254)}),
    ("楼上私自搭了个阳光房，这算违建吗", {(PLAN, 64)}),
    ("小区里有人加盖了一层，没人管", {(PLAN, 64)}),
]


def run(use_dense: bool, use_rerank: bool = False) -> int:
    total = hit5 = hit10 = 0
    print(f"{'说法':<34}{'期望':<22}{'第几名':<10}")
    print("-" * 74)
    for query, want in CASES:
        hits = (search_hybrid(query, top_k=10, use_rerank=use_rerank) if use_dense
                else default_index().search(query, top_k=10))
        keys = [(h.statute.law, h.statute.article_no) for h in hits]
        rank = next((i + 1 for i, k in enumerate(keys) if k in want), None)
        total += 1
        hit5 += bool(rank and rank <= 5)
        hit10 += bool(rank and rank <= 10)
        shown = "/".join(f"{law[:2]}{no}" for law, no in list(want)[:2])
        print(f"{query[:32]:<34}{shown:<22}"
              f"{('第 %d 名' % rank) if rank else '没进前十':<10}")
    print("-" * 74)
    print(f"命中@5 = {hit5}/{total}   命中@10 = {hit10}/{total}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dense", action="store_true")
    ap.add_argument("--rerank", action="store_true", help="融合后再用 bge-reranker 精排")
    args = ap.parse_args()
    print("模式：" + ("BM25 + 向量融合" if args.dense else "纯 BM25") + "\n")
    return run(args.dense)


if __name__ == "__main__":
    sys.exit(main())
