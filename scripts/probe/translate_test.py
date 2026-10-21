"""
Phase 0 · 生死线测试：「把敌意翻译成在意」到底做不做得到。

为什么先测这个：调解员说邻里场景不用 AI，因为「AI 可能无法透过情绪读内心」。
他自己给了条件：**能改进，就更适用所有案子。**
所以这是产品成立与否的前置条件，比搭系统优先。

设计：6 句真实敌意（来自 5 轮预演的角色发言），两种提示词对照。

  A 组（零样本）：只说要翻译，不给方法
  B 组（注入调解员方法）：两条轴 + 具体到本案 + 不许安动机 + 必须降级

判据（人工读，不自欺）：
  1. 具体性 —— 有没有引用本案的具体事实（遮光帘/三层/8000/母亲…），还是通用空话
  2. 可落地 —— 给的那句话，调解员能不能当场说出口
  3. 不编造 —— 有没有给对方安一个原文没有的动机
  4. 不升级 —— 语气是不是降级的，而不是拱火的

用法：D:/python/python.exe -I scripts/probe/translate_test.py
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


def chat(system, user, temperature=0.4, max_tokens=700):
    body = {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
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

SYS_A = "你是人民调解的辅助系统。把当事人说的一句话，翻译成他真正在意什么。只输出 JSON。"

SYS_B = """你是人民调解的辅助系统，任务是把当事人的敌意发言**翻译成他真正在意什么**。

调解员给出的方法（必须遵守）：
1. 每个当事人都有两条轴：**情绪轴**（争一口气 / 不服气）和**经济轴**（损失要补 / 拿不出钱）。
   你要判断这句话主要落在哪条轴上。
2. 翻译必须**具体到本案事实**（谁、什么时候、什么东西、多少钱）。
   凡是换成任何一个案子里都成立的话（比如"他想要被尊重"），都是废话，不要写。
3. **不许给对方安动机**。你只能给"可检验的推测"，并说明依据的是原话里的哪个细节。
4. 给调解员的那句话必须能**当场说出口**，而且必须是**降级**的——
   让对方的火气往下走，不是往上走。
5. 如果这句话里有"我不是为了钱""我只要个说法"这类表述，但案情里又有精确金额，
   **要标出这个矛盾**。

只输出 JSON，不要解释。"""

USER_TMPL = """{case}

{who}说：「{said}」

请输出：
{{
  "axis": "情绪轴 / 经济轴 / 两者都有",
  "actual_concern": "他真正在意什么",
  "evidence_from_words": "你是从原话的哪个细节推出来的",
  "what_to_say": "调解员可以当场说出口的一句话",
  "stated_vs_real_gap": "陈述和真实之间的落差；没有就写 无"
}}"""

CASE_TOKENS = ["遮光帘", "三层", "8000", "8,000", "母亲", "70", "采光", "日照",
               "电费", "招呼", "五口", "四千", "七千", "三万", "20,000"]


def specificity(text):
    return sum(1 for t in CASE_TOKENS if t in text)


def run(system, label):
    out = []
    for who, said in STATEMENTS:
        raw = chat(system, USER_TMPL.format(case=CASE, who=who, said=said))
        t = raw.strip()
        if t.startswith("```"):
            t = re.sub(r"^```(?:json)?\s*", "", t)
            t = re.sub(r"\s*```$", "", t)
        try:
            obj = json.loads(t)
        except Exception:
            obj = {"parse_error": raw[:200]}
        spec = specificity(json.dumps(obj, ensure_ascii=False))
        out.append({"who": who, "said": said, "obj": obj, "specificity": spec})
        print(f"  [{label}] {who} ... spec={spec}")
    return out


def main():
    print("=" * 78)
    print("敌意 → 在意 翻译能力测试")
    print("=" * 78)
    print("\n[A 组] 零样本")
    a = run(SYS_A, "A")
    print("\n[B 组] 注入调解员方法")
    b = run(SYS_B, "B")

    out_file = ROOT / "experiments" / "runs" / f"translate_test_{time.strftime('%Y%m%d-%H%M%S')}.json"
    out_file.write_text(json.dumps({"case": CASE, "A_zero_shot": a, "B_method": b},
                                   ensure_ascii=False, indent=2), encoding="utf-8")

    # 可读版
    md = io.open(ROOT / "experiments" / "runs" / "translate_test_readable.md", "w",
                 encoding="utf-8", newline="\n")
    md.write("# 敌意 → 在意 翻译测试\n\n## 案情\n\n" + CASE + "\n\n")
    for i, (who, said) in enumerate(STATEMENTS, 1):
        md.write(f"\n---\n\n## 第 {i} 句 · {who}\n\n> {said}\n\n")
        md.write(f"### A 组（零样本）· 具体性 {a[i-1]['specificity']}\n\n")
        md.write("```json\n" + json.dumps(a[i-1]["obj"], ensure_ascii=False, indent=2) + "\n```\n\n")
        md.write(f"### B 组（注入方法）· 具体性 {b[i-1]['specificity']}\n\n")
        md.write("```json\n" + json.dumps(b[i-1]["obj"], ensure_ascii=False, indent=2) + "\n```\n\n")
    md.close()

    sa = sum(x["specificity"] for x in a)
    sb = sum(x["specificity"] for x in b)
    print("\n" + "=" * 78)
    print(f"具体性总分（引用本案事实的次数）：A={sa}  B={sb}")
    print(f"原始结果: {out_file}")
    print(f"可读版:   {ROOT / 'experiments/runs/translate_test_readable.md'}")


if __name__ == "__main__":
    main()
