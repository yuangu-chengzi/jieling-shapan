# -*- coding: utf-8 -*-
"""
方案生成（推演之前）和方案调整（推演之后）。

## 「偏向某一方」到底是什么意思

定义成：**条款在实体上更靠近那一方的核心诉求** ——
金额往那边靠、义务往对面身上加、期限往那边想要的方向改。

**同时必须避开「那一方自己都不会签」的形态**：兑现不了、没台阶、撕破脸。

> ⚠️ 为什么不定义成「更可能被对方接受」：
> **那是推演要回答的问题。** 生成器去猜，就是拿一次模型直觉顶掉一整场对话，
> 而且没法验证猜得对不对，方向一定会飘。
> 而「金额 600 → 900、乙方义务 +1 条」是**可以逐条核对**的。
>
> 这两种读法大多数时候一致，只在三种情况下分叉（见 docs/方案迭代设计.md §五）：
>   1. 写得越硬，当事人越不敢签（怕对方根本拿不出）
>   2. 当事人真正在乎的东西不在数字上
>   3. 当事人也要关系 —— 还住对门，不想撕破脸

## 结论由代码算，模型只写内容

- **改了哪几条**：代码拿新旧条款逐条 diff，不信模型的自述
- **方向有没有调反**：模型给每条改动标 `favors`，代码数一数
  （往甲调，结果大部分改动都是让乙方占便宜 → 判失败重试）

和 validate.py 的分工一样：模型负责说人话，代码负责算对错。
"""

from __future__ import annotations

import difflib
import json
from typing import Literal

from pydantic import BaseModel, Field, ValidationError

from .llm import MaaSClient, parse_json
from .negotiate import Clause, NegState, Persona

Lean = Literal["toward_a", "balanced", "toward_b"]

_LEAN_RULE = {
    "toward_a": "**往甲方那边调。** 条款在实体上更贴近甲方的核心诉求："
                "金额往甲方的方向靠、义务往乙方身上加、期限往甲方想要的方向改。",
    "toward_b": "**往乙方那边调。** 条款在实体上更贴近乙方的核心诉求："
                "金额往乙方的方向靠、义务往甲方身上加、期限往乙方想要的方向改。",
    "balanced": "**往中间调。** 落在你判断的双方都可能接住的区间里。",
}


# ── 数据结构 ────────────────────────────────────────────────────────

class PlanOption(BaseModel):
    """一份候选初始方案。"""

    key: str = Field(description="lean_a / balanced / lean_b")
    label: str = Field(description="显示用：偏向某某 / 折中")
    why: str = Field(description="为什么这么写，**必须点名动了哪个数或哪项义务**")
    clauses: list[Clause]


class Delta(BaseModel):
    """一条改动的方向声明。代码拿它核对方向有没有调反。"""

    target: str = Field(description="争点名，如 鉴定费 / 工期 / 道歉形式")
    before: str = Field(description="改之前")
    after: str = Field(description="改之后")
    favors: Literal["甲方", "乙方", "中立"] = Field(description="这条改动让谁占便宜")


class Revision(BaseModel):
    clauses: list[Clause] = Field(description="**完整的**新条款列表")
    deltas: list[Delta] = Field(default_factory=list)
    why: str = Field(description="要指回第几轮谁说了什么")


# ── 提示词：候选方案 ────────────────────────────────────────────────
#
# ⚠️ 2026-11-19 从「一次调用写三份」改成「一次写一份，调三次」。
#
# 起因：MaaS 换模型（deepseek-v4-flash 下线，改用 deepseek-v4.1-flash-1017）。
# 新模型想得久得多 —— 起草方案时 1800 个 token **全被思维链吃光**，正文为空。
# 把 max_tokens 提到 6000 仍然解析失败，而关掉思考后单次只要 5 秒，
# **但三份方案的相似度到了 0.95** —— 等于给了三个一样的选项。
#
# 实测三种写法：
#   一次调用开思考  34s，还是解析失败
#   一次调用关思考   5s，三份相似度 0.95（没法用）
#   三次调用关思考  11s，三份相似度 0.24 / 0.36 / 0.45（见 docs/换模型-2026-11-19.md）
#
# 拆开之后还有个额外好处：**第一份 3 秒就出来**，不用等三份全写完。
# 而且某一份失败不影响另外两份 —— 以前是一次失败全都没有。

SYS_ONE = """你是人民调解员的方案起草助手。起草**一份**初始调解方案。

**这份的倾向：**
{lean}

⚠️ **偏向一方，不等于把另一方逼到没有退路。** 这份必须是「那一方真的会签」的：
- 不写对方根本拿不出来的数（对方是退休老人、继承人，你写一次性赔五万，签了也是废纸，回头还得去起诉）
- 不撕破脸（公开张贴道歉信、当众检讨这类，当事人自己往往不愿意 —— 他们还住对门）
- 给对方留台阶

**硬要求：**

1. 每条条款必须是**可执行的具体动作**：谁、做什么、多少钱、多少天。
   不许写「双方各退一步」「妥善处理」「加强沟通」这种没法执行的空话。
2. `why` 不能只说「对某一方有利」。**必须点名**：动了哪个数（如 600 → 900）、
   加了哪项义务、改了哪个期限。没有具体数字或义务的 `why` 一律不合格。
3. 写完自己检查：这份方案摆在桌上，那一方会签吗？不会就改。

只输出 JSON。"""

USER_ONE = """案情：
{summary}

当事人：
{parties}

请起草「{label}」这一份，严格按下面的结构输出（字段名一个字都不能改）：

{{
  "why": "…",
  "clauses": [
    {{"clause_id": "1", "text": "…"}},
    {{"clause_id": "2", "text": "…"}}
  ]
}}"""


class PlanOne(BaseModel):
    """一次调用产出的单份方案。key 和 label 由代码给，不由模型编。"""

    why: str = Field(description="为什么这么写，**必须点名动了哪个数或哪项义务**")
    clauses: list[Clause]


# ── 提示词：基于推演结果调整 ────────────────────────────────────────

SYS_REVISE = """你是人民调解员的方案修订助手。一场对抗推演刚刚跑完，调解员要把方案往某个方向调。

**你手上的东西比调解员多**：除了双方说出口的话，还有他们**没说出口的内部立场** ——
每一轮的真实立场、什么条件下能接受、这一轮让了什么、在试探什么。
**嘴上说的可能是策略，内部立场更可信。**

**这次要往哪边调：**

{lean_rule}

**硬要求：**

1. 输出**完整的新条款列表**，不是只给改动的那几条。条数可以和原来不同。
2. 每条改动都写进 `deltas`：争点名、改之前、改之后、这条让谁占便宜。
   `favors` 要**如实写** —— 往一边调却把便宜给了对面，方向就调反了，会被打回。
3. `why` 必须指回推演里真实发生的事：第几轮、谁说了什么、他让到哪一步。
4. **不许出现对话里没有的新数字。** 涨价要涨得有依据。
5. 如果推演结果表明这个方向根本走不通（比如对方在那一点上是原则性对立），
   就**保持原样**并在 `why` 里说清楚 —— **不要硬编一个看起来更好的方案**。
6. 仍然要避开「那一方自己都不会签」的形态：兑现不了、没台阶、撕破脸。

只输出 JSON。"""

USER_REVISE = """案情：
{summary}

当前方案：
{plan}

**对话记录（双方说出口的）：**
{transcript}

**内部立场（双方没说出口的，只有你看得到）：**
{internal}

分析师上一轮给的推荐方案：
{recommendation}

调解员的额外要求：{note}

请输出：
{{
  "clauses": [{{"clause_id": "1", "text": "…"}}],
  "deltas": [
    {{"target": "争点名", "before": "改之前", "after": "改之后", "favors": "甲方 / 乙方 / 中立"}}
  ],
  "why": "指回第几轮谁说了什么"
}}"""


# ── 工具 ────────────────────────────────────────────────────────────

def _parties_text(personas: dict[str, Persona]) -> str:
    lines = []
    for role, p in personas.items():
        life = "、".join(p.life_situation) if p.life_situation else "（未填）"
        lines.append(f"- {role}：{p.name}（生活状况：{life}）")
        lines.append(f"  公开立场：{p.position or '（未填）'}")
        lines.append(f"  私密底线：{p.bottom_line or '（未填）'}")
        if p.notes:
            lines.append(f"  补充：{p.notes}")
    return "\n".join(lines)


def _fmt_plan(clauses: list[Clause]) -> str:
    return "\n".join(f"{c.clause_id}. {c.text}" for c in clauses)


def _rec_text(state: NegState) -> str:
    r = state.recommendation
    if not r:
        return "（还没有推荐方案）"
    txt = _fmt_plan(r.plan) + f"\n\n为什么：{r.why}"
    # ⚠️ 上一版被代码标出「当事人没答应过」的地方，调整时必须一起给它看 ——
    #    不然它会在新一版里原样再踩一遍（实测：练琴案连着两次写了书面道歉）
    if getattr(r, "caution", None):
        lines = []
        for c in r.caution:
            # 兼容两种形状：现在存的是 {clause_id, kind, message}
            if isinstance(c, dict):
                lines.append(f"- 【{c.get('kind', '')}】{c.get('message', '')}")
            else:
                lines.append(f"- {c}")
        txt += ("\n\n⚠️ 上一版被代码查出来的问题条款：\n"
                + "\n".join(lines)
                + "\n新方案要避开它们，或者明确说明这一次为什么能成。")
    return txt


def _call(client: MaaSClient, system: str, user: str, model_cls, *,
          temperature: float, max_tokens: int, on_delta=None, on_reasoning=None,
          thinking: bool | None = None):
    """带一次格式重试的调用。失败返回 (None, 错误说明)。

    `on_delta` 不为空时走流式。**只在第一遍开**：格式不对重出时再流一遍，
    用户会看到同样的方案重新长一次，像是系统出错了。
    """
    prompt = user
    last = ""
    for attempt in range(2):
        raw = client.chat(system, prompt, temperature=temperature, max_tokens=max_tokens,
                          on_delta=on_delta if attempt == 0 else None,
                          on_reasoning=on_reasoning if attempt == 0 else None,
                          thinking=thinking)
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


def _similarity(a: list[Clause], b: list[Clause]) -> float:
    """两份方案的相似度。用条款正文整体比对，够抓「三份写得差不多」。"""
    ta = "\n".join(c.text for c in a)
    tb = "\n".join(c.text for c in b)
    return difflib.SequenceMatcher(None, ta, tb).ratio()


def diff_clauses(before: list[Clause], after: list[Clause]) -> list[dict]:
    """逐条 diff。**改了什么由代码算，不信模型自述。**

    按 clause_id 对齐；新方案里没有的算删掉，多出来的算新增，正文不同算改。
    """
    old = {c.clause_id: c.text for c in before}
    new = {c.clause_id: c.text for c in after}
    out = []
    for cid in sorted(set(old) | set(new), key=lambda x: (len(x), x)):
        if cid in old and cid in new:
            if old[cid].strip() != new[cid].strip():
                out.append({"clause_id": cid, "kind": "改",
                            "before": old[cid], "after": new[cid]})
        elif cid in new:
            out.append({"clause_id": cid, "kind": "新增", "before": "", "after": new[cid]})
        else:
            out.append({"clause_id": cid, "kind": "删除", "before": old[cid], "after": ""})
    return out


# ── 生成候选方案 ────────────────────────────────────────────────────

def _specs(role_a: str, role_b: str, count: int) -> list[tuple[str, str, str]]:
    """(key, label, 倾向说明)。count 只影响挑哪几份。"""
    all_three = [
        ("lean_a", f"偏向{role_a}",
         f"条款在实体上更贴近{role_a}的核心诉求：金额往{role_a}的方向靠、"
         f"义务往{role_b}身上加、期限往{role_a}想要的方向改。"),
        ("balanced", "折中",
         "落在你判断的双方都可能接住的区间里。"),
        ("lean_b", f"偏向{role_b}",
         f"条款在实体上更贴近{role_b}的核心诉求：金额往{role_b}的方向靠、"
         f"义务往{role_a}身上加、期限往{role_b}想要的方向改。"),
    ]
    if count <= 2:
        # 只要两份时给**两头**，不是「偏向甲方 + 折中」——
        # 少了对面那一头，调解员就没有比价的锚点
        return [all_three[0], all_three[2]]
    return all_three


def generate_options(client: MaaSClient, case_id: str, summary: str,
                     personas: dict[str, Persona], count: int = 3,
                     *, temperature: float = 0.7, on_event=None
                     ) -> tuple[list[PlanOption], list[str]]:
    """起草几份倾向不同的初始方案。**一份一次调用，串行。**

    返回 (方案列表, 警告)。警告非空说明有问题（两份太像 / 某一份没产出），
    **不要静默吞掉** —— 让调解员知道这次给的东西可能不可靠。

    某一份失败**不拖累另外两份**：能出几份就出几份，失败原因进 warnings。
    """
    warnings: list[str] = []
    roles = list(personas.keys())
    if len(roles) < 2:
        raise ValueError("至少要两方当事人才能起草方案")
    role_a, role_b = roles[0], roles[1]

    options: list[PlanOption] = []
    for i, (key, label, lean) in enumerate(_specs(role_a, role_b, count)):
        if on_event is not None:
            # 不发「思考中」：起草时思考是关的（见上面的注释），
            # 发了就是在演戏。这里只告诉界面「第 i 份开始写了」。
            on_event({"type": "writing", "index": i})

        system = SYS_ONE.format(lean=lean)
        user = USER_ONE.format(summary=summary, parties=_parties_text(personas),
                               label=label)
        # max_tokens 给 1600：900 时实测被截断（"Unterminated string"），
        # 关掉思考后模型在条款上写得更啰嗦，不能按旧模型的预算给
        out, err = _call(client, system, user, PlanOne,
                         temperature=temperature, max_tokens=1600, thinking=False)
        if out is None or not out.clauses:
            warnings.append(f"「{label}」这一份没写出来：{err or '条款为空'}")
            continue

        opt = PlanOption(key=key, label=label, why=out.why, clauses=out.clauses)
        options.append(opt)
        if on_event is not None:
            on_event({"type": "item", "index": i, "value": opt.model_dump()})

    if len(options) < 2:
        warnings.append(f"只产出 {len(options)} 份方案，不够比较")
        return options, warnings

    # ⚠️ 「几份写得差不多」仍然要查 —— 三次调用不保证三份真的不同。
    # 实测分离调用后相似度降到 0.24~0.45，但换个案子可能又贴回去。
    for i in range(len(options)):
        for j in range(i + 1, len(options)):
            ratio = _similarity(options[i].clauses, options[j].clauses)
            if ratio > 0.92:
                warnings.append(
                    f"「{options[i].label}」和「{options[j].label}」几乎一样"
                    f"（相似度 {ratio:.0%}）—— 这两份没有比较价值")

    # 每份都得说清动了什么，不许只写「更有利于甲方」
    for o in options:
        if not any(ch.isdigit() for ch in o.why):
            warnings.append(f"「{o.label}」的说明里没有任何具体数字，可能是空话")

    return options, warnings


# ── 基于推演结果调整方案 ────────────────────────────────────────────

def _check_direction(lean: Lean, deltas: list[Delta]) -> str | None:
    """核对方向有没有调反。返回问题描述，没问题返回 None。

    规则：往一边调，至少有一条让那一边占便宜，而且**不能多数都便宜了对面**。
    （允许一条补偿性的让步 —— 比如把金额提上去，同时把付款期限放宽，
      那仍是在往甲方那边调。）
    """
    a = sum(1 for d in deltas if d.favors == "甲方")
    b = sum(1 for d in deltas if d.favors == "乙方")

    # 允许打平：往甲方调的同时给乙方放宽个期限，仍然算往甲方调。
    # 但一条都没便宜甲方、或者让乙方占便宜的更多，那就是调反了。
    if lean == "toward_a" and not (a >= 1 and a >= b):
        return f"要求往甲方调，但改动里甲方占便宜 {a} 条、乙方占便宜 {b} 条 —— 方向反了"
    if lean == "toward_b" and not (b >= 1 and b >= a):
        return f"要求往乙方调，但改动里甲方占便宜 {a} 条、乙方占便宜 {b} 条 —— 方向反了"
    return None


def revise(client: MaaSClient, state: NegState, lean: Lean, note: str = "",
           *, base: str = "plan",
           temperature: float = 0.4) -> tuple[Revision | None, list[dict], list[str]]:
    """看完推演，把方案往某个方向调一次。

    `base`：
      - `plan`（默认）—— 以**本场谈的那一版**为起点
      - `recommendation` —— 以**分析师刚给的那份推荐方案**为起点
        （2026-11-24 用户反馈：出了推荐方案还去调原来那版，推荐方案就白出了）

    返回 (修订结果, 代码算出来的逐条 diff, 警告)。
    """
    warnings: list[str] = []
    if not state.turns:
        raise ValueError("还没有任何对话，先跑几轮再调方案")

    src = state.plan
    if base == "recommendation":
        rec = state.recommendation
        if rec is None or not rec.plan:
            raise ValueError("还没有推荐方案，不能以它为基准调整")
        src = rec.plan

    system = SYS_REVISE.format(lean_rule=_LEAN_RULE[lean])
    user = USER_REVISE.format(
        summary=state.summary, plan=_fmt_plan(src),
        transcript=state.transcript_text(), internal=state.internal_text(),
        recommendation=_rec_text(state), note=note or "（无）")

    # 2600：关掉思考后输出更长，1800 会和 finalize 一样被截断
    rev, err = _call(client, system, user, Revision,
                     temperature=temperature, max_tokens=2600)
    if rev is None:
        warnings.append(f"方案调整失败：{err}")
        return None, [], warnings

    changed = diff_clauses(src, rev.clauses)
    if not changed:
        warnings.append("改完和原来一模一样 —— 这次调整没有产生任何变化")
        return rev, changed, warnings

    problem = _check_direction(lean, rev.deltas)
    if problem:
        # 给模型一次说清的机会，而不是直接把明显调反的结果塞给调解员
        retry_user = (user + f"\n\n⚠️ 上一次的改动方向有问题：{problem}\n"
                             "请重新调整，并让 favors 如实反映每条改动到底便宜了谁。")
        rev2, err2 = _call(client, system, retry_user, Revision,
                           temperature=temperature, max_tokens=2600)
        if rev2 is not None:
            changed2 = diff_clauses(src, rev2.clauses)
            if changed2 and not _check_direction(lean, rev2.deltas):
                return rev2, changed2, warnings
            # 没修好，用最新这份交出去，但下面要明说
            rev, changed = rev2, changed2
        # 重试也没修好 —— 照实说，不假装成功
        warnings.append(f"{problem}（已重试一次，仍未修正；请人工核对下面这份）")

    return rev, changed, warnings


def render_options(options: list[PlanOption], warnings: list[str]) -> str:
    lines = ["# 候选方案", ""]
    for o in options:
        lines.append(f"## {o.label}（{o.key}）")
        for c in o.clauses:
            lines.append(f"{c.clause_id}. {c.text}")
        lines += ["", f"*为什么：{o.why}*", ""]
    if warnings:
        lines += ["## ⚠️ 检查", ""] + [f"- {w}" for w in warnings]
    return "\n".join(lines)
