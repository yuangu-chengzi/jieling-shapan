# -*- coding: utf-8 -*-
"""
输出结构定义。

对应 docs/Phase0-发现记录.md D10 的四条修法：
  - surface_demand：先写清"他字面在要什么"，否则"相反"没有参照物
  - contrary 带 negates / if_true_changes / falsifier：让"相反"可检验
  - 所有字段都留着给校验层用

⚠️ 设计原则：**能算的不要问模型。**
   solvability、数字、角色方向这些，校验层要能独立复核。
"""

from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator

Axis = Literal["情绪轴", "经济轴", "两者都有"]
Solvability = Literal["有解", "需引入新变量", "原则性对立"]
Suitability = Literal["适合直接说", "只供参考看人下菜", "此刻不要说"]
Confidence = Literal["高", "中", "低"]


class CaseContext(BaseModel):
    """案件上下文 + 角色表。

    角色表和方向约束**模型看不到** —— 它们只给校验层用。
    模型给一个答案，校验层拿事实去核对它，而不是让模型自己保证。
    """

    case_id: str
    summary: str
    # 角色表：谁掏钱、谁收钱。用于抓"付款方写成收款方"这类方向错。
    payer: str = Field(description="掏钱的一方")
    receiver: str = Field(description="收钱的一方")
    # 方向约束：本案如果在争"光不够"，就禁止出现遮阳类方案
    forbid_terms: list[str] = Field(default_factory=list,
                                    description="本案方向相反、禁止出现的词")
    must_terms: list[str] = Field(default_factory=list,
                                  description="出现时必须伴随的正面词，可选")
    # 允许的称呼：party_id -> 案情里出现过的称呼
    allowed_appellations: dict[str, list[str]] = Field(default_factory=dict)
    # 当事人性别：party_id -> 男/女/未知。用于抓"王某被叫成王大姐"
    party_gender: dict[str, str] = Field(default_factory=dict)


def _norm_enum(value, mapping: dict[str, tuple[str, ...]], default: str) -> str:
    """把模型给的近义写法归一到枚举。

    模型经常写"情绪"而不是"情绪轴"、"都有"而不是"两者都有"。
    因为这个词写错就把整句分析废掉，太脆了。但**归不到就抛**，
    不要静默兜底 —— 上一版的教训是静默降级会掩盖真问题。
    """
    if not isinstance(value, str):
        raise ValueError(f"期望字符串，收到 {type(value).__name__}")
    text = value.strip()
    for canonical, keys in mapping.items():
        if text == canonical:
            return canonical
        if any(k in text for k in keys):
            return canonical
    raise ValueError(f"无法归一到枚举：{value!r}")


_AXIS_MAP = {
    "两者都有": ("两者", "都有", "兼有", "情绪轴和经济轴", "情绪与经济", "情绪和经济"),
    "情绪轴": ("情绪", "情感", "感受"),
    "经济轴": ("经济", "金钱", "钱"),
}


class SurfaceDemand(BaseModel):
    """他字面在要什么 —— 后面判"相反"的唯一参照物。"""

    literal_demand: str = Field(description="他字面上在要什么，一句话，不超过 30 字")
    axis: Axis
    evidence: str = Field(description="原话里哪一句让你这么判断，逐字引用")

    @field_validator("axis", mode="before")
    @classmethod
    def _v_axis(cls, v):
        # 先看是不是同时提到两条轴，再退到单轴
        if isinstance(v, str) and "情绪" in v and "经济" in v:
            return "两者都有"
        return _norm_enum(v, _AXIS_MAP, "两者都有")


class Hypothesis(BaseModel):
    """一条主假设。只允许"同向但更深"或"同向但更具体"，不许冒充相反。"""

    hypothesis: str
    evidence: str = Field(description="必须逐字引用原话或案情原文")
    confidence: Confidence


class Contrary(BaseModel):
    """相反的解释 —— **必须由独立的一次调用生成**，不能和主假设同一次出。"""

    hypothesis: str
    negates: str = Field(description="它否定的是 surface_demand 的哪一部分，逐字指出")
    evidence: str = Field(description="必须逐字引用原话或案情原文")
    if_true_changes: str = Field(
        description="如果这条成立，调解员接下来问的第一个问题（具体写出这句话）。"
                    "如果和按表面诉求该问的一样，说明它不改变动作 —— 那就不成立")
    falsifier: str = Field(description="什么观察能推翻它")
    confidence: Confidence


class RedTeamResult(BaseModel):
    """红队的输出。

    ⚠️ **允许 found=False。** 强制每条都凑一个"相反"，正是上一版变成模板的原因
    （D10：12 条里只有 2 条真正成立）。说实话"这条找不到相反的可能"，
    比编一个更诚实，也更有用。
    """

    found: bool = Field(description="是否找到真正与原话相反的动机")
    contrary: Optional[Contrary] = None
    why_not: str = Field(default="", description="found=false 时，说明为什么找不到")


_SOLV_MAP = {
    "原则性对立": ("原则性", "无解", "谈不拢", "不能调"),
    "需引入新变量": ("新变量", "引入", "需要新的", "补变量"),
    "有解": ("有解", "可解", "能解", "可以谈"),
}

_SUIT_MAP = {
    "此刻不要说": ("不要说", "别说", "不该说", "不宜说", "暂时不"),
    "只供参考看人下菜": ("参考", "看人下菜", "视情况"),
    "适合直接说": ("适合", "直接说", "可以用"),
}


class Wording(BaseModel):
    text: str
    suitability: Suitability
    why: str

    @field_validator("suitability", mode="before")
    @classmethod
    def _v_suit(cls, v):
        return _norm_enum(v, _SUIT_MAP, "此刻不要说")


class Analysis(BaseModel):
    """一次完整的分析。红队的 contrary 由调用方合并进来。"""

    surface_demand: SurfaceDemand
    hypotheses: list[Hypothesis] = Field(default_factory=list, max_length=3)
    contrary: Optional[Contrary] = None
    conditional_position: str = ""
    solvability: Solvability
    solvability_reason: str = ""
    suggested_wording: Optional[Wording] = None

    @field_validator("solvability", mode="before")
    @classmethod
    def _v_solv(cls, v):
        return _norm_enum(v, _SOLV_MAP, "需引入新变量")


class Finding(BaseModel):
    """校验层的一条发现。"""

    code: str
    severity: Literal["high", "medium", "low"]
    field: str
    message: str
    evidence: str = ""


class BriefView(BaseModel):
    """速览视图 —— **由代码从 Analysis 投影出来，不重新生成、不改写判断和数字**。"""

    main: str
    contrary: str
    verdict: str
    say: Optional[str] = None
    warning: Optional[str] = None
