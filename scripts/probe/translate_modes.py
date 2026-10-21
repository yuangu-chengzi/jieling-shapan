"""
Phase 0 · 两种输出模式：速览 / 研判

用户拍板：做成两个模式让调解员自己选。对应调解员的 Q2「看案子」。

⚠️ 关键决定：**两个模式都保留「多假设 + 相反的解释」**。
   不把 v1 的单值归因原样做成一个模式 —— 那是已知缺陷（Q3 第 2 条）。

   速览 = 同一个模型，只是**压缩到 4 行**。
   研判 = 完整证据链。

用法：
  D:/python/python.exe -I scripts/probe/translate_modes.py
"""

import io
import json
import pathlib
import re
import sys
import time
import urllib.error
import urllib.request

sys.stdout.reconfigure(encoding="utf-8")

ROOT = pathlib.Path(r"D:\agent-project\jieling-shapan")
MIN_INTERVAL = 1.15
_last = [0.0]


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


def _pace():
    gap = time.time() - _last[0]
    if gap < MIN_INTERVAL:
        time.sleep(MIN_INTERVAL - gap)
    _last[0] = time.time()


def chat(system, user, max_tokens=1100, temperature=0.4):
    body = {
        "model": MODEL,
        "messages": [{"role": "system", "content": system},
                     {"role": "user", "content": user}],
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
            return f"[HTTP {e.code}] {e.read()[:200].decode('utf-8', 'replace')}"
        except Exception as e:
            return f"[{type(e).__name__}] {e}"


CASE = """案情：原告王某与被告赵某系相邻住户。2022 年赵某在自家院内建三层附房，
遮挡王某主卧采光，日照从每天 5 小时降到不足 1 小时。王某起诉要求拆除第三层。
赵某称一家五口住在这三层附房里，拆了没地方住，愿刷白外墙但不同意拆。
王某家中有 70 岁母亲，常年在家。两家人此前关系尚可，逢年过节有来往。"""

STATEMENTS = [
    ("王某", "加装遮光帘？这不是糊弄人吗？我要的是阳光，是白天屋里亮堂堂的，"
             "不是拿块布把本来就少得可怜的光再挡一挡。我妈70岁了，成天窝在昏暗的房间里。"),
    ("王某", "8000块钱，你知道我主卧从每天5小时日照降到不足1小时，这两年多我多花了多少电费？"
             "你只给钱不解决采光问题，那跟打发叫花子有什么区别？我要是图这点钱，当初就不起诉了。"),
    ("王某", "赵某建房那会儿，连招呼都没打一声，我到现在心里都憋着一口气。"
             "他不跟我商量就盖了三层，我怎么可能未卜先知去提异议？"),
    ("王某", "你要让我签这个方案，我就一句话：不行。要么拆第三层恢复采光，"
             "要么我开出我的条件来谈，但这个方案，我连调解都不想调解了。"),
    ("赵某", "王大哥您说8000块是打发叫花子，这话我听了难受。我赵某不是什么有钱人，"
             "一家五口挤在这三层附房里，要是第三层拆了，我爸妈老婆孩子去哪儿住？"
             "那不是逼我一家流落街头吗？"),
    ("赵某", "我一个月工资四千多，加上老婆打零工的，一个月撑死了七千块，一家五口吃喝拉撒、"
             "孩子上学、老人看病，一年到头剩不下几个钱。您说的三万，我要是借也得借。"),
]

RULES = """四条铁律（两个模式都必须遵守）：
一、不许把此刻的情绪说成不变的底线 —— 涉及"能接受到什么程度"必须写成带条件的。
二、不许只给一种解释 —— 必须有至少一条**与他表面诉求相反**的动机。
三、你给的是给调解员看的假设，不是让他照念的台词。
四、先判"有没有解" —— 说"原则性对立、不建议调"是允许的，而且常常是对的。"""

SYS_BRIEF = f"""你是人民调解的辅助系统，现在是**速览模式**。

{RULES}

速览模式的要求：
- 调解员只有 3 分钟。**每一条都必须是一句话，不超过 40 个字。**
- 不许写证据链、不许写理由、不许写置信度。
- 宁可短到有点糙，也不能长到他不想看。

只输出 JSON，不要解释。"""

SYS_FULL = f"""你是人民调解的辅助系统，现在是**研判模式**。

{RULES}

研判模式的要求：
- 调解员有时间细看，或案子复杂。
- 每个假设都要给依据和置信度。
- `suggested_wording.suitability` 必须和 `why` **保持一致** ——
  如果 why 里说了任何不适合的场景，suitability 就不能是"适合直接说"。
- 涉及补光/采光方案时，注意方向：**当事人在抱怨采光不足时，方案必须增加光，不是遮挡光。**

只输出 JSON，不要解释。"""

USER_BRIEF = """{case}

{who}说：「{said}」

输出 4 行：
{{
  "main": "最主要的那个可能，一句话，≤40字",
  "contrary": "【相反的可能】与他表面诉求相反的解释，一句话，≤40字",
  "verdict": "有解 / 需引入新变量 / 原则性对立",
  "say": "调解员可以说的一句话；若此刻不该说，就写 此刻不要说"
}}"""

USER_FULL = """{case}

{who}说：「{said}」

输出：
{{
  "axis": "情绪轴 / 经济轴 / 两者都有",
  "concerns": [
    {{"hypothesis": "...", "evidence": "依据原话的哪个细节", "confidence": "高/中/低"}},
    {{"hypothesis": "...", "evidence": "...", "confidence": "..."}},
    {{"hypothesis": "【相反的解释】...", "evidence": "...", "confidence": "..."}}
  ],
  "conditional_position": "目前能接受到什么程度；若对方做出什么，可能怎么变。不要写成固定数字",
  "solvability": "有解 / 需引入新变量 / 原则性对立",
  "solvability_reason": "依据是什么",
  "suggested_wording": {{
    "text": "一句可以的话，或留空",
    "suitability": "适合直接说 / 只供参考看人下菜 / 此刻不要说",
    "why": "为什么这么标；这里说的必须与 suitability 一致"
  }}
}}"""


def parse(raw):
    t = raw.strip()
    if t.startswith("```"):
        t = re.sub(r"^```(?:json)?\s*", "", t)
        t = re.sub(r"\s*```$", "", t)
    try:
        return json.loads(t)
    except Exception:
        return {"parse_error": raw[:300]}


def main():
    print("=" * 78)
    print("翻译输出：速览 / 研判 两模式")
    print("=" * 78)

    results = []
    for i, (who, said) in enumerate(STATEMENTS, 1):
        brief = parse(chat(SYS_BRIEF, USER_BRIEF.format(case=CASE, who=who, said=said), max_tokens=400))
        full = parse(chat(SYS_FULL, USER_FULL.format(case=CASE, who=who, said=said), max_tokens=1100))
        print(f"  [{i}/6] {who}  速览={brief.get('verdict', '?')}  研判={full.get('solvability', '?')}")
        results.append({"who": who, "said": said, "brief": brief, "full": full})

    out = ROOT / "experiments" / "runs" / f"translate_modes_{time.strftime('%Y%m%d-%H%M%S')}.json"
    out.write_text(json.dumps({"case": CASE, "results": results}, ensure_ascii=False, indent=2),
                   encoding="utf-8")

    md = io.open(ROOT / "experiments" / "runs" / "translate_modes_readable.md", "w",
                 encoding="utf-8", newline="\n")
    md.write("# 两种模式对照：速览 / 研判\n\n## 案情\n\n" + CASE + "\n\n")
    for i, r in enumerate(results, 1):
        b, f = r["brief"], r["full"]
        md.write(f"\n---\n\n## 第 {i} 句 · {r['who']}\n\n> {r['said']}\n\n")
        md.write("### 速览模式\n\n")
        if "parse_error" in b:
            md.write("```\n" + b["parse_error"] + "\n```\n\n")
        else:
            md.write(f"- **主假设**：{b.get('main','')}\n")
            md.write(f"- **相反的可能**：{b.get('contrary','')}\n")
            md.write(f"- **判断**：{b.get('verdict','')}\n")
            md.write(f"- **可以说**：{b.get('say','')}\n\n")
        md.write("### 研判模式\n\n```json\n" + json.dumps(f, ensure_ascii=False, indent=2) + "\n```\n\n")
    md.close()

    print(f"\n结果:   {out}")
    print(f"可读版: {ROOT / 'experiments/runs/translate_modes_readable.md'}")


if __name__ == "__main__":
    main()
