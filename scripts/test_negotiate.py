# -*- coding: utf-8 -*-
"""端到端测多轮对抗预演：建 → 一轮一轮跑 → 中途改人设 → 出推荐方案。"""
import json
import sys
import urllib.error
import urllib.request

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
BASE = "http://127.0.0.1:8101"


def call(path, method="GET", body=None):
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=180) as r:
        raw = r.read()
        return json.loads(raw) if raw else None


ok = 0


def check(label, cond, extra=""):
    global ok
    ok += 1 if cond else 0
    print(f"  {'✓' if cond else '✗'} {label}" + (f"  {extra}" if extra else ""))


# 1. 建预演
case = call("/api/cases/P3_piano_noise")
neg = call("/api/negotiations", "POST",
           {"case_id": "P3_piano_noise", "plan": case["plans"][0]["clauses"],
            "max_rounds": 4})
nid = neg["neg_id"]
print(f"预演 {nid}，{neg['max_rounds']} 轮")
check("初始 0 轮", neg["round_no"] == 0)
check("人设从案子带过来", len(neg["personas"]) == 2)

# 2. 一轮一轮跑
for i in range(4):
    st = call(f"/api/negotiations/{nid}/step", "POST")
    r = st["round_no"]
    last = st["turns"][-1] if st["turns"] else {}
    print(f"\n第{r}轮 · {last.get('speaker')}：{last.get('speech','')[:60]}…")
    print(f"        让步={last.get('conceded','')[:30]}  可接受={last.get('acceptable_if','')[:30]}")
check("跑满 4 轮", st["round_no"] == 4)

# 3. 中途改人设（这时候已经跑完了，再改一次验证接口）
roles = list(st["personas"].keys())
p = call(f"/api/negotiations/{nid}/personas", "PATCH",
         {"role": roles[1], "bottom_line": "其实可以接受书面致歉，但绝不当面说对不起"})
check("改人设生效", "书面致歉" in p["personas"][roles[1]]["bottom_line"])

# 4. 出推荐方案
fin = call(f"/api/negotiations/{nid}/finish", "POST")
rec = fin.get("recommendation") or {}
check("有推荐方案", bool(rec.get("plan")))
check("有接受区间", bool(rec.get("zopa")))
check("有下一步", bool(rec.get("next_move")))
check("状态变 done", fin["status"] == "done")

print("\n=== 推荐方案 ===")
for c in rec.get("plan", []):
    print(f"{c.get('clause_id')}. {c.get('text')}")
print(f"\n为什么：{rec.get('why','')[:120]}")
print("\n接受区间：")
for z in rec.get("zopa", []):
    print(f"  {z['issue']:<10} 甲≥{z['a_needs'][:20]:<22} 乙≤{z['b_offers'][:20]:<22} {z['overlap']}")

# 5. 列表
lst = call("/api/cases/P3_piano_noise/negotiations")
check("案子下能列出来", len(lst.get("negotiations", [])) >= 1)

print(f"\n{ok}/9 通过")
sys.exit(0 if ok == 9 else 1)
