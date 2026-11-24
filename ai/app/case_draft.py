# -*- coding: utf-8 -*-
"""从一段大白话里整理出一个案子（标题 / 案情 / 两方当事人）。

## 为什么要有这个

调解员手上本来就有案子，让他先学会填表单是反的 —— 他更愿意先讲一遍
「楼上漏水，两家吵了半年」。这里把那段话抽成结构化数据，缺什么再问什么。

## 三条硬规矩

1. **只整理用户说过的**，不补编细节。用户没提金额，就不要写金额 ——
   编出来的案情会一路带到预演里，比没有更糟。
2. **`bottom_line` 一律留空。** 那是调解员对当事人的私下判断，
   直接决定预演怎么谈；让模型猜等于让它自己设边界（见 docs/让步实验-结果.md）。
3. 信息不够时 **`ready=false` 并提问**，一次只问最关键的 1–2 个缺口 ——
   一口气列七条，用户就不填了。
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from .llm import MaaSClient, parse_json

SYS = """你是人民调解员的录入助手。用户会用大白话讲一个纠纷，你要把它整理成"案子"。

**硬要求：**

1. **只整理用户说过的。** 用户没提金额、没提时间，你就不要写 ——
   编出来的细节会一路带到后面的预演里，比缺着更糟。
2. 两方当事人要有称呼（张先生、602 业主、楼上那家都行）。role 固定用「甲方」「乙方」。
3. **bottom_line（私下底线）一律留空字符串。** 那是调解员自己的判断，
   不许替他猜，也不许从对话里推断。
4. 判断信息够不够：
   - 够：有标题、有 80 字以上的案情摘要、两方都有称呼 → `ready: true`，`questions: []`
   - 不够：`ready: false`，`questions` 里放**最关键的 1–2 个**缺口，用问用户的话来写
5. 摘要写清：谁和谁、因为什么、现在卡在哪。

只输出 JSON。"""

USER = """用户到目前为止说的话：

{convo}

请输出（字段名不能改）：
{{
  "ready": false,
  "questions": ["还差什么，用一句话问"],
  "title": "一句话标题",
  "summary": "80-150 字案情摘要",
  "parties": [
    {{"role": "甲方", "name": "称呼", "position": "他的公开诉求"}},
    {{"role": "乙方", "name": "称呼", "position": "他的公开诉求"}}
  ]
}}"""


class DraftParty(BaseModel):
    role: str = Field(default="")
    name: str = Field(default="")
    position: str = Field(default="")
    #: 永远是空 —— 见模块说明第 2 条
    bottom_line: str = Field(default="")


class DraftOut(BaseModel):
    ready: bool = False
    questions: list[str] = Field(default_factory=list)
    title: str = ""
    summary: str = ""
    parties: list[DraftParty] = Field(default_factory=list)


#: 这些「名字」等于没写。模型在信息不足时会很诚实地填「待补充」，
#: 但长度校验会把它当成真名字 —— 实测「我想调解一个纠纷」能直接建出一个
#: 标题叫「待补充：纠纷基本情况」的案子（2026-11-24）
_PLACEHOLDER = {"", "待补充", "待定", "未知", "不详", "未提供", "未说明",
                "甲方", "乙方", "当事人", "对方", "某人"}

#: 摘要里出现这些，说明模型在写「信息不足」而不是在写案情
_META_SUMMARY = ("尚未说明", "信息不足", "不足以整理", "需要补充", "还没有提供")


def _norm(d: DraftOut) -> DraftOut:
    """把模型的输出规整到「能落库」的样子，并重新判定 ready。"""
    parties = []
    for p in d.parties[:2]:
        role = (p.role or "").strip() or ("甲方" if not parties else "乙方")
        parties.append(DraftParty(role=role, name=(p.name or "").strip(),
                                  position=(p.position or "").strip(),
                                  bottom_line=""))
    d.parties = parties
    d.title = (d.title or "").strip()
    d.summary = (d.summary or "").strip()

    missing = []
    if len(d.parties) < 2 or any(p.name.strip() in _PLACEHOLDER for p in d.parties):
        missing.append("两方当事人分别怎么称呼？")
    if len(d.summary) < 40 or any(w in d.summary for w in _META_SUMMARY):
        missing.append("能再说说事情经过吗？比如什么时候开始的、现在卡在哪。")
        d.summary = ""
        d.title = ""

    # 名字是占位的，标题也别留着占位语
    if any(p.name.strip() in _PLACEHOLDER for p in d.parties):
        d.title = ""
    if not d.title and len(d.summary) >= 40:
        d.title = d.summary[:20]

    # 模型说 ready 但字段不全 → 不信它，按字段重新判
    if missing:
        d.ready = False
        # 已经问过的不重复问
        d.questions = (d.questions + missing)[:2]
    elif d.ready:
        d.questions = []
    else:
        # 字段齐了但模型说不够 → 也给用户一个能点的下一步
        d.ready = True
        d.questions = []
    return d


def draft(client: MaaSClient, messages: list[dict]) -> dict:
    convo = "\n".join(
        f"{'调解员' if m.get('role') == 'user' else '助手'}：{m.get('content', '')}"
        for m in messages if m.get("content"))
    raw = client.chat(SYS, USER.format(convo=convo[-2000:]),
                      temperature=0.3, max_tokens=900)
    out = _norm(DraftOut.model_validate(parse_json(raw)))
    return out.model_dump()
