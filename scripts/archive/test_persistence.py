# -*- coding: utf-8 -*-
"""端到端测持久化：建案子 → 建方案 → 跑预演 → 查历史。开发用。"""
import json
import sys
import time
import urllib.request

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8100"


def call(path, method="GET", body=None):
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        raw = r.read()
        return json.loads(raw) if raw else None


ok = 0


def check(label, cond, extra=""):
    global ok
    ok += 1 if cond else 0
    print(f"  {'✓' if cond else '✗'} {label}" + (f"  {extra}" if extra else ""))


# 1. 建案子
cid = call("/api/cases", "POST", {
    "title": "测试：楼上漏水",
    "summary": "楼上水管爆了，泡了楼下的天花板。",
    "parties": [
        {"role": "甲方", "name": "楼下", "position": "要赔", "bottom_line": "低于8000不谈", "notes": ""},
        {"role": "乙方", "name": "楼上", "position": "愿意赔但没那么多", "bottom_line": "最多一万", "notes": ""},
    ],
})["case_id"]
print(f"新建案子 {cid}")

# 2. 建方案版本
p1 = call(f"/api/cases/{cid}/plans", "POST", {
    "clauses": [{"clause_id": "1", "text": "楼上赔楼下 9000 元。"}],
    "note": "初稿",
})
p2 = call(f"/api/cases/{cid}/plans", "POST", {
    "clauses": [{"clause_id": "1", "text": "楼上赔楼下 10000 元，分两次付。"}],
    "note": "加钱 + 分期",
})
check("方案版本自增", (p1["version"], p2["version"]) == (1, 2), f"{p1['version']},{p2['version']}")

# 3. 跑预演（用 v2）
job = call("/api/simulate", "POST", {"case_id": cid, "plan_id": p2["plan_id"],
                                     "plan": p2["clauses"]})
print(f"提交预演 {job['job_id']}，run {job['run_id']}")
t0 = time.time()
while True:
    j = call(f"/api/jobs/{job['job_id']}")
    if j["status"] != "running":
        break
    time.sleep(2)
print(f"用时 {round(time.time() - t0)}s，状态 {j['status']}")
check("预演成功", j["status"] == "done", str(j.get("error") or ""))

# 4. 记录落库
r = call(f"/api/runs/{job['run_id']}")
check("预演记录可取回", r is not None and r["status"] == "done")
check("记录里存了条款快照", r and r["clauses"][0]["text"] == p2["clauses"][0]["text"])
check("记录里有结论", r and r["result"]["judge"]["overall"] in ("能成", "改一改能成", "谈不成"))

# 5. 案子详情里能看到历史和版本
detail = call(f"/api/cases/{cid}")
check("案子详情含 2 个方案版本", len(detail["plans"]) == 2)
check("案子详情含 1 条预演记录", len(detail["runs"]) == 1)
check("记录关联到 v2", detail["runs"][0]["plan_id"] == p2["plan_id"])

# 6. 改案子
call(f"/api/cases/{cid}", "PATCH", {"title": "测试：楼上漏水（改名）"})
check("改名生效", call(f"/api/cases/{cid}")["title"].endswith("（改名）"))

# 7. 删案子级联
call(f"/api/cases/{cid}", "DELETE")
try:
    call(f"/api/cases/{cid}")
    gone = False
except Exception:
    gone = True
check("删除后取不到", gone)
try:
    call(f"/api/runs/{job['run_id']}")
    runs_gone = False
except Exception:
    runs_gone = True
check("预演记录一起删了", runs_gone)

print(f"\n{ok}/11 通过")
sys.exit(0 if ok == 11 else 1)
