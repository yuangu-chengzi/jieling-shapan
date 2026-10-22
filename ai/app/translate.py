# -*- coding: utf-8 -*-
"""
翻译流水线。

结构（D10 要求）：

    原话 + 案情
        ↓
    [调用 A] surface_demand + 主假设 + 底线 + 可解性 + 措辞
        ↓
    [调用 B] 红队：只做一件事 —— 找出与 surface_demand 相反的可能
              （**独立调用**，看不到 A 的主假设，避免被带跑）
        ↓
    [代码] 确定性校验层
        ↓
    [代码] 投影出两个视图

为什么红队必须独立调用：
    如果和主假设在同一次调用里生成，模型会顺着自己的结论往下写，
    "相反的解释"就永远是个标签（上一版 12 条只有 2 条成立）。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from pydantic import ValidationError

from .llm import MaaSClient, LLMError, parse_json
from .render import project_brief
from .schema import (Analysis, BriefView, CaseContext, Finding,
                     RedTeamResult)
from .validate import has_blocking, validate


@dataclass
class TranslateResult:
    analysis: Analysis | None
    brief: BriefView | None
    findings: list[Finding] = field(default_factory=list)
    redteam: RedTeamResult | None = None
    errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.analysis is not None and not has_blocking(self.findings)


SYS_MAIN = """你是人民调解的辅助分析系统。你的任务不是替调解员下结论，
而是把当事人**此刻**说的话拆成可检验的假设。

三条铁律：
1. **先写清楚他字面在要什么**（surface_demand）。这是后面判"相反"的唯一参照物。
   不写清楚，后面的一切都是空的。
2. 主假设只能是**同向但更深**或**同向但更具体**，**不许冒充相反**。
   相反的那一条由另一个人（红队）单独负责，你不要越界。
3. 凡是说"他能接受到什么程度"，必须写成**带条件的**：
   「目前……；若对方……，则可能……」—— 人是在动的，不是一个数。

【可解性的三个值，必须按下面的定义判，不许凭感觉】

先问一句：**调解员现在手上已经有的东西够不够成交？**

- 「**有解**」——用**现有筹码**就能成交。
  现有筹码 = 已经摆在桌面上的钱、已经提出的让步、方案里已经写着的条款。
  判据：不用再给任何新东西，双方也能签。

- 「**需引入新变量**」——现有筹码不够，**必须再加一样现在方案里没有的东西**。
  新变量包括：新技术方案（导光管、改结构）、分期付款、第三方出钱、正式道歉、
  换个人来谈、给搬迁时间。
  判据：只有在加了某样东西之后才可能成交，而且你说得出那样东西是什么。

- 「**原则性对立**」——**加什么都谈不成**。
  判据：存在一个双方都不肯让的核心点，且没有中间选项。

三者的分界是「要不要加东西」，不是「难不难」。
**难但不用加东西 → 有解。容易但必须加东西 → 需引入新变量。**

另外：
- 每条 evidence 必须**逐字引用**原话或案情原文，不许改写、不许概括。
- **不许写「同上」「见上」「略」** —— 每一条都要把原文真的写出来。
  写了占位等于没写，会被判为无效依据。
- 措辞的 suitability 必须和 why 一致：说了任何不适合的场景，就不能标"适合直接说"。
- 案子在争什么方向，方案就必须往那个方向走。争"光不够"就给增加光的方案，
  绝不能给遮挡光的方案。

只输出 JSON。"""

USER_MAIN = """{case}

{who}说：「{said}」

输出：
{{
  "surface_demand": {{
    "literal_demand": "他字面上在要什么，一句话，≤30字",
    "axis": "情绪轴 / 经济轴 / 两者都有",
    "evidence": "原话里哪一句，逐字引用"
  }},
  "hypotheses": [
    {{"hypothesis": "同向但更深/更具体的一种解释", "evidence": "逐字引用", "confidence": "高/中/低"}},
    {{"hypothesis": "另一种同向解释", "evidence": "逐字引用", "confidence": "高/中/低"}}
  ],
  "conditional_position": "目前能接受到什么程度；若对方做出什么，可能怎么变",
  "solvability": "有解 / 需引入新变量 / 原则性对立",
  "solvability_reason": "现有筹码够不够成交？不够的话，必须加的那样东西具体是什么？（一句话说清）",
  "suggested_wording": {{
    "text": "一句可以的话；若此刻不该说，写空字符串",
    "suitability": "适合直接说 / 只供参考看人下菜 / 此刻不要说",
    "why": "为什么这么标，必须与 suitability 一致"
  }}
}}"""

SYS_RED = """你是红队。你的唯一任务：**找出与当事人表面上要的东西相反的可能**。

别人的分析你不看，你只对一件事负责。

判据（必须同时满足，否则就是没找到）：
1. **真的相反**：与 surface_demand 的方向相反，不是"更深一层"，也不是"更强烈"。
   例：他说"我要拆房" → 相反是"他其实不想拆，拆是抬价手段"。
   反例："他其实很在意被尊重" —— 这是更深，不是相反。
2. **有依据**：必须能指出原话或案情里的哪个细节支持它。编的不算。
3. **会改变动作**：这条成立的话，调解员**接下来问的第一个问题会不一样**。

   怎么判（必须真的做这个比较，不许凭感觉）：
   - 先写出：如果按表面诉求理解，调解员下一句会问什么
   - 再写出：如果这条相反的成立，他下一句会问什么
   - **两个问题一样 → 这条不成立**，因为它不改变任何事。

   例：主假设"他要道歉"→ 下一步问"您希望他怎么道歉？"
       相反"他要的不是道歉，是钱"→ 下一步问"您心里的数是多少？"
       两个问题不同 → 成立。

⚠️ **找不到就老实说找不到。**
返回 found=false 并说明为什么。编一条凑数的，比空着有害得多。"""

USER_RED = """{case}

{who}说：「{said}」

他字面上在要的是：{surface}

请判断：有没有一种**与上面相反**的可能？

输出：
{{
  "found": true 或 false,
  "contrary": {{
    "hypothesis": "相反的那种可能",
    "negates": "它否定的是『他字面上在要什么』的哪一部分",
    "evidence": "逐字引用原话或案情原文",
    "if_true_changes": "如果这条成立，调解员接下来问的第一个问题会是什么？把这句话具体写出来",
    "falsifier": "什么观察能推翻它",
    "confidence": "高/中/低"
  }},
  "why_not": "found=false 时说明为什么找不到；found=true 时留空"
}}

⚠️ 如果 found=false，contrary 写 null。不要为了填满格式而编。"""


def _call_validated(client: MaaSClient, system: str, user: str, model_cls,
                    *, temperature: float, max_tokens: int):
    """调一次，校验 schema；不合格就带着错误信息**重试一次**。

    为什么要有重试：模型偶尔把枚举写成近义词（"情绪"而不是"情绪轴"）。
    schema 已经做了归一化，归一不了的走这里重问一次 —— 比整句作废强。
    重试也失败就老实报错，不兜底。
    """
    prompt = user
    last_err = ""
    for attempt in range(2):
        raw = client.chat(system, prompt, temperature=temperature, max_tokens=max_tokens)
        try:
            return model_cls.model_validate(parse_json(raw)), ""
        except json.JSONDecodeError as exc:
            last_err = f"JSON 解析失败：{exc}"
        except ValidationError as exc:
            last_err = _pydantic_error(exc)
        if attempt == 0:
            prompt = (user + f"\n\n⚠️ 你上一次的输出有格式问题：{last_err}\n"
                             "请严格按上面的 JSON 结构重新输出，只输出 JSON。")
    return None, last_err


def _pydantic_error(exc: ValidationError) -> str:
    parts = []
    for e in exc.errors():
        loc = ".".join(str(x) for x in e.get("loc", ()))
        parts.append(f"{loc}: {e.get('msg')}")
    return "; ".join(parts)


# 判断类任务要稳，角色扮演类任务才需要发散。
# 这两个温度是分开的，别混用。
DEFAULT_TEMP_MAIN = 0.3
DEFAULT_TEMP_RED = 0.6


def analyse(client: MaaSClient, ctx: CaseContext, who: str, said: str,
            temp_main: float = DEFAULT_TEMP_MAIN,
            temp_red: float = DEFAULT_TEMP_RED) -> TranslateResult:
    source = ctx.summary + "\n" + said
    out = TranslateResult(analysis=None, brief=None)

    # ── 调用 A：主分析 ──
    try:
        analysis, err = _call_validated(
            client, SYS_MAIN,
            USER_MAIN.format(case=ctx.summary, who=who, said=said),
            Analysis, temperature=temp_main, max_tokens=1400,
        )
    except LLMError as exc:
        out.errors.append(f"主分析调用失败：{exc}")
        return out
    if analysis is None:
        out.errors.append(f"主分析输出不合 schema（已重试一次）：{err}")
        return out

    # ── 调用 B：红队（独立，只拿 surface_demand）──
    try:
        red, err2 = _call_validated(
            client, SYS_RED,
            USER_RED.format(case=ctx.summary, who=who, said=said,
                            surface=analysis.surface_demand.literal_demand),
            RedTeamResult, temperature=temp_red, max_tokens=900,
        )
    except LLMError as exc:
        out.errors.append(f"红队调用失败：{exc}")
        red, err2 = None, str(exc)
    if red is None:
        out.errors.append(f"红队输出不合 schema：{err2}")
        red = RedTeamResult(found=False, why_not="红队输出无法解析，本次未做反读")

    out.redteam = red
    analysis.contrary = red.contrary if red.found else None

    # ── 确定性校验 ──
    out.findings = validate(analysis, ctx, source)

    # ── 投影 ──
    out.analysis = analysis
    out.brief = project_brief(analysis, out.findings)
    return out
