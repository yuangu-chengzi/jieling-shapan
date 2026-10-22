# -*- coding: utf-8 -*-
"""
争点级评估 —— **纯代码，不问模型**。

为什么（D13）：
    在句子级问"这案有没有解"，六句同案必然同值，稳定但没信息。
    把同一个问题压到案件级一个标签，又变成"案子固化"。
    正确单位是**争点**：金额可能有的谈，拆除可能谈不拢。

所以这里只做一件事：
    把各句话按争点归类 → 看每个争点上双方各自是什么姿态 → 算这个争点的状态。

四态：
    有解 / 需引入新变量 / 原则性对立 / **信息不足**

「信息不足」是新增的。没有这一档，"不知道对方底线"会被折叠成"需引入新变量"，
那正是上一版六句全同值的来源。
"""

from __future__ import annotations

from .coupling import apply_couplings, detect, has_risky
from .schema import (ISSUE_LABEL, Analysis, CaseAssessment, CaseContext,
                     IssueCell, IssueStatus)
from .validate import money_numbers

REDLINE = "红线"
CONCESSION = "已让步"
OFFER = "开价"
CONDITION = "条件"


def _cell(party: str, analyses: list[Analysis]) -> IssueCell:
    """把一个当事人在所有话里关于这个争点的信息收拢。

    注意：调用方已经按争点过滤过 analyses。
    """
    cell = IssueCell(party=party)
    for a in analyses:
        for ref in a.issues:
            cell.quotes.append(ref.quote)
            cell.stances.append(ref.stance)
            # 性质必须按争点取 —— 同一句话在不同争点上性质可以不同。
            # 真事：孙某「要道歉、赔偿只要两千」，对道歉是红线，对钱是开价。
            cell.negotiabilities.append(ref.negotiability)
            cell.amounts.extend(money_numbers(ref.quote))
        cell.amounts.extend(money_numbers(a.conditional_position))
        if a.issues:
            cell.spoken = True
    return cell


def _overlap(cells: list[IssueCell], ctx: CaseContext) -> tuple[bool | None, str]:
    """只有金额争点能真的算重叠。

    返回 (是否重叠, 说明)。算不出来时返回 (None, 原因)。
    """
    payer = next((c for c in cells if c.party == ctx.payer), None)
    recv = next((c for c in cells if c.party == ctx.receiver), None)
    if not payer or not recv or not payer.amounts or not recv.amounts:
        return None, "有一方没报过数字"
    payer_max = max(payer.amounts)
    recv_min = min(recv.amounts)
    if payer_max >= recv_min:
        return True, f"付方最高 {payer_max:.0f} ≥ 收方最低 {recv_min:.0f}"
    return False, f"付方最高 {payer_max:.0f} < 收方最低 {recv_min:.0f}，缺口 {recv_min - payer_max:.0f}"


def _judge_issue(code: str, cells: dict[str, IssueCell], ctx: CaseContext) -> IssueStatus:
    """一个争点的状态。顺序很重要：先排除"不知道"，再看"对不对立"，最后看"能不能算"。

    ⚠️ 「信息不足」只在**真的不知道**时用，不能当成兜底。
       上一版把"双方都在谈但判不出来"也扔进信息不足，
       结果「拆除/结构」这种明明两边立场完全相反的争点被判成"不知道"。
    """
    label = ISSUE_LABEL.get(code, code)
    parties = list(cells.keys())

    # ① 有人没就这个争点表过态 → 信息不足，不猜
    silent = [p for p in parties if not cells[p].spoken]
    if silent:
        return IssueStatus(
            issue_code=code, label=label, cells=cells, status="信息不足",
            reason=f"{'、'.join(silent)} 没有就「{label}」表过态，无法判断")

    stances = {s for c in cells.values() for s in c.stances if s and s != "不明"}
    redlines = [p for p in parties if REDLINE in cells[p].negotiabilities]
    # 「要」和「不要/维持现状」同时出现 = 方向相反
    opposed = ("要" in stances) and bool({"不要", "维持现状"} & stances)

    # ② 金额争点：能算就算，比"对立"更精确
    if code == "money":
        ok, why = _overlap(list(cells.values()), ctx)
        if ok is True:
            return IssueStatus(issue_code=code, label=label, cells=cells,
                               status="有解", reason=why)
        if ok is False:
            return IssueStatus(issue_code=code, label=label, cells=cells,
                               status="需引入新变量", reason=why,
                               missing_variable=f"金额缺口（{why}）")

    # ③ 立场相反，且双方都划了红线 → 原则性对立
    if opposed and parties and len(redlines) == len(parties):
        return IssueStatus(
            issue_code=code, label=label, cells=cells, status="原则性对立",
            reason="双方在这个争点上立场相反，且都表了红线")

    # ④ 立场相反 → 必须加一个现在没有的东西
    if opposed:
        who = "、".join(f"{p}要{'' if '要' in cells[p].stances else '不要'}"
                       for p in parties)
        return IssueStatus(
            issue_code=code, label=label, cells=cells, status="需引入新变量",
            reason=f"双方在「{label}」上方向相反（{who}）",
            missing_variable="能同时满足两边的替代安排")

    # ⑤ 一方红线（但立场不冲突）
    if redlines:
        return IssueStatus(
            issue_code=code, label=label, cells=cells, status="需引入新变量",
            reason=f"{'、'.join(redlines)} 在此争点上划了红线",
            missing_variable="不触碰这条红线的替代安排")

    # ⑥ 双方都让过 → 有解
    if parties and all(CONCESSION in cells[p].negotiabilities for p in parties):
        return IssueStatus(issue_code=code, label=label, cells=cells,
                           status="有解", reason="双方在此争点上都做过让步")

    # ⑦ 真的判不出来
    return IssueStatus(
        issue_code=code, label=label, cells=cells, status="信息不足",
        reason="双方都在谈这个争点，但立场不明确，说得出的话不足以判断缺口在哪")


def assess(utterances: list[tuple[str, Analysis]], ctx: CaseContext) -> CaseAssessment:
    """把整场对话汇总成逐争点状态。

    参数 utterances：[(谁说的, 这句話的分析), ...]，覆盖整个案子。
    """
    parties = ctx.parties or sorted({who for who, _ in utterances})
    codes = sorted({ref.issue_code for _, a in utterances for ref in a.issues})
    # 原话里出现了钱，但模型一个金额争点都没标 —— 也要建这个争点。
    # 否则整条金额线会凭空消失，而且看起来像"双方都没谈钱"。
    if any(money_numbers(getattr(a, "raw_text", "") or "") for _, a in utterances):
        codes = sorted(set(codes) | {"money"})

    issues: list[IssueStatus] = []
    for code in codes:
        cells: dict[str, IssueCell] = {}
        for party in parties:
            subset = [a for who, a in utterances
                      if who == party and any(r.issue_code == code for r in a.issues)]
            cells[party] = _cell(party, subset)
            # ⚠️ 模型漏标争点时，"信息不足"会伪装成数据不足。
            # 金额是最容易验的：原话里出现了钱，就说明他确实谈过钱。
            if code == "money" and not cells[party].spoken:
                raw = " ".join(getattr(a, "raw_text", "") or ""
                               for who, a in utterances if who == party)
                amts = money_numbers(raw)
                if amts:
                    cells[party].spoken = True
                    cells[party].amounts.extend(amts)
        issues.append(_judge_issue(code, cells, ctx))

    # ── 争点绑定：正交维度，**不改 status** ──
    couplings = apply_couplings(issues, detect(utterances, ctx), ctx)
    headline, kind = _headline(issues, couplings)

    return CaseAssessment(
        issues=issues,
        headline=headline,
        headline_kind=kind,
        couplings=couplings,
        has_unconfirmed_coupling=any(c.resolution is None for c in couplings),
    )


# 静态化限定：这是快照，不是判决。调解员明确提醒过"人会松动"。
SNAPSHOT_NOTE = "（基于目前已说过的话；人会松动，有新信息要重算）"


def _headline(issues: list[IssueStatus], couplings=None) -> tuple[str, str]:
    """案件级只做聚合，不重新生成。返回 (标题, 标题类型)。"""
    if not issues:
        return "还没有足够的信息判断", "无争点"
    counts = {s: 0 for s in ("有解", "需引入新变量", "原则性对立", "信息不足")}
    for i in issues:
        counts[i.status] += 1
    n = len(issues)
    parts = [f"{ISSUE_LABEL.get(i.issue_code, i.issue_code)}：{i.status}" for i in issues]
    detail = "；".join(parts)

    # ⚠️ 有"有解"争点被绑定 → 标题绝不能裸着写"各争点都有解"/"部分有解"。
    # 这是反方指出的问题：状态不改，但标题必须提醒。
    risky = has_risky(couplings or [], issues)
    if risky:
        questions = "；".join(q for q in
                              (i.confirm_question for i in issues if i.coupling_note) if q)
        confirmed_dead = [c for c in risky
                          if c.resolution == "dependent"
                          and next((i for i in issues if i.issue_code == c.blocker), None)
                          and next(i for i in issues if i.issue_code == c.blocker).status
                          == "原则性对立"]
        if confirmed_dead:
            return f"已确认绑定，相关争点实际也谈不成 —— {detail}{SNAPSHOT_NOTE}", "已确认绑定"
        return (f"注意：存在未确认的争点绑定，部分『有解』可能不成立 —— {detail}；"
                f"先确认：{questions}{SNAPSHOT_NOTE}", "存在未确认绑定")

    if counts["有解"] == n:
        return "各争点都有解 —— " + detail + SNAPSHOT_NOTE, "各争点都有解"
    if counts["信息不足"] == n:
        return "信息不足，还判断不了 —— " + detail + SNAPSHOT_NOTE, "信息不足"
    if counts["有解"] and (counts["原则性对立"] or counts["需引入新变量"]):
        return "部分有解 —— " + detail + SNAPSHOT_NOTE, "部分有解"
    return "需引入新变量 —— " + detail + SNAPSHOT_NOTE, "需引入新变量"
