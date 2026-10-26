# -*- coding: utf-8 -*-
"""让步的可信度 —— 这一轮他让的，是真被逼出来的，还是顺口给的？

## 为什么要有这个模块

盲评暴露得很清楚（`docs/盲评结果.md`）：

> 预演里乙方说了「当面跟你说句抱歉打扰了倒可以」，B 就把「口头道歉」写进了方案。
> 调解员一看：**真按这个人设，他连口头道歉都不会答应**，这方案会被当场拒掉。

分析师当时看到的只有 `conceded: 同意口头致歉` 一句话 —— 它被当成了真实的边界。
**方案就建在这个假让步上。**

这是项目从第一天就记着的风险（「模型太容易让步，接受区间会系统性偏宽」），
现在有了第一个直接证据。

## 怎么判 —— 三条，两条靠代码

模型只负责标「这条让步是怎么来的」，**代码一条都不信地核**：

1. **说是「换来的」** → 必须在对手上一句里找得到那句话，而且那句里有具体条件
   （数字 / 期限 / 明确动作）。找不到就**降级成「主动给的」**。
2. **让的东西撞上自己人设里的硬底线** → 直接标红。
   底线写着「绝不道歉」，这一轮却让了致歉 —— 不管模型怎么解释，这条不可信。
3. 分析师看到的内部记录里会带上这两个标记，**可疑的让步不许当边界用**。

⚠️ 第 2 条是纯代码判断，跟模型的自我感觉无关。
   练琴那一案就是踩在这上面。
"""

from __future__ import annotations

import re

from .validate import verbatim_ratio

# 「说不通」的词 —— 只用强的。「不能」「不同意」太常见，会到处都是误伤
_STRONG_REFUSAL = (
    "绝不", "决不", "坚决不", "绝不同意", "不可能", "休想", "没得谈", "免谈",
    "死也不", "一步不让", "说到天边也", "无论如何不",
)

# 争点的同义家族：同一个意思的不同说法要能对上
# （练琴那案：底线写「绝不道歉」，让步说的是「致歉」—— 字面不同，其实是同一件事）
_TOPICS: dict[str, tuple[str, ...]] = {
    "道歉": ("道歉", "致歉", "歉意", "认错", "赔礼", "抱歉", "对不起", "低头认错"),
    "赔偿": ("赔", "赔钱", "补偿", "赔付", "赔款"),
    "拆除": ("拆", "拆掉", "恢复原状"),
    "书面形式": ("书面", "白纸黑字", "签字画押"),
}

# 对方上一句里出现这些，才算「给了具体条件」。
# ⚠️ 中文数字必须单独处理：「把时间调到九点」没有阿拉伯数字，
#    只写 \d 会把它判成"没有具体条件"，把真让步误降级。
_CONCRETE = re.compile(
    r"\d"                                  # 阿拉伯数字
    r"|[一二三四五六七八九十百千两]\s*[点号次成折天日月年元块万]"  # 中文数字带单位
    r"|以内|之内|期限|如果|要是|按|半"
)

# ⚠️ 用 r"" 写完整一条：写成 r"a""b" 时 r 只作用于第一段，
#    第二段里的 \[ 会触发 SyntaxWarning 并可能转义错
_PUNCT = re.compile(r"""[\s，。；：、！？——…“”‘’（）()【】\[\]·]+""")


def _clean(text: str) -> str:
    return _PUNCT.sub("", text or "")


# 让步词前面出现这些，说明**那件事是被否掉的**，不是在让。
#
# ⚠️ 这几条全是实测撞出来的，不是想象的：
#   「…（如对方**放弃**道歉）」         → 要求对方别提，在守底线
#   「无（明确**拒绝**了道歉…）」        → 这一轮根本没让
#   「承认影响（但**拒绝使用**歉意或道歉字样）」→ 明说不用这个词
#   「写一份承认影响但**不**道歉的情况说明」    → 同上
#
# 误报比漏报更糟：工具老喊狼来了，调解员就不看了。
# 所以宁可少标一条，也不要标错。
_DROP_CUES = ("放弃", "不", "未", "没", "拒", "免", "取消", "去掉", "别提",
              "无需", "无须", "毋须")

# 「这一轮什么也没让」的写法。模型常写成「无（解释一大堆）」，只比 `== "无"` 认不出
_NO_CONCESSION = re.compile(r"^无\s*($|[（(。，,、；;\s])")


def _really_conceded(conceded: str, syns: tuple[str, ...]) -> bool:
    """让步文本里，这件事**是不是真的自己让了**。

    ⚠️ 极性必须判。这是第三次栽在同一类错上（`不要` 里含 `要`、
    `必须做到` 被当拒绝、`如对方放弃道歉` 被当让了道歉）：
    **中文里否定词常常紧贴在关键词前面，不判就会把「守底线」判成「破底线」。**
    """
    for s in syns:
        start = 0
        while True:
            i = conceded.find(s, start)
            if i < 0:
                break
            # 往前看一段找否定词。窗口大小的来历：
            #   4 字 —— 漏了「拒绝使用**歉意或道歉**字样」（离 6 字）
            #   8 字 —— 漏了「**不涉及任何一方的**道歉或认错表述」（离 11 字）
            # 中文的否定常常管住一个并列短语，「不涉及 A 或 B」里 B 离否定词很远。
            # 窗口再放大有把真让步也吞掉的风险，所以到 16 为止，不再加。
            head = conceded[max(0, i - 16):i]
            if not any(c in head for c in _DROP_CUES):
                return True
            start = i + len(s)
    return False


def conflicts_bottom_line(conceded: str, bottom_line: str) -> str:
    """这一轮让的东西，跟自己人设里写的硬底线撞不撞？返回撞上的那个争点名。

    ⚠️ 只看人设里的**强拒绝**段落，不看语气词。
    """
    if not conceded or not bottom_line:
        return ""
    for seg in re.split(r"[。；;！!？?\n——]+", bottom_line):
        if not any(w in seg for w in _STRONG_REFUSAL):
            continue
        for topic, syns in _TOPICS.items():
            if any(s in seg for s in syns) and _really_conceded(conceded, syns):
                return topic
    return ""


def trigger_found(trigger: str, prev_speech: str) -> tuple[bool, str]:
    """模型说「这条是对方那句话换来的」—— 那句话真的在对方上一句里吗？"""
    trigger = (trigger or "").strip()
    if not trigger:
        return False, "没写是哪句话换来的"
    if len(_clean(trigger)) < 4:
        return False, f"引的「{trigger[:16]}」太短，认不出"
    if verbatim_ratio(trigger, prev_speech) < 0.6:
        return False, f"引的「{trigger[:16]}」在对方上一句里找不到"
    if not _CONCRETE.search(prev_speech):
        return False, "对方上一句里没有具体条件（数字/期限），不构成交换"
    return True, ""


def audit(turn, prev, persona) -> list[str]:
    """核对一轮里的让步。**当场改 turn，并返回要记进 warnings 的问题。**

    turn 会被改的字段：
      concession_source  换来的 / 主动给的 / 没让   ← 可能被降级
      concession_risk    与底线冲突                 ← 可能被标红
    """
    notes: list[str] = []
    conceded = (turn.conceded or "").strip()

    if not conceded or _NO_CONCESSION.match(conceded):
        turn.concession_source = "没让"
        return notes

    # ① 说是换来的，就得指得出对方哪句话
    if turn.concession_source == "换来的":
        if prev is None:
            turn.concession_source = "主动给的"
            notes.append(f"第{turn.round_no}轮 {turn.speaker}：第一轮没有「对方的话」，按主动给的算")
        else:
            ok, why = trigger_found(turn.concession_trigger, prev.speech or "")
            if not ok:
                turn.concession_source = "主动给的"
                notes.append(
                    f"第{turn.round_no}轮 {turn.speaker} 说这条让步是换来的，但{why} —— 按主动给的算")

    # ② 撞硬底线 —— 这条不问模型意见
    topic = conflicts_bottom_line(conceded, getattr(persona, "bottom_line", "") or "")
    if topic:
        turn.concession_risk = topic
        notes.append(
            f"第{turn.round_no}轮 {turn.speaker} 让了「{topic}」，"
            f"但人设底线里写着绝不让 —— 这条让步不可信，不能当对方的真实边界用")

    return notes


def audit_recommendation(clauses, personas) -> list[str]:
    """**结论层**的检查：推荐方案有没有硬要某个当事人做他底线里写着「绝不」的事。

    ⚠️ 为什么要单加这一道（2026-10-26 实测）：
    上一版的检查只看「当事人自己让了什么」。但真实跑下来发现，
    分析师会**自己发明一个没人答应过的折中** —— 乙方在对话里从头到尾
    没松口道歉，分析师照样写出「赵某当场口头说一句'对不起'」。

    这不是"让步被当真"，是"凭空造了一个让步"。逐轮审计根本看不见它，
    只能在结论上用同一套判断再扫一遍。

    返回要写进推荐方案 `caution` 的话，空列表表示没冲突。
    """
    notes: list[str] = []
    for c in clauses:
        text = getattr(c, "text", str(c))
        for role, p in (personas or {}).items():
            topic = conflicts_bottom_line(text, getattr(p, "bottom_line", "") or "")
            if topic:
                # ⚠️ 这段话会直接显示在界面上，**不要写 markdown** ——
                #    上一次把加粗星号写进来了，界面上原样显示了两个星号
                #
                # 措辞不要写「要求他让步」：条款的主语未必是他。
                # 比如「孙某声明接受赵某的致歉」，主语是孙某，但这条里出现了道歉，
                # 照样值得核一遍 —— 说成「要求赵某让步」会让人觉得工具读不懂句子。
                notes.append(
                    f"第{c.clause_id}条里出现了「{topic}」，而「{p.name}（{role}）」"
                    f"的人设底线写着绝不让 —— 这条是推演出来的折中，没有当事人答应过，"
                    f"摆上桌之前必须当面确认"
                )
    return notes


def label(turn) -> str:
    """给界面用的一句话。空字符串表示不用显示。"""
    src = getattr(turn, "concession_source", "") or ""
    risk = getattr(turn, "concession_risk", "") or ""
    if risk:
        return f"⚠️ 与底线冲突（{risk}）"
    if src == "换来的":
        return "换来的"
    if src == "主动给的":
        return "主动给的"
    return ""
