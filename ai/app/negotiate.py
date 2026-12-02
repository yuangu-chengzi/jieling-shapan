# -*- coding: utf-8 -*-
"""
多轮对抗推演。

## 和旧版（simulate.py）的根本区别

旧版：方案 → 双方各表态一次 → 裁判汇总。**那是个方案评价器。**

这一版：方案 → 双方**来回对话多轮**，每轮只暴露一点信息 → 最后给**推荐方案**。
底线不是一次说清的，是**被对方一轮一轮逼出来的**。

## 每一轮的产物

每个当事人说话时，除了解释性的 `speech`（对方能看到），
还要给出**只有分析层能看到**的四项：

    position       我现在的立场
    acceptable_if  什么条件下我能接受（还没到就写"还不能"）
    conceded       这一轮我让了什么
    probing        我这一轮在试探对方什么

**立场随轮次移动的过程，就是底线被试探出来的过程。**

## 人在回路

每轮结束，调解员可以改人设（公开立场 / 私密底线 / 生活状况），下一轮立刻生效。
这就是「你可以在过程中修改他们形象，使得结果更准确」。
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, Field, ValidationError

from . import concession as cc
from . import plan_check as pc
from .llm import LLMError, MaaSClient, parse_json
from .streamjson import SpeechExtractor

log = logging.getLogger(__name__)

Role = Literal["甲方", "乙方"]


class Clause(BaseModel):
    clause_id: str
    text: str


class Persona(BaseModel):
    """一个当事人的设定。bottom_line 是私密的，对方 agent 看不到。"""

    name: str
    role: str = ""
    position: str = Field(description="公开立场")
    bottom_line: str = Field(description="私密底线，只有他自己的 agent 看得到")
    life_situation: list[str] = Field(default_factory=list)
    notes: str = ""


class Turn(BaseModel):
    """一轮发言。speech 是说出口的，其余是内部状态。"""

    # 这几个由代码填，不由模型给 —— 模型只需要产出发言内容
    round_no: int = 0
    speaker: str = ""
    speech: str = Field(description="说出口的话")
    position: str = Field(description="当前立场")
    acceptable_if: str = Field(description="什么条件下能接受；还不能就写「还不能」")
    conceded: str = Field(description="这一轮让了什么；没让写「无」")
    probing: str = Field(description="这一轮在试探对方什么")

    # ── 让步的可信度（见 concession.py）──────────────────────────
    concession_source: Literal["换来的", "主动给的", "没让"] = Field(
        default="没让",
        description="这一轮的让步怎么来的：换来的 = 对方给了具体条件我才让；"
                    "主动给的 = 没人逼我，我自己提的；没让 = 这一轮没让步")
    concession_trigger: str = Field(
        default="",
        description="如果是「换来的」，把对方那句话**原样抄一小段**过来；否则留空")
    # ⚠️ 下面这个由代码判，不接受模型的答案
    concession_risk: str = Field(default="", description="（代码填）与本人底线冲突的争点")


class ZopaItem(BaseModel):
    issue: str = Field(description="争点，如 金额 / 道歉 / 工期")
    a_needs: str = Field(description="甲方在这上面的最低要求")
    b_offers: str = Field(description="乙方在这上面最多能给到")
    overlap: Literal["有", "没有", "需要新变量"]
    note: str = ""


class Recommendation(BaseModel):
    """整场推演的结论 —— 给调解员看的东西。"""

    plan: list[Clause] = Field(description="推荐方案，逐条")
    why: str = Field(description="为什么这么改，要指回对话里的哪一句")
    zopa: list[ZopaItem] = Field(default_factory=list)
    unresolved: list[str] = Field(default_factory=list, description="还没解决的")
    next_move: str = Field(description="调解员下一步最先做的那件事")

    # ⚠️ 代码填，不接受模型的答案（见 plan_check.py）
    # 每项 {clause_id, kind, message}，kind 是三选一：
    #   会被打回 / 写了也没用 / 要先确认
    caution: list[dict] = Field(
        default_factory=list,
        description="（代码填）方案里的问题条款。kind 分三类，见 plan_check.py")


#: 状态快照的格式版本。**改字段就加一**，旧快照会明确报错而不是静默丢字段。
NEG_STATE_VERSION = 1


@dataclass
class NegState:
    case_id: str
    summary: str
    plan: list[Clause]
    personas: dict[str, Persona]       # key: 甲方 / 乙方，**可变**
    turns: list[Turn] = field(default_factory=list)
    max_rounds: int = 6
    recommendation: Recommendation | None = None
    warnings: list[str] = field(default_factory=list)

    # ── 快照（checkpoint / 回放 / 评测复现的地基）─────────────────
    # ⚠️ 返回的是**可 JSON 序列化的 dict**，不是字符串 —— LangGraph 的
    #    checkpoint 直接存这个形状，也方便人工 diff。
    def to_json(self) -> dict:
        return {
            "version": NEG_STATE_VERSION,
            "case_id": self.case_id,
            "summary": self.summary,
            "plan": [c.model_dump() for c in self.plan],
            "personas": {k: p.model_dump() for k, p in self.personas.items()},
            "turns": [t.model_dump() for t in self.turns],
            "max_rounds": self.max_rounds,
            "recommendation": (self.recommendation.model_dump()
                               if self.recommendation else None),
            "warnings": list(self.warnings),
        }

    @classmethod
    def from_json(cls, data: dict | str) -> "NegState":
        """从快照恢复。

        ⚠️ 版本对不上直接抛 —— 宁可报错，也不能按新结构去读旧快照，
           那样会把字段悄悄读成默认值，回放出来的结果和当时根本不是一回事。
        """
        if isinstance(data, str):
            data = json.loads(data)
        version = data.get("version")
        if version != NEG_STATE_VERSION:
            raise ValueError(
                f"NegState 快照版本不匹配：{version!r}（当前 {NEG_STATE_VERSION}）")
        rec = data.get("recommendation")
        return cls(
            case_id=data["case_id"],
            summary=data["summary"],
            plan=[Clause.model_validate(c) for c in data.get("plan") or []],
            personas={k: Persona.model_validate(v)
                      for k, v in (data.get("personas") or {}).items()},
            turns=[Turn.model_validate(t) for t in data.get("turns") or []],
            max_rounds=int(data.get("max_rounds", 6)),
            recommendation=Recommendation.model_validate(rec) if rec else None,
            warnings=list(data.get("warnings") or []),
        )

    @property
    def party_count(self) -> int:
        return max(1, len(self.personas))

    @property
    def round_no(self) -> int:
        """已经说完的**轮**数。一轮 = 每个当事人各说一句。

        ⚠️ 这里按「轮」算，不是按「句」算 —— 对话记录里两条发言属于同一轮。
        之前按句算，界面上会出现「双方都没说完就进下一轮」，调解员看着别扭。
        """
        return len(self.turns) // self.party_count

    @property
    def done(self) -> bool:
        return self.round_no >= self.max_rounds

    def speaker(self) -> str:
        """轮流说话。一句一句轮，每 party_count 句算一轮。"""
        keys = list(self.personas.keys())
        return keys[len(self.turns) % len(keys)]

    def is_round_opener(self) -> bool:
        """这一句是不是本轮的**第一句**。开场和中局的措辞不一样。"""
        return len(self.turns) % self.party_count == 0

    def transcript_text(self) -> str:
        if not self.turns:
            return "（还没人说话）"
        lines = []
        for t in self.turns:
            lines.append(f"第{t.round_no}轮 {t.speaker}：{t.speech}")
        return "\n".join(lines)

    def internal_text(self) -> str:
        """内部立场变化 —— 只给最后的分​​析师看，不给对方。"""
        if not self.turns:
            return "（无）"
        out = []
        for t in self.turns:
            mark = cc.label(t)
            mark = f"  ← {mark}" if mark else ""
            out.append(f"第{t.round_no}轮 {t.speaker}\n"
                       f"  立场：{t.position}\n"
                       f"  可接受条件：{t.acceptable_if}\n"
                       f"  本轮让步：{t.conceded}{mark}\n"
                       f"  在试探：{t.probing}")
        return "\n".join(out)


SYS_PARTY = """你在扮演一场调解里的**一方当事人**。你不是调解员，不是助手，你是坐在这张桌子上的人。

{turn_rule}

**三条铁律：**

1. **你只为自己的利益说话，不是为了让调解员好做。**
   该拒绝就拒绝，该强硬就强硬。真人不会因为对方开口就点头。

2. **你的底线不能直接说出来。**
   对方试探你时，你可以含糊、可以反问、可以把话题岔开、可以说"你先把你的数说出来"。
   **只有对方给的条件真的触到你底线时，你才松口，而且要表现得不情愿。**

3. **每一轮至少要透露一点信息，但不要全说。**
   真人谈判就是这样：既不能全交底，也不能一句话不说。

**另外：**
- 说话要像真人，不要写报告，不要列举一二三。
- 你的让步必须是**具体的**（数字、期限、条件），不是"我可以考虑"。
- 如果对方这轮说的完全没触及你的底线，就明确拒绝，并说出你真正想要什么。

**关于让步，必须老实交代：**

让步分两种，性质完全不同：

- **换来的**：对方明确给了某个具体条件（数字、期限、某项义务），你**因为这个才**松口。
  要能指出对方是哪句话。`concession_trigger` 把那一小段**原样抄过来**。
- **主动给的**：没人逼你，你自己为了表示诚意先让一步。

⚠️ **不许对不存在的条件说"换来的"。** 对方上一句里没有具体条件，你只能说主动给的。
被拆穿的话这一轮会作废重来。

⚠️ **不许让出你底线里写明绝不让的东西。**
如果这一轮你忍不住在底线上松了口，那不是"灵活"，那是你没守住角色 ——
分析层会把它标成"与底线冲突"，并且**不会把它当成对方的真实边界**。

只输出 JSON。"""

USER_PARTY = """案情：
{summary}

你是：{name}（{role}）
你的公开立场：{position}
你的私密底线（**绝对不能说出口，但要守住**）：{bottom_line}
生活状况：{life}
补充：{notes}

调解员提出的方案：
{plan}

到目前为止的对话：
{transcript}

第 {round_no} 轮，轮到你说话。

输出：
{{
  "speech": "你说出口的话，像真人说话，不要写报告",
  "position": "你现在的立场（一句话，给自己和分析看）",
  "acceptable_if": "什么条件下你会接受；还不能接受就写「还不能」",
  "conceded": "这一轮你让了什么，要具体；没让就写「无」",
  "probing": "你这一轮在试探对方什么",
  "concession_source": "换来的 / 主动给的 / 没让（三选一，不许含糊）",
  "concession_trigger": "如果填「换来的」，把对方那句话原样抄一小段过来；否则留空"
}}"""


SYS_ANALYST = """你是这次推演的分析师。你读完了整场对话，**包括双方没说出口的东西**。

你不是裁判，不判谁对谁错。你的任务是根据这场对话，给调解员一份**能直接用的东西**：

1. **推荐方案** —— 逐条写。要基于你看到的信息，判断哪一版最可能被两边同时接受。
   不要写"双方各退一步"这种废话，要写具体的数字、期限、条件。
2. **逐争点的接受区间** —— 甲方最低要什么、乙方最多能给什么、有没有重合。
3. **还没解决的** —— 哪些是真的卡死了。
4. **下一步** —— 调解员最先该做的那一件事。

⚠️ **注意**：
- 有些"条件"是嘴上说的，有些是**试探中被逼出来的**（看内部立场的变化）。
  后者更可信。
- 如果反复试探后双方区间**没有重合**，就直说没有，不要硬凑一个方案。
- `why` 要能指回对话里具体哪一句。

⚠️ **让步分三档，内部记录里会标出来，别一视同仁：**

| 标记 | 意思 | 能不能当边界用 |
|---|---|---|
| `← 换来的` | 对方给了具体条件才让的 | ✅ 可以，这是真的交换 |
| `← 主动给的` | 没人逼，自己先让一步 | ⚠️ 打七折，更像客气话 |
| `← ⚠️ 与底线冲突（X）` | 他让了 X，而 X 恰好是他底线里写明绝不让的 | ❌ **绝对不行** |

**最重要的一条**：标了「与底线冲突」的让步是**模拟出来的松动，真人不会这么让**。
推荐方案**不要建在这上面**。

如果实在绕不开（不写这条方案就不成立），必须在该条的 `note` 或 `why` 里写明：
「这条基于第 N 轮 X 的一句松动，与他的底线有出入，**需要当面核实**」。
**不许装作没看见。**

⚠️ **`overlap` 只能填三个词之一，一个字都不能多**：

    有           两边区间有重合，这个争点谈得成
    没有         两边区间没重合，再怎么谈也谈不成
    需要新变量   光在这个争点上加减没用，得引入别的东西（分期、第三方、替代方案…）

**不许写成**「有重合」「部分有」「没有重合」「需要引入新变量」「可能」——
带修饰、带后缀、近义词，全都算错，整份结果会作废。

⚠️ **判断纪律（宁可保守，不许猜）：**

- **只有双方都明确说出可接受的具体数字 / 条件，才填「有」**。
  一方只是「没反对 / 没提 / 没表态」，不算，填「需要新变量」。
- **只有一方明确拒绝了另一方的具体条件，才填「没有」**。
  只是差距大、还没谈拢，填「需要新变量」。
- 金额争点：先把双方原话里的数字写进 `a_needs` / `b_offers`，
  再按数字比较；**不许自己编一个数**。
- **不确定就填「需要新变量」** —— 这是三态存在的意义，不是失败。

只输出 JSON。"""

USER_ANALYST = """案情：
{summary}

调解员最初提的方案：
{plan}

**对话记录（双方说出口的）：**
{transcript}

**内部立场变化（双方没说出口的，只有你能看到）：**
{internal}

请输出：
{{
  "plan": [
    {{"clause_id": "1", "text": "推荐方案的第一条，要具体"}},
    {{"clause_id": "2", "text": "第二条"}}
  ],
  "why": "为什么这么改，指回对话里的具体句子",
  "zopa": [
    {{"issue": "争点名", "a_needs": "甲方最低要求", "b_offers": "乙方最多能给",
      "overlap": "有", "note": "这里只能填 有 / 没有 / 需要新变量 三者之一，不要加修饰"}}
  ],
  "unresolved": ["还没解决的"],
  "next_move": "调解员下一步最先做的那件事"
}}"""


def _fmt_plan(plan: list[Clause]) -> str:
    return "\n".join(f"{c.clause_id}. {c.text}" for c in plan)


# ── 把写歪的 overlap 拉回三态 ────────────────────────────────────────

_OVERLAP = ("有", "没有", "需要新变量")


def _norm_overlap(value) -> str:
    """把「有重合」「部分有」「需要引入新变量」这类近乎对的写法拉回三态。

    ⚠️ 为什么要有这个兜底：实测里模型写了三态以外的词，
    pydantic 直接判整份结果不合 schema —— **一场跑了两分钟的推演，
    推荐方案就这么没了**，调解员只能重跑。

    ⚠️ 但**认不出来就返回空字符串**，让它照常失败重试 ——
    宁可报错，也不能瞎猜一个态。那是给调解员看的判断，猜错了比没有更糟。
    """
    s = str(value or "").strip()
    if s in _OVERLAP:
        return s
    # 顺序要紧：「没有」里含「有」，必须先判否定
    if any(k in s for k in ("没有", "没重合", "无", "否", "不重合", "不存在", "谈不成")):
        return "没有"
    if any(k in s for k in ("新变量", "引入", "新条件", "换思路")):
        return "需要新变量"
    if any(k in s for k in ("有", "重合", "一致", "谈得成")):
        return "有"
    return ""


def _fix_recommendation(data: dict) -> tuple[dict, list[str]]:
    """校验前先把 overlap 规整好。返回 (数据, 改了什么)。"""
    notes: list[str] = []
    for i, z in enumerate(data.get("zopa") or [], start=1):
        if not isinstance(z, dict):
            continue
        raw = z.get("overlap")
        fixed = _norm_overlap(raw)
        if fixed and fixed != raw:
            notes.append(f"第 {i} 个争点的重合判断「{raw}」按「{fixed}」处理")
            z["overlap"] = fixed
    return data, notes


#: 「一方还没说清」的写法。命中就不许判「有」
_VAGUE = re.compile(r"未明确|没提|未提|未表态|不清楚|不知道|待定|再看看|未给出|没有说|未说")
_MONEY_ISSUE = ("赔偿", "补偿", "金额", "损失", "赔款")


def _one_money(text: str) -> float | None:
    """抠出唯一的金额；抠不准（0 个 / 多个 / 太小的数字）返回 None。"""
    from .validate import extract_numbers
    vals = sorted({round(v, 2) for _, v in extract_numbers(text or "") if v >= 100})
    return vals[0] if len(vals) == 1 else None


def _stabilize_zopa(rec: Recommendation) -> list[str]:
    """把「价值判断」里最飘的部分用代码收一收（不调模型）。

    两类校正，都是**保守方向**：
      1. 判「有」但一方没给出明确条件 → 降为「需要新变量」，不许猜。
      2. 金额争点两边都抠得出数：乙给的 < 甲要的 → 判「没有」。
    只动「有」：不把「没有 / 需要新变量」强行改成「有」——
    没有明确证据时，保守比乐观安全。
    """
    notes: list[str] = []
    for i, z in enumerate(rec.zopa, start=1):
        if z.overlap != "有":
            continue
        a, b = (z.a_needs or "").strip(), (z.b_offers or "").strip()
        if not a or not b or _VAGUE.search(a) or _VAGUE.search(b):
            z.overlap = "需要新变量"
            notes.append(f"第 {i} 个争点「{z.issue}」双方条件不明确，"
                         "重合判断改为「需要新变量」")
            continue
        if any(k in z.issue for k in _MONEY_ISSUE):
            va, vb = _one_money(a), _one_money(b)
            if va is not None and vb is not None and vb < va:
                z.overlap = "没有"
                notes.append(f"第 {i} 个争点「{z.issue}」按数字比较："
                             f"甲要 {va:g}，乙给 {vb:g}，没有重合")
    return notes


def _call(client: MaaSClient, system: str, user: str, model_cls,
          *, temperature: float, max_tokens: int, fix=None, on_delta=None):
    """调一次，做一次格式重试。

    `fix` 是可选的「校验前先规整」钩子：拿解析出来的 dict，返回
    (改好的 dict, 改了什么)。用来兜那些**近乎对**的写法，
    免得一个词不对就作废整份结果。
    """
    prompt = user
    last = ""
    for attempt in range(2):
        # 流式只在第一遍开：格式不对要重出时，再流一遍会让用户看见两句话
        # 第二遍不再让 chat 自己重试 429：两层各重试一遍 = 最坏 8 次调用。
        # 第一遍用默认预算（429 最多 3 次），第二遍只留 1 次机会。
        raw = client.chat(system, prompt, temperature=temperature,
                          max_tokens=max_tokens,
                          on_delta=on_delta if attempt == 0 else None,
                          retries=None if attempt == 0 else 0)
        try:
            data = parse_json(raw)
        except json.JSONDecodeError as exc:
            last = f"JSON 解析失败：{exc}"
            if attempt == 0:
                log.warning("模型 JSON 解析失败，重试一次（%s）：%s",
                            model_cls.__name__, last)
                prompt = (user + f"\n\n⚠️ 上一次输出有格式问题：{last}\n"
                                 "请严格按上面的 JSON 结构重出，只输出 JSON。")
            continue
        notes: list[str] = []
        if fix is not None:
            data, notes = fix(data)
        try:
            return model_cls.model_validate(data), notes
        except ValidationError as exc:
            last = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}"
                             for e in exc.errors())
        if attempt == 0:
            log.warning("模型输出不合 schema，重试一次（%s）：%s",
                        model_cls.__name__, last)
            prompt = (user + f"\n\n⚠️ 上一次输出有格式问题：{last}\n"
                             "请严格按上面的 JSON 结构重出，只输出 JSON。")
    log.warning("模型输出两次都不合 schema（%s）：%s", model_cls.__name__, last)
    return None, [last]


def _party_system(round_no: int, total: int, opener: bool) -> str:
    """按「第几轮 + 是不是本轮第一句」决定说话姿态。

    ⚠️ 一轮里两个人都要说一句。第一个开口的人是回应上一轮的对方，
    不是重新开场 —— 措辞要跟着变，否则第二个人会当成第一次看到方案。
    """
    if round_no == 1 and opener:
        rule = "这是**开场**。调解员刚把方案摆上桌，你要说出你的第一反应。"
    elif round_no >= total:
        rule = "这是**最后一轮**。你要给出最终立场：接，还是不接，什么条件。"
    elif opener:
        rule = "这是**新一轮**。上一轮对方刚说完，你先回应他，再争取你的利益。"
    else:
        rule = "这是**同一轮里你接话**。对方刚说的那些就在眼前，直接回他。"
    return SYS_PARTY.format(turn_rule=rule)


def speak(client: MaaSClient, state: NegState, *,
          temperature: float = 0.7, on_speech=None,
          retry_hint: str = "", last_chance: bool = False) -> Turn | None:
    """让当前该说话的那一方说一句 —— **只调模型，不把发言记进 state**。

    `on_speech` 不为空时走流式：每多吐几个字就回调一次**到目前为止的整句话**
    （不是增量片段）。界面上按整句替换最省事，也不会因为一次丢包就错位。

    `retry_hint` 是「这一句越界了，重跑」时加重的约束（争点名，如「道歉」）。
    只在调解员选了「重跑」时由图上带进来 —— **不是给模型更多自由，是更少**。
    `last_chance` 为真表示这是最后一次重说机会（图上按重说上限算好），
    要把「再越界就只能记下来」说死。

    ⚠️ 拆出来给 LangGraph 用：`speak` 是**有模型的节点**，`commit` 是
       **没有模型的节点**。图上这一刀必须真实存在，不能只是画着好看。

    ⚠️ 流出来的是**中途状态**，不是结论。格式校验、让步核对、
        底线冲突判定全都在流结束之后 —— 用户看到的字也许会改主意，
        但**分析层永远拿不到没校验过的东西**。
    """
    if state.done:
        return None
    who = state.speaker()
    p = state.personas[who]
    life = "、".join(p.life_situation) if p.life_situation else "（未填）"

    rnd = state.round_no + 1
    system = _party_system(rnd, state.max_rounds, state.is_round_opener())
    if retry_hint:
        # ⚠️ 这是「拦停之后」的加重约束：上一次的发言让出了底线里写明绝不让的东西，
        #    调解员选择重跑。告诉模型具体是哪件事，别让它换个说法再让一次。
        system += (f"\n\n⚠️ **上一句你让出了「{retry_hint}」，而这件事写在你自己的私密底线里，"
                   f"写明绝不让。** 这一轮**不许再让「{retry_hint}」** —— "
                   f"守住它，用别的方式（反问、拖延、要求对方先给条件）争取利益。")
        system += (f"\n\n你自己的私密底线原文是：「{p.bottom_line}」。"
                   f"这一轮**任何在「{retry_hint}」上的让步都不允许** —— "
                   f"不要提、不要答应、不要含糊；宁可把问题推回给对方。")
        if last_chance:
            system += (f"\n\n⚠️ 这已经是**最后一次重说**了：上一次重说仍然越界。"
                       f"如果你这一句还是让了「{retry_hint}」，系统会**直接把它"
                       f"替换成守住底线的版本**，你这句话就白说了。")
    user = USER_PARTY.format(
        summary=state.summary, name=p.name, role=p.role or who,
        position=p.position, bottom_line=p.bottom_line, life=life,
        notes=p.notes or "（无）", plan=_fmt_plan(state.plan),
        transcript=state.transcript_text(), round_no=rnd)

    sink = None
    if on_speech is not None:
        extractor = SpeechExtractor()

        def sink(chunk: str) -> None:  # noqa: F811
            text = extractor.feed(chunk)
            if text is not None:
                on_speech(text)

    turn, notes = _call(client, system, user, Turn,
                        temperature=temperature, max_tokens=700, on_delta=sink)
    if turn is None:
        state.warnings.append(f"第{rnd}轮 {who} 的回答格式不对，这一轮先跳过（不是你的问题）；{'；'.join(notes)}")
        return None

    turn.round_no = rnd
    turn.speaker = who
    return turn


def commit(state: NegState, turn: Turn) -> list[str]:
    """把这一句记进对话，并做让步核对 —— **不调模型**。

    ⚠️ `concession_risk` 由这里填。模型说「换来的」不算数，代码核过才算。

    返回这次核对产生的提醒（也已记进 state.warnings）。
    """
    p = state.personas[turn.speaker]
    prev = state.turns[-1] if state.turns else None
    notes = cc.audit(turn, prev, p)
    state.warnings.extend(notes)
    state.turns.append(turn)
    return notes


def step(client: MaaSClient, state: NegState, *,
         temperature: float = 0.7, on_speech=None) -> Turn | None:
    """跑一轮（一个人说一次话）。返回这一轮，失败返回 None。

    等价于 `speak()` + `commit()`，接口和以前一样。
    """
    turn = speak(client, state, temperature=temperature, on_speech=on_speech)
    if turn is None:
        return None
    commit(state, turn)
    return turn


def analyze(client: MaaSClient, state: NegState, *,
            temperature: float = 0.15) -> Recommendation | None:
    """分析师出推荐方案 —— **只调模型，不跑规则**。

    同样拆给 LangGraph：`analyze` 有模型，`attach_caution` 没有。
    """
    user = USER_ANALYST.format(
        summary=state.summary, plan=_fmt_plan(state.plan),
        transcript=state.transcript_text(), internal=state.internal_text())
    # 2600：关掉思考后正文变长，1400 实测在 char 2447 处被截断
    # （"Unterminated string"），表现为 finalize 一律 502
    rec, notes = _call(client, SYS_ANALYST, user, Recommendation,
                       temperature=temperature, max_tokens=2600,
                       fix=_fix_recommendation)
    if rec is None:
        state.warnings.append(f"分析师这次的回答格式不对，先跳过（不是你的问题）；{'；'.join(notes)}")
        return None
    # 规整过的地方要说出来 —— 那是我们替模型做的判断，不能悄悄改
    for n in notes:
        state.warnings.append(f"重合判断已规整：{n}")
    for n in _stabilize_zopa(rec):
        state.warnings.append(f"重合判断已校正：{n}")

    state.recommendation = rec
    return rec


def attach_caution(state: NegState) -> list[pc.Finding]:
    """结论层规则收口 —— **不调模型**。

    ⚠️ 分析师可能自己发明了一个没人答应过的折中
       （实测：乙方全程没松口道歉，方案里照样写「赵某口头说一句对不起」）。
       另外几条规则（案外人义务 / 既有协议失效 / 开放私人空间 /
       罚则过重 / 缺司法确认）都来自调解员的亲口指出，见 plan_check.py。
    """
    rec = state.recommendation
    if rec is None:
        return []
    found = pc.check_plan(rec.plan, state.personas)

    # ⚠️ 越界让步是**调解员选择「接受风险」**留下来的，不是被忽略的。
    #    这个标记必须一直挂在推荐方案上 —— 重建 recommendation 时也要重新扫一遍
    #    turns，不能指望模型自觉写进去。
    for t in state.turns:
        if t.concession_risk:
            found.append(pc.Finding(
                "", "要先确认",
                f"推荐方案基于第 {t.round_no} 轮 {t.speaker} 的让步"
                f"「{t.conceded}」，而「{t.concession_risk}」写在他的底线里、"
                f"写明绝不让 —— 这条结论需要当面核实。"))

    rec.caution = [f.as_dict() for f in found]
    state.warnings.extend(f"{f.kind}：{f.message}" for f in found)
    return found


def finalize(client: MaaSClient, state: NegState, *,
             temperature: float = 0.15) -> Recommendation | None:
    """对话结束，出推荐方案。等价于 `analyze()` + `attach_caution()`。"""
    rec = analyze(client, state, temperature=temperature)
    if rec is None:
        return None
    attach_caution(state)
    return rec


def update_persona(state: NegState, role: str, **changes) -> None:
    """调解员中途改人设。下一轮立刻生效。"""
    p = state.personas.get(role)
    if not p:
        raise ValueError(f"没有这个当事人：{role}")
    for k, v in changes.items():
        if v is None:
            continue
        if hasattr(p, k):
            setattr(p, k, v)
    state.warnings.append(
        f"第 {state.round_no} 轮后，调解员调整了「{p.name}」的设定："
        + "、".join(changes.keys()))


def render(state: NegState) -> str:
    lines = [f"# 对抗推演 · {state.case_id}", ""]

    lines += ["## 方案", ""]
    for c in state.plan:
        lines.append(f"{c.clause_id}. {c.text}")

    lines += ["", "## 对话（双方说出口的）", ""]
    for t in state.turns:
        lines.append(f"**第{t.round_no}轮 · {t.speaker}**")
        lines.append(f"> {t.speech}")
        lines.append(f"*（站在 {t.position}；让步：{t.conceded}；试探：{t.probing}）*")
        lines.append("")

    if state.recommendation:
        r = state.recommendation
        lines += ["## 推荐方案", ""]
        for c in r.plan:
            lines.append(f"{c.clause_id}. {c.text}")
        lines += ["", f"**为什么**：{r.why}", ""]

        if r.zopa:
            lines += ["## 接受区间", "", "| 争点 | 甲方最低 | 乙方最多 | 重合 |", "|---|---|---|---|"]
            for z in r.zopa:
                lines.append(f"| {z.issue} | {z.a_needs} | {z.b_offers} | {z.overlap} |")
            lines.append("")

        if r.unresolved:
            lines += ["## 还没解决的", ""]
            for u in r.unresolved:
                lines.append(f"- {u}")
            lines.append("")

        lines += [f"**下一步**：{r.next_move}"]

    if state.warnings:
        lines += ["", "## ⚠️ 检查", ""]
        for w in state.warnings:
            lines.append(f"- {w}")

    return "\n".join(lines)


def run(client: MaaSClient, state: NegState) -> NegState:
    """跑完整场（命令行用）。UI 那边是一轮一轮调的。"""
    while not state.done:
        if step(client, state) is None:
            break
    if not state.done:
        state.warnings.append(f"只完成了 {state.round_no}/{state.max_rounds} 轮")
    finalize(client, state)
    return state
