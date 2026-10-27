# -*- coding: utf-8 -*-
"""推荐方案里的「摆上桌会出事」条款 —— 代码扫，不靠模型自省。

## 这些规则是怎么来的

不是拍脑袋想的。**是调解员在盲评里亲手指出来的**（`docs/盲评结果.md`）：
他每个案子都答了「哪一份最可能在桌上被打回？哪一条？」，六条里有四条
能写成规则，另外两条（费用分摊不公、既有协议失效的法律风险）太依赖判断，
这里不硬做。

| 他指出的 | 他的理由 | 这里怎么查 |
|---|---|---|
| 物业公司核查修复、费用由业主单位承担 | **调解协议约束不了案外人** | `案外人义务` |
| 原有人民调解协议自动失效 | 自动失效风险高 | `既有协议失效` |
| 甲方配合乙方进入 303 室查看 | 钱赔完了还强制开放家门 | `开放私人空间` |
| 验收不合格就付全额 + 违约金 | 惩罚过重，修复本身有技术不确定性 | `罚则过重` |
| （练琴）当面口头道歉 | 撞当事人底线 | 见 `concession.py` |

## 一条铁律

**这些话会直接显示给调解员，所以宁可少标一条，也不要标错。**
每一条规则都要有反例测试（`scripts/test_plan_check.py`）。
工具老喊狼来了，调解员就不看了。
"""

from __future__ import annotations

import re

from .concession import conflicts_bottom_line

# ── ① 给案外人设义务 ────────────────────────────────────────────────
# 调解协议只能约束当事人。给物业、房管所、业委会派活，签了也执行不了。
_ORG = r"(?:物业公司|物业管理|物业|房管所|业主委员会|业委会|业主单位|居委会|居民委员会)"
_ORG_RE = re.compile(_ORG)
_DUTY_RE = re.compile(r"(?:应当|应|必须|须|负责|承担|核查|修复|出具|保证|完成)")
# 组织名和动词之间出现这些，说明**不是在派活**：
#   「若物业…**未能**出具承诺」   → 条件句
#   「**向**物业…提交申请，**请求**对方出具承诺」 → 只是请求，人家没答应
# 第二种尤其要放过 —— 调解员在 Q3 里恰恰表扬过这种写法（拿不到承诺就暂缓），
# 标它就是标错了好设计。
_NOT_A_DUTY = re.compile(r"未能|未|不能|无法|没有|不|请求|申请|争取|希望|向")

# 组织名**前面**出现这些，说明它是被雇来干活的乙方，不是被派活的案外人：
#   「原告可自行**委托**物业或专业师傅安装」 → 当事人出钱请人，协议没约束物业
_HIRED_BEFORE = re.compile(r"(?:委托|聘用|聘请|雇|请|找|约)[^。；，]{0,4}$")

# ── ② 让既有的调解协议失效 ──────────────────────────────────────────
_OLD_AGREEMENT_RE = re.compile(
    r"(?:原有|原|此前|之前|先前)[^。；]{0,8}(?:调解协议|协议)[^。；]{0,12}"
    r"(?:自动失效|失效|作废|不再有效|归于无效)"
)

# ── ③ 要求一方开放自己的住所 ────────────────────────────────────────
# 「赔完钱还要让你进我家看」——调解员说甲方大概率抵触。
_ENTER_RE = re.compile(
    r"(?:配合|允许|同意)[^。；]{0,12}?(?:进入|进屋|上门|查看)"
    r"[^。；]{0,12}?(?:室|房屋|住所|家里|屋内)"
)

# ── ④ 罚则过重 ──────────────────────────────────────────────────────
# 一次不合格就「付全额 + 违约金」，修复本身有技术不确定性，当事人会强烈抵触。
_FULL_AMOUNT = re.compile(r"(?:全部|全额|一次性付清)[^。；]{0,10}(?:元|款|支付|承担)")
_PENALTY = re.compile(r"(?:违约金|加付|加倍|罚则)")
_CAP = re.compile(r"(?:不超过|上限|最高不超过|以.{0,6}为限)")


def _sentence_from(text: str, begin: int, limit: int = 42) -> str:
    """从 begin 起截一个**读得完的**片段：到句末标点为止，最长 limit 字。

    ⚠️ 引文断在半截比不引还糟 —— 实测截出过「…7日内，核」，
    词都没说完，调解员看不出在说哪句。
    """
    tail = text[begin:begin + limit]
    m = re.search(r"[。；;！!？?\n]", tail)
    return tail[:m.start()] if m else tail


def check_third_party_duty(clause_id: str, text: str) -> str:
    for m in _ORG_RE.finditer(text):
        # 前面是「委托/聘请」—— 这是当事人花钱请的施工方，不是案外人
        if _HIRED_BEFORE.search(text[max(0, m.start() - 8):m.start()]):
            continue
        tail = text[m.end():m.end() + 28]
        duty = _DUTY_RE.search(tail)
        if not duty:
            continue
        # 组织名和动词之间夹了「未能/不能」「请求」，那是条件句或请求，不是派活
        if _NOT_A_DUTY.search(tail[:duty.start()]):
            continue
        # ⚠️ 必须把**触发的那一小段**引出来。一条条款里可能有好设计和坏细节并存 ——
        #    实测有一条他夸「渐进式违约分层」的，同一句里确实还塞了个「居委会须 2 小时到场」。
        #    只标条款号，他会以为我们在否定他夸的那个设计。
        #
        # 起点要取**离动词最近的那个**组织名：条文里常写「通知社区居委会。居委会须在…」，
        # 从第一个"居委会"引会带上前一句的尾巴，引出来是「居委会。居委会须在 2 小时内到」。
        # tail 里若还有组织名，那才是真正的主语（「通知居委会。居委会须在…」）；
        # 没有的话，主语就是最开始匹配到的那个 —— 起点要回到它身上，
        # 不然截出来是「在史某整改完成后7日内，核」，把主语丢了。
        inner = [o.start() for o in _ORG_RE.finditer(tail, 0, duty.start())]
        begin = m.end() + inner[-1] if inner else m.start()
        span = _sentence_from(text, begin)
        return (f"第{clause_id}条里这句给案外人派了活：「{span}」。"
                f"调解协议只能约束当事人，对物业/房管/居委会没有约束力 —— "
                f"这一句签了也执行不了，要改成由当事人自己去做，或者另走正式渠道")
    return ""


def check_old_agreement(clause_id: str, text: str) -> str:
    m = _OLD_AGREEMENT_RE.search(text)
    if not m:
        return ""
    return (f"第{clause_id}条里这句让原有协议失效：「{m.group(0)}」。"
            f"万一新协议没履行完，当事人就两头落空 —— "
            f"谈的时候对方会因为怕失去原有保障而拒签")


def check_private_space(clause_id: str, text: str) -> str:
    m = _ENTER_RE.search(text)
    if not m:
        return ""
    return (f"第{clause_id}条里这句要求一方让对方进自己家里：「{m.group(0)}」。"
            f"钱赔完之后再要求开放住所，当事人大概率抵触 —— "
            f"改成看照片、看验收单，或者由第三方去看")


def check_harsh_penalty(clause_id: str, text: str) -> str:
    full = _FULL_AMOUNT.search(text)
    if not (full and _PENALTY.search(text)):
        return ""
    if _CAP.search(text):
        return ""
    return (f"第{clause_id}条里这句是「一次不合格就付全额，再加违约金」：「{full.group(0)}」。"
            f"修复本身有技术不确定性，罚这么重当事人会强烈抵触 —— "
            f"建议分档，或者给一次返工机会")


_CHECKERS = (check_third_party_duty, check_old_agreement,
             check_private_space, check_harsh_penalty)


def check_plan(clauses, personas) -> list[str]:
    """扫一份方案。返回要显示给调解员的话，空列表表示没扫出问题。

    `personas` 用来做底线冲突检查（见 concession.py）。
    """
    out: list[str] = []
    for c in clauses:
        text = getattr(c, "text", str(c))
        cid = getattr(c, "clause_id", "?")

        for checker in _CHECKERS:
            note = checker(cid, text)
            if note:
                out.append(note)

        # 撞当事人硬底线 —— 和上面四条不同，这条要看人设
        for role, p in (personas or {}).items():
            topic = conflicts_bottom_line(text, getattr(p, "bottom_line", "") or "")
            if topic:
                out.append(
                    f"第{cid}条里出现了「{topic}」，而「{p.name}（{role}）」"
                    f"的人设底线写着绝不让 —— 这条是推演出来的折中，没有当事人答应过，"
                    f"摆上桌之前必须当面确认"
                )
    return out
