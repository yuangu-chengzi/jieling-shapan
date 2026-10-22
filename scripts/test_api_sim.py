# -*- coding: utf-8 -*-
"""端到端测预演接口：提交 → 轮询 → 打印结果。开发用。"""
import json
import sys
import time
import urllib.request

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
BASE = "http://127.0.0.1:8100"


def post(path, body):
    req = urllib.request.Request(
        BASE + path, data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def get(path):
    with urllib.request.urlopen(BASE + path, timeout=30) as r:
        return json.load(r)


case_id = sys.argv[1] if len(sys.argv) > 1 else "P3_piano_noise"
case = get(f"/api/cases/{case_id}")
print(f"案子：{case['title']}，{len(case['plan'])} 条")

t0 = time.time()
job = post("/api/simulate", {"case_id": case_id, "plan": case["plan"]})
jid = job["job_id"]
print(f"提交成功 {jid}")

last = None
while True:
    j = get(f"/api/jobs/{jid}")
    if j["step_label"] != last:
        print(f"  [{round(time.time() - t0):3d}s] {j['status']} · {j['step_label']} "
              f"· {round((j['progress'] or 0) * 100)}%")
        last = j["step_label"]
    if j["status"] != "running":
        break
    time.sleep(2)

print(f"\n用时 {round(time.time() - t0)}s")

if j["status"] == "failed":
    print("❌ 失败：", j["error"])
    sys.exit(1)

r = j["result"]
print(f"\n结论：{r['judge']['overall']}")
print(f"下一步：{r['judge']['next_move']}")
print("\n打回点：")
for p in r["judge"]["rejection_points"]:
    print(f"  [{p['severity']}] 第{p['clause_id']}条（{p['raised_by']}）：{p['point']}")
    print(f"       改法：{p['fix']}")
if r.get("warnings"):
    print("\n检查：")
    for w in r["warnings"]:
        print("  -", w)
print(f"\n甲方 {r['party_a']['name']}：{r['party_a']['overall']}")
print(f"乙方 {r['party_b']['name']}：{r['party_b']['overall']}")
