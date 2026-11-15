# -*- coding: utf-8 -*-
"""法条检索的评测：**标答是法官自己援引的法条**。

## 为什么这个评测可信

前面手工列的「这案子应该引哪几条」是主观的 —— 那正是这个项目在
方案体检上踩过的循环论证：规则从哪几条来，就拿那几条去验，
命中率当然好看。

判决书不一样：**法官在判项里写「依照《民法典》第 X 条之规定」，
那是他真刀真枪用上的**。拿它当标答，不用我判断对不对。

## 输入只用诉前能拿到的东西

`claim`（原告起诉状）+ `defense`（被告答辩）——
这是调解员在**立案前**能听到的话。

**刻意不用 `found`（本院查明）**：那是法院查清后写的，
用它当输入，系统会显得比真实场景聪明，这就是项目文档 §5.3 说的回测泄漏。

## 指标

- `recall@k`：法官援引的、且收进法条库的那几条，前 k 条里能捞回几条
- `第 288 条`单独看：它是相邻关系的兜底原则，12/14 份判决都引了，
  **太好命中了，会掩盖真实水平** —— 所以另算一个「除 288 外」的数

跑法：
    python scripts/eval_statutes.py
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ai"))
sys.path.insert(0, str(ROOT / "scripts"))

from app.rag.statutes import default_index, search_hybrid  # noqa: E402
from fetch_statutes import cn_to_int  # noqa: E402

CORPUS = ROOT / "corpus" / "parsed" / "judgments.jsonl"
EVAL_CORPUS = ROOT / "corpus" / "eval" / "judgments_bulk.jsonl"
_CITE = re.compile(r"第([一二三四五六七八九十百零千]{1,8})条")


def load_corpus():
    """读全部能读到的判决语料：现有 14 份 + eval/ 里的放大样本。

    eval/ 不存在时不能崩——提示样本偏小，但照跑。
    """
    rows = [json.loads(l) for l in CORPUS.open(encoding="utf-8") if l.strip()]
    if EVAL_CORPUS.exists():
        extra = [json.loads(l) for l in EVAL_CORPUS.open(encoding="utf-8") if l.strip()]
        print(f"语料来源：基础 {len(rows)} 份 + 评测集 {len(extra)} 份 = {len(rows) + len(extra)} 份")
        rows.extend(extra)
    else:
        print(f"⚠️ 只跑了 {len(rows)} 份，样本偏小（corpus/eval/ 不存在）"
              f"——一次名次翻转就能让 recall 动 0.08~0.5")
    return rows


def cited(judgment: dict) -> set[int]:
    """从判项 + 说理里抠出法官援引的条号。

    ⚠️ 判项里也会出现「依照《民事诉讼法》第 X 条」——
    那些条号不在民法典法条库里，下面的 `in_library` 会把它们筛掉。
    """
    text = (judgment.get("reasoning") or "") + (judgment.get("judgment") or "")
    out = set()
    for m in _CITE.finditer(text):
        n = cn_to_int(m.group(1))
        if n:
            out.add(n)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dense", action="store_true",
                    help="用「BM25 + 向量」融合检索（默认只跑 BM25）")
    args = ap.parse_args()

    idx = default_index()
    have = {s.article_no for s in idx.statutes}
    rows = load_corpus()

    mode = "BM25 + 向量融合" if args.dense else "纯 BM25"
    print(f"法条库 {len(have)} 条，判决 {len(rows)} 份（{mode}）\n")
    print(f"{'案件':<26} {'标答(在库内)':<20} {'命中@5':<18} 结果")
    print("-" * 78)

    sum_recall5 = sum_recall10 = 0.0
    sum_r5_no288 = 0.0
    n = n_no288 = 0
    per_case = []

    for r in rows:
        gold = cited(r) & have
        if not gold:
            continue
        query = f"{r.get('claim','')} {r.get('defense','')}"
        hits = (search_hybrid(query, top_k=10) if args.dense
                else idx.search(query, top_k=10))
        # ⚠️ 只算法典的命中。库里有消防法、人民调解法，
        # 它们的条号会和民法典撞车 —— 消防法第 28 条冒充民法典第 28 条，
        # 会让评测凭空多出「命中」。判据是法官援引的**民法典**条文。
        got = [h.statute.article_no for h in hits
               if h.statute.law == "中华人民共和国民法典"]

        def recall(k: int) -> float:
            return len(set(got[:k]) & gold) / len(gold)

        r5 = recall(5)
        sum_recall5 += r5
        sum_recall10 += recall(10)
        n += 1

        g_no288 = gold - {288}
        r5_no = (len(set(got[:5]) & g_no288) / len(g_no288)) if g_no288 else None
        if r5_no is not None:
            sum_r5_no288 += r5_no
            n_no288 += 1

        per_case.append((r["case_no"], sorted(gold), got[:5], r5))
        mark = "✅" if r5 >= 0.999 else ("🟡" if r5 > 0 else "❌")
        print(f"{r['case_no'][:24]:<26} {str(sorted(gold)):<20} "
              f"{str(got[:5]):<18} {mark} {r5:.0%}")

    print("-" * 78)
    print(f"平均 recall@5  = {sum_recall5 / max(1, n):.3f}   （{n} 份判决）")
    print(f"平均 recall@10 = {sum_recall10 / max(1, n):.3f}")
    print(f"除第 288 条外 recall@5 = {sum_r5_no288 / max(1, n_no288):.3f}"
          f"   （{n_no288} 份判决有 288 以外的标答）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
