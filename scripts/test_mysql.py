# -*- coding: utf-8 -*-
"""
MySQL 专项验证。

和 H2 最本质的区别是「重启之后数据还在」—— 这个必须单独验，
一次会话里跑多少次 CRUD 都证明不了。

用法（三次调用，中间重启 Java）：
    D:/python/python.exe scripts/test_mysql.py seed     # 建一个带标记的案子，记下 id
    （重启 Java）
    D:/python/python.exe scripts/test_mysql.py check <case_id>   # 确认还在、中文没坏
    D:/python/python.exe scripts/test_mysql.py clean <case_id>   # 清理
"""

import json
import sys
import urllib.error
import urllib.request

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
BASE = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1].startswith("http") else "http://127.0.0.1:8101"
ARGS = [a for a in sys.argv[1:] if not a.startswith("http")]

# 故意混入中文、数字、标点 —— 顺带验字符集
MARK = "重启验证·中文标点（）【】123"
PARTIES = [
    {"role": "甲方", "name": "张三·甲", "position": "要求赔偿「一分不能少」",
     "bottom_line": "低于 8000 不谈", "life_situation": ["倒班/夜班", "独居"],
     "notes": "性格急躁，曾与邻居有旧怨"},
    {"role": "乙方", "name": "李四·乙", "position": "愿意赔但没那么多",
     "bottom_line": "最多一万", "life_situation": [], "notes": ""},
]


def call(path, method="GET", body=None):
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(BASE + path, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        raw = r.read()
        return json.loads(raw) if raw else None


def seed():
    cid = call("/api/cases", "POST",
               {"title": MARK, "summary": "中文摘要：楼上漏水，泡了楼下的天花板。",
                "parties": PARTIES})["case_id"]
    call(f"/api/cases/{cid}/plans", "POST",
         {"clauses": [{"clause_id": "1", "text": "楼上赔楼下 9000 元，分两次付。"}],
          "note": "初稿·中文备注"})
    print(cid)


def check(cid):
    ok = 0
    d = call(f"/api/cases/{cid}")
    print(f"案子标题：{d['title']}")
    ok += 1 if d["title"] == MARK else 0
    print(f"摘要：{d['summary']}")
    ok += 1 if "楼上漏水" in d["summary"] else 0

    p = d["parties"][0]
    print(f"当事人：{p['name']} / {p['position']} / 底线 {p['bottom_line']}")
    ok += 1 if p["name"] == "张三·甲" else 0
    ok += 1 if p["bottom_line"] == "低于 8000 不谈" else 0
    ok += 1 if p["life_situation"] == ["倒班/夜班", "独居"] else 0

    ok += 1 if len(d["plans"]) == 1 else 0
    if d["plans"]:
        ok += 1 if d["plans"][0]["note"] == "初稿·中文备注" else 0
        ok += 1 if "分两次付" in d["plans"][0]["clauses"][0]["text"] else 0

    print(f"\n重启后数据完整性：{ok}/8")
    return 0 if ok == 8 else 1


def clean(cid):
    call(f"/api/cases/{cid}", "DELETE")
    print("已清理")


if __name__ == "__main__":
    cmd = ARGS[0] if ARGS else "seed"
    if cmd == "seed":
        seed()
    elif cmd == "check" and len(ARGS) > 1:
        sys.exit(check(ARGS[1]))
    elif cmd == "clean" and len(ARGS) > 1:
        clean(ARGS[1])
    else:
        print(__doc__)
        sys.exit(2)
