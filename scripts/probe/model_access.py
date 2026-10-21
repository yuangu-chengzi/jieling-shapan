"""
Phase 0 · 测 MaaS 上 11 个模型哪些**真的能调**。

背景：/models 会返回 11 个模型，但 glm-5.3 和 qwen3-30b-a3b 调用返回
      403 ModelArts.81004（do not have access to it）。
      —— 列出来的 ≠ 你能用的。这直接决定模型路由怎么配。

用法：D:/python/python.exe scripts/probe/model_access.py
"""

import json
import pathlib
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

# 先拉一遍 /models，再逐个试探
req = urllib.request.Request(BASE + "/models", headers={"Authorization": "Bearer " + KEY})
with urllib.request.urlopen(req, timeout=30) as r:
    listed = sorted(m["id"] for m in json.load(r)["data"])

print(f"/models 列出 {len(listed)} 个\n")
print(f"{'model':<26} {'HTTP':>5}  {'latency':>8}  verdict")
print("-" * 78)

results = []
for i, model in enumerate(listed):
    body = {
        "model": model,
        "messages": [{"role": "user", "content": "只回复两个字：收到"}],
        "temperature": 0,
        "max_tokens": 16,
    }
    req = urllib.request.Request(
        BASE + "/chat/completions",
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + KEY},
        method="POST",
    )
    t0 = time.time()
    status, note = None, ""
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            payload = json.load(r)
        status = 200
        note = repr((payload["choices"][0]["message"].get("content") or "")[:20])
    except urllib.error.HTTPError as e:
        status = e.code
        raw = e.read()[:240].decode("utf-8", "replace")
        try:
            note = json.loads(raw)["error"]["code"]
        except Exception:
            note = raw[:60]
    except Exception as e:
        status = 0
        note = f"{type(e).__name__}"

    lat = time.time() - t0
    verdict = "USABLE" if status == 200 else ("NO_ACCESS" if status == 403 else f"ERR {note}")
    print(f"{model:<26} {status:>5}  {lat:>7.1f}s  {verdict}  {note if status != 200 else ''}")
    results.append({"model": model, "status": status, "latency": round(lat, 2), "note": note})

    if i < len(listed) - 1:
        time.sleep(MIN_INTERVAL)

usable = [r["model"] for r in results if r["status"] == 200]
print("\n" + "=" * 78)
print(f"可用模型 {len(usable)}/{len(results)}: {', '.join(usable) if usable else '（无）'}")

out = ROOT / "experiments" / "runs" / f"model_access_{time.strftime('%Y%m%d-%H%M%S')}.json"
out.write_text(json.dumps({"usable": usable, "results": results}, ensure_ascii=False, indent=2),
               encoding="utf-8")
print(f"结果写入: {out}")
