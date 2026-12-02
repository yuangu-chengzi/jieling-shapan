# -*- coding: utf-8 -*-
"""方案条款的三类问题 —— 代码扫，不靠模型自省。

## 为什么分成三类（2026-10-27 调解员访谈改的）

第一版把所有问题都叫「会被打回」，拿给他看，他指出两处**误伤**：

> 「隔断门第 5 条我标的是★，工具抓出里面『居委会须 2 小时到场』这处语病，
>   等于误伤了整条。**条款本身没有强制力**，不是整条要废。」
>
> 「练琴第 3 条：条款本身的技术设计是漂亮的调解技巧……
>   **只是存在前置确认风险，不是条款写法错误**。」

两句话说的是**两种完全不同的问题**：

| 类 | 什么意思 | 该怎么办 |
|---|---|---|
| `会被打回` | 对方会卡在这里，谈不下去 | 改写 |
| `写了也没用` | 没强制力、执行不了、有法律瑕疵 | 删掉或换渠道，别指望它 |
| `要先确认` | 推演出来的折中，当事人没答应过 | 上桌前单独问一句，不一定要改 |

把它们混成一个红框，他会觉得"工具说我这条写得烂"——而他骂的其实是那个半句。

## 规则是从哪来的

前四条来自他盲评时亲手指出来的打回点；后三条来自这次访谈：

| 来源 | 他说的 | 规则 | 归类 |
|---|---|---|---|
| 盲评 | 物业公司核查修复、费用由业主单位承担 | `案外人义务` | 写了也没用 |
| 盲评 | 原有人民调解协议自动失效 | `既有协议失效` | 会被打回 |
| 盲评 | 甲方配合乙方进入 303 室查看 | `开放私人空间` | 会被打回 |
| 盲评 | 验收不合格就付全额 + 违约金 | `罚则过重` | 会被打回 |
| 盲评 | （练琴）当面口头道歉 | 见 `concession.py` | 要先确认 |
| **访谈** | **「人民调解协议不能直接申请强制执行，需先司法确认」** | `缺司法确认` | 写了也没用 |
| **访谈** | **「消防通道、违建，法律不允许协商折中」** | `撞法律强制规定` | 法律表述瑕疵 |

## 一条铁律

**标错好设计比漏标更伤。** 他要是被标了一次、而那条恰恰是他自己的妙招，
这功能就再也别想让他用了。
每条规则都要有反例测试（`scripts/test_concession.py`），
而且**必须把触发的那一小句引出来**，别让他以为在否定整条。
"""

from __future__ import annotations

import re
from typing import Literal, NamedTuple

from .concession import conflicts_bottom_line

# 四类。维度是「**谁在拒绝**」—— 这是调解员 2026-10-27 亲口给出的分法：
#
#   会被打回        当事人不接受实体内容（金额、底线诉求）
#   写了也没用      第三人不受这份协议约束（物业、居委会、房管所）
#   要先确认        当事人还没表过态（推演出来的折中）
#   法律表述瑕疵    双方都愿意，但法院在司法确认环节会驳回
#
# 第四类是他补的，理由：「不是不想接受，也不是约束案外人，只是写法有法律硬伤」。
Kind = Literal["会被打回", "写了也没用", "要先确认", "法律表述瑕疵"]


class Finding(NamedTuple):
    clause_id: str
    kind: Kind
    message: str

    def as_dict(self) -> dict:
        return {"clause_id": self.clause_id, "kind": self.kind, "message": self.message}


# ── ① 给案外人设义务 ────────────────────────────────────────────────
# 调解协议只能约束当事人。给物业、房管所、业委会派活，**签了也执行不了**。
_ORG = r"(?:物业公司|物业管理|物业|房管所|业主委员会|业委会|业主单位|居委会|居民委员会)"
_ORG_RE = re.compile(_ORG)
_DUTY_RE = re.compile(r"(?:应当|应|必须|须|负责|承担|核查|修复|出具|保证|完成)")
# 组织名和动词之间出现这些，说明**不是在派活**：
#   「若物业…**未能**出具承诺」   → 条件句
#   「**向**物业…提交申请，**请求**对方出具承诺」 → 只是请求，人家没答应
# 第二种尤其要放过 —— 调解员在 Q3 里恰恰表扬过这种写法。
_NOT_A_DUTY = re.compile(r"未能|未|不能|无法|没有|不|请求|申请|争取|希望|向")
# 组织名**前面**是「委托/聘请」—— 当事人花钱请的施工方，不是案外人
_HIRED_BEFORE = re.compile(r"(?:委托|聘用|聘请|雇|请|找|约)[^。；，]{0,4}$")

# ── ② 让既有的调解协议失效 ──────────────────────────────────────────
_OLD_AGREEMENT_RE = re.compile(
    r"(?:原有|原|此前|之前|先前)[^。；]{0,8}(?:调解协议|协议)[^。；]{0,12}"
    r"(?:自动失效|失效|作废|不再有效|归于无效)"
)

# ── ③ 要求一方开放自己的住所 ────────────────────────────────────────
_ENTER_RE = re.compile(
    r"(?:配合|允许|同意)[^。；]{0,12}?(?:进入|进屋|上门|查看)"
    r"[^。；]{0,12}?(?:室|房屋|住所|家里|屋内)"
)

# ── ④ 罚则过重 ──────────────────────────────────────────────────────
_FULL_AMOUNT = re.compile(r"(?:全部|全额|一次性付清)[^。；]{0,10}(?:元|款|支付|承担)")
_PENALTY = re.compile(r"(?:违约金|加付|加倍|罚则)")
_CAP = re.compile(r"(?:不超过|上限|最高不超过|以.{0,6}为限)")

# ── ⑤ 缺司法确认就写强制执行 ────────────────────────────────────────
# 调解员访谈里指出的：人民调解协议**不能直接**申请强制执行，要先经司法确认。
# 写「凭本协议申请强制执行」是法律瑕疵，对方律师一看就会质疑。
_ENFORCE_RE = re.compile(r"(?:申请|请求)[^。；]{0,4}强制执行")
_CONFIRM_RE = re.compile(r"司法确认|确认协议效力")
# 要指向「执行这份协议/追究不履行」，才谈得上司法确认。
# 「未在约定期限内完成改造」也是违约的写法，要算进来 ——
# 只认「违约」两个字会漏掉一整批（实测漏过天井那条第 4 款）。
_ENFORCE_BASIS = re.compile(r"协议|不履行|违约|未按|未完成|逾期|不符合|违反")
# 「按原**诉讼请求**强制执行拆除」是起诉后的强制执行，跟调解协议没关系。
# 看**整条**而不是只看匹配点前面 —— 那个词可能出现在后面（实测就在这翻过车）。
_ENFORCE_IS_LITIGATION = re.compile(r"诉讼请求|诉请|判决")


def _sentence_from(text: str, begin: int, limit: int = 42) -> str:
    """从 begin 起截一个**读得完的**片段：到句末标点为止，最长 limit 字。

    ⚠️ 引文断在半截比不引还糟 —— 实测截出过「…7日内，核」，
    词都没说完，调解员看不出在说哪句。
    """
    tail = text[begin:begin + limit]
    m = re.search(r"[。；;！!？?\n]", tail)
    s = tail[:m.start()] if m else tail
    # 括号常把片段切在半截（「物业指定位置）」）—— 首尾的孤立括号去掉，读着别扭
    return s.strip().rstrip("）)】】")


# ── 各条规则：返回 (类别, 话) 或 None ───────────────────────────────

def check_third_party_duty(clause_id: str, text: str) -> Finding | None:
    for m in _ORG_RE.finditer(text):
        if _HIRED_BEFORE.search(text[max(0, m.start() - 8):m.start()]):
            continue
        tail = text[m.end():m.end() + 28]
        duty = _DUTY_RE.search(tail)
        if not duty:
            continue
        if _NOT_A_DUTY.search(tail[:duty.start()]):
            continue
        inner = [o.start() for o in _ORG_RE.finditer(tail, 0, duty.start())]
        begin = m.end() + inner[-1] if inner else m.start()
        return Finding(clause_id, "写了也没用",
                       f"「{_sentence_from(text, begin)}」这一句，是给协议外面的人派的活。"
                       f"调解协议只管得住签字的两方，物业、居委会不吃这一套，"
                       f"写上去也执行不了。换成当事人自己去做，或者把这一句拿掉。")
    return None


def check_old_agreement(clause_id: str, text: str) -> Finding | None:
    m = _OLD_AGREEMENT_RE.search(text)
    if not m:
        return None
    return Finding(clause_id, "会被打回",
                   f"「{m.group(0)}」把原来那份协议作废了。新协议万一没履行完，"
                   f"当事人两头落空；谈到这一句，对方多半不肯签。")


def check_private_space(clause_id: str, text: str) -> Finding | None:
    m = _ENTER_RE.search(text)
    if not m:
        return None
    return Finding(clause_id, "会被打回",
                   f"第{clause_id}条要求一方让人进自己家里：「{m.group(0)}」。"
                   f"钱都赔完了还要开门，多数人到这里就翻脸。"
                   f"改成看照片、看验收单，或者让第三方去看。")


def check_harsh_penalty(clause_id: str, text: str) -> Finding | None:
    full = _FULL_AMOUNT.search(text)
    if not (full and _PENALTY.search(text)):
        return None
    if _CAP.search(text):
        return None
    return Finding(clause_id, "会被打回",
                   f"「{_sentence_from(text, full.start())}」——一次不合格就付全额，还加违约金。"
                   f"修东西本来就会反复，罚这么重没人愿意签。"
                   f"给一次返工机会，后果分档写。")


# 单个中文数字。`validate.cn_to_number` 不认这类 —— 它是给「三万」「八千」
# 那种带单位的金额写的，裸的「二」会返回 None。
_CN_SINGLE = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
              "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}


def _rate_value(unit: str, num: str) -> float | None:
    """把「千分之二」「万分之五」换算成小数。"""
    n = _CN_SINGLE.get(num)
    if n is None:
        try:
            n = float(num)
        except ValueError:
            return None
    return n / (1000 if unit == "千分之" else 10000)


def check_usury(clause_id: str, text: str) -> Finding | None:
    """违约金/滞纳金的日利率过高。

    调解员 2026-10-27 指出的：「日千分之二，年化 73%，标准过高，
    容易被对方抗辩打回」。

    阈值取**日万分之五**（年化 18.25%）—— 这是实务里常见的上限，
    他之前看过的方案里写「按日万分之五」时**没有**提出异议，
    说明这条线跟他心里的线是重合的。
    """
    if "日" not in text:
        return None
    for m in re.finditer(r"(千分之|万分之)([0-9]+(?:\.[0-9]+)?|[一二三四五六七八九十两]+)", text):
        rate = _rate_value(m.group(1), m.group(2))
        if rate is None or rate <= 0.0005:
            continue
        yearly = rate * 365 * 100
        return Finding(clause_id, "会被打回",
                       f"日利率「{m.group(0)}」，折合年化约 {yearly:.0f}%。"
                       f"这个数对方一定拿「过分高于实际损失」来抗辩。"
                       f"降到日万分之五以内，或者按实际损失约定。")
    return None


def check_enforcement(clause_id: str, text: str) -> Finding | None:
    m = _ENFORCE_RE.search(text)
    if not m:
        return None
    if _CONFIRM_RE.search(text):
        return None        # 写了司法确认就没问题
    if _ENFORCE_IS_LITIGATION.search(text):
        return None        # 「按原诉讼请求强制执行」是起诉后的，不是执行调解协议
    if not _ENFORCE_BASIS.search(text):
        return None        # 没提到协议/不履行/违约，指向不明，不判
    return Finding(clause_id, "法律表述瑕疵",
                   # 引文往前多带 14 个字：「申请强制执行」这五个字看不出在说什么，
                   # 带上「凭本协议直接向法院」才读得懂
                   f"「{_sentence_from(text, max(0, m.start() - 14))}」。"
                   f"人民调解协议不能直接拿去强制执行，得先经司法确认。"
                   f"不写这一步，法院在司法确认环节会驳回。"
                   f"改成「经司法确认后申请强制执行」。")


# ── ⓪ 撞法律强制规定：消防通道 / 违法建设 ───────────────────────────
#
# 调解员 2026-11-09 的批评③：
#   「有些事项表面看双方可以商量，但法律不允许协商折中（消防通道、违建），
#     系统只看当事人话术，对法律红线的权重不足。」
#
# 这是四类里**唯一不由当事人决定的**：双方都同意也不行，法院在司法确认环节会驳。
# 所以归到「法律表述瑕疵」（谁在拒绝 = 法院），但消息里要说清是**内容**违法，
# 不是措辞问题 —— 否则调解员会以为改个说法就能过。
#
# ⚠️ 误报是这里最大的风险。中文里「不得占用消防通道」和「可以占用消防通道」
#    只差两个字，判错一次这个功能就废了（项目在极性上栽过五次）。
#
# ── 2026-11-18 修过一版，记一下为什么 ─────────────────────────────
#
# 第一版判据是「通道类对象 + 许可类词 + 许可词后面 12 个字里没有『畅通』」。
# 拿 7 条**正确写法**一测，误报 3 条：
#    「保留消防通道，由物业每日巡查，保持畅通」 → 标了（安全词在 12 字之外）
#    「改造期间保留消防车通道，确保 24 小时可用」 → 标了
#    「允许在消防通道旁设置临时告示牌」 → 标了
# 全是调解员真会写的、而且写对了的句子。**这个错比漏报严重得多。**
#
# 根因是判据在问「保留这两个字后面有没有好词」，而真正该问的是
# **「被保留下来的到底是什么东西」**：
#   保留消防通道            → 保留的是通道本身，没问题
#   保留楼梯间隔断          → 保留的是挡在通道上的东西，违法
# 所以现在看**许可动词旁边有没有阻碍物名词**，而不是看有没有安全词。

_FIRE_OBJECT = re.compile(r"(消防通道|消防车通道|疏散通道|安全出口|防火间距)")
#: 真正把通道堵上的动作。不含「设置」「安装」—— 在通道旁装个告示牌不算占用。
#: 不含「搭建」—— 「保留对乙方搭建物的追偿权」会因此误报（实测）。
_OCCUPY = re.compile(r"(占用|堵塞|封闭|堆放|停放)")
_PERMIT = re.compile(r"(保留|维持现状|继续使用|继续占用|暂缓拆除|暂不拆除|"
                     r"不予拆除|不再拆除|暂不清理|不予清理|允许|可以)")

#: 「被留下来的那个东西」—— 有它才算占用。
#:
#: 刻意**不含**这几类：
#:   防火门 / 消防设施 —— 留着它们是消防要求，标了就成笑话
#:   搭建物 / 建筑物  —— 「保留对搭建物的追偿权」是常见好写法；违建走下面那条分支
#:   告示牌 / 广告牌  —— 立在通道旁边不等于堵住通道
_BLOCKER = re.compile(r"(隔断|防盗门|铁门|杂物|货物|车辆|电动车|自行车"
                      r"|储物柜|货架|建材|花盆|晾衣)")

#: 「消防通道**旁**」只是位置参照，不是被占的那块。
_LOCATIVE = re.compile(r"^(旁|边|附近|周边|两侧|一侧|外侧)")

#: 条款在要求**清掉**这些东西时，会顺带描述现状（「3 日内清理通道内堆放的杂物」）。
#: 描述不等于约定保留 —— 有肯定式的清理动词，A 路就不该抓。
_REMOVE = re.compile(r"(清理|清除|拆除|移除|搬离|腾退|恢复原状)")
_NEGATION = ("不得", "禁止", "严禁", "不准", "不许", "不能", "不应", "无需", "无须")

#: 违法建设的说法。
#:
#: ⚠️ **只认条款里明说违法的写法。** 方案如果只写「天井内搭建物」，规则判不出来 ——
#:    因为「搭建」本身不说明合法不合法（雨棚、防盗窗也是搭建，很多是允许的）。
#:    要判那种得看案情上下文，而 check_plan 只拿得到条款和人设。
#:    **宁可漏，也别把合法搭建一律当违建。**
_ILLEGAL_BUILD = re.compile(r"(违法建筑|违章建筑|违建|未取得.{0,6}规划许可|未办理.{0,6}规划许可)")
_KEEP_BUILD = re.compile(r"(保留|不予拆除|不再拆除|暂缓拆除|继续使用|可以保留)")


def _negated(text: str, pos: int, window: int = 8) -> bool:
    """pos 前面 window 个字里有否定词吗。"""
    return any(n in text[max(0, pos - window):pos] for n in _NEGATION)


def check_legal_constraint(clause_id: str, text: str) -> Finding | None:
    """把「法律不允许协商的事」写进协议 —— 双方都同意也无效。"""
    # ① 消防通道被占用，或被约定保留一条挡路的东西
    obj = _FIRE_OBJECT.search(text)
    if obj:
        why = _fire_hit(text, obj)
        if why:
            return Finding(
                clause_id, "法律表述瑕疵",
                f"第{clause_id}条{why}。《消防法》第二十八条写着「任何单位、个人不得……占用、堵塞、"
                f"封闭疏散通道、安全出口、消防车通道」。这一条法律不允许协商，"
                f"双方都同意也不行，司法确认时会被驳。"
                f"要么明确排除妨碍，要么别写这一条。")
    # ② 违法建设被约定保留
    bad = _ILLEGAL_BUILD.search(text)
    if bad:
        keep = _KEEP_BUILD.search(text)
        if keep and not _negated(text, keep.start()):
            return Finding(
                clause_id, "法律表述瑕疵",
                f"约定保留「{bad.group(0)}」。《城乡规划法》第六十四条规定，"
                f"未取得规划许可就建设的，要限期改正，改不了就限期拆除。"
                f"这不是双方能商量的事，协议里约定保留，法院不会确认。")
    return None


def _fire_hit(text: str, obj: "re.Match[str]") -> str | None:
    """消防通道这一条。命中时返回「是什么毛病」的半句话，否则 None。

    两条路，都要落在「通道被堵」上：
      A. 条款里直接写了占用动作（占用/堵塞/封闭/堆放/停放），且没被否定；
      B. 条款里留了样东西（隔断/防盗门/杂物…），而且那个东西就挨着许可动词
         ——「保留楼梯间隔断」「杂物暂不清理」。
    只有 A 没有 B 是不行的：「保留消防通道」是正确写法，它留的是通道本身。
    """
    near_corridor = not _LOCATIVE.match(text[obj.end():obj.end() + 2])
    # 有肯定式的清理要求 → 条款是在解决问题，不是在保留问题
    removing = any(not _negated(text, m.start()) for m in _REMOVE.finditer(text))

    # A. 直接占用 —— 「不得占用」「禁止堆放」不抓
    for occ in _OCCUPY.finditer(text):
        if _negated(text, occ.start()) or removing:
            continue
        # 「在消防通道旁堆放建材」：位置在通道旁边，动作又只是摆放性质的，不抓
        if not near_corridor and occ.group(0) not in ("占用", "堵塞", "封闭"):
            continue
        return f"把「{obj.group(0)}」的{occ.group(0)}状态写进了协议"

    # B. 留了挡路的东西 —— 判据是「阻碍物挨着许可动词」，不是「许可动词后有安全词」
    for perm in _PERMIT.finditer(text):
        if _negated(text, perm.start()):
            continue        # 「不得保留」「不暂缓拆除」
        for blocker in _BLOCKER.finditer(text):
            # 阻碍物在许可动词前后各 8 个字内，就算被这个动词处置了（实测 6 会漏「保留疏散通道尽头的储物柜」）
            if perm.end() <= blocker.start() <= perm.end() + 8:
                return f"约定保留「{blocker.group(0)}」，而没有要求清掉它"
            if perm.start() - 8 <= blocker.end() <= perm.start():
                return f"约定保留「{blocker.group(0)}」，而没有要求清掉它"
    return None


_RULES = (check_legal_constraint, check_third_party_duty, check_old_agreement, check_private_space,
          check_harsh_penalty, check_usury, check_enforcement)


#: 体检表：一条规则一行，给界面做「逐项打勾」用（2026-11-24 用户要求：
#: 「直接把标准竖着列几个框，合格打勾，不合格说理由」）。
#: 顺序 = 界面上从上到下的顺序，**按「最容易被忽略」排**，不是按代码顺序。
_CHECKLIST = (
    ("会给案外人派活", "物业、居委会、房管所不受调解协议约束",
     lambda cid, text: check_third_party_duty(cid, text)),
    ("撞法律强制规定", "消防通道、违建这类法律不允许协商折中",
     lambda cid, text: check_legal_constraint(cid, text)),
    ("没写司法确认就要强制执行", "人民调解协议得先经司法确认才能强制执行",
     lambda cid, text: check_enforcement(cid, text)),
    ("罚则过重", "一次不合格就付全额、再加违约金",
     lambda cid, text: check_harsh_penalty(cid, text)),
    ("违约金日利率过高", "超过日万分之五，对方会拿「过分高于实际损失」抗辩",
     lambda cid, text: check_usury(cid, text)),
    ("要求一方开放住所", "钱赔完了还让人进自己家",
     lambda cid, text: check_private_space(cid, text)),
    ("让原有协议失效", "新协议没履行完，当事人两头落空",
     lambda cid, text: check_old_agreement(cid, text)),
)


def checklist(clauses, personas) -> list[dict]:
    """逐条给出「过没过」，而不是只列问题。

    每条：{name, hint, ok, items:[{clause_id, message}]}
    """
    out: list[dict] = []
    for name, hint, rule in _CHECKLIST:
        items = []
        for c in clauses:
            text = getattr(c, "text", str(c))
            cid = str(getattr(c, "clause_id", "?"))
            found = rule(cid, text)
            if found:
                items.append({"clause_id": cid, "message": found.message})
        out.append({"name": name, "hint": hint, "ok": not items, "items": items})

    # 最后一条是「撞当事人底线」—— 它要人设，和上面七条来源不同
    items = []
    for c in clauses:
        text = getattr(c, "text", str(c))
        cid = str(getattr(c, "clause_id", "?"))
        for role, p in (personas or {}).items():
            topic = conflicts_bottom_line(text, getattr(p, "bottom_line", "") or "")
            if topic:
                items.append({
                    "clause_id": cid,
                    "message": f"第{cid}条出现了「{topic}」，而{p.name}的底线写着绝不让。"
                               f"这是推演出来的折中，当事人还没答应过。"})
    out.append({"name": "撞当事人底线", "hint": "条款碰到了角色设定里写死不退的那条",
                "ok": not items, "items": items})
    return out


def check_plan(clauses, personas) -> list[Finding]:
    """扫一份方案。返回查到的问题，空列表表示这几条规则都没扫出来。

    `personas` 用来做底线冲突检查（见 concession.py）。
    """
    out: list[Finding] = []
    for c in clauses:
        text = getattr(c, "text", str(c))
        cid = str(getattr(c, "clause_id", "?"))

        for rule in _RULES:
            found = rule(cid, text)
            if found:
                out.append(found)

        # 撞当事人硬底线 —— 和上面几条不同，这条**不是写作问题**，
        # 是"这个折中是推演出来的、当事人没答应过"，所以要单独归一类。
        # 调解员原话：「只是存在前置确认风险，不是条款写法错误」。
        for role, p in (personas or {}).items():
            topic = conflicts_bottom_line(text, getattr(p, "bottom_line", "") or "")
            if topic:
                out.append(Finding(
                    cid, "要先确认",
                    f"第{cid}条里出现了「{topic}」，而「{p.name}（{role}）」"
                    f"的角色设定里写着绝不让 —— 这条是推演出来的折中，没有当事人答应过。"
                    f"条款写法不一定有问题，但摆上桌前必须单独问他一句"))
    return out
