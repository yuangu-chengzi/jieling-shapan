# -*- coding: utf-8 -*-
"""
方案预演 —— 把调解员的方案放进沙盘，让双方的 agent 先打一遍。

流程：

    方案（若干条款）
        ↓
    [调用 1] 甲方逐条反应：接受 / 有条件接受 / 拒绝
        ↓
    [调用 2] 乙方逐条反应（能看到甲方的反应，可以针对性地怼）
        ↓
    [调用 3] 裁判汇总：哪些条款被谁打回、多严重、怎么改

为什么不用一次调用让模型给总评：
    一次调用出的"总评"没法验证，也没法归因。
    逐条反应可以对着条款核对，而且"什么条件下会接受"是可直接执行的。

⚠️ 从前面几轮学到的教训：
    1. 模型太容易让步（D7：一轮之内从 8000 让到 10000）
       → 给私密底线，并明确"你的默认是不接受"
       → 再加一个确定性检查：全员接受 = 可疑
    2. 模型会把推测写成事实
       → 每条反应必须给依据；拒绝必须给"什么条件下会接受"
    3. 不许替对方做决定
       → 甲方 agent 只能谈甲方自己的底线
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, Field, ValidationError

from .llm import LLMError, MaaSClient, parse_json

Verdict = Literal["接受", "有条件接受", "拒绝"]
Severity = Literal["deal_breaker", "negotiable", "minor"]
Overall = Literal["能成", "改一改能成", "谈不成"]


class Clause(BaseModel):
    clause_id: str
    text: str


class Persona(BaseModel):
    """一个当事人的设定。bottom_line 是私密的，对方的 agent 看不到。"""

    name: str
    role: str = Field(description="原告 / 被告 / 申请人 / 被申请人")
    position: str = Field(description="公开立场，双方都知道的")
    bottom_line: str = Field(description="私密底线，只有他自己的 agent 能看到")
    notes: str = Field(default="", description="性格、顾虑、过往恩怨等")


class SimulationCase(BaseModel):
    case_id: str
    summary: str
    parties: dict[str, Persona] = Field(description="key 用甲方/乙方")
    plan: list[Clause]


class ClauseReaction(BaseModel):
    clause_id: str
    verdict: Verdict
    reason: str = Field(description="为什么。必须能指回人设或案情里的某一条")
    what_would_change: str = Field(
        description="什么条件下会转为接受。拒绝或有条件接受时必填；"
                    "如果说不出来，说明这条不是真的拒绝，而是情绪。")
    evidence: str = Field(description="依据的是人设/案情里的哪句话，逐字引用")


class PartyReaction(BaseModel):
    overall: str = Field(description="整体态度，一句话")
    reactions: list[ClauseReaction]
    bottom_line_hint: str = Field(description="他最多能让到哪 —— 给裁判看，不给对方看")


class RejectionPoint(BaseModel):
    clause_id: str
    raised_by: str
    point: str = Field(description="这条会在哪里被打回，一句话")
    severity: Severity
    fix: str = Field(description="建议怎么改这一条，要具体到能写进下一版方案")


class SimulationResult(BaseModel):
    rejection_points: list[RejectionPoint] = Field(default_factory=list)
    overall: Overall
    next_move: str = Field(description="如果要改，第一个该动哪一条，怎么动")


@dataclass
class SimRun:
    result: SimulationResult | None
    a_reaction: PartyReaction | None = None
    b_reaction: PartyReaction | None = None
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


SYS_PARTY = """你在扮演一场调解里的**一方当事人**。

你不是调解员，不是 AI 助手，**你是坐在这张桌子上、有自己利益的人。**

对着调解员提出的方案，**逐条**说明你的反应：

- **接受** —— 这条我能认
- **有条件接受** —— 大体能认，但要改一点，或你答应我一件事
- **拒绝** —— 这条我不干

三条铁律：

1. **你的默认是"不接受"。** 调解员是拿一个方案来试探你的，你不会因为对方开口就点头。
   只有真的没碰到你的底线、而且对你没坏处，你才接受。

2. **拒绝必须说清"什么条件下会接受"。**
   说不出条件的拒绝，是情绪，不是立场 —— 那种情况请标成"有条件接受"并写出条件。
   （只有真的动到你底线、且没有任何交换余地时，才允许条件写"没有"。）

3. **你只能谈你自己的底线，不许替对方做决定。**
   不可以说"他应该……"、"这样对他也好"。

另外：
- 你的**私密底线**不能让对方知道 —— 但你要守住它。
- reason 和 evidence 要能指回你人设或案情里的具体内容，**逐字引用**。
- 不要客气，不要因为对方是邻居就妥协。真人不会。

只输出 JSON。"""

USER_PARTY = """案情：
{summary}

你是：{name}（{role}）
你的公开立场：{position}
你的私密底线（不能透露，但要守住）：{bottom_line}
补充：{notes}

调解员提出的方案：
{plan}

{opponent_block}

请逐条给出你的反应，并输出：
{{
  "overall": "你的整体态度，一句话",
  "reactions": [
    {{
      "clause_id": "第一条的编号",
      "verdict": "接受 / 有条件接受 / 拒绝",
      "reason": "为什么",
      "what_would_change": "什么条件下会接受；拒绝时必须写清楚",
      "evidence": "依据人设或案情里的哪句话，逐字引用"
    }}
  ],
  "bottom_line_hint": "你最多能让到哪（给裁判看，不给对方看）"
}}"""

SYS_JUDGE = """你是这次预演的**裁判**。你不判谁对谁错，
你的任务是：把双方的逐条反应汇总成**可执行的打回点清单**。

规则：

1. **一条打回点 = 一个条款上的一处阻挠。** 不要合并，不要写总评。
2. `severity` 三级：
   - `deal_breaker` —— 这条不过，整个方案就不成立
   - `negotiable` —— 可以谈，但要改或要加东西
   - `minor` —— 措辞或细节，改一下就行
3. `fix` 必须**具体到能写进下一版方案**。
   不要写"加强沟通"这种话；要写"把 30 天改成 45 天，并写明街道提供清运车辆"。
4. **如果一方在每条上都"接受"，要在 next_move 里标出来** —— 那多半是没读进去，
   或者底线给错了，不是真的全同意。

只输出 JSON。"""

USER_JUDGE = """案情：
{summary}

方案：
{plan}

甲方的逐条反应：
{a_reaction}

乙方的逐条反应：
{b_reaction}

请汇总成打回点清单：
{{
  "rejection_points": [
    {{
      "clause_id": "第几条",
      "raised_by": "谁打回的",
      "point": "这条会在哪里被打回，一句话",
      "severity": "deal_breaker / negotiable / minor",
      "fix": "建议怎么改，具体到能写进下一版方案"
    }}
  ],
  "overall": "能成 / 改一改能成 / 谈不成",
  "next_move": "如果要改，第一个该动哪一条，怎么动"
}}"""


def _fmt_plan(plan: list[Clause]) -> str:
    return "\n".join(f"{c.clause_id}. {c.text}" for c in plan)


def _call(client: MaaSClient, system: str, user: str, model_cls,
          *, temperature: float, max_tokens: int):
    prompt = user
    last = ""
    for attempt in range(2):
        raw = client.chat(system, prompt, temperature=temperature, max_tokens=max_tokens)
        try:
            return model_cls.model_validate(parse_json(raw)), ""
        except json.JSONDecodeError as exc:
            last = f"JSON 解析失败：{exc}"
        except ValidationError as exc:
            last = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}"
                             for e in exc.errors())
        if attempt == 0:
            prompt = (user + f"\n\n⚠️ 上一次输出有格式问题：{last}\n"
                             "请严格按上面的 JSON 结构重出，只输出 JSON。")
    return None, last


def _check_too_agreeable(name: str, reaction: PartyReaction | None) -> list[str]:
    """全员接受 = 可疑。

    D7 实测过：模型一轮之内从 8000 让到 10000，真人不会这样。
    如果一方每条都"接受"，多半是它没读进去，不是方案真的好。
    """
    if not reaction or not reaction.reactions:
        return []
    if all(r.verdict == "接受" for r in reaction.reactions):
        return [f"{name} 对**每一条**都接受。两种可能："
                "① 方案本来就偏向他 —— 那没问题；"
                "② 底线给得太松，或者它没真读方案 —— 那这个结果不能当真。"
                "请核对是哪种。"]
    return []


def _check_reaction_consistency(name: str, reaction: PartyReaction | None) -> list[str]:
    """判的和写的不许打架。

    真事：甲方对第 3 条判「有条件接受」，条件那栏却写「无条件接受，必须真诚道歉」。
    这种矛盾会直接误导调解员。
    """
    if not reaction:
        return []
    out = []
    for r in reaction.reactions:
        w = (r.what_would_change or "").strip()
        if not w:
            continue
        if r.verdict == "有条件接受" and w.startswith("无条件"):
            out.append(f"{name} 对第 {r.clause_id} 条判「有条件接受」，"
                       f"条件却写「{w[:24]}」—— 自相矛盾")
        if r.verdict == "接受" and ("不接受" in w or "不同意" in w):
            out.append(f"{name} 对第 {r.clause_id} 条判「接受」，"
                       f"条件里却有否定（「{w[:24]}」）—— 自相矛盾")
        # 「无条件接受，但必须……」—— 说了无条件又附条件，等于没说清
        if r.verdict == "接受" and "无条件" in w and any(
                k in w for k in ("但", "必须", "要求", "前提")):
            out.append(f"{name} 对第 {r.clause_id} 条写「{w[:30]}」—— "
                       "一边说无条件一边附条件，调解员没法判断到底接不接受")
        if r.verdict == "拒绝" and not w:
            out.append(f"{name} 对第 {r.clause_id} 条拒绝了，但没写什么条件下会接受")
    return out


def _check_line_coverage(case: SimulationCase, reaction: PartyReaction | None,
                         who: str) -> list[str]:
    """每条条款都要有反应，缺一条就是漏了。"""
    if not reaction:
        return [f"{who} 没有给出反应"]
    got = {r.clause_id for r in reaction.reactions}
    miss = [c.clause_id for c in case.plan if c.clause_id not in got]
    return [f"{who} 漏了对第 {', '.join(miss)} 条的反应"] if miss else []


def simulate(client: MaaSClient, case: SimulationCase,
             temp_party: float = 0.6, temp_judge: float = 0.3) -> SimRun:
    run = SimRun(result=None)
    plan_txt = _fmt_plan(case.plan)

    keys = list(case.parties.keys())
    if len(keys) < 2:
        run.errors.append("至少要有两方当事人")
        return run
    a_key, b_key = keys[0], keys[1]
    a, b = case.parties[a_key], case.parties[b_key]

    # ── 调用 1：甲方 ──
    try:
        a_react, err = _call(
            client, SYS_PARTY,
            USER_PARTY.format(summary=case.summary, name=a.name, role=a.role,
                              position=a.position, bottom_line=a.bottom_line,
                              notes=a.notes, plan=plan_txt, opponent_block=""),
            PartyReaction, temperature=temp_party, max_tokens=1400)
    except LLMError as exc:
        run.errors.append(f"甲方调用失败：{exc}")
        return run
    if a_react is None:
        run.errors.append(f"甲方输出不合 schema：{err}")
        return run
    run.a_reaction = a_react

    # ── 调用 2：乙方（能看到甲方的反应）──
    opponent_block = (
        f"对方（{a.name}）刚才逐条反应如下，你可以针对性地回应，"
        f"但**仍然只谈你自己的底线**：\n"
        f"{json.dumps(a_react.model_dump(), ensure_ascii=False, indent=2)}\n"
    )
    try:
        b_react, err2 = _call(
            client, SYS_PARTY,
            USER_PARTY.format(summary=case.summary, name=b.name, role=b.role,
                              position=b.position, bottom_line=b.bottom_line,
                              notes=b.notes, plan=plan_txt,
                              opponent_block=opponent_block),
            PartyReaction, temperature=temp_party, max_tokens=1400)
    except LLMError as exc:
        run.errors.append(f"乙方调用失败：{exc}")
        return run
    if b_react is None:
        run.errors.append(f"乙方输出不合 schema：{err2}")
        return run
    run.b_reaction = b_react

    # ── 调用 3：裁判 ──
    try:
        result, err3 = _call(
            client, SYS_JUDGE,
            USER_JUDGE.format(
                summary=case.summary, plan=plan_txt,
                a_reaction=json.dumps(a_react.model_dump(), ensure_ascii=False),
                b_reaction=json.dumps(b_react.model_dump(), ensure_ascii=False)),
            SimulationResult, temperature=temp_judge, max_tokens=1600)
    except LLMError as exc:
        run.errors.append(f"裁判调用失败：{exc}")
        return run
    if result is None:
        run.errors.append(f"裁判输出不合 schema：{err3}")
        return run
    run.result = result

    # ── 确定性检查 ──
    run.warnings += _check_too_agreeable(a.name, a_react)
    run.warnings += _check_too_agreeable(b.name, b_react)
    run.warnings += _check_reaction_consistency(a.name, a_react)
    run.warnings += _check_reaction_consistency(b.name, b_react)
    run.warnings += _check_line_coverage(case, a_react, a.name)
    run.warnings += _check_line_coverage(case, b_react, b.name)

    # 裁判漏掉的打回点 —— 只有「拒绝」漏列才算错。
    # 「有条件接受」不报：双方对同一条提了同样的条件，那是共识不是打回点
    # （真事：P1 第2条双方都要"先付钱再签放弃"，裁判不列是对的）。
    listed = {p.clause_id for p in result.rejection_points}
    for who, react in ((a.name, a_react), (b.name, b_react)):
        for r in react.reactions:
            if r.verdict == "拒绝" and r.clause_id not in listed:
                run.warnings.append(
                    f"⚠️ {who} **明确拒绝**了第 {r.clause_id} 条，"
                    "但裁判没把它列进打回点 —— 裁判漏了")

    return run


def render_run(case: SimulationCase, run: SimRun) -> str:
    lines = [f"# 预演：{case.case_id}", "", "## 方案", ""]
    for c in case.plan:
        lines.append(f"{c.clause_id}. {c.text}")
    lines.append("")

    if run.errors:
        lines.append("## ❌ 失败")
        for e in run.errors:
            lines.append(f"- {e}")
        return "\n".join(lines)

    for label, react, key in (("甲方", run.a_reaction, list(case.parties)[0]),
                              ("乙方", run.b_reaction, list(case.parties)[1])):
        if not react:
            continue
        name = case.parties[key].name
        lines.append(f"## {label}：{name}")
        lines.append(f"*{react.overall}*")
        lines.append("")
        for r in react.reactions:
            mark = {"接受": "✅", "有条件接受": "⚠️", "拒绝": "❌"}.get(r.verdict, "?")
            lines.append(f"- {mark} **第 {r.clause_id} 条**：{r.verdict}")
            lines.append(f"  - 为什么：{r.reason}")
            if r.what_would_change and r.what_would_change not in ("没有", "无", ""):
                lines.append(f"  - 什么条件下会接受：{r.what_would_change}")
        lines.append(f"- 底线提示（仅裁判可见）：{react.bottom_line_hint}")
        lines.append("")

    if run.result:
        lines.append("## 打回点")
        lines.append("")
        sev = {"deal_breaker": "🔴 致命", "negotiable": "🟡 可谈", "minor": "⚪ 细节"}
        for p in sorted(run.result.rejection_points,
                        key=lambda x: {"deal_breaker": 0, "negotiable": 1, "minor": 2}[x.severity]):
            lines.append(f"- {sev.get(p.severity, p.severity)} **第 {p.clause_id} 条**"
                         f"（{p.raised_by}）：{p.point}")
            lines.append(f"  - 怎么改：{p.fix}")
        lines.append("")
        lines.append(f"**结论**：{run.result.overall}")
        lines.append(f"**下一步**：{run.result.next_move}")

    if run.warnings:
        lines.append("")
        lines.append("## ⚠️ 检查")
        for w in run.warnings:
            lines.append(f"- {w}")

    return "\n".join(lines)
