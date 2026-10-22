# -*- coding: utf-8 -*-
"""
争点绑定检测。

调解员原话（Q3 第 2 条）：
    「很多诉求是绑定的。比如案子 5，当事人很可能是『给钱的前提是对方道歉』，
     系统拆开独立判断，忽略 A 条件是 B 条件的前提；单独看钱有解，
     但真实场景是捆绑条件，实际上钱也谈不成。」

⚠️ 关键决定：**不改任何争点的 status。**
   调解员对案子 5 的「金额=有解」勾了同意；把状态降级等于作废他的判断。
   「单独看有解」和「组合后不一定成立」是两件事，必须分开表达。

所以这里只做一件事：**发现"可能绑定"的信号，标出来，给调解员一个要问的问题。**

判据（全部是代码，不问模型）：
    共现  = 同一个人在同一句话里，对 A 划红线，对 B 给可谈姿态
    明示  = 同一句话里还有"如果/只要/前提/先…再"这类条件词
    解绑  = 同一个人说了"一码归一码/两码事/分开算"，整句不连
    方向  = blocker 必须是**说话人自己在要**的东西
            （付款方说"我不道歉、钱照给"时 apology.stance=不要，不连）
"""

from __future__ import annotations

import hashlib
import re

from .schema import ISSUE_LABEL, CaseContext, Coupling, IssueStatus
from .validate import money_numbers, norm

# 硬信号：明确不让
HARD_WORDS = ("绝不", "坚决不", "不可能", "没得谈", "免谈", "休想", "想都别想",
              "不会同意", "绝不同意", "不同意", "不能接受", "必须做到",
              "一定要", "一分不能少", "没商量", "不接受")

# 软信号：明确可谈
SOFT_RE = re.compile(
    r"好说|没问题|可以给|能给|愿意给|可以谈|没意见|我认|"
    r"好商量|不是问题|无所谓|随你|看着办|我不在乎|(?<!不)可以(?!不)")

# 解绑：明确说这两件事没关系
UNBIND_RE = re.compile(
    r"一码归一码|两码事|分开算|各算各的|各归各|不搭界|"
    r"扯不到一起|跟.{0,8}没关系|和.{0,8}没关系|与.{0,8}没关系")

# 条件词
COND_RE = re.compile(
    r"如果|只要(?!\s*[0-9零一二两三四五六七八九十百千万])|"
    r"除非|前提|要是|若是|的话|"
    r"先(?=.{0,8}(再|才|道歉|赔|给|拆|履行|解决))")

# blocker 必须是说话人**自己在要**的东西
DEMAND_WORDS = ("必须", "要求", "一定要")


def _is_hard(ref) -> bool:
    q = ref.quote or ""
    h = any(w in q for w in HARD_WORDS)
    s = bool(SOFT_RE.search(q))
    if h and not s:
        return True
    if s and not h:
        return False
    return ref.negotiability in ("红线", "条件")


def _is_soft(ref) -> bool:
    q = ref.quote or ""
    h = any(w in q for w in HARD_WORDS)
    s = bool(SOFT_RE.search(q)) or bool(money_numbers(q))
    if h and not s:
        return False
    if s and not h:
        return True
    return ref.negotiability in ("开价", "已让步")


def _demands(ref) -> bool:
    """他是在**要**这个东西，不是**拒绝**它。

    付款方说"我不道歉、钱照给"时，apology 的 stance 是"不要"，
    这时不能把 apologize 当成 blocker。
    """
    return ref.stance == "要" or any(w in (ref.quote or "") for w in DEMAND_WORDS)


def _explicit(raw: str, qa: str, qb: str) -> bool:
    """两个争点的引文出现在同一个句子里，且那句里有条件词。"""
    na, nb = norm(qa), norm(qb)
    if not na or not nb or na not in norm(raw) or nb not in norm(raw):
        return False
    for sent in re.split(r"[。！？；]", raw):
        ns = norm(sent)
        if na in ns and nb in ns and COND_RE.search(sent):
            return True
    return False


def _sid(case_id: str, party: str, blk: str, dep: str, eh: str) -> str:
    return hashlib.sha1(f"{case_id}|{party}|{blk}|{dep}|{eh}".encode("utf-8")).hexdigest()[:12]


def _eh(text: str) -> str:
    return hashlib.sha1(norm(text).encode("utf-8")).hexdigest()[:12]


def detect(utterances: list[tuple[str, object]], ctx: CaseContext) -> list[Coupling]:
    """扫描所有发言，找出"疑似绑定"信号。"""
    out: list[Coupling] = []
    for idx, (party, a) in enumerate(utterances):
        raw = getattr(a, "raw_text", "") or "".join(r.quote for r in a.issues)
        if not raw:
            continue
        if UNBIND_RE.search(raw):
            continue        # 明确解绑，整句不连

        by: dict[str, list] = {}
        for r in a.issues:
            by.setdefault(r.issue_code, []).append(r)

        hard: dict[str, list] = {}
        soft: dict[str, list] = {}
        for code, refs in by.items():
            h = any(_is_hard(r) for r in refs)
            s = any(_is_soft(r) for r in refs)
            if h and not s:
                hard[code] = refs
            elif s and not h:
                soft[code] = refs
            # 同一争点又硬又软 = 引用截断或歧义，不参与，避免乱连

        for dep, dep_refs in soft.items():
            for blk, blk_refs in hard.items():
                if dep == blk:
                    continue
                if not any(_demands(r) for r in blk_refs):
                    continue
                qd = next((r.quote for r in dep_refs if _is_soft(r)), "")
                qb = next((r.quote for r in blk_refs if _is_hard(r)), "")
                eh = _eh(raw)
                out.append(Coupling(
                    signal_id=_sid(ctx.case_id, party, blk, dep, eh),
                    blocker=blk, dependent=dep, party=party,
                    kind="明示" if _explicit(raw, qd, qb) else "疑似",
                    evidence=raw, evidence_hash=eh, source_index=idx,
                ))
    return out


def apply_couplings(issues: list[IssueStatus], couplings: list[Coupling],
                    ctx: CaseContext) -> list[Coupling]:
    """把信号标注到争点上。**不修改 status。**"""
    by = {i.issue_code: i for i in issues}
    kept: list[Coupling] = []

    for c in couplings:
        res = ctx.coupling_resolutions.get(c.signal_id)
        if res == "independent":
            continue                       # 调解员确认过没关系，不显示
        c.resolution = res                 # type: ignore[assignment]
        kept.append(c)
        dep = by.get(c.dependent)
        if dep is None:
            continue
        blk_label = ISSUE_LABEL.get(c.blocker, c.blocker)
        dep.coupled_with = sorted(set(dep.coupled_with) | {c.blocker})
        dep.coupling_ids = sorted(set(dep.coupling_ids) | {c.signal_id})
        dep.coupling_kind = c.kind

        if c.resolution == "dependent" and by.get(c.blocker) \
                and by[c.blocker].status == "原则性对立":
            dep.coupling_note = (f"已由调解员确认以「{blk_label}」为前提；"
                                 f"该前提原则性对立，本争点实际也谈不成")
        elif c.kind == "明示":
            dep.coupling_note = (f"原话明示以「{blk_label}」为条件；"
                                 "未确认是真实底线还是口头策略")
        else:
            dep.coupling_note = (f"表面有解；但{c.party}在同一句话里对「{blk_label}」划红线、"
                                 f"对「{dep.label}」给可谈姿态，**疑似绑定**，"
                                 "未确认前不能当作可单独成交")
        dep.confirm_question = (
            f"「{dep.label}」和「{blk_label}」是不是绑在一起的？"
            f"如果「{blk_label}」谈不成，「{dep.label}」还按现在说的算吗？")

    return kept


def has_risky(couplings: list[Coupling], issues: list[IssueStatus]) -> list[Coupling]:
    """"有解"的争点被一个**本身谈不成**的前提绑住了 —— 标题才需要警觉。

    注意：如果前提自己也「有解」，这个绑定不构成威胁。
    例：张某「我可以给一万，但希望能签个协议」——
    钱依赖程序，但程序本身好办，不算风险。
    """
    by = {i.issue_code: i for i in issues}
    out = []
    for c in couplings:
        dep, blk = by.get(c.dependent), by.get(c.blocker)
        if not dep or dep.status != "有解":
            continue
        if blk and blk.status == "有解":
            continue          # 前提自己就有解，不威胁
        out.append(c)
    return out
