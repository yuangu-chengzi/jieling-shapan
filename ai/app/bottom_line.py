# -*- coding: utf-8 -*-
"""给一条写模糊的底线，建议一个具体数字。

## 为什么单独一个文件

`persona_check.py` 的定位是**纯规则、不问模型**（它只判断「这条底线算不算模糊」）。
这里要调模型，性质不一样，分开放，免得以后有人以为人设检查会花 token。

## 为什么不让调解员自己填

他要能自己填就不会写「赔偿可以让」了。这条路径的价值是**给个能改的起点**：
模型按案情推一个数，调解员改成他觉得对的，比从空白开始快。

## ⚠️ 建议的数字不是判断，只是草稿

prompt 里明确要求「按案情里出现过的数额推」，不许凭空造一个大数。
调解员点「采用」之前，界面上要能看到这句话是在建议什么。见 `SYS`。
"""

from __future__ import annotations

import re

from pydantic import BaseModel, Field

from .llm import MaaSClient, parse_json
from .negotiate import Persona

SYS = """你是人民调解员的助手。调解员给一方当事人写了底线，但写得模糊 ——
没有具体数字，模型没法照着谈，会自己编一个，而且往往编到极端。

你要做的：**按案情**给这条底线补一个具体数额或期限。

硬要求：

1. **先看模糊的是哪一维**：是钱（赔偿、鉴定费、补偿）、是期限（多久拆完、多久付），
   还是别的（道歉形式、要不要书面）。**模糊的是哪一维，就给哪一维一个数。**
2. 给钱的时候**从案情里出现过的金额推**（诉求额、修复费、鉴定费），
   不要凭空放大；案情里一个数都没有，就按同类邻里纠纷的常见量级给。
   ⚠️ 不要写成「一分不要」「都行」这种更极端的话 —— 那是原来的毛病，不是解决办法。
3. **数字一律用阿拉伯数字**（1500 元 / 7 天 / 30 日内）。
4. 输出一句当事人自己能说出口的话，例如：
   「可以让，但至少要 1500 元」「最多赔 500，再多就走法院」「7 天内拆，别再拖」。
5. 不要写成法律意见，不要解释法律条文。
6. `why` 一句话说清这个数是从哪来的（引案情里的哪个数）。

只输出 JSON。"""

USER = """案情：
{summary}

两方当事人：
{parties}

要补底线的是：**{role}「{name}」**
他现在写的底线是：「{bottom}」

请按下面的结构输出（字段名不能改）：
{{
  "suggestion": "带上具体数字的一句话",
  "why": "这个数是从哪来的"
}}"""


#: 阿拉伯数字或中文数字都算 —— 「三十日内」和「30 日内」一样有用
_NUM = re.compile(r"[0-9零一二三四五六七八九十百千万亿]")


class Suggestion(BaseModel):
    suggestion: str = Field(description="带具体数字的一句话")
    why: str = Field(description="这个数是从哪来的")


def _parties_text(personas: dict[str, Persona]) -> str:
    lines = []
    for role, p in personas.items():
        lines.append(f"- {role}：{p.name}；公开立场：{p.position or '（未填）'}；"
                     f"底线：{p.bottom_line or '（未填）'}")
    return "\n".join(lines)


def suggest(client: MaaSClient, summary: str, personas: dict[str, Persona],
            role: str) -> tuple[dict | None, str]:
    """返回 ({suggestion, why}, 错误说明)。失败时第一项为 None。"""
    p = personas.get(role)
    if p is None:
        return None, f"没有这个当事人：{role}"
    raw = client.chat(SYS, USER.format(
        summary=summary, parties=_parties_text(personas),
        role=role, name=p.name, bottom=p.bottom_line or "（空）"),
        temperature=0.4, max_tokens=400)
    try:
        out = Suggestion.model_validate(parse_json(raw))
    except Exception as exc:  # noqa: BLE001
        return None, f"建议生成失败：{type(exc).__name__}: {exc}"
    # 没有数字的建议没有意义 —— 这条是「补一个数字」，不是「换个说法」。
    # 中文数字也算数：模型偶尔写「三十日内」，那同样是个边界
    if not _NUM.search(out.suggestion):
        return None, f"模型给的建议里没有数字：{out.suggestion[:40]}"
    return {"suggestion": out.suggestion, "why": out.why}, ""
