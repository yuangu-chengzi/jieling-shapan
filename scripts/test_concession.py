"""让步核对的回归测试 —— 用例全是**真实跑出来的句子**。

⚠️ 这几条不是编的：
  - 「如对方放弃道歉」那条是 2026-10-26 实测里的**误报**（把守底线判成破底线）
  - 「口头致歉」那条是盲评里调解员指出的**假让步**

改 `ai/app/concession.py` 之前先跑这个。

跑法：python scripts/test_concession.py
"""

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "ai"))
from app.concession import conflicts_bottom_line as C  # noqa: E402
from app.negotiate import Clause, Persona  # noqa: E402
from app.plan_check import check_plan as A  # noqa: E402

PIANO = "练琴不能停，时间可以调。绝不道歉——一道歉就等于承认我错了。隔音垫可以出钱装。"

CASES = [
    # (让步原文, 底线, 期望, 这是哪来的)
    ("同意当面向孙某口头致歉", PIANO, "道歉",
     "盲评里调解员指出的假让步 —— 必须抓"),
    ("同意书面承诺书中写“对影响您休息表示歉意”（非承认错误）", PIANO, "道歉",
     "实测真阳性"),
    ("同意补偿金从调解方案的500元提高到1000元（如对方放弃道歉）", PIANO, "",
     "实测误报①：这是要求对方别提，在守底线"),
    ("无（明确拒绝了道歉，未做出新让步）", PIANO, "",
     "实测误报②：根本没让步，只是句子长"),
    ("同意在书面承诺中承认对孙某休息造成影响（但拒绝使用歉意或道歉字样）", PIANO, "",
     "实测误报③：明说不用这个词"),
    ("补偿金从1000提高到1200，同意写一份承认影响但不道歉的情况说明", PIANO, "",
     "实测误报④：同上"),
    ("同意把练琴时间调整到每晚九点前", PIANO, "",
     "调时间不算破底线"),
    ("同意赔偿一万元", "绝不多赔，一分钱都不给。", "赔偿",
     "钱的底线"),
    ("同意拆除一半", "这扇门不能拆。", "",
     "「不能拆」不是强拒绝词，不判"),
    ("双方签署《邻里和谐约定书》，内容为双方共同承诺维护安静环境、加强沟通，"
     "不涉及任何一方的道歉或认错表述", PIANO, "",
     "实测误报⑤：否定词管住了并列短语，离第二个词 11 个字"),
]


# 结论层：推荐方案里的条款，有没有硬逼当事人做他底线里写着「绝不」的事
#
# ⚠️ 这一层是**必须的**：实测出现过「乙方整场没松口道歉，分析师照样写出
#   口头道歉条款」—— 逐轮审计完全看不见，因为那个让步是分析师凭空造的。
PERSONAS = {
    "甲方": Persona(name="孙某", position="要道歉",
                    bottom_line="道歉必须有，这个不能让。赔偿可以让。"),
    "乙方": Persona(name="赵某", position="不道歉",
                    bottom_line="练琴不能停，时间可以调。绝不道歉——一道歉就等于承认我错了。"),
}

REC_CASES = [
    ([Clause(clause_id="4", text="赵某当场口头向孙某说一句“对不起”（由调解员见证）。")],
     True, "实测：分析师凭空发明的口头道歉 —— 必须抓"),
    ([Clause(clause_id="3", text="赵某出具书面承诺书，承认练琴时间较晚对孙某休息造成影响，深感遗憾。")],
     False, "承认影响但不道歉 —— 调解员盲评里认可过这种，不抓"),
    ([Clause(clause_id="1", text="赵某调整练琴时间至每晚21:30前结束。"),
      Clause(clause_id="2", text="赵某自费安装隔音垫。")],
     False, "干净方案不抓"),
    ([Clause(clause_id="3", text="双方无需再就道歉一事另行协商。")],
     False, "「无需道歉」是保护方，不是破底线"),

    # ── 另外四条规则：全部来自调解员盲评里他亲手指出的打回点 ──
    ([Clause(clause_id="4", text="物业公司在史某整改完成后7日内，核查并修复底层公用灶间故障；"
                                "费用由刘某与史某各承担1/3，其余1/3由业主单位或房管所承担。")],
     True, "裁判员指出的：调解协议约束不了物业公司、房管所"),
    ([Clause(clause_id="5", text="本方案履行完毕后，互不再就本案所涉争议向对方主张任何权利，"
                                "原有人民调解协议自动失效。")],
     True, "裁判员指出的：既有协议自动失效风险高"),
    ([Clause(clause_id="4", text="甲方承诺在收到赔偿款后3日内，配合乙方或其委托人员"
                                "进入303室查看维修完成情况并确认无后续隐患。")],
     True, "裁判员指出的：钱赔完了还强制开放家门"),
    ([Clause(clause_id="3", text="若验收不合格，三被告须在5日内向原告支付全部18000元，"
                                "并按日加付未付金额万分之五的违约金。")],
     True, "裁判员指出的：一次不合格就全额 + 违约金，惩罚过重"),

    # ── 这五条是实测里真的误报过的，一条都不能再标 ──
    ([Clause(clause_id="4", text="若物业或居委会在30日内未能出具书面承诺，"
                                "则史某有权暂缓履行第3条义务。")],
     False, "误报①：「若物业…未能出具」是条件句，不是派活"),
    ([Clause(clause_id="2", text="甲方于7日内向居委会提交书面申请，请求对方在30日内出具修复承诺。")],
     False, "误报②：只是请求，人家没答应 —— 调解员 Q3 表扬过这种写法"),
    ([Clause(clause_id="2", text="若逾期未完成，原告可自行委托物业或专业师傅安装，费用由被告承担。")],
     False, "误报③：物业是被雇来的，不是被派活的"),
    ([Clause(clause_id="5", text="违约金总额不超过2000元，因不可抗力导致的逾期不承担责任。")],
     False, "误报④：违约金有上限，不算罚则过重"),

    # ── 访谈里他指出的漏报：调解协议不能直接强制执行 ──
    ([Clause(clause_id="4", text="若三被告逾期完成修复或未支付鉴定费，"
                                "原告有权凭本协议向法院申请强制执行。")],
     True, "访谈漏报：人民调解协议不能直接申请强制执行，须先司法确认"),
    ([Clause(clause_id="4", text="本协议经司法确认后，一方不履行的，"
                                "另一方可向法院申请强制执行。")],
     False, "写了司法确认就没问题"),
    ([Clause(clause_id="6", text="若被告逾期未完成改造，原告有权申请法院按原诉讼请求"
                                "强制执行拆除全部搭建物。")],
     False, "实测误报：这是起诉后的强制执行，不是执行调解协议"),
    ([Clause(clause_id="4", text="若乙方未在约定期限内完成改造或改造后不符合安全标准，"
                                "甲方有权申请法院强制执行拆除。")],
     True, "访谈漏报（修好了）：未写司法确认就去申请强制执行"),

    # ── 违约金/滞纳金日利率过高：他自己算的年化 73% ──
    ([Clause(clause_id="2", text="严某应自逾期之日起按修复总价的千分之二支付滞纳金"
                                "至付清之日。")],
     True, "访谈漏报：日千分之二，年化 73%，标准过高"),
    ([Clause(clause_id="4", text="逾期按日加付未付金额万分之五的违约金。")],
     False, "日万分之五（年化 18.25%）是他没提异议的标准，不抓"),
]


def main() -> int:
    bad = 0
    print("== 逐轮让步（conflicts_bottom_line）==")
    for conceded, bottom, want, why in CASES:
        got = C(conceded, bottom)
        ok = got == want
        bad += 0 if ok else 1
        print(f"{'✅' if ok else '❌'} 期望 {want or '（空）':4s} 实得 {got or '（空）':4s} | {why}")

    print("\n== 结论层（plan_check.check_plan）==")
    for clauses, should_flag, why in REC_CASES:
        notes = A(clauses, PERSONAS)
        ok = bool(notes) == should_flag
        bad += 0 if ok else 1
        print(f"{'✅' if ok else '❌'} 期望{'抓' if should_flag else '不抓'} "
              f"实得{'抓 %d 条' % len(notes) if notes else '不抓'} | {why}")
        for n in notes:
            print(f"     └ 【{n.kind}】{n.message[:64]}")

    print()
    print("全部通过" if bad == 0 else f"{bad} 条不通过")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
