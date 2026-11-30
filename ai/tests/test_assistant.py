# -*- coding: utf-8 -*-
"""助手的三道闸门。

**每条都对应一次实测里真出过的问题**，不是「测一下函数能跑」。

| 闸门 | 当时出的错 |
|---|---|
| 去 markdown | 回答里带 `**加粗**`，界面上原样显示成星号（项目在这个坑上摔过四次） |
| 条号核对 | 问「第288条」，检索顺带带回第 5 条，挂在「依据」下面像在说它也相关 |
| 预测检测 | 「赵某那边大概率不会反对」—— 提示词明令禁止，模型照犯 |

跑法：python ai/tests/test_assistant.py
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.assistant import (_GUESS, _cn_to_int, _CITE, answer, build_user,
                           check_citations, strip_markdown)
from app.rag import statutes as law_rag
from app.rag.statutes import Statute

S288 = Statute(article_no=288, article_label="第二百八十八条",
               chapter="", text="不动产的相邻权利人应当按照有利生产……")
S294 = Statute(article_no=294, article_label="第二百九十四条",
               chapter="", text="不动产权利人不得违反国家规定……")


# ── 闸门一：markdown ────────────────────────────────────────────────

def test_strip_bold():
    assert strip_markdown("**现在可以做的**：先看第3轮") == "现在可以做的：先看第3轮"


def test_strip_list_and_heading():
    out = strip_markdown("## 建议\n- 第一条\n* 第二条")
    assert "#" not in out and "- 第一条" not in out
    assert "第一条" in out and "第二条" in out


def test_strip_inline_code():
    assert strip_markdown("用 `查法条` 按钮") == "用 查法条 按钮"


# ── 闸门二：条号核对 ────────────────────────────────────────────────

def test_citation_inside_allowed_is_fine():
    assert check_citations("按第288条，邻里应当互相体谅", [S288]) == []


def test_citation_outside_allowed_is_flagged():
    """模型说了本次没检索到的条号 —— 必须抓出来。"""
    bad = check_citations("按第294条，不得排放噪声", [S288])
    assert bad == ["第294条"]


def test_arabic_article_number_works():
    """调解员反问时用阿拉伯数字（第288条），正则也得认。"""
    assert _cn_to_int(_CITE.search("第288条是什么意思").group(1)) == 288
    assert check_citations("第1254条讲高空抛物", [S288]) == ["第1254条"]


def test_plan_clause_numbers_are_not_citations():
    """⭐ 2026-11-22 实测误报：助手说「方案第 3 条」被当成编造的法条。

    方案最多十几条，所以：条号 ≤ 方案条数、前面又不是《》的，当条款引用放过。
    宁可漏报 —— 界面上喊一次假狼来了，调解员就不信这个警告了。
    """
    reply = "方案第3条和第4条还没落地，第2轮乙方原话是「道歉的事先放一边」"
    assert check_citations(reply, [S288], plan_max=5) == []


def test_real_citation_still_flagged_when_plan_is_short():
    """放行条款引用，不能把真的法条一起放掉。"""
    assert check_citations("按第288条，邻里应当互相体谅", [], plan_max=5) == ["第288条"]
    # 《》后面跟的，一律当法条
    assert check_citations("《民法典》第3条", [], plan_max=5) == ["第3条"]


def test_direct_lookup_by_number():
    """点名问某一条时直接查表 —— BM25 对「第288条」这种输入几乎必然失手。"""
    s = law_rag.default_index().get(288)
    assert s is not None
    assert s.article_no == 288
    assert "相邻" in s.text


# ── 上下文：起点方案 vs 推荐方案 ────────────────────────────────────

def test_prompt_separates_negotiated_plan_and_recommendation():
    """2026-11-30 用户实测：问「推荐方案有什么问题」，助手拿本轮预演谈的方案冒充。

    提示词里必须把两份方案分开叫，并且先出起点方案、后出推荐方案。
    """
    text = build_user(
        "这个推荐方案有什么问题",
        case={"title": "漏水", "summary": "楼上漏水", "parties": []},
        plan=[{"clause_id": "1", "text": "乙方赔偿两千"}],
        recommendation={
            "plan": [{"clause_id": "1", "text": "乙方赔偿一千八"}],
            "why": "第 2 轮乙方松口",
            "unresolved": ["道歉"],
            "next_move": "先确认金额",
            "caution": [{"kind": "要先确认", "message": "第1条碰到乙方底线"}],
        },
        sources=[],
    )
    assert "本轮预演谈的方案" in text
    assert "分析师刚出的推荐方案" in text
    assert "两千" in text and "一千八" in text
    assert "要先确认" in text
    assert text.index("本轮预演谈的方案") < text.index("分析师刚出的推荐方案")


def test_prompt_says_recommendation_is_missing():
    """没有推荐方案时，必须给它一句「还没有」，并禁止拿起点方案顶上。"""
    text = build_user(
        "推荐方案呢",
        case={"title": "漏水", "summary": "", "parties": []},
        plan=[{"clause_id": "1", "text": "起点方案"}],
        sources=[],
    )
    assert "还没有" in text
    assert "不要拿起点方案顶上" in text


class _CaptureClient:
    def __init__(self):
        self.user = ""

    def chat(self, system, user, **kwargs):
        self.user = user
        return "推荐方案第5条需要先确认一下。"


def test_answer_includes_recommendation_and_allows_its_clause_numbers():
    """推荐方案里的条款号不能被误报成「编造的法条」。"""
    client = _CaptureClient()
    out = answer(
        client, "推荐方案第5条有问题吗",
        case={"title": "漏水", "summary": "", "parties": []},
        plan=[{"clause_id": "1", "text": "起点方案"}],
        recommendation={"plan": [{"clause_id": "5", "text": "推荐条款"}]},
    )
    assert "分析师刚出的推荐方案" in client.user
    assert "推荐条款" in client.user
    assert not any("没核对上的条号" in w for w in out.warnings), out.warnings


# ── 闸门三：预测当事人反应 ──────────────────────────────────────────

def test_guess_phrases_are_caught():
    for s in ("赵某那边大概率不会反对时间调整",
              "孙某八成会打回这一条",
              "这么写他应该会接受"):
        assert _GUESS.search(s), f"没抓到预测性措辞：{s}"


def test_factual_statements_are_not_caught():
    """**不能误伤**：说已经发生的事、说没碰底线，都不是预测。"""
    for s in ("这条没有碰他的底线诉求",
              "预演里第 3 轮他说过不道歉",
              "双方区间在这个点上没有重合"):
        assert not _GUESS.search(s), f"误伤了正常表达：{s}"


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
