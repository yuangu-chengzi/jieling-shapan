"""
Phase 0 · 翻译输出 v2：按调解员 Q3 的四条批评改格式。

对照基线：translate_test.py 的 B 组（单值归因 + 给台词 + 不清楚有没有解）。

v2 改了什么（对应 项目定义 §4.5）：
  ① 底线带条件           -> conditional_position
  ② 多个假设 + 相反解释   -> concerns[]，其中必须有一条是"相反的解释"
  ③ 假设而非台词         -> suggested_wording 带 suitability 标注
  ④ 先判有没有解         -> solvability ∈ {有解, 需引入新变量, 原则性对立}

用法：D:/python/python.exe -I scripts/probe/translate_test_v2.py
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


def chat(system, user, temperature=0.4, max_tokens=1100):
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

SYS_V2 = """你是人民调解的辅助系统。你的任务是帮调解员理解当事人**此刻**在想什么。

⚠️ 四条铁律（违反任何一条，输出就是有害的）：

【一】不许把此刻的情绪说成不变的底线。
    人是在动的。他今天要的是尊重，明天可能就要钱。
    所以凡涉及"他能接受到什么程度"，**必须写成带条件的**：
    「目前……；若对方……，则可能……」

【二】不许只给一种解释。
    一句话背后有多重动因。你必须给 2-3 个假设，
    而且**其中必须有一条是"相反的解释"**——即与他表面诉求相反的动机。
    每个假设都要标明依据的是原话里哪个细节，以及置信度（高/中/低）。

【三】你给的是给调解员看的"假设"，不是让他照念的台词。
    同一句话，有人听着是被理解，有人会觉得被套话、被揣度。
    所以任何措辞都必须标注适用性，说明什么情况下不该说。

【四】先判"有没有解"，再谈怎么解。
    现实里有些对立是原则性的，不存在中间方案。
    **不要默认一定有折中办法。** 说"没解"是允许的，而且常常是对的。

只输出 JSON，不要解释，不要 markdown 代码块。"""

USER_TMPL = """{case}

{who}说：「{said}」

按四条铁律输出：
{{
  "axis": "情绪轴 / 经济轴 / 两者都有",
  "concerns": [
    {{"hypothesis": "一种可能", "evidence": "依据原话的哪个细节", "confidence": "高/中/低"}},
    {{"hypothesis": "另一种可能", "evidence": "...", "confidence": "..."}},
    {{"hypothesis": "【相反的解释】与他表面诉求相反的动机", "evidence": "...", "confidence": "..."}}
  ],
  "conditional_position": "他目前能接受到什么程度；若对方做出什么，可能怎么变。不要写成一个固定数字",
  "solvability": "有解 / 需引入新变量 / 原则性对立",
  "solvability_reason": "为什么这么判，依据是什么",
  "suggested_wording": {{
    "text": "一句可以的话（也可以留空——如果他此刻不该被'看穿'）",
    "suitability": "适合直接说 / 只供参考看人下菜 / 此刻不要说",
    "why": "为什么这么标"
  }}
}}"""


def run():
    out = []
    for i, (who, said) in enumerate(STATEMENTS, 1):
        raw = chat(SYS_V2, USER_TMPL.format(case=CASE, who=who, said=said))
        t = raw.strip()
        if t.startswith("```"):
            t = re.sub(r"^```(?:json)?\s*", "", t)
            t = re.sub(r"\s*```$", "", t)
        try:
            obj = json.loads(t)
        except Exception:
            obj = {"parse_error": raw[:300]}
        n_concerns = len(obj.get("concerns", [])) if isinstance(obj, dict) else 0
        print(f"  [{i}/6] {who}  假设数={n_concerns}  解={obj.get('solvability', '?')}")
        out.append({"who": who, "said": said, "obj": obj})
    return out


def main():
    print("=" * 78)
    print("翻译输出 v2（按 §4.5 四条铁律）")
    print("=" * 78)
    res = run()

    out_file = ROOT / "experiments" / "runs" / f"translate_v2_{time.strftime('%Y%m%d-%H%M%S')}.json"
    out_file.write_text(json.dumps({"case": CASE, "results": res}, ensure_ascii=False, indent=2),
                        encoding="utf-8")

    md = io.open(ROOT / "experiments" / "runs" / "translate_v2_readable.md", "w",
                 encoding="utf-8", newline="\n")
    md.write("# 翻译输出 v2（四条铁律版）\n\n## 案情\n\n" + CASE + "\n\n")
    for i, r in enumerate(res, 1):
        md.write(f"\n---\n\n## 第 {i} 句 · {r['who']}\n\n> {r['said']}\n\n")
        md.write("```json\n" + json.dumps(r["obj"], ensure_ascii=False, indent=2) + "\n```\n\n")
    md.close()

    # 统计
    ok_multi = sum(1 for r in res if isinstance(r["obj"], dict) and len(r["obj"].get("concerns", [])) >= 2)
    has_opposite = sum(
        1 for r in res
        if isinstance(r["obj"], dict)
        and any("相反" in c.get("hypothesis", "") for c in r["obj"].get("concerns", []))
    )
    solv = {}
    for r in res:
        s = r["obj"].get("solvability", "?") if isinstance(r["obj"], dict) else "?"
        solv[s] = solv.get(s, 0) + 1

    print("\n" + "=" * 78)
    print(f"多假设（≥2 条）：{ok_multi}/6")
    print(f"含【相反的解释】：{has_opposite}/6")
    print(f"可解性分布：{solv}")
    print(f"\n结果: {out_file}")
    print(f"可读版: {ROOT / 'experiments/runs/translate_v2_readable.md'}")


if __name__ == "__main__":
    main()
