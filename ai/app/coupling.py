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


def _head(label: str) -> str:
    """把「道歉/尊重」这类标签取前半截，好塞进一句话里。

    直接拼全名会读成「如果最后道歉/尊重这事谈不成」，斜杠很别扭。
    这是**给模板用的粗处理**，不是语义分析 —— 真正的措辞得调解员自己组织，
    模板只负责把「该问哪两件事」说清楚。
    """
    return (label or "").split("/")[0].strip() or (label or "")


def _is_hard(ref) -> bool:
    """只有**红线**才算硬信号。

    ⚠️ 「条件」不能算硬。真踩过：张某「我可以给一万，但希望能签个协议」
       被当成"对程序划红线"，于是误报出 money←process。
       条件是可以交换的，通常能满足，不构成威胁；
       只有他自己说了"绝不可能/必须做到"才是红线。
    """
    q = ref.quote or ""
    h = any(w in q for w in HARD_WORDS)
    s = bool(SOFT_RE.search(q))
    if h and not s:
        return True
    if s and not h:
        return False
    return ref.negotiability == "红线"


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

        # 调解员：提示太多会关掉。只有前提**本身很难谈成**时才给用户看的提示。
        blk_status = by[c.blocker].status if c.blocker in by else None
        if blk_status not in RISKY_BLOCKER_STATES and c.resolution != "dependent":
            continue

        if c.resolution == "dependent" and by.get(c.blocker) \
                and by[c.blocker].status == "原则性对立":
            dep.coupling_note = (f"已由调解员确认以「{blk_label}」为前提；"
                                 f"该前提原则性对立，本争点实际也谈不成")
        elif c.kind == "明示":
            dep.coupling_note = (f"原话明示以「{blk_label}」为条件；"
                                 "未确认是真实底线还是口头策略")
        else:
            dep.coupling_note = (f"表面有解；但{c.party}在同一句话里对「{blk_label}」划红线、"
                                 f"对「{dep.label}」给可谈姿态，疑似绑定，"
                                 "未确认前不能当作可单独成交")
        # ⚠️ 措辞被调解员当场否过一次（2026-11-09）。
        #
        # 原来写的是：「A 和 B 是不是绑在一起的？」
        # 他的原话：「现场不能用这么干、像问卷式的提问……直白的绑定提问
        #   容易让当事人立刻警觉、把原本可松动的立场锁死。」
        #
        # 所以改成**假设句**：只说「如果 A 谈不成，B 还按现在说的算吗」，
        # 一个字都不提「绑定」—— 提了就等于提醒他可以把两件事绑死。
        dep.confirm_question = (
            f"我跟您确认一件事：如果最后{_head(blk_label)}这事谈不成，"
            f"{_head(dep.label)}这块您还愿意按现在说的来吗？")
        dep.ask_caution = (
            "别照念，也别问「这两件事是不是绑在一起的」——"
            "那样问等于提醒对方可以把两件事绑死，原本能松的立场反而被锁死。"
            "用假设句轻轻带过就够了。")

        # ⚠️ 调解员明确说：时机他自己平时想不到。所以除了问题，还要给时机。
        dep.when_to_ask = (
            "先分别把两边各自的诉求复述一遍、等他确认你理解对了，再问这句 —— "
            "不要在对方还在发火、还在陈述事实的时候插进来，会打断情绪承接")

        # 以及这句提示**改变了什么**。
        # ⚠️ 措辞必须带条件：现在只是"疑似"，还没核实。
        #    调解员原话：「只是疑似绑定，还没向孙某核实确认，
        #    不能直接下定论『方案等于空谈』」—— 那等于把推测当事实。
        dep.impact = (
            f"现在只是疑似，还没核实，别急着下定论。"
            f"先把原计划调成「不优先主攻{dep.label}」，把这件事列为首要核实项。"
            f"核实后分两条：确认绑定 → 「{blk_label}」变成前置门槛，先搁置{dep.label}、"
            f"转头去谈{blk_label}的替代方案；"
            f"确认不绑定 → 恢复原计划，先拿{dep.label}的共识打底")

    return kept


# 只有这两种前提状态值得预警。
# 调解员原话：「提示的价值，只用于【前置争点本身是原则对立、很难谈成】的捆绑场景，
#            也就是高风险绑定才预警」「提示太多我会关掉」
RISKY_BLOCKER_STATES = ("原则性对立", "需引入新变量")


def has_risky(couplings: list[Coupling], issues: list[IssueStatus]) -> list[Coupling]:
    """"有解"的争点被一个**本身很难谈成**的前提绑住了 —— 只有这种才预警。

    不预警的两种情况：
      · 前提自己「有解」→ 程序性事项，调解员默认能同步处理，提示是噪音
      · 前提「信息不足」→ 还没谈到，调解员自然会问到，不必额外提醒
    """
    by = {i.issue_code: i for i in issues}
    out = []
    for c in couplings:
        dep, blk = by.get(c.dependent), by.get(c.blocker)
        if not dep or dep.status != "有解":
            continue
        if not blk or blk.status not in RISKY_BLOCKER_STATES:
            continue
        out.append(c)
    return out
