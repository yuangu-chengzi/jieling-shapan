# -*- coding: utf-8 -*-
"""法条检索层的测试。

原则和项目里其他测试一致：**每条都对应一个真实发生过的错**，
不是「测一下函数能跑」。

跑法：
    D:/python/python.exe ai/tests/test_rag.py
（装了 pytest 也可以 `-m pytest ai/tests -q`）
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.rag import cite, search_laws, statutes
from app.rag.statutes import default_index


# ── 法条库本身 ─────────────────────────────────────────────────────


def test_library_is_not_empty():
    idx = default_index()
    assert len(idx.statutes) >= 50, "法条库太小，先跑 scripts/fetch_statutes.py"


def test_core_article_verbatim():
    """第 288 条必须和官方原文一字不差。

    这是全项目引用校验的地基：原文是「有利生产、方便生活、团结互助、
    公平合理」。要是哪天有人手改了 statutes.jsonl，这个测试先炸。
    """
    s = default_index().get(288)
    assert s is not None
    assert s.text == (
        "不动产的相邻权利人应当按照有利生产、方便生活、团结互助、公平合理的原则，"
        "正确处理相邻关系。"
    ), s.text


def test_no_editorial_labels_in_text():
    """正文里不能有「【条文主旨】」这种编辑加的标签。

    实测来源：有的政府站点在每条前面加【处理相邻关系的原则】，
    不切掉的话引用校验天天报「与原文不符」，而人会以为校验写错了。
    """
    bad = [s.article_no for s in default_index().statutes
           if "【" in s.text or "】" in s.text]
    assert not bad, f"这些条里混进了编辑标签：{bad}"


def test_cross_source_caught_a_real_typo():
    """第 1254 条必须是「**由**可能加害的建筑物使用人给予补偿」。

    实测来源：地方门户 longling 漏了一个「由」字，写成「有可能加害的…」。
    只有两个来源时这种错只能靠丢弃回避；加了最高检做第三个来源之后，
    多数票把正确版本留了下来。**这条测试守的就是那个多数票。**
    """
    s = default_index().get(1254)
    assert s is not None
    assert "由可能加害的建筑物使用人给予补偿" in s.text
    assert "有可能加害的建筑物使用人给予补偿" not in s.text


# ── 引用校验 ───────────────────────────────────────────────────────


def _hits(q: str):
    return [h.statute for h in search_laws(q, top_k=5)]


def test_quote_must_be_verbatim():
    """编造的引文必须被拒 —— 这是整个模块存在的理由。"""
    allowed = _hits("相邻关系")
    fake = cite.Citation(
        article_no=288,
        article_label="第二百八十八条",
        # 一段**很像**第 288 条、但根本不存在的话
        quote="相邻权利人应当为对方通行提供便利。",
    )
    r = cite.verify(fake, allowed)
    assert not r.ok, "编造的引文竟然通过了校验"
    assert "不符" in r.reason


def test_article_must_come_from_retrieval():
    """条号不在本次检索结果里 → 拒。防模型凭空报一个条号。"""
    allowed = _hits("采光")
    if 1254 in {s.article_no for s in allowed}:
        return  # 正好被检索到了，这一条测不到
    fake = cite.Citation(article_no=1254, article_label="第一千二百五十四条",
                         quote="禁止从建筑物中抛掷物品。")
    assert not cite.verify(fake, allowed).ok


def test_wrong_label_is_rejected():
    """条号对、引文对，但标签写错（把 288 写成 291）→ 拒。"""
    allowed = _hits("相邻关系")
    s = next((x for x in allowed if x.article_no == 288), None)
    if s is None:
        return  # 288 没被检索到，这一条测不到
    bad = cite.Citation(article_no=288, article_label="第二百九十一条",
                        quote=s.text)
    assert not cite.verify(bad, allowed).ok


def test_from_statute_produces_valid_citation():
    """自己造的引用必须自己验得过 —— 否则界面上引文和原文对不上。"""
    allowed = _hits("噪声扰民")
    assert allowed
    for s in allowed:
        assert cite.verify(cite.from_statute(s), allowed).ok, s.article_no


# ── 检索效果（这几条是产品的主路径） ───────────────────────────────


def test_focused_queries_hit_the_right_article():
    """**问得具体**的时候检索是准的 —— 这才是产品里真正的调用方式。

    ⚠️ 调研结论：整案一把梭（把起诉状+答辩状整段丢进去）效果很差，
    见 `docs/法条检索.md` 的回测数字。所以产品里只在
    「方案体检命中一条」「调解员点名问一个争点」时调检索。

    这三条不是编的，都是从真实案卷里摘的说法。
    """
    cases = [
        ("练琴声音太大，天天到晚上十点，吵得睡不着", 294),   # 噪声污染
        ("他在我家门口装摄像头，正对着我家门", 1032),          # 隐私权
        ("楼上空调外机滴水，墙面渗水，邻居不管", 290),          # 用水排水便利
    ]
    for query, expect in cases:
        got = [h.statute.article_no for h in search_laws(query, top_k=5)]
        assert expect in got, f"「{query}」期望第 {expect} 条，实得 {got}"


def test_privacy_query_not_filtered_out_by_structure_code():
    """回归：摄像头纠纷必须能查到隐私权条款。

    真事：文本里有个「门」字，争点被推成 structure，一按 code 筛，
    第 1032/1033 条（隐私权）直接被筛没了，端上来的是第 236 条。
    """
    got = [h.statute.article_no for h in search_laws(
        "他在我家门口装摄像头，正对着我家门", top_k=5)]
    assert 1032 in got or 1033 in got, f"隐私权条款被筛掉了：{got}"


# ── 民法典以外的法（2026-11-09） ────────────────────────────────────

def test_other_laws_are_lookupable():
    """消防法第 28 条必须查得到。

    调解员的批评 ③：「消防通道、违建，法律不允许协商折中」——
    民法典里补不了这个洞，消防通道根本不在民法典里。
    """
    s = statutes.lookup(28, "中华人民共和国消防法")
    assert s is not None, "全库没查到消防法第 28 条"
    assert "消防车通道" in s.text, s.text[:60]


def test_same_article_number_does_not_collide():
    """**消防法第 28 条 ≠ 民法典第 28 条。**

    不同法律的条号会重复，所以「第几条」永远得连着法名一起说。
    这一条守的是索引键 —— 键里少一个法名，两部法就串了。
    """
    civ = statutes.lookup(28, "中华人民共和国民法典")
    fire = statutes.lookup(28, "中华人民共和国消防法")
    assert civ is not None and fire is not None
    assert civ.law != fire.law
    assert civ.text != fire.text


def test_citation_across_laws_is_not_rejected():
    """引消防法不能被判「法名不符」。

    原来的校验拿常量「民法典」去比，库里一多出别的法，
    它们的引用会被全部判成错 —— 而这是校验自己错了。
    """
    s = statutes.lookup(33, "中华人民共和国人民调解法")
    assert s is not None
    c = cite.from_statute(s)
    assert cite.verify(c, [s]).ok, cite.verify(c, [s]).reason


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
