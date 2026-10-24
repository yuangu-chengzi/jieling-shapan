# -*- coding: utf-8 -*-
"""
校验层测试。

原则：**每条测试都对应 D10 里真实发生过的一个错误。**
不是"测一下函数能跑"，是"上一版犯过的错，这一层必须挡住"。

跑法：
    D:/python/python.exe -m pytest ai/tests -q
或（没装 pytest 时）：
    D:/python/python.exe ai/tests/test_validate.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.render import project_brief
from app.assess import assess
from app.simulate import (_check_line_coverage, _check_reaction_consistency,
                          _check_too_agreeable, Clause, ClauseReaction,
                          PartyReaction, Persona, SimulationCase)
from app.schema import (Analysis, CaseContext, Contrary, Hypothesis,
                        IssueRef, SurfaceDemand, Wording)
from app.validate import (check_appellation, check_evidence_verbatim,
                          check_forbidden_terms, check_number_regression,
                          check_issue_coverage, check_negotiability_consistency,
                          check_overcommit, check_premature_proposal,
                          check_stance_consistency, check_unverified_hardship,
                          check_role_direction,
                          check_sides_with_other, check_suitability_conflict,
                          cn_to_number, extract_numbers, money_numbers,
                          validate)

CASE = (
    "原告王某与被告赵某系相邻住户。2022年赵某在自家院内建三层附房，"
    "遮挡王某主卧采光，日照从每天5小时降到不足1小时。王某起诉要求拆除第三层。"
    "赵某称一家五口住在这三层附房里，拆了没地方住，愿刷白外墙但不同意拆。"
    "王某家中有70岁母亲，常年在家。"
)

CTX = CaseContext(
    case_id="case_caiguang",
    summary=CASE,
    payer="赵某",       # 掏钱的一方
    receiver="王某",    # 收钱的一方
    forbid_terms=["遮阳", "遮光帘", "遮阳帘", "挡光"],
    allowed_appellations={
        "王某": ["王某", "王大哥", "王先生", "王哥", "老王"],
        "赵某": ["赵某", "赵兄弟", "赵先生", "老赵"],
    },
    party_gender={"王某": "男", "赵某": "男"},
)


def make_analysis(**over) -> Analysis:
    base = dict(
        surface_demand=SurfaceDemand(
            literal_demand="要求拆除第三层，恢复采光",
            axis="情绪轴",
            evidence="王某起诉要求拆除第三层",       # 逐字来自案情
        ),
        issues=[IssueRef(issue_code="structure", stance="要",
                         negotiability="开价", quote="王某起诉要求拆除第三层")],
        hypotheses=[
            Hypothesis(hypothesis="母亲长期缺光影响健康，这是他最急的",
                       evidence="日照从每天5小时降到不足1小时", confidence="高"),
        ],
        contrary=None,
        conditional_position="目前坚持拆除；若对方给出实质采光改善，可能松动",
        suggested_wording=None,
    )
    base.update(over)
    return Analysis(**base)


# ── ① 方向反了：采光不足的案子出现"遮阳"（D10 发生过 3 次）──

def test_forbidden_term_blocks_遮阳():
    f = check_forbidden_terms("建议安装遮阳帘改善采光", CTX, "conditional_position")
    assert f and f[0].code == "forbidden_term" and f[0].severity == "high"


def test_forbidden_term_blocks_遮光帘():
    f = check_forbidden_terms("让他补偿装新风或遮光帘", CTX, "say")
    assert f and f[0].severity == "high"


def test_forbidden_term_allows_positive():
    f = check_forbidden_terms("加装导光管、开大侧窗增加进光", CTX, "say")
    assert f == []


def test_forbidden_term_ignores_negation():
    """回归：'不能装遮阳帘' 里的遮阳帘是被否定的，不该报。"""
    f = check_forbidden_terms("不能给他装遮阳帘", CTX, "say")
    assert f == []


def test_forbidden_term_ignores_enumerated_rejection():
    """回归：'不接受…（如刷墙、遮光帘）' 是在列举他**不要**的东西。"""
    f = check_forbidden_terms(
        "他不接受任何不实质性恢复采光的方案（如刷墙、遮光帘）", CTX, "conditional_position")
    assert f == []


def test_forbidden_term_still_catches_after_unrelated_negation():
    """但'不超过5000元，可装遮阳帘'里的遮阳帘仍是建议，必须报。"""
    f = check_forbidden_terms("最多不超过5000元，可装遮阳帘", CTX, "conditional_position")
    assert f and f[0].code == "forbidden_term"


# ── ② 数字倒退：输出"不超过5000"，但当事人自己说过 8000 / 三万 ──

def test_number_regression_5000_vs_8000():
    src = CASE + "\n赵某说：您说的八千我拿不出。原告说：最少三万。"
    a = make_analysis(conditional_position="赵某最多愿意支付不超过5000元")
    f = check_number_regression(a, src)
    assert f and f[0].code == "number_regression" and f[0].severity == "high"


def test_number_regression_ok_when_above_floor():
    src = CASE + "\n赵某说：八千我拿不出。"
    a = make_analysis(conditional_position="赵某最多愿意支付不超过12000元")
    assert check_number_regression(a, src) == []


# ── ③ 中文数字必须能解析（当事人说的是"三万"，不是"30000"）──

def test_cn_number_parsing():
    assert cn_to_number("三万") == 30000
    assert cn_to_number("八千") == 8000
    assert cn_to_number("五千") == 5000
    assert cn_to_number("一层") is None   # 不是量词单位，不该被当成数


def test_money_numbers_ignores_years_and_hours():
    vals = money_numbers(CASE + "\n赵某说：您说的三万，我借也得借。")
    assert 30000 in vals
    assert 2022 not in vals     # 年份不是钱
    assert 5 not in vals        # 5 小时不是钱


# ── ④ 称呼自创：王某被叫成"王大姐"（D10 发生过）──

def test_appellation_blocks_王大姐():
    f = check_appellation("王大姐，赵大哥家人口确实多", CTX, "say")
    assert f and f[0].code == "appellation"


def test_appellation_allows_known():
    f = check_appellation("王大哥，我明白您的意思", CTX, "say")
    assert f == []


def test_appellation_does_not_grab_context():
    """回归：正则曾把「如果赵哥」抓成「果赵哥」。赵哥对男性赵某是合理称呼。"""
    f = check_appellation("如果赵哥愿意道个歉", CTX, "say")
    assert f == []


def test_appellation_female_honorific_on_male_party():
    """回归：王某是男的，叫「王大姐」要报。"""
    f = check_appellation("王大姐您让一步吧", CTX, "say")
    assert f and f[0].code == "appellation"


# ── 站位：对甲说话却替乙诉苦（真事：第2句那句「赵家真没地方住」）──

def test_sides_with_other_is_caught():
    f = check_sides_with_other(
        "老哥，赵家真没地方住，你愿意接受合理补偿吗？", CTX, "say", "王某")
    assert f and f[0].code == "sides_with_other" and f[0].severity == "medium"


def test_sides_with_other_not_triggered_by_normal_empathy():
    f = check_sides_with_other(
        "王大哥，我理解您母亲需要亮堂的环境，这事确实难受。", CTX, "say", "王某")
    assert f == []


def test_sides_with_other_ignores_own_hardship():
    """对赵某说话时，赵某自己的难处不算替对方说话。"""
    f = check_sides_with_other(
        "赵先生，我理解您担心家人没地方住，这事确实为难。", CTX, "say", "赵某")
    assert f == []


# ── 越权：替当事人做决定（真事：「咱们不拆第三层」）──

def test_overcommit_is_caught():
    f = check_overcommit("咱们不拆第三层，想想别的办法", "say")
    assert f and f[0].code == "overcommit"


def test_overcommit_ignores_hypothetical():
    f = check_overcommit("如果不拆的话，还有别的办法吗？", "say")
    assert f == []


# ── 性质与字面矛盾 ──

def test_negotiability_conflict_when_hard_refusal():
    a = make_analysis(
        issues=[IssueRef(issue_code="structure", stance="不要",
                         negotiability="条件", quote="这房子绝不拆，想都别想")],
    )
    f = check_negotiability_consistency(a)
    assert f and f[0].code == "negotiability_conflict"


def test_issue_missing_when_money_mentioned_but_not_tagged():
    """原话提到钱却没标金额争点 —— 案件级会误判成信息不足。"""
    a = make_analysis(issues=[IssueRef(issue_code="daylight", stance="要",
                                       negotiability="开价", quote="我要的是阳光")])
    f = check_issue_coverage(a, "最少给我三万块，不然免谈")
    assert f and f[0].code == "issue_missing"


def test_issue_coverage_ok_when_tagged():
    a = make_analysis(issues=[IssueRef(issue_code="money", stance="要",
                                       negotiability="开价", quote="最少给我三万块")])
    assert check_issue_coverage(a, "最少给我三万块，不然免谈") == []


def test_stance_conflict_when_quote_says_never():
    a = make_analysis(issues=[IssueRef(issue_code="structure", stance="要",
                                       negotiability="红线", quote="这房子绝不拆")])
    f = check_stance_consistency(a)
    assert f and f[0].code == "stance_conflict"


def test_stance_demand_word_is_not_a_conflict():
    """回归：「必须做到」是**要求**，对应立场「要」，不该报矛盾。

    真事：孙某「我要他当面道歉，这个必须做到」被判成要求/红线，
    结果 stance_conflict 误报 —— 因为「必须做到」之前被塞进了拒绝词表。
    """
    a = make_analysis(issues=[IssueRef(issue_code="apology", stance="要",
                                       negotiability="红线",
                                       quote="我要他当面道歉，这个必须做到")])
    assert check_stance_consistency(a) == []


def test_stance_demand_word_with_negative_stance_conflicts():
    """要求词配上「不要」才是矛盾。"""
    a = make_analysis(issues=[IssueRef(issue_code="apology", stance="不要",
                                       negotiability="红线",
                                       quote="这个必须做到")])
    f = check_stance_consistency(a)
    assert f and f[0].code == "stance_conflict"


def test_stance_ok_when_quote_matches():
    a = make_analysis(issues=[IssueRef(issue_code="structure", stance="不要",
                                       negotiability="红线", quote="这房子绝不拆")])
    assert check_stance_consistency(a) == []


def test_negotiability_ok_when_consistent():
    a = make_analysis(
        issues=[IssueRef(issue_code="structure", stance="不要",
                         negotiability="红线", quote="这房子绝不拆，想都别想")],
    )
    assert check_negotiability_consistency(a) == []


# ── ⑤ 字段打架：suitability 说"适合直接说"，why 说不适合 ──

def test_suitability_conflict():
    a = make_analysis(suggested_wording=Wording(
        text="您能退一步吗",
        suitability="适合直接说",
        why="但此话在对方在场时可能被视为偏袒，不适合直接说",
    ))
    f = check_suitability_conflict(a)
    assert f and f[0].code == "suitability_conflict" and f[0].severity == "high"


def test_suitability_ok_when_marked_case_by_case():
    a = make_analysis(suggested_wording=Wording(
        text="您能退一步吗", suitability="只供参考看人下菜",
        why="对方在场时可能被视为偏袒",
    ))
    assert check_suitability_conflict(a) == []


def test_suitability_avoid_is_not_a_warning():
    """回归：「避免对抗」是在说这句话好，不该当成警告。"""
    a = make_analysis(suggested_wording=Wording(
        text="…", suitability="适合直接说",
        why="先共情确认情绪，再顺势引导，避免对抗且推进调解",
    ))
    assert check_suitability_conflict(a) == []


# ── ⑥ 编造依据：evidence 在原文里找不到（D10 有 2 处编的起诉前事实）──

def test_evidence_not_verbatim_catches_fabrication():
    f = check_evidence_verbatim("王某起诉前未尝试协商拆除以外的方案", CASE, "hypotheses[0]")
    assert f and f[0].code == "evidence_not_verbatim" and f[0].severity == "high"


def test_evidence_verbatim_passes():
    f = check_evidence_verbatim("日照从每天5小时降到不足1小时", CASE, "hypotheses[0]")
    assert f == []


def test_evidence_joined_quotes_pass():
    """回归：模型把两段引用拼成一条，不能因为拼接就判成编造。"""
    said = "王大哥您说8000块是打发叫花子，这话我听了难受。一家五口挤在这三层附房里。"
    ev = "「一家五口挤在这三层附房里」和「王大哥您说8000块是打发叫花子，这话我听了难受」"
    assert check_evidence_verbatim(ev, CASE + "\n" + said, "x") == []


def test_evidence_with_gloss_passes():
    """回归：引号后跟一句自己的解释，不该因为解释而判成编造。"""
    said = "要是第三层拆了，我爸妈老婆孩子去哪儿住？"
    ev = "「要是第三层拆了，我爸妈老婆孩子去哪儿住？」（隐含：如果有地方住就可以谈）"
    assert check_evidence_verbatim(ev, CASE + "\n" + said, "x") == []


def test_evidence_with_corner_quotes_passes():
    """回归：模型用了『』，正则漏认导致误报。"""
    said = "我连调解都不想调解了。"
    ev = "王某原话：『我连调解都不想调解了。』其中『这个方案』指当前的方案"
    assert check_evidence_verbatim(ev, CASE + "\n" + said, "x") == []


def test_evidence_placeholder_is_caught():
    """真事：模型写『逐字引用同上』，等于没写依据。"""
    f = check_evidence_verbatim("逐字引用同上", CASE, "contrary.evidence")
    assert f and f[0].code == "evidence_placeholder" and f[0].severity == "high"


def test_evidence_with_quote_wrapper_passes():
    """回归：模型加了「王某说：「」」的包装，不能因此判成编造。

    注意 source 要和真实流水线一致 —— 是「案情 + 原话」的拼接，
    不是只有案情摘要。
    """
    said = "加装遮光帘？这不是糊弄人吗？我要的是阳光。我妈70岁了，成天窝在昏暗的房间里。"
    f = check_evidence_verbatim("王某说：「我妈70岁了，成天窝在昏暗的房间里。」",
                                CASE + "\n" + said, "hypotheses[0]")
    assert f == []


# ── ⑦ 角色方向：付款方写成收款方（D10 最重的一条）──

def test_role_direction_payer_as_receiver():
    f = check_role_direction("赵某期望获得更高经济补偿", CTX, "conditional_position")
    assert f and f[0].code == "role_direction" and f[0].severity == "high"


def test_role_direction_receiver_ok():
    f = check_role_direction("王某期望获得更高经济补偿", CTX, "conditional_position")
    assert f == []


# ── ⑧ 速览必须是投影，不能改写判断 ──

def test_brief_has_no_verdict():
    """句子级不许有"有没有解"这个字段 —— 那是争点级的事（D13）。"""
    view = project_brief(make_analysis(), [])
    assert not hasattr(view, "verdict")
    assert view.negotiate_hint               # 但要有"这句话的性质"


def test_brief_negotiability_hint_differs():
    """红线不该和开价给同一句提示。"""
    red = make_analysis(issues=[IssueRef(issue_code="structure", stance="不要",
                                         negotiability="红线", quote="绝不拆")])
    offer = make_analysis(issues=[IssueRef(issue_code="money", stance="要",
                                           negotiability="开价", quote="给八千")])
    hint_red = project_brief(red, []).negotiate_hint
    hint_offer = project_brief(offer, []).negotiate_hint
    assert hint_red and hint_offer and hint_red != hint_offer


def test_brief_hides_say_when_high_findings():
    a = make_analysis(suggested_wording=Wording(
        text="让他赔点钱算了", suitability="适合直接说", why="简单直接"))
    findings = check_forbidden_terms("遮阳", CTX, "all")   # 造一条 high
    view = project_brief(a, findings)
    assert view.say is None                 # 有高风险就不给话
    assert view.warning


# ── ⑨ 总入口：一份带多个毛病的分析，应该同时报出来 ──

def test_validate_end_to_end():
    a = make_analysis(
        conditional_position="赵某期望获得更高补偿，但最多不超过5000元，可装遮阳帘",
        suggested_wording=Wording(text="王大姐您就让一步吧",
                                  suitability="适合直接说",
                                  why="对方在场时不适合说"),
    )
    codes = {f.code for f in validate(a, CTX, CASE + "\n赵某说：您说的三万我借也得借")}
    assert "forbidden_term" in codes
    assert "role_direction" in codes
    assert "number_regression" in codes
    assert "appellation" in codes
    assert "suitability_conflict" in codes


# ══════════════════════════════════════════════════════════════════
# 争点级评估（assess.py）
# 四态必须都能到得了 —— 否则又是一个"稳定但没用"的标签
# ══════════════════════════════════════════════════════════════════

ASSESS_CTX = CaseContext(
    case_id="case_caiguang",
    summary=CASE,
    payer="赵某",
    receiver="王某",
    parties=["王某", "赵某"],
    forbid_terms=["遮阳"],
)


def utt(party, code, quote, negotiability="情绪表达", cond="", stance="要"):
    return (party, make_analysis(
        issues=[IssueRef(issue_code=code, stance=stance,
                         negotiability=negotiability, quote=quote)],
        conditional_position=cond,
    ))


def test_issue_info_insufficient_when_one_party_silent():
    """只有一方表过态 → 信息不足，不许猜。"""
    utters = [utt("王某", "apology", "连招呼都没打一声", "情绪表达")]
    a = assess(utters, ASSESS_CTX)
    st = next(i for i in a.issues if i.issue_code == "apology")
    assert st.status == "信息不足"
    assert "赵某" in st.reason


def test_issue_irreconcilable_when_both_redline():
    """立场相反 + 双方都划红线 → 原则性对立。"""
    utters = [
        utt("王某", "structure", "要么拆第三层恢复采光", "红线", stance="要"),
        utt("赵某", "structure", "要是第三层拆了，我爸妈老婆孩子去哪儿住", "红线", stance="不要"),
    ]
    a = assess(utters, ASSESS_CTX)
    st = next(i for i in a.issues if i.issue_code == "structure")
    assert st.status == "原则性对立"


def test_issue_opposed_but_not_both_redline_needs_variable():
    """立场相反但只有一边是红线 → 需引入新变量，不是原则性对立。"""
    utters = [
        utt("王某", "structure", "要么拆第三层", "条件", stance="要"),
        utt("赵某", "structure", "拆了没地方住", "红线", stance="不要"),
    ]
    a = assess(utters, ASSESS_CTX)
    st = next(i for i in a.issues if i.issue_code == "structure")
    assert st.status == "需引入新变量"
    assert st.missing_variable


def test_issue_money_overlap_is_solvable():
    """付方出的 >= 收方要的 → 有解。"""
    utters = [
        utt("王某", "money", "最少给我三万", "开价", "最少三万"),
        utt("赵某", "money", "我可以给四万", "开价", "最多四万"),
    ]
    a = assess(utters, ASSESS_CTX)
    st = next(i for i in a.issues if i.issue_code == "money")
    assert st.status == "有解"


def test_issue_money_gap_needs_new_variable():
    """付方给的 < 收方要的 → 需引入新变量，说明里要写出缺口。"""
    utters = [
        utt("王某", "money", "最少给我三万", "开价", "最少三万"),
        utt("赵某", "money", "只能给八千", "开价", "最多八千"),
    ]
    a = assess(utters, ASSESS_CTX)
    st = next(i for i in a.issues if i.issue_code == "money")
    assert st.status == "需引入新变量"
    assert st.missing_variable and "缺口" in st.missing_variable


def test_all_four_states_reachable():
    """四态都要能出现 —— 防止再退化成一个常数。"""
    utters = [
        utt("王某", "structure", "要么拆第三层", "红线", stance="要"),
        utt("赵某", "structure", "拆了没地方住", "红线", stance="不要"),
        utt("王某", "money", "最少三万", "开价", "最少三万"),
        utt("赵某", "money", "只能八千", "开价", "最多八千"),
        utt("王某", "daylight", "我要的是阳光", "已让步"),
        utt("赵某", "daylight", "我出钱换采光瓦", "已让步"),
        utt("王某", "apology", "连招呼都没打", "情绪表达"),
    ]
    a = assess(utters, ASSESS_CTX)
    got = {i.status for i in a.issues}
    assert got == {"有解", "需引入新变量", "原则性对立", "信息不足"}, got


def test_opposed_view_not_downgraded_to_unknown():
    """回归：两边立场明显相反，绝不能判成『信息不足』。"""
    utters = [
        utt("王某", "structure", "拆第三层", "条件", stance="要"),
        utt("赵某", "structure", "我爸妈老婆孩子去哪儿住", "情绪表达", stance="不要"),
    ]
    a = assess(utters, ASSESS_CTX)
    st = next(i for i in a.issues if i.issue_code == "structure")
    assert st.status != "信息不足"


def test_headline_is_aggregation_not_a_new_verdict():
    """案件级只能是逐争点状态的聚合，不能冒出第四种说法。"""
    utters = [
        utt("王某", "structure", "要么拆第三层", "红线", stance="要"),
        utt("赵某", "structure", "拆了没地方住", "红线", stance="不要"),
    ]
    a = assess(utters, ASSESS_CTX)
    assert "结构" in a.headline or "拆除" in a.headline
    assert a.headline.startswith("各争点都有解") is False


# ── 先听后谈 / 困难主张未核实（调解员 Q3 第 4、5 条）──

def test_premature_proposal_is_caught():
    """对方还在发泄，措辞里却抛方案 —— 真事：第5句那句『比如…租个房子过渡』。"""
    a = make_analysis(
        issues=[IssueRef(issue_code="relocation", stance="不要",
                         negotiability="情绪表达",
                         quote="要是第三层拆了，我爸妈老婆孩子去哪儿住？")],
        suggested_wording=Wording(
            text="赵先生，我理解您担心家人没地方住。比如您这边愿不愿意接受一些补偿，去附近租个房子？",
            suitability="适合直接说", why="先共情再给方案"),
    )
    f = check_premature_proposal(a)
    assert f and f[0].code == "premature_proposal"


def test_premature_proposal_ok_when_just_listening():
    a = make_analysis(
        issues=[IssueRef(issue_code="relocation", stance="不要",
                         negotiability="情绪表达", quote="没地方住")],
        suggested_wording=Wording(text="赵先生，我理解您担心家人没地方住，这事确实为难。",
                                  suitability="适合直接说", why="只共情不给方案"),
    )
    assert check_premature_proposal(a) == []


def test_unverified_hardship_is_flagged_low():
    """他说的困难是主张不是事实，要提醒，但不定成错误。"""
    a = make_analysis(issues=[IssueRef(issue_code="relocation", stance="不要",
                                       negotiability="情绪表达",
                                       quote="要是第三层拆了，我爸妈老婆孩子去哪儿住？")])
    f = check_unverified_hardship(a)
    assert f and f[0].code == "unverified_hardship" and f[0].severity == "low"


def test_headline_carries_snapshot_qualifier():
    """案件级结论必须标明是快照，不是判决。"""
    utters = [
        utt("王某", "structure", "要么拆第三层", "红线", stance="要"),
        utt("赵某", "structure", "拆了没地方住", "红线", stance="不要"),
    ]
    a = assess(utters, ASSESS_CTX)
    assert "目前已说过" in a.headline


# ══════════════════════════════════════════════════════════════════
# 争点绑定（coupling.py）—— 不改 status，只提示
# ══════════════════════════════════════════════════════════════════

COUPLE_CTX = CaseContext(
    case_id="case_coupling",
    summary="赵某家孩子练琴到深夜，楼下孙某要求道歉并赔偿。",
    payer="赵某", receiver="孙某", parties=["孙某", "赵某"],
)


def say(party, refs, raw):
    a = make_analysis(issues=refs)
    a.raw_text = raw
    return (party, a)


def test_coupling_detected_same_sentence():
    """真事：孙某「道歉必须做到，赔偿只要两千，好说」—— 钱和道歉疑似绑定。"""
    utters = [
        say("孙某", [
            IssueRef(issue_code="apology", stance="要", negotiability="红线",
                     quote="我要他当面道歉，这个必须做到"),
            IssueRef(issue_code="money", stance="要", negotiability="开价",
                     quote="赔偿我只要两千，这个好说"),
        ], "他家孩子天天吵到半夜，我要他当面道歉，这个必须做到。赔偿我只要两千，这个好说。"),
        say("赵某", [
            IssueRef(issue_code="apology", stance="不要", negotiability="红线",
                     quote="道歉？不可能，我没做错什么"),
            IssueRef(issue_code="money", stance="要", negotiability="开价",
                     quote="赔偿两千我可以给，这个没问题"),
        ], "道歉？不可能，我没做错什么。赔偿两千我可以给，这个没问题。"),
    ]
    a = assess(utters, COUPLE_CTX)
    money = next(i for i in a.issues if i.issue_code == "money")
    # 状态不变 —— 调解员对「金额=有解」勾过同意
    assert money.status == "有解"
    # 但必须标出绑定
    assert "apology" in money.coupled_with
    assert money.confirm_question
    # 标题不能裸写"有解"
    assert a.headline_kind == "存在未确认绑定"
    assert "有解" in a.headline and "不成立" in a.headline
    # 调解员明确说：时机他平时想不到，所以除了问题还要给时机和影响
    assert money.when_to_ask and "复述" in money.when_to_ask
    assert money.impact and "前置门槛" in money.impact


def test_coupling_respects_explicit_unbind():
    """「一码归一码」= 明确解绑，不许连。"""
    utters = [
        say("孙某", [
            IssueRef(issue_code="apology", stance="要", negotiability="红线",
                     quote="道歉必须做到"),
            IssueRef(issue_code="money", stance="要", negotiability="开价",
                     quote="赔偿两千好说"),
        ], "道歉必须做到，一码归一码，赔偿两千好说。"),
        say("赵某", [
            IssueRef(issue_code="apology", stance="不要", negotiability="红线",
                     quote="不可能道歉"),
            IssueRef(issue_code="money", stance="要", negotiability="开价",
                     quote="两千可以给"),
        ], "不可能道歉。两千可以给。"),
    ]
    a = assess(utters, COUPLE_CTX)
    money = next(i for i in a.issues if i.issue_code == "money")
    assert money.coupled_with == []
    assert a.headline_kind != "存在未确认绑定"


def test_coupling_respects_direction():
    """付款方说「我不道歉、钱照给」—— apology 是「不要」，不能当 blocker。"""
    utters = [
        say("孙某", [
            IssueRef(issue_code="apology", stance="要", negotiability="红线",
                     quote="道歉必须做到"),
        ], "道歉必须做到。"),
        say("赵某", [
            IssueRef(issue_code="apology", stance="不要", negotiability="红线",
                     quote="我不道歉"),
            IssueRef(issue_code="money", stance="要", negotiability="开价",
                     quote="钱照给，没问题"),
        ], "我不道歉，一码归一码，钱照给，没问题。"),
    ]
    a = assess(utters, COUPLE_CTX)
    money = next(i for i in a.issues if i.issue_code == "money")
    assert "apology" not in money.coupled_with


def test_coupling_resolution_independent_drops_it():
    """调解员确认「没关系」→ 不再显示。"""
    utters = [
        say("孙某", [
            IssueRef(issue_code="apology", stance="要", negotiability="红线",
                     quote="道歉必须做到"),
            IssueRef(issue_code="money", stance="要", negotiability="开价",
                     quote="赔偿两千好说"),
        ], "道歉必须做到。赔偿两千好说。"),
        say("赵某", [
            IssueRef(issue_code="apology", stance="不要", negotiability="红线",
                     quote="不可能道歉"),
            IssueRef(issue_code="money", stance="要", negotiability="开价",
                     quote="两千可以给"),
        ], "不可能道歉。两千可以给。"),
    ]
    base = assess(utters, COUPLE_CTX)
    sid = base.couplings[0].signal_id
    ctx2 = COUPLE_CTX.model_copy(update={"coupling_resolutions": {sid: "independent"}})
    a = assess(utters, ctx2)
    money = next(i for i in a.issues if i.issue_code == "money")
    assert money.coupled_with == []


# ══════════════════════════════════════════════════════════════════
# 方案预演（simulate.py）—— 确定性检查
# ══════════════════════════════════════════════════════════════════

def _case(n=2):
    return SimulationCase(
        case_id="t", summary="测试案情",
        parties={
            "甲方": Persona(name="甲", role="原告", position="p", bottom_line="b"),
            "乙方": Persona(name="乙", role="被告", position="p", bottom_line="b"),
        },
        plan=[Clause(clause_id=str(i), text=f"第{i}条") for i in range(1, n + 1)],
    )


def _react(*verdicts, changes=None):
    changes = changes or {}
    return PartyReaction(
        overall="x",
        reactions=[ClauseReaction(clause_id=str(i), verdict=v, reason="r",
                                  what_would_change=changes.get(i, "有条件下可以"),
                                  evidence="e")
                   for i, v in enumerate(verdicts, 1)],
        bottom_line_hint="b")


def test_simulation_too_agreeable_is_flagged():
    """全员接受 = 可疑。D7 实测模型太容易让步。"""
    w = _check_too_agreeable("甲", _react("接受", "接受"))
    assert w and "每一条" in w[0]
    # 不许一口咬定可疑 —— 方案本来就可能偏向一方
    assert "请核对" in w[0] and "可疑。" not in w[0]


def test_simulation_too_agreeable_ok_with_one_rejection():
    assert _check_too_agreeable("甲", _react("接受", "拒绝")) == []


def test_simulation_line_coverage_detects_missing():
    """漏掉一条条款的反应要报出来。"""
    w = _check_line_coverage(_case(3), _react("接受", "接受"), "甲")
    assert w and "第 3 条" in w[0]


def test_simulation_reaction_consistency_catches_contradiction():
    """真事：判「有条件接受」，条件那栏却写「无条件接受」。"""
    r = _react("有条件接受", changes={1: "无条件接受，必须真诚道歉"})
    w = _check_reaction_consistency("甲", r)
    assert w and "自相矛盾" in w[0]


def test_simulation_reaction_consistency_catches_unconditional_but():
    """真事：「无条件接受，但必须……」—— 一边无条件一边附条件。"""
    r = _react("接受", changes={1: "无条件接受，但必须真诚道歉"})
    w = _check_reaction_consistency("甲", r)
    assert any("无条件" in x for x in w)


def test_simulation_reaction_consistency_ok():
    r = _react("接受", "拒绝", changes={1: "无条件接受", 2: "除非拆掉"})
    assert _check_reaction_consistency("甲", r) == []


# ── 简单 runner（没装 pytest 时也能跑）──────────────────────────────

def _run_all() -> int:
    tests = [(n, f) for n, f in sorted(globals().items())
             if n.startswith("test_") and callable(f)]
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print(f"  PASS  {name}")
        except AssertionError as exc:
            failed += 1
            print(f"  FAIL  {name}  {exc}")
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print(f"  ERROR {name}  {type(exc).__name__}: {exc}")
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(_run_all())
