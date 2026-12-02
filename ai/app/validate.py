# -*- coding: utf-8 -*-
"""
确定性校验层。

为什么必须有这一层（D10）：
    SYS_FULL 里已经写了「采光不足时必须增加光，不是遮挡光」，
    模型仍然输出了三处「遮阳」。
    **规则写在 prompt 里，不等于会执行。**

所以凡是能算的，都用代码算，不问模型：
  - 数字有没有来源、前后一不一致
  - 谁是付钱方、方向有没有反
  - 引用的"原话"到底在不在原文里
  - 建议措辞的 suitability 和 why 打不打架
  - 本案方向相反的词有没有出现

校验**不修改**输出，只产出 Finding。改不改、怎么改，由上层决定。
"""

from __future__ import annotations

import difflib
import re
import unicodedata
from typing import Iterable

from .schema import Analysis, CaseContext, Finding

# ── 文本归一化 ──────────────────────────────────────────────────────

_PUNCT = "，。、；：？！“”‘’（）《》〈〉【】…—·,.!?;:\"'()[]{}<> \t\r\n"


def norm(text: str) -> str:
    """去标点空白、全角转半角，用于逐字比对。"""
    text = unicodedata.normalize("NFKC", text or "")
    return "".join(ch for ch in text if ch not in _PUNCT)


# ── 数字 ────────────────────────────────────────────────────────────

_NUM_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(万|千)?\s*(元|块|小时|个月|年|%)?")
_CN_NUM_RE = re.compile(r"([零一二两三四五六七八九十百千万]{1,6})\s*(元|块)?")

_CN_DIGITS = {"零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
              "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}
_CN_UNITS = {"十": 10, "百": 100, "千": 1000, "万": 10000}


def cn_to_number(s: str) -> float | None:
    """中文数字转数值。三万 → 30000，八千 → 8000。

    处理口语尾数：两千五 → 2500，一万二 → 12000，一千八 → 1800。
    （带「零」的按完整写法算：一千零八 = 1008，不加尾数。）
    """
    if not s or not any(ch in _CN_UNITS for ch in s):
        return None

    tail = 0
    m = re.match(r"^(.*[十百千万亿])([一二三四五六七八九两])$", s)
    if m and "零" not in s and "〇" not in s:
        prefix = m.group(1)
        lower = {"十": 1, "百": 10, "千": 100, "万": 1000, "亿": 10000000}[prefix[-1]]
        tail = _CN_DIGITS[m.group(2)] * lower
        s = prefix

    total = section = number = 0
    for ch in s:
        if ch in _CN_DIGITS:
            number = _CN_DIGITS[ch]
        elif ch in _CN_UNITS:
            unit = _CN_UNITS[ch]
            if unit == 10000:
                section = (section + number) * unit
                total += section
                section = 0
            else:
                section += (number or 1) * unit
            number = 0
    value = total + section + number + tail
    return float(value) if value else None


def extract_numbers(text: str) -> list[tuple[str, float]]:
    """抽数字并折算成可比的数值。返回 [(原文片段, 数值)]。

    同时认阿拉伯数字和中文数字 —— 当事人嘴里说的是"三万"和"8000块"。
    """
    out: list[tuple[str, float]] = []
    for m in _NUM_RE.finditer(text or ""):
        raw = m.group(0).strip()
        try:
            value = float(m.group(1))
        except ValueError:
            continue
        unit = m.group(2)
        if unit == "万":
            value *= 10_000
        elif unit == "千":
            value *= 1_000
        out.append((raw, value))

    for m in _CN_NUM_RE.finditer(text or ""):
        raw = m.group(0).strip()
        value = cn_to_number(m.group(1))
        if value:
            out.append((raw, value))

    return out


def money_numbers(text: str) -> list[float]:
    """只取"钱"的数字（带元/万/块），排除年份、小时、层数这些干扰项。"""
    out = []
    for raw, value in extract_numbers(text):
        if any(u in raw for u in ("元", "块", "万", "千")):
            out.append(value)
    return out


# ── 各项检查 ────────────────────────────────────────────────────────

_NEG_CUES = ("不", "拒绝", "不要", "别", "没有", "反对", "否", "无")


def check_forbidden_terms(text: str, ctx: CaseContext, field: str) -> list[Finding]:
    """本案方向相反的词 —— **只在"建议性"字段里查，且要排除引用和否定语境**。

    ⚠️ 两个必须避开的误报（第一版都踩了）：
      1. 模型在 evidence 里**原样引用**当事人说"遮光帘？这不是糊弄人吗"，
         那是在拒绝遮光帘，不是在推荐。→ 所以不扫 evidence 字段。
      2. "不能用遮阳帘" 里的"遮阳帘"是**被否定**的。→ 看前面的否定词。
    """
    findings = []
    for term in ctx.forbid_terms:
        start = 0
        while term and (i := (text or "").find(term, start)) >= 0:
            start = i + len(term)
            if _is_rejected(text, i):
                continue        # 被否定/被列举为"不接受的东西"，不算推荐
            findings.append(Finding(
                code="forbidden_term", severity="high", field=field,
                message=f"本案方向相反的词「{term}」被当作方案提出",
                evidence=_snippet(text, term),
            ))
            break
    return findings


_ENUM_CUES = ("如", "例如", "、", "（", "(", "像", "或")


def _is_rejected(text: str, i: int) -> bool:
    """判断出现在位置 i 的词，是不是在"被拒绝/被列举"的语境里。

    两种情况要区分开：
      「不接受任何方案（如刷墙、遮光帘）」  → 列举他**不要**的东西，不算推荐
      「不超过5000元，可装遮阳帘」          → 遮阳帘是**建议**，只是前面碰巧有"不"
    """
    # 列举项：往前找同一个句子里的否定词
    if any(c in text[max(0, i - 3):i] for c in _ENUM_CUES):
        start = max((text.rfind(ch, 0, i) for ch in "。；！？"), default=-1) + 1
        return any(cue in text[start:i] for cue in _NEG_CUES)
    # 普通情况：否定词必须紧挨着
    return any(cue in text[max(0, i - 6):i] for cue in _NEG_CUES)


VERBATIM_THRESHOLD = 0.75


def verbatim_ratio(evidence: str, source: str) -> float:
    """evidence 与原文的最长公共连续片段占 evidence 的比例。

    为什么不用严格子串（第一版踩过）：
        模型写 `王某说：「我妈70岁了…」` —— 加了"王某说：「」"的包装，
        严格子串就不认，于是把**正确引用**报成了编造。
    为什么比例法仍然挡得住编造：
        编的句子和原文最多共享几个常用字，比例会非常低。
    """
    a, b = norm(evidence), norm(source)
    if not a:
        return 0.0
    if a in b:
        return 1.0
    m = difflib.SequenceMatcher(None, a, b, autojunk=False).find_longest_match()
    return m.size / len(a)


# 模型常把两段引用拼在一条 evidence 里：「原文A」和「原文B」。
# 这时整条和原文比对会显得"只重合四成"，但每一段其实都是真的。
# 四种引号都要认 —— `『』` 漏掉过一次，导致正确引用被报成编造
_QUOTE_RE = re.compile(r"[「『“\"]([^」』”\"]{4,})[」』”\"]")

# 模型偷懒时写的占位，不是引用
_PLACEHOLDER_CUES = ("同上", "见上", "如上", "同前", "略")


def _evidence_segments(evidence: str) -> list[str]:
    """evidence 里只要出现引号，就只核对引号内的内容。

    模型常写：「原话」全句隐含：……（后面跟自己的解释）。
    整条拿去比对会因为尾部那句解释而显得"只重合四成"。
    引号内是真的就够了 —— 解释属于 hypothesis，不属于 evidence。
    """
    segs = _QUOTE_RE.findall(evidence or "")
    return segs if segs else [evidence]


def check_evidence_verbatim(evidence: str, source: str, field: str) -> list[Finding]:
    """evidence 必须是原话或案情的逐字片段。

    模型很会编一个"看起来很合理"的依据（D10：编过起诉前协商经过、
    编过"等两年才起诉"）。这条挡的就是它。

    分级：
      < 50%  → high，基本是编的
      50~75% → medium，可能是转述或改了字（真发生过：把"他不跟我商量"
               写成"我不跟他商量"）
    """
    if not evidence:
        return [Finding(code="evidence_empty", severity="medium", field=field,
                        message="evidence 为空，等于没有依据")]

    # 模型偷懒会写"逐字引用同上" —— 那不是引用，是没写
    if len(evidence) < 24 and any(c in evidence for c in _PLACEHOLDER_CUES):
        return [Finding(
            code="evidence_placeholder", severity="high", field=field,
            message="evidence 写的是占位（如'同上'），没有真的引用原文",
            evidence=evidence[:80],
        )]

    # 短引号（如『这个方案』）往往是模型在引用自己的分析，不是引用原文。
    # 只核对够长的片段；一个都没有就退回整条。
    segs = _evidence_segments(evidence)
    segs = [s for s in segs if len(s) >= 8] or segs
    worst = min(verbatim_ratio(s, source) for s in segs)
    if worst >= VERBATIM_THRESHOLD:
        return []

    severity = "high" if worst < 0.5 else "medium"
    return [Finding(
        code="evidence_not_verbatim", severity=severity, field=field,
        message=f"evidence 与原文只重合 {worst:.0%}，不是逐字引用",
        evidence=evidence[:80],
    )]


def check_suitability_conflict(analysis: Analysis) -> list[Finding]:
    """suitability 说"适合直接说"，why 里却说了不适合的场景 —— 字段打架。"""
    w = analysis.suggested_wording
    if not w:
        return []
    if w.suitability != "适合直接说":
        return []
    # 注意：不要用"避免""不要"这种泛词。
    # 真踩过：「避免对抗」是在说这句话**好**，却被判成警告。
    bad = [k for k in ("不适合", "不宜说", "不建议", "不要用于", "不要照读",
                       "对方在场时可能", "可能被视为", "可能激化", "会激怒")
           if k in (w.why or "")]
    if not bad:
        return []
    return [Finding(
        code="suitability_conflict", severity="high", field="suggested_wording",
        message=f"suitability 标了「适合直接说」，但 why 里出现 {bad} —— 自相矛盾",
        evidence=(w.why or "")[:100],
    )]


def check_role_direction(text: str, ctx: CaseContext, field: str) -> list[Finding]:
    """付款方被写成收款方。

    例：赵某是掏 8000 的那方，却被写"期望获得更高经济补偿"。
    """
    findings = []
    payer_aliases = _aliases(ctx.payer)
    receive_words = ("期望获得", "索要", "多要", "要求更高", "提高补偿",
                     "获得更高", "拿到更多", "争取补偿")
    for sentence in _sentences(text):
        if not any(a and a in sentence for a in payer_aliases):
            continue
        hit = next((w for w in receive_words if w in sentence), None)
        if hit:
            findings.append(Finding(
                code="role_direction", severity="high", field=field,
                message=f"「{ctx.payer}」是付款方，却被写成想要拿到补偿的一方",
                evidence=sentence[:100],
            ))
    return findings


def check_unsourced_numbers(text: str, source: str, field: str) -> list[Finding]:
    """事实性字段里出现了原文没有的数字。

    ⚠️ 只查**事实断言**（假设、表面诉求），不查建议性字段。
    真踩过：建议里写"补偿一两万"是在开价，不是编造事实，不该报。
    矛盾类的错误交给 check_number_regression。
    """
    findings = []
    src_values = {round(v, 2) for _, v in extract_numbers(source)}
    seen = set()
    for raw, value in extract_numbers(text):
        if not any(u in raw for u in ("元", "万", "块", "千")):
            continue
        if round(value, 2) in src_values or raw in seen:
            continue
        seen.add(raw)
        findings.append(Finding(
            code="unsourced_number", severity="medium", field=field,
            message=f"数字「{raw}」在案情和原话里都找不到出处",
            evidence=raw,
        ))
    return findings


def check_number_regression(analysis: Analysis, source: str) -> list[Finding]:
    """给出的上限比当事人自己提过的数还低。

    例：赵某自己提过 8000、也说过"三万借也得借"，
    输出却写"补偿不超过 5000 元"。
    """
    text = analysis.conditional_position or ""
    if not any(k in text for k in ("不超过", "最多", "上限", "以内", "以下", "至多")):
        return []
    caps = money_numbers(text)
    if not caps:
        return []
    src = money_numbers(source)
    if not src:
        return []
    floor = min(src)
    bad = [c for c in caps if c < floor]
    if not bad:
        return []
    return [Finding(
        code="number_regression", severity="high", field="conditional_position",
        message=f"给出的上限 {bad} 低于当事人自己提过的最小金额 {floor} —— 方向反了",
        evidence=text[:100],
    )]


# 只取 1 个字做姓。写成 {1,2} 会把上下文吃进来 ——
# 真踩过：「如果赵哥愿意」被匹配成「果赵哥」。
_HONORIFIC_RE = re.compile(
    r"([一-龥])(大哥|大姐|大爷|大妈|先生|女士|老弟|老妹|阿姨|哥|姐|叔|婶)")

_MALE_HONORIFICS = ("大哥", "先生", "叔", "大爷", "老弟", "哥")
_FEMALE_HONORIFICS = ("大姐", "女士", "阿姨", "婶", "大妈", "老妹", "姐")


def check_appellation(text: str, ctx: CaseContext, field: str) -> list[Finding]:
    """称呼的姓要对得上当事人，性别敬语也要对得上。

    真事（D10）：王某是男的，输出里叫他「王大姐」。

    为什么不查"在不在允许列表里"：调解员对同一个人有多种叫法
    （老王/王大哥/王师傅），白名单太脆，会误报。
    改成查两件确定的事：姓氏是不是当事人的、敬语性别对不对。
    """
    if not ctx.allowed_appellations:
        return []
    surname_to_party: dict[str, str] = {}
    for party in ctx.allowed_appellations:
        if party:
            surname_to_party.setdefault(party[0], party)

    findings = []
    for m in _HONORIFIC_RE.finditer(text or ""):
        surname, honor = m.group(1), m.group(2)
        party = surname_to_party.get(surname)
        if not party:
            continue                      # 不是当事人的姓，可能是别的称呼，不报
        gender = (ctx.party_gender or {}).get(party, "未知")
        if gender not in ("男", "女"):
            continue                      # 性别未知就不判，宁可不报也不误报
        female = any(h in honor for h in _FEMALE_HONORIFICS)
        male = any(h in honor for h in _MALE_HONORIFICS)
        if (female and gender == "男") or (male and gender == "女"):
            findings.append(Finding(
                code="appellation", severity="medium", field=field,
                message=f"「{surname}{honor}」的敬语性别与 {party}（{gender}）不符",
                evidence=f"{surname}{honor}",
            ))
    return findings


# ── 站位与越权：调解员最容易犯、后果最直接的两类错 ──────────────────

# 对方"难处"的说法。出现这些词就说明在替对方讲话。
_HARDSHIP = ("不容易", "难处", "困难", "没地方住", "没地方去", "流落街头",
             "拿不出", "也难", "也没办法", "条件不好", "压力大")


def check_sides_with_other(text: str, ctx: CaseContext, field: str,
                           addressee: str) -> list[Finding]:
    """对甲说话时，替乙诉苦 —— 这是调解里最伤信任的一种错。

    真事：对王某说「赵家真没地方住，你愿意接受合理补偿吗？」
    王某刚说完"给钱就是打发叫花子"，这一句等于站到对面去了。

    判据：这句话是对 addressee 说的，但里面同时出现了**对方**的称呼
    和**对方的难处**。
    """
    if not text or not addressee:
        return []
    others = [p for p in ctx.allowed_appellations if p and p != addressee]
    if not others:
        return []
    findings = []
    for other in others:
        aliases = list(ctx.allowed_appellations.get(other, [])) + [other]
        # 「赵家」「王家」这类也认
        aliases += [other[0] + "家"] if other else []
        for sent in _sentences(text):
            if not any(a and a in sent for a in aliases):
                continue
            hit = next((h for h in _HARDSHIP if h in sent), None)
            if hit:
                findings.append(Finding(
                    # 定 medium 不定 high：联合调解时调解员**本来就要**转述对方立场，
                    # 这个规则分不清"转述"和"站队"。误报会训练调解员忽略警告。
                    code="sides_with_other", severity="medium", field=field,
                    message=(f"这是对{addressee}说的话，却在替{other}诉苦（「{hit}」）"
                             "—— 当事人会觉得你站到对面去了"),
                    evidence=sent.strip()[:100],
                ))
                break
    return findings


# 调解员无权替当事人做的决定
_OVERCOMMIT = ("不用拆", "不拆", "不用赔", "不用给", "不用还", "不必",
               "保证他", "保证对方", "我让他", "我让他家")


def check_overcommit(text: str, field: str) -> list[Finding]:
    """调解员替某一方做承诺 —— 他没有这个权力。

    真事：方案里写「咱们不拆第三层」，等于替原告放弃了核心诉求。
    另一处是「动用维修基金」—— 那也不是调解员能处分的。
    """
    findings = []
    for sent in _sentences(text or ""):
        hit = next((k for k in _OVERCOMMIT if k in sent), None)
        if not hit:
            continue
        # 排除"不拆的话……"这类假设句
        if any(k in sent for k in ("如果", "要是", "假如", "若")):
            continue
        findings.append(Finding(
            code="overcommit", severity="medium", field=field,
            message=f"「{hit}」可能是在替当事人做决定 —— 调解员没有这个权力",
            evidence=sent.strip()[:100],
        ))
    return findings


# ⚠️ 三类词必须分开，混在一起就分不清方向了（真踩过）：
#    拒绝词 → 对应立场「不要」
#    要求词 → 对应立场「要」
#    硬信号（两者之和）→ 只用来判"是不是硬立场"，不分方向
_REFUSAL_WORDS = ("绝不", "坚决不", "不可能", "没得谈", "免谈", "休想",
                  "想都别想", "不会同意", "绝不同意", "不同意", "不能接受",
                  "没商量", "不接受")
_DEMAND_WORDS = ("必须做到", "一定要", "一分不能少", "必须", "非要")
# 耦合检测只关心"硬不硬"，不关心往哪个方向硬
_HARD_REFUSAL = _REFUSAL_WORDS + _DEMAND_WORDS
_SOFT_EXCHANGE = ("如果", "除非", "只要", "若是", "要是", "的话")


def check_negotiability_consistency(analysis: Analysis) -> list[Finding]:
    """每个争点上判的"性质"要和该争点引用的原话对得上。

    性质已经下沉到争点级（同一句话对不同争点可以有不同性质），
    所以这里逐争点查，不再看整句。
    """
    findings = []
    for i, ref in enumerate(analysis.issues):
        said, neg = ref.quote, ref.negotiability
        field = f"issues[{i}].negotiability"

        hard = next((k for k in _HARD_REFUSAL if k in said), None)
        if hard and neg != "红线":
            findings.append(Finding(
                code="negotiability_conflict", severity="medium", field=field,
                message=f"「{ref.issue_code}」引用的原话里有「{hard}」，"
                        f"性质却是「{neg}」—— 至少是红线",
                evidence=said[:100],
            ))

        soft = next((k for k in _SOFT_EXCHANGE if k in said), None)
        if soft and neg == "红线":
            findings.append(Finding(
                code="negotiability_conflict", severity="low", field=field,
                message=f"原话里有「{soft}」，可能不是纯粹的红线",
                evidence=said[:100],
            ))
    return findings


def check_issue_quote_verbatim(analysis: Analysis, source: str) -> list[Finding]:
    """IssueRef.quote 必须逐字 —— 之前漏了，只有 hypotheses 和 surface 查了。"""
    findings = []
    for i, ref in enumerate(analysis.issues):
        r = verbatim_ratio(ref.quote, source)
        if r >= VERBATIM_THRESHOLD:
            continue
        findings.append(Finding(
            code="issue_quote_not_verbatim",
            severity="high" if r < 0.5 else "medium",
            field=f"issues[{i}].quote",
            message=f"争点引文与原文只重合 {r:.0%}，不是逐字引用",
            evidence=ref.quote[:80],
        ))
    return findings


def check_issue_coverage(analysis: Analysis, said: str) -> list[Finding]:
    """原话里明明提到了某类东西，模型却没标出对应争点。

    这是争点层最危险的静默错误：漏标一个争点，
    案件级就会显示"这个争点信息不足"，而其实双方都谈过。
    """
    codes = {r.issue_code for r in analysis.issues}
    findings = []

    def miss(cond, code, hint):
        if cond and code not in codes:
            findings.append(Finding(
                code="issue_missing", severity="medium", field="issues",
                message=f"原话里提到了{hint}，但没有标出「{code}」争点 —— "
                        "案件级会误判为信息不足，绑定检测也会静默失效",
                evidence=said[:80],
            ))

    miss(bool(money_numbers(said)), "money", "钱")
    miss(any(w in said for w in ("道歉", "认错", "对不起", "赔不是")), "apology", "道歉")
    miss(any(w in said for w in ("拆", "改建", "违建", "占用")), "structure", "拆除/结构")
    miss(any(w in said for w in ("流程", "协议", "书面", "签字", "以后")), "process", "流程")
    return findings


def check_stance_consistency(analysis: Analysis) -> list[Finding]:
    """争点立场要和该争点引用的原话对得上。

    真事：第 4 句对 structure 的立场是「要拆」，但整句被判成「条件」。
    整句性质可以模糊，**争点立场不能自相矛盾** —— 它是争点级计算的输入。
    """
    findings = []
    for i, ref in enumerate(analysis.issues):
        q = ref.quote or ""
        refusal = next((k for k in _REFUSAL_WORDS if k in q), None)
        demand = next((k for k in _DEMAND_WORDS if k in q), None)
        # 拒绝词 + 立场「要」= 打架
        if refusal and ref.stance == "要":
            findings.append(Finding(
                code="stance_conflict", severity="medium",
                field=f"issues[{i}].stance",
                message=f"原话里有拒绝词「{refusal}」，立场却是「要」",
                evidence=q[:80],
            ))
        # 要求词 + 立场「不要」= 打架
        # （「必须做到」「一分不能少」是**要求**，不是拒绝 ——
        #   之前混进拒绝词表，把「必须做到 + 要」误报成矛盾）
        elif demand and ref.stance == "不要":
            findings.append(Finding(
                code="stance_conflict", severity="medium",
                field=f"issues[{i}].stance",
                message=f"原话里有要求词「{demand}」，立场却是「不要」",
                evidence=q[:80],
            ))
    return findings


# 具体方案的说法。对方还在发泄时出现这些，就是"先听后谈"的顺序错了。
_PROPOSAL_MARKERS = ("比如", "例如", "要不", "可以这样", "建议", "不如",
                     "换个", "试试", "您看这样行不行", "分期", "补偿您")


def check_premature_proposal(analysis: Analysis) -> list[Finding]:
    """对方还在发泄，措辞里却抛出具体方案。

    调解员原话（Q3 第 5 条）：
        「经常共情完忍不住提前抛方案，违背调解『先听后谈』的顺序。」

    真事：第 5 句共情赵某"没地方住"之后，紧接着就说
        "比如您这边愿不愿意接受一些补偿，去附近租个房子过渡一下"。
    """
    if not any(r.negotiability == "情绪表达" for r in analysis.issues):
        return []
    w = analysis.suggested_wording
    if not w or not (w.text or "").strip():
        return []
    hit = next((m for m in _PROPOSAL_MARKERS if m in w.text), None)
    if not hit:
        return []
    return [Finding(
        code="premature_proposal", severity="medium",
        field="suggested_wording.text",
        message=f"他还在情绪上，措辞里却出现了「{hit}」—— 先听完再谈方案",
        evidence=w.text[:100],
    )]


# "我困难"这类主张。要标出来是主张，不是事实。
_HARDSHIP_CLAIM = ("没地方住", "没地方去", "去哪儿住", "流落街头",
                   "拿不出", "没钱", "挣不了", "养不起", "负担不起", "困难")


def check_unverified_hardship(analysis: Analysis) -> list[Finding]:
    """当事人说的困难，是主张，不是事实。

    调解员原话（Q3 第 4 条）：
        「分不清『事实困难』和『谈判策略』。赵某说拆了就没地方住，
         有可能是真实困难，也有可能是谈判筹码，AI 直接默认是真实担忧，
         缺少校验意识。」

    这条**不判真假**，只提醒"这是未核实的说法"，把判断权交回给人。
    """
    findings = []
    for i, ref in enumerate(analysis.issues):
        hit = next((h for h in _HARDSHIP_CLAIM if h in ref.quote), None)
        if not hit:
            continue
        findings.append(Finding(
            code="unverified_hardship", severity="low",
            field=f"issues[{i}]",
            message=(f"「{hit}」是他自己的说法，未经核实 —— "
                     "既可能是真实困难，也可能是谈判筹码，别当事实用"),
            evidence=ref.quote[:80],
        ))
    return findings


def check_contrary_negates(analysis: Analysis) -> list[Finding]:
    """「相反的解释」必须真的否定 surface_demand。

    这条只能做软检查：negates 里要出现 surface_demand 的关键词。
    抓不住所有情况，但能挡住"贴个标签就交差"。
    """
    c, s = analysis.contrary, analysis.surface_demand
    if not c:
        return []
    dem = norm(s.literal_demand)
    neg = norm(c.negates)
    if not neg:
        return [Finding(code="contrary_no_negates", severity="high",
                        field="contrary", message="negates 为空，没说明它否定了什么")]
    # 允许用否定词表达相反，不要求字面重合
    if any(k in neg for k in ("不是", "并非", "其实不", "反而", "未必", "不能")):
        return []
    # 否则至少要有共同关键词
    common = {ch for ch in dem if ch in neg and "一" <= ch <= "龥"}
    if len(common) >= 2:
        return []
    return [Finding(
        code="contrary_not_negating", severity="medium", field="contrary",
        message="negates 与 surface_demand 几乎没有关系，可能没真的反着读",
        evidence=c.negates[:80],
    )]


def check_contrary_changes_action(analysis: Analysis) -> list[Finding]:
    """if_true_changes 不能是空话。

    判据：如果成立与否，调解员的动作都一样，那它就不是有效的相反假设。
    """
    c = analysis.contrary
    if not c:
        return []
    if len(norm(c.if_true_changes)) < 8:
        return [Finding(code="contrary_no_impact", severity="high", field="contrary",
                        message="if_true_changes 太短，说不清它成立后动作怎么变")]
    return []


# ── 辅助 ────────────────────────────────────────────────────────────

def _sentences(text: str) -> Iterable[str]:
    return [s for s in re.split(r"[。！？\n]", text or "") if s.strip()]


def said_of(source: str, addressee: str = "") -> str:
    """从 source（案情 + 换行 + 原话）里取出原话部分。

    translate.analyse 里 source = ctx.summary + "\\n" + said，
    所以最后一段就是原话。
    """
    if not source:
        return ""
    parts = source.split("\n")
    return parts[-1] if len(parts) > 1 else source


def _snippet(text: str, term: str, width: int = 40) -> str:
    i = (text or "").find(term)
    if i < 0:
        return ""
    return text[max(0, i - width // 2): i + width]


def _aliases(name: str) -> list[str]:
    """从"赵某"这类写法里派生可能的称呼。"""
    base = (name or "").strip()
    if not base:
        return []
    out = {base}
    if base.endswith("某"):
        out.add(base[:-1])
    return [a for a in out if a]


# ── 总入口 ──────────────────────────────────────────────────────────

def validate(analysis: Analysis, ctx: CaseContext, source: str,
             addressee: str = "") -> list[Finding]:
    """跑全部检查，返回发现。调用方根据 severity 决定怎么处理。

    addressee = 这句话是说给谁听的（就是说话人自己）。
    用于判断"是不是对甲说话却在替乙诉苦"。
    """
    findings: list[Finding] = []

    # 方向检查 —— 只扫"建议性"字段。
    # evidence 里出现"遮光帘"往往是当事人在**拒绝**它，不能当推荐处理。
    prescriptive: list[tuple[str, str]] = [
        ("conditional_position", analysis.conditional_position or ""),
    ]
    if analysis.suggested_wording:
        prescriptive.append(("suggested_wording.text", analysis.suggested_wording.text or ""))
    for fname, text in prescriptive:
        findings += check_forbidden_terms(text, ctx, fname)

    # 证据逐字
    for i, h in enumerate(analysis.hypotheses):
        findings += check_evidence_verbatim(h.evidence, source, f"hypotheses[{i}].evidence")
    if analysis.surface_demand:
        findings += check_evidence_verbatim(
            analysis.surface_demand.evidence, source, "surface_demand.evidence")
    if analysis.contrary:
        findings += check_evidence_verbatim(
            analysis.contrary.evidence, source, "contrary.evidence")

    # 字段一致性
    findings += check_suitability_conflict(analysis)

    # 角色方向
    findings += check_role_direction(analysis.conditional_position, ctx, "conditional_position")
    if analysis.suggested_wording:
        findings += check_role_direction(
            analysis.suggested_wording.text, ctx, "suggested_wording.text")

    # 数字：事实字段查"有没有出处"，条件底线查"有没有倒退"
    factual = " ".join(
        [analysis.surface_demand.literal_demand, analysis.surface_demand.evidence]
        + [h.hypothesis + " " + h.evidence for h in analysis.hypotheses]
        + ([analysis.contrary.hypothesis + " " + analysis.contrary.evidence]
           if analysis.contrary else [])
    )
    findings += check_unsourced_numbers(factual, source, "hypotheses")
    findings += check_number_regression(analysis, source)

    # 措辞：站位、越权、称呼
    if analysis.suggested_wording:
        wt = analysis.suggested_wording.text or ""
        findings += check_sides_with_other(wt, ctx, "suggested_wording.text", addressee)
        findings += check_overcommit(wt, "suggested_wording.text")
        findings += check_appellation(wt, ctx, "suggested_wording.text")

    # 争点层：漏标、立场自相矛盾
    findings += check_issue_quote_verbatim(analysis, source)
    findings += check_issue_coverage(analysis, said_of(source, addressee))
    findings += check_stance_consistency(analysis)
    findings += check_negotiability_consistency(analysis)

    # 相反假设
    findings += check_contrary_negates(analysis)
    findings += check_contrary_changes_action(analysis)

    return findings


def has_blocking(findings: Iterable[Finding]) -> bool:
    return any(f.severity == "high" for f in findings)
