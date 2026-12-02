# -*- coding: utf-8 -*-
"""敏感度扫描（P6）：同一条起点，只改一个人的底线，跑 N 条，看结论在哪一格翻。

## 为什么要有它

效果表里一直有一条被追问的数：「3 案 × 3 次：结构判断 100% 一致，
价值判断只有 67%」。它回答的是「多跑几次稳不稳」，但调解员真正会问的是
**「如果某一方的底线不是这个数呢？」**

这个问题不用猜 —— 把那条底线系统性挪几个位置，只跑前两轮 + 出一次推荐方案，
看逐争点的判定在哪一条上从「有」变成「没有」。这就是这张桌子上的**敏感度**：

- 结论不随底线变 → 这个判断对那条假设不敏感，可以说「换个数也一样」；
- 一变就翻 → 我们知道结论依赖哪条假设，材料里必须写清楚。

## 和 `scripts/stability.py` 的分工

| | 变的是什么 | 回答的问题 |
|---|---|---|
| `stability.py` | 什么都不变，重跑 N 次 | 同一输入下结论稳不稳（随机性） |
| 这里 | 只变一条底线 | 结论对这条假设敏不敏感 |

## 纪律

- **只跑前 `rounds` 轮（默认 2）+ 出一次推荐方案**。扫描是实验，不是推演；
  每多一轮都是 4 倍的等待。
- **不拦停**（`interrupt_on_risk=False`）：扫描不能停下来等人决定。
  越界让步照常被 `concession_risk` 标出来，写进这一条的 warnings。
- **温度压到 0.2**：要的是「改了一个条件」造成的差异，不是模型即兴发挥的差异。
  ⚠️ 但随机性消不干净 —— 结论按**方向**读（翻 / 不翻），不按单次数字读。
- **不写业务表**：结果只回给 Java，由 Java 决定存哪。
  Python 仍然是无状态的纯函数。
"""

from __future__ import annotations

import copy
import logging
import time

from langgraph.checkpoint.memory import InMemorySaver

from . import graph as gr
from . import negotiate as ng

log = logging.getLogger(__name__)

#: 扫描用的发言温度。比正常推演（0.7）低得多 ——
#: 这一轮的目的不是看见「另一个可能的未来」，而是看见「换了个条件后的未来」。
SCAN_TEMPERATURE = 0.2

MIN_VALUES = 2
MAX_VALUES = 6
DEFAULT_ROUNDS = 2
MAX_ROUNDS = 4


# ── 争点名归并（和 scripts/stability.py 同一套规则）──────────────────

def _canon(s: str) -> str:
    """同一件事的不同叫法先归一，再做二字片段比较。"""
    for old, new in (("致歉", "道歉"), ("歉意", "道歉"), ("认错", "道歉"),
                     ("赔礼", "道歉"), ("抱歉", "道歉"),
                     ("补偿", "赔偿"), ("赔款", "赔偿"), ("赔付", "赔偿"),
                     ("维修", "修复"), ("修好", "修复")):
        s = s.replace(old, new)
    return s


def similar(a: str, b: str) -> bool:
    """同一件事可能一次叫「赔偿金额」、一次叫「金额」，不归并就会算成两个争点。"""
    a, b = _canon((a or "").strip()), _canon((b or "").strip())
    if not a or not b:
        return False
    if a == b:
        return True
    if len(a) < 2 or len(b) < 2:
        return False

    # ⚠️ 短词吞长词：二字片段的比例对「子串」天然是 1.0 ——
    #    「限期履行」和「期限」会被判成同一件事。短的那个不到长的一半，
    #    就不算（「赔偿金额 / 金额」= 0.5，仍然算；「赔偿金额 / 赔偿」= 0.5，仍算）。
    shorter, longer = (a, b) if len(a) <= len(b) else (b, a)
    if shorter in longer and len(shorter) / len(longer) < 0.5:
        return False

    def grams(s: str) -> set[str]:
        return {s[i:i + 2] for i in range(len(s) - 1)}

    A, B = grams(a), grams(b)
    return len(A & B) / min(len(A), len(B)) >= 0.3


def group_issues(runs: list[dict]) -> list[dict]:
    """把各次扫描里的争点按名字归并，返回 [{label, names}]。"""
    groups: list[dict] = []
    for run in runs:
        for z in run.get("issues") or []:
            name = str(z.get("issue") or "").strip()
            if not name:
                continue
            g = next((x for x in groups if similar(x["label"], name)), None)
            if g is None:
                groups.append({"label": name, "names": [name]})
            elif name not in g["names"]:
                g["names"].append(name)
    return groups


def _cell(run: dict, group: dict) -> dict | None:
    for z in run.get("issues") or []:
        if str(z.get("issue") or "").strip() in group["names"]:
            return z
    return None


def summarize(runs: list[dict]) -> dict:
    """逐争点对齐，找出「哪条底线一动，判断就翻」。

    `sequence` 按扫描顺序对应每条底线；某一条里没这个争点，记 `None`。
    只要序列里有不一样的值（含「有 / 没有 / 缺失」），就算不稳定 ——
    宁可多标，不能让一个悄悄消失的争点看起来像「稳定」。
    """
    groups = group_issues(runs)
    issues = []
    for g in groups:
        seq = []
        for run in runs:
            z = _cell(run, g)
            seq.append(z.get("overlap") if z else None)
        flip_index = next((i for i in range(1, len(seq)) if seq[i] != seq[0]), None)
        # 「有 → 没有」是判断翻转；「有 → 没提这个争点」是争点本身时有时无。
        # 两件事要分开说 —— 混在一起，材料里就会把「模型漏写了一条」说成「结论翻了」。
        kind = ("判断翻转" if all(x is not None for x in seq) else "时有时无")
        issues.append({
            "issue": g["label"],
            "names": g["names"],
            "sequence": seq,
            "changed": flip_index is not None,
            "kind": kind,
            "from": seq[0] if seq else None,
            "to": seq[flip_index] if flip_index is not None else None,
            "flip_at": runs[flip_index].get("value", "") if flip_index is not None else "",
            "flip_from": runs[0].get("value", "") if flip_index is not None else "",
        })
    flips = [it for it in issues if it["changed"]]
    return {
        "issues": issues,
        "flips": flips,
        "judgment_flips": [it for it in flips if it["kind"] == "判断翻转"],
        "presence_flips": [it for it in flips if it["kind"] == "时有时无"],
        "changed": bool(flips),
        # 某条底线没跑出来时，这张表不完整 —— 前端要提示，别把「缺」当成「翻」
        "complete": all(run.get("ok") for run in runs),
    }


# ── 扫描本体 ────────────────────────────────────────────────────────

def _clean_values(values: list[str]) -> list[str]:
    out: list[str] = []
    for v in values or []:
        s = str(v or "").strip()
        if s and s not in out:
            out.append(s)
    return out


def run_scan(client, state: ng.NegState, party: str, values: list[str],
             *, rounds: int = DEFAULT_ROUNDS, on_progress=None) -> dict:
    """跑 N 条底线，返回逐条的推荐方案 + 对齐后的翻转判断。

    `values` 是这一方**完整的底线文本**（不是单个数字）——
    因为模型读到的是整句话，改数字和改措辞同样是「改底线」。
    """
    if party not in state.personas:
        raise ValueError(f"没有这个当事人：{party}")
    values = _clean_values(values)
    if len(values) < MIN_VALUES:
        raise ValueError(f"至少要有 {MIN_VALUES} 条不同的底线才能比较")
    if len(values) > MAX_VALUES:
        raise ValueError(f"一次最多扫 {MAX_VALUES} 条底线（收到 {len(values)} 条）")
    rounds = max(1, min(MAX_ROUNDS, int(rounds or DEFAULT_ROUNDS)))

    # 从头跑：这一场已有的对话不进扫描 —— 四条底线必须站在同一个起点上。
    # deepcopy 比 to_json → from_json 便宜；状态只有 plan / personas，没有大对象。
    base = copy.deepcopy(state)
    base.turns = []
    base.recommendation = None
    base.max_rounds = rounds
    base.warnings = []

    # 扫描永远不暂停（拦停关着），不需要 checkpoint 落盘。
    # 整个扫描共用一份 InMemorySaver，省掉每条底线 5 次 SQLite open/close。
    mem_saver = InMemorySaver()

    runs: list[dict] = []
    for i, value in enumerate(values):
        variant = copy.deepcopy(base)
        variant.personas[party].bottom_line = value
        steps = rounds * variant.party_count
        failed = ""

        for k in range(steps):
            who = variant.speaker()
            rnd = variant.round_no + 1
            if on_progress:
                on_progress({
                    "i": i + 1, "n": len(values), "value": value,
                    "phase": "speak", "step": k + 1, "steps": steps,
                    "speaker": who, "round": rnd,
                })
            before = len(variant.turns)
            variant, pending = gr.run_step(
                client, variant, interrupt_on_risk=False,
                temperature=SCAN_TEMPERATURE, saver=mem_saver)
            if pending is not None:
                # 拦停是显式关掉的；真出现了说明图的行为变了，不能装作没看见
                failed = "扫描里出现了拦停（不应发生）"
                break
            # 用 before 而不是循环计数 k —— 不依赖「turns 只增不减」这个隐式约定
            if len(variant.turns) <= before:
                failed = variant.warnings[-1] if variant.warnings else "这一句没产出"
                break

        rec = None
        if not failed:
            if on_progress:
                on_progress({
                    "i": i + 1, "n": len(values), "value": value,
                    "phase": "analyze", "step": steps, "steps": steps,
                    "speaker": "", "round": rounds,
                })
            variant = gr.run_finalize(client, variant)
            rec = variant.recommendation
            if rec is None:
                failed = variant.warnings[-1] if variant.warnings else "分析师没有产出结果"

        if failed:
            # 日志给人排查：保留完整底线。给前端的 message 里再截断。
            log.warning("敏感度扫描：底线「%s」失败：%s", value, failed)

        runs.append({
            "value": value,
            "ok": not failed,
            "error": failed,
            "issues": [z.model_dump() for z in rec.zopa] if rec else [],
            "unresolved": list(rec.unresolved) if rec else [],
            "next_move": rec.next_move if rec else "",
            "plan": [c.model_dump() for c in rec.plan] if rec else [],
            # 扫描里被代码标出的越界让步（不拦停，但要带出来）
            "warnings": [w for w in variant.warnings if "底线" in w][-3:],
        })

    if not any(run["ok"] for run in runs):
        # 全失败时把每一条的错误都带出去 —— Java 只透传 message，
        # 现场挂掉时「到底哪条、为什么」比一句笼统的失败有用得多
        errs = []
        for run in runs:
            if not run.get("error"):
                continue
            value = str(run.get("value") or "")
            label = value if len(value) <= 24 else value[:24] + "…"
            errs.append(f"{label}: {run['error']}")
        detail = "；".join(errs) or (runs[0]["error"] or "所有底线都没跑出结果")
        raise RuntimeError(
            f"敏感度扫描失败（{len(runs)} 条全部无效）：{detail}")

    summary = summarize(runs)
    return {
        "kind": "sensitivity",
        "party": party,
        "rounds": rounds,
        "temperature": SCAN_TEMPERATURE,
        "values": values,
        "runs": runs,
        "issues": summary["issues"],
        "flips": summary["flips"],
        "judgment_flips": summary["judgment_flips"],
        "presence_flips": summary["presence_flips"],
        "changed": summary["changed"],
        "complete": summary["complete"],
        "generated_at": time.time(),
    }
