# -*- coding: utf-8 -*-
"""
翻译流水线。

   原话 + 案情
       ↓
   [调用 A] 句子级抽取：表面诉求、碰到哪些争点、主假设、这句话的性质、措辞
       ↓
   [调用 B] 红队：只做一件事 —— 找出与表面诉求相反的可能（独立调用）
       ↓
   [代码] 确定性校验
       ↓
   [代码] 投影出速览视图

⚠️ **句子级不判"有没有解"**（D13）。
   那是争点级的事，由 assess.py 用代码算。
   在句子级问，六句同案必然同值，稳定而无效。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from pydantic import ValidationError

from .llm import LLMError, MaaSClient, parse_json
from .render import project_brief
from .schema import Analysis, BriefView, CaseContext, Finding, RedTeamResult
from .validate import has_blocking, validate

# 判断类任务要稳，角色扮演类任务才需要发散。
DEFAULT_TEMP_MAIN = 0.3
DEFAULT_TEMP_RED = 0.6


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
而是把当事人**此刻**说的这一句话拆开，让调解员看清它是什么。

【一】先写清楚他字面在要什么（surface_demand）。这是后面判"相反"的唯一参照物。

【二】标出这句话碰到了哪些**争点**（issues），以及**他在这争点上站哪边**。
    一句话可以碰多个争点。
    可选（**只能从这六个里选**）：
      daylight  采光 / 通风 / 日照 / 渗漏 / 滴水 / 通行 / 噪音
      structure 拆除 / 搭建 / 改建 / 恢复原状 / 排除妨碍
      money     金额 / 赔偿 / 损失 / 费用
      apology   道歉 / 认错 / 尊重
      process   协商程序本身的分歧（"没跟我商量就动工""不肯来谈"）
                ⚠️ 单纯叙述"物业来看过""我报修过"**不算争点**，那是背景
      relocation 搬迁 / 安置 / 居住

    一句话确实什么都没碰到，就返回空数组 —— **不要硬凑一个码**。

    每个争点要给三样：
    · stance —— 他要什么：`要` / `不要` / `维持现状` / `不明`
    · negotiability —— **在这个争点上**这句话是什么性质：
        开价（报了个数，可以谈）/ 条件（有"如果/除非/只要"，可以换）/
        红线（明确说不行、绝不可能、没得谈）/ 已让步（退了一步）/
        情绪表达（主要在发泄，没有可抓的筹码）
    · quote —— 原话里对应这个争点的片段，**逐字引用**

    ⚠️ **stance 和 negotiability 都是争点级的，不是整句话的。**
       一句话可以碰多个争点，在不同争点上性质完全不同。
       例：「道歉必须做到，赔偿我只要两千，好说」
           → apology 这个争点：stance=要，negotiability=**红线**
           → money   这个争点：stance=要，negotiability=**开价**
       如果你给整句话只判一个性质，就会把「对钱松、对道歉硬」
       误判成「整句都好谈」，然后踩到红线。

【四】主假设只能"同向但更深"或"同向但更具体"，**不许冒充相反**。
    相反的那一条由另一个人（红队）单独负责，你不要越界。

【五】⚠️ **不要判断"这个案子有没有解"。**
    那是案件层面的事，由别人按争点算。你只管这一句话。

另外：
- 每条 evidence / quote 必须**逐字引用**原话或案情原文，不许改写、不许概括。
- **不许写「同上」「见上」「略」** —— 写了等于没写。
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
  "issues": [
    {{"issue_code": "daylight|structure|money|apology|process|relocation",
      "stance": "要 / 不要 / 维持现状 / 不明",
      "negotiability": "开价 / 条件 / 红线 / 已让步 / 情绪表达",
      "quote": "原话里对应这个争点的片段，逐字引用"}}
  ],
  "hypotheses": [
    {{"hypothesis": "同向但更深/更具体的一种解释", "evidence": "逐字引用", "confidence": "高/中/低"}},
    {{"hypothesis": "另一种同向解释", "evidence": "逐字引用", "confidence": "高/中/低"}}
  ],
  "conditional_position": "目前能接受到什么程度；若对方做出什么，可能怎么变（不要写成固定数字）",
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
   - 先写出：按表面诉求理解，调解员下一句会问什么
   - 再写出：这条相反的成立，他下一句会问什么
   - **两个问题一样 → 这条不成立**，因为它不改变任何事。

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


def _pydantic_error(exc: ValidationError) -> str:
    parts = []
    for e in exc.errors():
        loc = ".".join(str(x) for x in e.get("loc", ()))
        parts.append(f"{loc}: {e.get('msg')}")
    return "; ".join(parts)


def _call_validated(client: MaaSClient, system: str, user: str, model_cls,
                    *, temperature: float, max_tokens: int):
    """调一次，校验 schema；不合格就带着错误信息重试一次。"""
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


def analyse(client: MaaSClient, ctx: CaseContext, who: str, said: str,
            temp_main: float = DEFAULT_TEMP_MAIN,
            temp_red: float = DEFAULT_TEMP_RED) -> TranslateResult:
    source = ctx.summary + "\n" + said
    out = TranslateResult(analysis=None, brief=None)

    # ── 调用 A：句子级抽取 ──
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
    # 耦合检测要用整句原话，不是模型给的 quote
    analysis.raw_text = said

    # ── 确定性校验 ──
    out.findings = validate(analysis, ctx, source, addressee=who)

    # ── 投影 ──
    out.analysis = analysis
    out.brief = project_brief(analysis, out.findings)
    return out
