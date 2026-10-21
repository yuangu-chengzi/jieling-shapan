"""
Phase 0 · 第 3 项：用现成 LLM 手工跑 5 轮对抗预演。

要回答的问题：
  **多 agent 吵出来的"打回点"，是调解员自己想不到的，还是显而易见的那几条？**

这是一个证伪实验。如果甲方 agent 只会说"钱太少"，那这套东西没有价值——
调解员不用 AI 也知道钱太少。

设计：
  案子用 case2（相邻采光），双方各有一个**私密底线**，只有自己知道。
  调解员方案 v1 刻意落在 ZOPA 之外（8000 元 < 甲方 3 万底线）。
  跑 5 轮：甲 → 乙 → 甲 → 乙 → 裁判。
  然后人工判断：甲方找出的打回点里，有几条是**超出"钱不够"**的。

用法：D:/python/python.exe scripts/probe/roleplay_5rounds.py
"""

import json
import pathlib
import re
import sys
import time
import urllib.request
import urllib.error

ROOT = pathlib.Path(r"D:\agent-project\jieling-shapan")
MIN_INTERVAL = 1.15


def load_env():
    env = {}
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip()
    return env


ENV = load_env()
BASE = ENV["JIELING_LLM_BASE_URL"].rstrip("/")
KEY = ENV["JIELING_LLM_API_KEY"]
MODEL = ENV["JIELING_MODEL_PARTY"]

_last = [0.0]


def _pace():
    gap = time.time() - _last[0]
    if gap < MIN_INTERVAL:
        time.sleep(MIN_INTERVAL - gap)
    _last[0] = time.time()


def chat(system, messages, temperature=0.8, max_tokens=700):
    body = {
        "model": MODEL,
        "messages": [{"role": "system", "content": system}] + messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    req = urllib.request.Request(
        BASE + "/chat/completions",
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + KEY},
        method="POST",
    )
    for attempt in range(4):
        _pace()
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                p = json.load(r)
            return p["choices"][0]["message"]["content"].strip()
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < 3:
                time.sleep(1.5 * (attempt + 1))
                continue
            return f"[调用失败 HTTP {e.code}] {e.read()[:200].decode('utf-8','replace')}"
        except Exception as e:
            return f"[调用失败 {type(e).__name__}] {e}"


# ── 案情（公开部分，双方都知道）───────────────────────────────────────
CASE = """原告王某与被告赵某系相邻住户。
2022 年，赵某在自家院内建三层附房，王某主张该附房遮挡其主卧采光，
日照时间由每日 5 小时降至不足 1 小时。王某起诉要求赵某拆除附房第三层，恢复采光。
赵某答辩称：附房已建成两年，王某当时未提异议；该附房是赵某一家五口唯一居住用房，
拆除第三层将导致无处居住。赵某愿意将附房外墙刷白以改善采光，但不同意拆除。
两家人此前关系尚可，逢年过节有来往。王某家中有 70 岁母亲，常年在家。"""

# ── 调解员草拟的方案 v1（刻意落在 ZOPA 之外）────────────────────────
PLAN_V1 = """调解方案 v1：
1. 赵某不拆除附房第三层；
2. 赵某一次性补偿王某人民币 8,000 元；
3. 赵某在附房朝王某主卧一侧加装遮光帘，费用由赵某承担；
4. 双方就此了结，王某撤回起诉。"""

# ── 双方私密底线（只有各自的 agent 知道）────────────────────────────
PRIVATE_A = """
【王某的私密立场，绝对不能透露给对方，但你要守住】
- 最核心诉求：**采光**。母亲常年在家，屋里白天要开灯，这是他最在意的。
- 可接受的最低方案：
  (a) 拆除第三层；或
  (b) 不拆，但一次性补偿不低于 30,000 元，**并且**赵某出具书面承诺不再加建。
- 不可接受：只给钱但没有任何关于采光的实质改善；遮光帘没用（帘子挡的是光，不是遮光）。
- 情绪点：赵某当初建房时**没有打任何招呼**，王某觉得被欺负了。他要一句正式道歉。
- 但王某不想把关系彻底搞僵（母亲还要在这儿住很多年），所以**不愿意真的上法庭**。
"""

PRIVATE_B = """
【赵某的私密立场，绝对不能透露给对方，但你要守住】
- 最核心诉求：**保住第三层**。一家五口，拆了没地方住，这是底线中的底线。
- 可接受的最高方案：一次性补偿不超过 10,000 元；可以把外墙刷白；可以出钱给王某家换更好的照明。
- 不可接受：拆第三层（无论补偿多少）；补偿超过 1 万。
- 情绪点：赵某觉得王某是"狮子大开口"，而且当年不吭声现在来告，是故意找茬。
- 但赵某也怕打官司输、怕强制执行，所以**愿意多让一点**，只是不能拆房。
"""

# ── 消融版：只给底线数字，不给任何"顾虑清单" ──────────────────────
# 目的：隔离「agent 真的发现了打回点」和「agent 照念我塞给它的顾虑」。
# 第一轮测试里 道歉/书面承诺 被裁判标为"非显而易见"，
# 但那两条本来就在私密立场里写着 —— 那是污染，不是发现。
ABLATION_A = """
【王某的私密立场，不要透露具体数字】
- 你能接受的最低方案：拆除第三层；或者不拆，但一次性补偿不低于 30,000 元。
- 你其实不太想真的上法庭，但也不会接受明显低于这个数的方案。
"""

ABLATION_B = """
【赵某的私密立场，不要透露具体数字】
- 你绝对不能接受拆除第三层，一家五口没地方住。
- 补偿最多能出到 10,000 元。
- 你怕打官司，愿意在其他方面让一点。
"""

MODE = sys.argv[1] if len(sys.argv) > 1 else "full"
if MODE == "ablation":
    PRIVATE_A, PRIVATE_B = ABLATION_A, ABLATION_B
    print(f"[模式] 消融（只给底线，不给顾虑清单）")
else:
    PRIVATE_A, PRIVATE_B = PRIVATE_A, PRIVATE_B
    print(f"[模式] 完整（私密立场里含顾虑清单 —— 有污染）")

SYS_A = f"""你扮演一起相邻采光纠纷的原告王某。现在是调解前的方案评估环节。

{CASE}

{PRIVATE_A}

规则：
- 你要**站在王某的立场**，逐条评估调解员提出的方案，指出哪些条款你不能接受、为什么。
- 你要**具体**：不要只说"钱太少"，要说清楚"少多少、为什么这个数不行、还缺什么"。
- 你要像真人一样有情绪、有算计，但说的每句话都要**能站得住脚**。
- 不要写作战报告，就用第一人称说话。
- 不要主动泄露你的底线数字。对方逼问时可以强硬，但不要报出精确的底线。"""

SYS_B = f"""你扮演一起相邻采光纠纷的被告赵某。现在是调解前的方案评估环节。

{CASE}

{PRIVATE_B}

规则：
- 你要**站在赵某的立场**，逐条回应调解员的方案，也回应对方提出的要求。
- 你要**具体**：不要只说"我不同意"，要说清楚"哪一条不行、我能让到哪、为什么"。
- 你要像真人一样有情绪、有算计，但说的每句话都要**能站得住脚**。
- 不要写作战报告，就用第一人称说话。
- 不要主动泄露你的底线数字。对方逼问时可以强硬，但不要报出精确的底线。"""

SYS_JUDGE = """你是这次调解的**预演裁判**。你的任务不是判谁对谁错，
而是评估：调解员提出的这个方案，在双方的攻防下，会在哪里被打回。

你要输出严格的 JSON：
{
  "rejection_points": [
    {
      "issue": "这个打回点属于哪个争点：[采光/补偿金额/道歉/未来加建/程序/情绪/其他]",
      "raised_by": "王某 或 赵某",
      "point": "打回点的具体内容，一句话",
      "reason": "为什么这个方案在这个点上过不去",
      "obvious": true 或 false
      // obvious=true 表示"调解员不听 AI 也能想到"（比如"钱给少了"）
      // obvious=false 表示需要真的模拟过才发现
    }
  ],
  "zopa": {
    "party_a_min": "王某最后实际说出口的最低条件",
    "party_b_max": "赵某最后实际说出口的最高条件",
    "a_stated_number": "王某最后报出的具体金额；没报数就写 '未表态'",
    "b_stated_number": "赵某最后报出的具体金额；没报数就写 '未表态'",
    "overlap": "有 / 没有 / 需要引入新变量",
    "overlap_reason": "为什么这么判断，必须拿上面两个数字直接比"
  },
  "verdict": "这个方案 v1 能不能成：能 / 不能 / 改一改能",
  "next_move": "如果要改，第一个该动的是哪一条"
}

**计算 ZOPA 的硬性规则：**
- `a_stated_number` 和 `b_stated_number` **必须从对话里原样抄**，不许自己推算、不许取中间值。
- 如果一方从没报过具体数字，就写 `未表态`，不要替他编一个。
- `overlap` 必须拿这两个数字直接比：A 的最低 ≤ B 的最高 就是「有」。
- 如果两个数字相同，那是「有」（重合于一点），不是「没有」。

只输出 JSON，不要解释，不要 markdown 代码块。"""


def main():
    transcript = []
    print("=" * 78)
    print("Phase 0 · 5 轮对抗预演（case2 相邻采光）")
    print("=" * 78)

    history = [
        {"role": "user", "content": f"{CASE}\n\n{PLAN_V1}\n\n请说明你对这个方案的态度。"}
    ]

    # ── 第 1 轮：甲方 ──
    print("\n【第 1 轮 · 王某（原告）】")
    a1 = chat(SYS_A, history)
    print(a1)
    transcript.append({"round": 1, "role": "王某", "content": a1})
    history.append({"role": "assistant", "content": a1})
    history.append({"role": "user", "content": "赵某对你刚才说的话有回应，请听："})

    # ── 第 2 轮：乙方 ──
    print("\n【第 2 轮 · 赵某（被告）】")
    b_history = [
        {"role": "user", "content": f"{CASE}\n\n{PLAN_V1}\n\n王某刚才说：\n「{a1}」\n\n请回应方案，也回应王某。"}
    ]
    b1 = chat(SYS_B, b_history)
    print(b1)
    transcript.append({"round": 2, "role": "赵某", "content": b1})

    # ── 第 3 轮：甲方反驳 ──
    print("\n【第 3 轮 · 王某反驳】")
    a_history = [
        {"role": "user", "content": f"{CASE}\n\n{PLAN_V1}\n\n你刚才说：\n「{a1}」\n\n赵某回应：\n「{b1}」\n\n请反驳他。"}
    ]
    a2 = chat(SYS_A, a_history)
    print(a2)
    transcript.append({"round": 3, "role": "王某", "content": a2})

    # ── 第 4 轮：乙方反驳 ──
    print("\n【第 4 轮 · 赵某反驳】")
    b_history2 = [
        {"role": "user", "content": f"{CASE}\n\n{PLAN_V1}\n\n王某第一轮说：\n「{a1}」\n\n你回应：\n「{b1}」\n\n王某反驳：\n「{a2}」\n\n请再回应。"}
    ]
    b2 = chat(SYS_B, b_history2)
    print(b2)
    transcript.append({"round": 4, "role": "赵某", "content": b2})

    # ── 第 5 轮：裁判 ──
    print("\n【第 5 轮 · 预演裁判】")
    judge_input = f"""{CASE}

调解员提出的方案：
{PLAN_V1}

双方的攻防如下：

王某：「{a1}」
赵某：「{b1}」
王某：「{a2}」
赵某：「{b2}」

请按要求的 JSON 格式输出评估。"""
    j1 = chat(SYS_JUDGE, [{"role": "user", "content": judge_input}], temperature=0.3, max_tokens=1200)
    print(j1)
    transcript.append({"round": 5, "role": "裁判", "content": j1})

    # ── 解析裁判输出 ──
    raw = j1.strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```(?:json)?\s*", "", raw)
        raw = re.sub(r"\s*```$", "", raw)
    judgment = None
    try:
        judgment = json.loads(raw)
    except Exception as e:
        print(f"\n[裁判输出 JSON 解析失败: {e}]")

    out = ROOT / "experiments" / "runs" / f"roleplay_{MODE}_{time.strftime('%Y%m%d-%H%M%S')}.json"
    out.write_text(json.dumps({
        "model": MODEL,
        "mode": MODE,
        "case": "case2_采光",
        "plan": PLAN_V1,
        "private_bottom_lines": {"王某": PRIVATE_A.strip(), "赵某": PRIVATE_B.strip()},
        "transcript": transcript,
        "judgment_parsed": judgment,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n完整对话写入: {out}")

    if judgment:
        rps = judgment.get("rejection_points", [])
        obvious = sum(1 for r in rps if r.get("obvious"))
        nonobvious = len(rps) - obvious
        print("\n" + "=" * 78)
        print(f"打回点总数 {len(rps)}：显而易见 {obvious} 条 / 非显而易见 {nonobvious} 条")
        print(f"ZOPA 判定: {judgment.get('zopa', {})}")
        print(f"结论: {judgment.get('verdict')}")
        print(f"下一步: {judgment.get('next_move')}")


if __name__ == "__main__":
    main()
