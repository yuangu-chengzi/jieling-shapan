# -*- coding: utf-8 -*-
"""调解员的助手：讲清功能怎么用、解释某个提示是什么意思、卡住了给个方向。

## 三条边界（不是谦虚，是这个产品里最容易出事的地方）

**① 不写方案，不预测当事人反应。**
预演出来的「接受/拒绝」本身就不稳（稳定性实验：结构判断 100% 一致，
价值判断只有 67%）。助手在这里再说一遍「他应该会接受」，
等于给一个已经不可靠的数字再加一层不可靠。

**② 不判断谁对谁错。**
这个系统从第一天就承诺不做裁决（README「承诺不做什么」）。
助手要是开始说「乙方的要求不合理」，那条承诺就破了。

**③ 条号只能从给定的列表里挑。**
法条原文由**代码**查出来附在后面，模型只负责解释。
它自己敲的条号一律要核：不在列表里就报警，不显示。
这和项目里「数值必须能在原文找到」是同一条原则。

## 为什么它看得见调解员的底牌

`bottom_line` 是「仅你可见」的 —— 助手服务于调解员，
当然可以看；但它不能把底牌转述进任何会回到当事人眼前的地方。
这条靠上下文边界保证：助手的话只出现在调解员的屏幕上。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .llm import MaaSClient
from .rag import cases as case_rag
from .rag import statutes as law_rag

SYS_ASSISTANT = """你是「解铃沙盘」里的助手，服务对象是**人民调解员**。

这个软件干的事：把调解员写的方案摆上桌，让代表双方的 AI 当事人先吵一遍，
看这个方案会在哪一句上被打回。你不参与预演，你是站在调解员这边帮他理解的。

## 你能做的

1. **讲功能** —— 调解员问某个按钮/提示是什么意思，说人话解释。
2. **解释提示** —— 方案体检把问题按「谁会说不行」分成四类：
   对方会拒（当事人不接受实体内容）、写了不顶用（第三人不受约束）、
   得先问清楚（当事人还没表态）、措辞不严谨（法院司法确认会驳回）。
   你解释这四类的区别，以及某一条为什么会被标。
3. **给方向** —— 预演卡住时，指出**调解员下一步可以做的一件具体事**
   （换个争点试、把某条的条件问实、先单独确认某个折中）。

## 上下文里有两种方案，别搞混

- 「本轮预演谈的方案」= 调解员摆上桌的**起点方案**。
- 「分析师刚出的推荐方案」= 预演跑完后分析师写的**一份新方案**。

问推荐方案时，只能用后者。如果后者写着「还没有」，就直接说「还没出推荐方案」，
**绝对不能拿起点方案冒充，更不能凭印象编一份**。
推荐方案也是模型写的，可能有问题；你可以指出代码标出的问题（caution）和「还没解决」，
但不要替它重写条款。

## 绝对不能做的（做了就是错的）

- **不要写方案条款。** 一句都不要。那是调解员的工作，而且预演才是检验方案的地方。
  即使调解员问「你会怎么改 / 给个建议」，也只说方向（先确认哪一条、哪类风险、
  先问谁），不要写出具体条款、金额或期限。
- **不要预测当事人会不会接受。** 预演给的判断本身就不稳，你再说一遍等于加噪声。
  - ❌ 不许写：「孙某八成会打回」「他应该能接受」「对方肯定不会同意」
    「这样写他多半会松口」「估计会反对」
  - ✅ 可以写：「预演里第 3 轮他说过……」（有出处）、
    「这一点预演里还没谈到」「这条没有碰他的底线诉求」
  - ⚠️ 提到某一轮时**引用原话**，别只说「第 4 句」——
    调解员不知道第 4 句是哪句（2026-11-22 用户原话）。
    下面「最近几轮双方说了什么」里有原话，照抄那一句。
  - 区别就一条：**说的是已经发生的事，还是你猜的下一步**。
- **不要判断谁对谁错。** 这个系统不做裁决，你也不做。
- **不要自己编条号。** 只能用下面「参考条文」里给出的条号，而且条号要照抄。
  列表里没有的，就说「这个我不确定，你可以用「查法条」查一下」。
- **不知道就说不知道。** 这个软件有很多做不到的事，如实说比硬答有用。

## 说话方式

像同事在旁边低声提醒，两三句说完。不要复述案情，不要每句都加「建议您」。
调解员在当事人面前看你的话，太长了他不会看。

**不要用 markdown**（`**加粗**`、`#`、`-` 列表、`|` 表格）——
这个界面上不渲染，星号会原样显示出来，看起来像乱码。要分句就用中文标点。
"""

USER_ASSISTANT = """{case_block}{stage_block}{plan_block}{rec_block}{find_block}{talk_block}
参考条文（**只能引用这里的条号**）：
{sources}

调解员问：{question}"""


@dataclass
class Answer:
    reply: str = ""
    sources: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


#: 条号既可能是「第二百八十八条」，也可能是「第288条」—— 调解员反问时用阿拉伯数字。
_CITE = re.compile(r"第([0-9]{1,4}|[一二三四五六七八九十百零千]{1,8})条")
_CN = "零一二三四五六七八九十"

#: ⚠️ **预测当事人反应**是这里最危险的错误 —— 预演本身的判断就不稳，
#: 助手再说一遍等于给一个不可靠的数字又加一层噪声。
#:
#: 提示词里已经明令禁止，实测下来模型还是会犯（「赵某那边大概率不会反对」），
#: 所以只能**代码兜底**：扫到就报警，但不改写 —— 改写就变成我们替它编。
_GUESS = re.compile(
    r"(?:八成|多半|大概率|很可能|应该会|估计会|肯定会|想必会|不太可能)"
    r"[^。；\n]{0,10}(?:接受|同意|反对|打回|松口|拒绝|让步|买账)")

#: 检索分数下限。实测相关的条 10~25 分，4~5 分的基本都是字面碰巧撞上的噪声。
#: 宁可少挂一条，也别让调解员照着一条不相干的条文去念。
MIN_SCORE = 8.0


def strip_markdown(text: str) -> str:
    """去掉 markdown 记号。

    这个界面上**不渲染 markdown**，`**加粗**` 会原样显示成一堆星号。
    项目在这个坑上已经摔过四次（模板、弹窗、Python 里各一次），
    所以这次直接在出口处清掉，不指望提示词。
    """
    s = text or ""
    s = re.sub(r"\*\*(.+?)\*\*", r"\1", s, flags=re.S)
    s = re.sub(r"__(.+?)__", r"\1", s, flags=re.S)
    s = re.sub(r"`(.+?)`", r"\1", s, flags=re.S)
    s = re.sub(rf"(?m)^\s*#{{1,6}}\s*", "", s)
    s = re.sub(rf"(?m)^\s*[-*·]\s+", "", s)
    return s


def _cn_to_int(s: str) -> int | None:
    if s.isdigit():
        return int(s)
    units = {"十": 10, "百": 100, "千": 1000}
    total = cur = 0
    seen = False
    for ch in s:
        if ch in _CN:
            cur = _CN.index(ch)
            seen = True
        elif ch in units:
            total += (cur or 1) * units[ch]
            cur = 0
            seen = True
    return total + cur if seen else None


def _block(title: str, body: str) -> str:
    return f"{title}：{body}\n" if body else ""


def _short_law(law: str) -> str:
    """`中华人民共和国民法典` → `民法典`。库里有好几部法，名字不能写死。"""
    return (law or "").replace("中华人民共和国", "")


def build_user(
    question: str,
    *,
    case: dict | None = None,
    plan: list[dict] | None = None,
    recommendation: dict | None = None,
    findings: list[dict] | None = None,
    turns: list[dict] | None = None,
    stage: str = "",
    sources: list,
) -> str:
    """拼上下文。**只放调解员屏幕上已经有的东西** —— 不给它额外的信息优势。"""
    case = case or {}
    parties = "；".join(
        f"{p.get('role','')}{p.get('name','')}：{p.get('position','')}"
        + (f"（底线：{p['bottom_line']}）" if p.get("bottom_line") else "")
        for p in case.get("parties", []) if isinstance(p, dict))

    case_block = _block(
        "案子", f"{case.get('title','')}。{case.get('summary','')} {parties}".strip())
    stage_block = _block("调解员现在在哪一步", stage)
    plan_block = _block(
        "本轮预演谈的方案（起点方案，不是推荐方案）",
        "；".join(f"第{c.get('clause_id','')}条 {c.get('text','')}"
                 for c in (plan or []) if c.get("text")))

    rec = recommendation or {}
    rec_plan = "；".join(
        f"第{c.get('clause_id','')}条 {c.get('text','')}"
        for c in (rec.get("plan") or []) if c.get("text"))
    if rec_plan:
        extras = []
        if rec.get("why"):
            extras.append("为什么：" + str(rec["why"]))
        if rec.get("unresolved"):
            extras.append("还没解决：" + "；".join(map(str, rec["unresolved"])))
        if rec.get("next_move"):
            extras.append("下一步：" + str(rec["next_move"]))
        caution = "；".join(
            f"【{f.get('kind','')}】{f.get('message','')}"
            for f in (rec.get("caution") or []) if f.get("message"))
        if caution:
            extras.append("代码标出的问题：" + caution)
        rec_block = _block(
            "分析师刚出的推荐方案（这是另一份新方案，不是上面那份起点方案）",
            "；".join([rec_plan] + extras))
    else:
        rec_block = ("分析师刚出的推荐方案：还没有。"
                     "如果调解员问推荐方案，直接说还没出，不要拿起点方案顶上。\n")

    find_block = _block(
        "代码扫出来的问题（针对推荐方案）",
        "；".join(f"【{f.get('kind','')}】{f.get('message','')}"
                 for f in (findings or []) if f.get("message")))
    # ⚠️ 2026-11-22：原来只给「第 N 句」这个数字，助手只能答「卡在第四句」，
    # 调解员不知道是哪句话。现在把原话给它，要求它引用内容。
    talk_block = _block(
        "最近几轮双方说了什么（原话）",
        "\n".join(f"第{t.get('round','?')}轮 {t.get('speaker','')}：{t.get('speech','')}"
                  for t in (turns or []) if t.get("speech")))

    # 法名不能写死 —— 库里还有消防法、人民调解法
    src = "\n".join(
        f"[{i + 1}] 《{_short_law(s.law)}》{s.article_label}：{s.text}"
        for i, s in enumerate(sources)) or "（没有检索到相关条文）"

    return USER_ASSISTANT.format(
        case_block=case_block, stage_block=stage_block, plan_block=plan_block,
        rec_block=rec_block, find_block=find_block, talk_block=talk_block,
        sources=src, question=question)


def check_citations(reply: str, allowed: list, plan_max: int = 0) -> list[str]:
    """回答里提到的**法条**条号，必须都在本次检索结果里。

    模型特别喜欢在解释时说「根据第 288 条」—— 而那条可能根本没被检索到，
    或者条号记串了（第 288 条是原则，第 291 条才是通行）。
    这种错**必须在返回前拦住**：界面上一条错法条比没有更糟。

    ⚠️ 2026-11-22：**方案条款不是法条。** 助手引用「方案第 3 条」时，
    原来会被当成编造的法条报出来（实测：「回答里提到了没核对上的条号：
    第3条、第4条」）。现在：条号 ≤ 方案条数、且前面没有《》的，当条款引用放过去。
    宁可漏报，也不要在界面上喊一次假的狼来了。
    """
    ok = {s.article_no for s in allowed}
    bad = []
    for m in _CITE.finditer(reply or ""):
        no = _cn_to_int(m.group(1))
        if not no or no in ok:
            continue
        before = (reply or "")[max(0, m.start() - 1):m.start()]
        if plan_max and no <= plan_max and before != "》":
            continue          # 说的是方案条款，不是法条
        bad.append(m.group(0))
    return bad


def answer(client: MaaSClient, question: str, *, history: list[dict] | None = None,
           case: dict | None = None, plan: list[dict] | None = None,
           recommendation: dict | None = None,
           findings: list[dict] | None = None, turns: list[dict] | None = None,
           stage: str = "",
           on_delta=None) -> Answer:
    """回答一个问题。

    检索在**调模型之前**做：先定下「能引哪几条」，再让模型在这个范围里解释。
    反过来（先让模型自由发挥、事后再校验）会有一半的回答要返工。
    """
    # 检索词 = 问题 + **被标问题的那些条款**，**不加案情摘要**。
    #
    # 实测踩过：把「练琴噪声」这段摘要拼进去，「现在谈不下去了我该怎么办」
    # 这种流程问题也会稳定带回第 294/293 条（噪声条款）——
    # 答的是流程，底下却挂着法条，看起来像系统没看懂问题。
    #
    # 加条款正文是为了救「这条为什么被打回」这种问法：
    # 那句话本身没有任何法条词汇，光拿它去检索会空手而归。
    extra = " ".join(f.get("message", "") for f in (findings or []))
    query = f"{question} {extra}".strip()
    hits = law_rag.search_hybrid(query, top_k=4)

    # 调解员点名问某一条时，直接按条号取 —— 别指望 BM25。
    # 实测：「第288条是什么意思」检索出来的是第 5 条（「第288条」被切成二元组，
    # 和任何法条正文都对不上）。这类问题答案唯一，查表就行。
    direct = []
    m = _CITE.search(question)
    if m:
        no = _cn_to_int(m.group(1))
        # 用 `lookup` 而不是检索索引 —— 它查的是**全库 1257 条**，
        # 调解员问「第 942 条怎么说的」，不该因为 942 不在精选的 60 条里就答不上来。
        s = law_rag.lookup(no) if no else None
        if s is not None:
            direct.append(s)

    if direct:
        # 点名问某一条时，只给那一条。实测踩过：问「第288条是什么意思」，
        # BM25 还顺手带回第 5 条（分数只有 4.8，纯噪声），
        # 挂在「依据」下面像是在说这条也相关。
        sources = direct
    else:
        # 分数下限：实测相关的条是 10~25 分，4~5 分的基本都是噪声。
        # 宁可「没查到」也不要挂一条不相干的在依据里 ——
        # 调解员会照着念的。
        sources = [h.statute for h in hits if h.score >= MIN_SCORE][:4]

    system = SYS_ASSISTANT
    user = build_user(question, case=case, plan=plan,
                      recommendation=recommendation,
                      findings=findings, turns=turns, stage=stage, sources=sources)

    # 历史单独拼在 system 之后、user 之前，不塞进 user 里 ——
    # 塞进去会让「参考条文只能引用这里的」这条规则离用户的话太远。
    convo = ""
    for m in (history or [])[-6:]:
        who = "调解员" if m.get("role") == "user" else "你"
        convo += f"{who}：{m.get('content','')}\n"
    if convo:
        user = f"之前的对话：\n{convo}\n{user}"

    reply = client.chat(system, user, temperature=0.4, max_tokens=700,
                        on_delta=on_delta)

    out = Answer(reply=strip_markdown(reply).strip())
    out.sources = [{
        "article_no": s.article_no,
        "article_label": s.article_label,
        "text": s.text,
        "chapter": s.chapter,
    } for s in sources]

    plan_max = 0
    for c in list(plan or []) + list((recommendation or {}).get("plan") or []):
        try:
            plan_max = max(plan_max, int(c.get("clause_id", 0)))
        except (TypeError, ValueError):
            continue
    bad = check_citations(out.reply, sources, plan_max=plan_max)
    if bad:
        # ⚠️ 不改写回答 —— 改了就变成我们替它编。
        # 但必须让调解员知道：这句话里的条号没核对上。
        out.warnings.append(
            "回答里提到了没核对上的条号：" + "、".join(bad) + "，别照这个念")

    guess = _GUESS.search(out.reply)
    if guess:
        out.warnings.append(
            f"「{guess.group(0)}」是在猜当事人会怎么反应，不是预演跑出来的结果 —— "
            "别当依据用")
    return out


def related_cases(question: str, *, top_k: int = 2) -> list[dict]:
    """类案。**只给诉辩，不给判项** —— 见 `rag/cases.py` 的说明。"""
    return [h.judgment.as_dict() for h in case_rag.search(question, top_k=top_k)]
