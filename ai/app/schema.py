# -*- coding: utf-8 -*-
"""
数据结构。

分三层（D13 的结论）：

    句子级  —— 模型抽取：这句话在说什么、什么语气、下一步该问什么
    争点级  —— **代码算**：每个争点各自缺口在哪
    案件级  —— **代码投影**：只是聚合，不重新生成

⚠️ 关键决定：**句子级不再判"有没有解"**。
   上一版在句子级问案件级的问题，六句同案必然同值，
   稳定是稳定了，区分度是 0。见 docs/Phase0-发现记录.md D12/D13。
"""

from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator

Axis = Literal["情绪轴", "经济轴", "两者都有"]
Confidence = Literal["高", "中", "低"]

# 这句话是什么性质 —— 句子级唯一该做的"判断"
Negotiability = Literal["开价", "条件", "红线", "情绪表达", "已让步"]

# 争点受控词表。不在这张表里的走 other。
IssueCode = Literal["daylight", "structure", "money", "apology",
                    "process", "relocation", "other"]

ISSUE_LABEL = {
    "daylight": "采光/通风",
    "structure": "拆除/结构",
    "money": "金额/补偿",
    "apology": "道歉/尊重",
    "process": "程序/协商",
    "relocation": "居住安置",
    "other": "其他",
}

# 争点状态四态。**「信息不足」是新增的** ——
# 没有这一档，"不知道对方底线"会被折叠成"需引入新变量"（D13）
IssueStatusValue = Literal["有解", "需引入新变量", "原则性对立", "信息不足"]

Suitability = Literal["适合直接说", "只供参考看人下菜", "此刻不要说"]


class CaseContext(BaseModel):
    """案件上下文 + 角色表 + 方向约束。

    这些是**事实**，模型看不到，只给代码校验和聚合用。
    """

    case_id: str
    summary: str
    payer: str = Field(description="掏钱的一方")
    receiver: str = Field(description="收钱的一方")
    parties: list[str] = Field(default_factory=list, description="当事人名，顺序即 a/b")
    forbid_terms: list[str] = Field(default_factory=list,
                                    description="本案方向相反、禁止出现的词")
    allowed_appellations: dict[str, list[str]] = Field(default_factory=dict)
    party_gender: dict[str, str] = Field(default_factory=dict)
    # 调解员确认过的绑定关系：signal_id -> independent / dependent
    coupling_resolutions: dict[str, str] = Field(default_factory=dict)


class SurfaceDemand(BaseModel):
    """他字面在要什么 —— 后面判"相反"的唯一参照物。"""

    literal_demand: str = Field(description="他字面上在要什么，一句话，≤30 字")
    axis: Axis
    evidence: str = Field(description="原话里哪一句，逐字引用")

    @field_validator("axis", mode="before")
    @classmethod
    def _v_axis(cls, v):
        if isinstance(v, str) and "情绪" in v and "经济" in v:
            return "两者都有"
        return _norm_enum(v, _AXIS_MAP, "两者都有")


Stance = Literal["要", "不要", "维持现状", "不明"]


class IssueRef(BaseModel):
    """这句话碰到了哪个争点，以及**在这个争点上他站哪边**。

    ⚠️ `stance` 是争点级的立场，不是整句话的性质。
       第 4 句整体是"提条件"，但它对 `structure` 的立场是"要拆"。
       只有按争点记立场，才能判出"两边要的方向相反"。
    """

    issue_code: IssueCode
    stance: Stance = Field(description="在这个争点上他要什么：要 / 不要 / 维持现状 / 不明")
    negotiability: Negotiability = Field(
        description="**在这个争点上**这句话是什么性质：开价 / 条件 / 红线 / 已让步 / 情绪表达")
    quote: str = Field(description="原话里对应这个争点的片段，逐字引用")

    @field_validator("stance", mode="before")
    @classmethod
    def _v_stance(cls, v):
        return _norm_enum(v, _STANCE_MAP, "不明")

    @field_validator("negotiability", mode="before")
    @classmethod
    def _v_neg(cls, v):
        return _norm_enum(v, _NEGOTIABILITY_MAP, "情绪表达")


class Hypothesis(BaseModel):
    """主假设。只能"同向但更深"或"同向但更具体"，不许冒充相反。"""

    hypothesis: str
    evidence: str = Field(description="必须逐字引用原话或案情原文")
    confidence: Confidence


class Contrary(BaseModel):
    """相反的解释 —— 必须由独立的一次调用生成。"""

    hypothesis: str
    negates: str = Field(description="它否定的是 surface_demand 的哪一部分")
    evidence: str = Field(description="必须逐字引用")
    if_true_changes: str = Field(
        description="如果成立，调解员接下来问的第一个问题会变成什么（写出这句话）")
    falsifier: str = Field(description="什么观察能推翻它")
    confidence: Confidence


class RedTeamResult(BaseModel):
    """红队输出。**允许 found=False** —— 编一条凑数的比空着有害。"""

    found: bool
    contrary: Optional[Contrary] = None
    why_not: str = Field(default="")


class Wording(BaseModel):
    text: str
    suitability: Suitability
    why: str

    @field_validator("suitability", mode="before")
    @classmethod
    def _v_suit(cls, v):
        return _norm_enum(v, _SUIT_MAP, "此刻不要说")


class Analysis(BaseModel):
    """**句子级**分析。注意：这里没有 solvability。"""

    surface_demand: SurfaceDemand
    issues: list[IssueRef] = Field(default_factory=list,
                                   description="这句话碰到的争点")
    hypotheses: list[Hypothesis] = Field(default_factory=list, max_length=3)
    contrary: Optional[Contrary] = None
    conditional_position: str = ""
    suggested_wording: Optional[Wording] = None
    # 原话全文，耦合检测要用。exclude=True 表示不进序列化。
    raw_text: str = Field(default="", exclude=True)


# ── 争点级（由代码构建，不经过模型）──────────────────────────────

class IssueCell(BaseModel):
    """一个当事人在一个争点上的状态。"""

    party: str
    quotes: list[str] = Field(default_factory=list)
    stances: list[str] = Field(default_factory=list,
                               description="这个人在这个争点上的立场")
    negotiabilities: list[str] = Field(default_factory=list)
    amounts: list[float] = Field(default_factory=list,
                                 description="这个争点上出现过的金额（已折算）")
    spoken: bool = Field(default=False, description="这个人有没有就这个争点说过话")


# ── 争点绑定（正交维度，不改变 status）────────────────────────────

CouplingKind = Literal["明示", "疑似"]
CouplingResolution = Literal["independent", "dependent"]
HeadlineKind = Literal["无争点", "各争点都有解", "部分有解", "需引入新变量",
                       "信息不足", "存在未确认绑定", "已确认绑定"]


class Coupling(BaseModel):
    """一个"疑似绑定"信号。

    ⚠️ **它不改变任何争点的 status。**
       调解员对案子 5 的"金额=有解"勾了同意；把状态降级等于作废他的判断。
       "单独看有解"和"组合后不一定成立"是两件事，必须分开表达。
    """

    signal_id: str
    blocker: str = Field(description="硬的一边，如 apology")
    dependent: str = Field(description="软的一边，如 money")
    party: str
    kind: CouplingKind = Field(description="同句有条件词=明示；只有硬+软共现=疑似")
    evidence: str = Field(description="整句原话，逐字")
    evidence_hash: str
    source_index: int
    resolution: Optional[CouplingResolution] = None


class IssueStatus(BaseModel):
    """一个争点的状态 —— **代码算出来的**。

    status 只表达"**单独看这个争点**，现有筹码够不够"。
    绑定风险记在 coupled_with / coupling_note，不改 status。
    """

    issue_code: str
    label: str
    cells: dict[str, IssueCell] = Field(default_factory=dict)
    status: IssueStatusValue
    reason: str
    missing_variable: Optional[str] = Field(
        default=None,
        description="需引入新变量时，必须点名缺的是什么；点不出就是信息不足")
    # 绑定提示（正交）
    coupled_with: list[str] = Field(default_factory=list)
    coupling_kind: Optional[CouplingKind] = None
    coupling_ids: list[str] = Field(default_factory=list)
    coupling_note: Optional[str] = None
    confirm_question: Optional[str] = None
    # 调解员明确说：时机他平时想不到。所以问题之外还要给时机和影响。
    when_to_ask: Optional[str] = None
    impact: Optional[str] = None
    #: ⚠️ 提问本身的副作用。调解员 2026-11-09 原话：
    #: 「提问本身就有『提醒当事人可以把两件事绑死』的副作用，
    #: 　所以话术一定要轻量化，不要强化绑定思维。」
    ask_caution: Optional[str] = None


class CaseAssessment(BaseModel):
    """案件级 = 争点状态的聚合投影，不重新生成。"""

    issues: list[IssueStatus] = Field(default_factory=list)
    headline: str = ""
    headline_kind: HeadlineKind = "无争点"
    couplings: list[Coupling] = Field(default_factory=list)
    has_unconfirmed_coupling: bool = False


class BriefView(BaseModel):
    """速览 —— **由代码从 Analysis 投影出来，不重新生成、不改写**。"""

    main: str
    contrary: str
    say: Optional[str] = None
    negotiate_hint: Optional[str] = None
    warning: Optional[str] = None


class Finding(BaseModel):
    code: str
    severity: Literal["high", "medium", "low"]
    field: str
    message: str
    evidence: str = ""


# ── 枚举归一化 ──────────────────────────────────────────────────────

def _norm_enum(value, mapping: dict[str, tuple[str, ...]], default: str) -> str:
    """把模型给的近义写法归一到枚举。

    ⚠️ **必须先精确匹配一遍，再退到子串匹配。**
       真踩过：「不要」里含「要」，子串匹配先撞上「要」那个桶，
       于是所有「不要」都被归一成「要」—— 立场永远冲突不起来。
       这个 bug 让「双方立场相反」这条判断完全失效。

    归不到就抛 —— 不静默兜底。静默降级会掩盖真问题。
    """
    if not isinstance(value, str):
        raise ValueError(f"期望字符串，收到 {type(value).__name__}")
    text = value.strip()

    # 第一遍：精确匹配（含 canonical 与各 key）
    for canonical, keys in mapping.items():
        if text == canonical or text in keys:
            return canonical

    # 第二遍：子串匹配
    for canonical, keys in mapping.items():
        if any(k in text for k in keys):
            return canonical

    raise ValueError(f"无法归一到枚举：{value!r}")


_AXIS_MAP = {
    "两者都有": ("两者", "都有", "兼有", "情绪轴和经济轴", "情绪与经济", "情绪和经济"),
    "情绪轴": ("情绪", "情感", "感受"),
    "经济轴": ("经济", "金钱", "钱"),
}

_SUIT_MAP = {
    "此刻不要说": ("不要说", "别说", "不该说", "不宜说", "暂时不"),
    "只供参考看人下菜": ("参考", "看人下菜", "视情况"),
    "适合直接说": ("适合", "直接说", "可以用"),
}

_STANCE_MAP = {
    "维持现状": ("维持现状", "保持不变", "别动", "原样", "现状"),
    "要": ("要", "要求", "希望", "应该", "必须", "支持"),
    "不要": ("不要", "拒绝", "反对", "不同意", "不能", "不愿"),
    "不明": ("不明", "不清楚", "无法判断"),
}

_NEGOTIABILITY_MAP = {
    "红线": ("红线", "非卖品", "不可能", "绝不", "底线", "没得谈", "不行"),
    "已让步": ("已让步", "已经让", "退了一步", "我让步", "已经同意"),
    "开价": ("开价", "报价", "要求", "要价", "赔我", "给我"),
    "条件": ("条件", "如果", "除非", "只要", "若是"),
    "情绪表达": ("情绪", "发泄", "抱怨", "生气"),
}
