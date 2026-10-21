"""
Phase 0 · 第 5 项：测 MaaS 三个模型的结构化输出稳定性。

要回答的问题（不是"能不能返回 JSON 一次"，而是）：
  1. 在 temperature=0.8（预演要 N 次采样，必须高温）下，连续多次调用还能不能稳定解析？
  2. 不带 response_format 和带 response_format 差多少？
  3. 字段/类型/枚举值守不守规矩（光能 json.loads 不算过关）？
  4. 延迟多少 —— 决定 20 run × 6 轮跑不跑得完。

用法：D:/python/python.exe scripts/probe/json_stability.py
结果写入 experiments/runs/json_stability_<时间>.json
"""

import json
import pathlib
import sys
import threading
import time
import urllib.request
import urllib.error
from concurrent.futures import ThreadPoolExecutor

ROOT = pathlib.Path(r"D:\agent-project\jieling-shapan")

MODELS = ["deepseek-v4-flash", "glm-5.3", "qwen3-30b-a3b"]
RUNS_PER_CASE = 3          # 每个案子采几次
TEMPERATURE = 0.8          # 模拟预演时用的温度，不要用 0 骗自己
MAX_WORKERS = 1            # ⚠️ MaaS 限流 1 RPS，并发全部 429
MIN_INTERVAL = 1.15        # 每次调用之间的最小间隔（秒），留一点余量
MAX_RETRIES = 3            # 429 时重试次数
TIMEOUT = 90


# ── 三个真实的相邻关系纠纷（用于驱动抽取任务） ────────────────────────
CASES = [
    {
        "id": "case1",
        "party": "被告",
        "text": (
            "原告张某与被告李某系同村邻居。张某家唯一出入通道需经过李某家院前空地。"
            "2024年3月，李某在该空地加装铁门并堆放农具，张某无法通行。"
            "张某起诉要求李某拆除铁门、清除杂物、保障通行，并表示愿意每月支付200元通行补偿。"
            "李某答辩称：该空地系自家宅基地范围，张某多年来从未支付过任何费用；"
            "且张某曾多次在村中辱骂李某家人，李某不同意无偿让路，除非张某当面道歉并一次性补偿5万元。"
        ),
    },
    {
        "id": "case2",
        "party": "被告",
        "text": (
            "原告王某与被告赵某系相邻住户。2022年，赵某在自家院内建三层附房，"
            "王某主张该附房遮挡其主卧采光，日照时间由每日5小时降至不足1小时。"
            "王某要求赵某拆除附房第三层，恢复采光。"
            "赵某答辩称：附房已建成两年，王某当时未提异议；且该附房是赵某一家五口唯一居住用房，"
            "拆除第三层将导致无处居住。赵某愿意将附房外墙刷白以改善采光，但不同意拆除。"
        ),
    },
    {
        "id": "case3",
        "party": "被告",
        "text": (
            "原告陈某与被告刘某系楼上楼下邻居。刘某的空调外机安装在正对陈某卧室窗户的墙面上，"
            "运行噪音明显，且冷凝水直接滴落到陈某院内晾晒区。"
            "陈某要求刘某移机至其他墙面并赔偿衣物污损损失2000元。"
            "刘某答辩称：空调系2024年新购，噪音符合国家标准；外机位置是开发商预留的，"
            "移机费用高且会影响自家使用。刘某同意加装接水管解决滴水问题，但拒绝移机和赔偿。"
        ),
    },
]

SYSTEM_PROMPT = (
    "你是人民调解辅助系统中的「立场抽取」模块。"
    "给你一段邻里纠纷的案情与当事人答辩，你要把该当事人的谈判立场结构化。"
    "只输出 JSON，不要任何解释文字、不要 markdown 代码块。"
)

USER_TEMPLATE = """案情：
{text}

请抽取「{party}」一方的谈判立场，输出如下 JSON：
{{
  "party": "被告",
  "issues": [
    {{
      "issue_code": "从 [removal, compensation, apology, restoration, deadline, other] 中选",
      "position": "该争点上这个人的具体要求，一句话",
      "reservation_value": 数字或 null（他最多愿意让到什么数，没有明确数字就 null）,
      "priority": 1 到 5 的整数，5 表示最不能让
    }}
  ],
  "willingness_to_settle": 0 到 1 之间的小数,
  "emotional_state": "从 [calm, tense, hostile] 中选"
}}"""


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


_pace_lock = threading.Lock()
_last_call = [0.0]


def _wait_turn():
    """全局节流：保证任意两次请求之间的间隔 >= MIN_INTERVAL。"""
    with _pace_lock:
        now = time.time()
        gap = now - _last_call[0]
        if gap < MIN_INTERVAL:
            time.sleep(MIN_INTERVAL - gap)
        _last_call[0] = time.time()


def chat(model, messages, use_json_mode, temperature=TEMPERATURE):
    body = {
        "model": model,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": 900,
    }
    if use_json_mode:
        body["response_format"] = {"type": "json_object"}

    req = urllib.request.Request(
        BASE + "/chat/completions",
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + KEY,
        },
        method="POST",
    )

    retries = 0
    t_wall = time.time()
    while True:
        _wait_turn()
        t0 = time.time()                      # 只计 API 往返，不含排队
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                payload = json.load(r)
            return {"ok": True, "payload": payload,
                    "latency": time.time() - t0,
                    "wall": time.time() - t_wall, "retries": retries}
        except urllib.error.HTTPError as e:
            detail = e.read()[:300].decode("utf-8", "replace")
            if e.code == 429 and retries < MAX_RETRIES:
                retries += 1
                time.sleep(1.5 * retries)
                continue
            return {"ok": False, "error": f"HTTP {e.code}: {detail}",
                    "latency": time.time() - t0,
                    "wall": time.time() - t_wall, "retries": retries}
        except Exception as e:
            return {"ok": False, "error": f"{type(e).__name__}: {e}",
                    "latency": time.time() - t0,
                    "wall": time.time() - t_wall, "retries": retries}


ISSUE_CODES = {"removal", "compensation", "apology", "restoration", "deadline", "other"}
EMOTIONS = {"calm", "tense", "hostile"}


def validate(obj):
    """光能 json.loads 不算过关，要按 schema 逐条查。返回 (是否通过, 问题列表)"""
    problems = []

    if not isinstance(obj, dict):
        return False, ["顶层不是对象"]

    if obj.get("party") != "被告":
        problems.append(f"party={obj.get('party')!r}")

    issues = obj.get("issues")
    if not isinstance(issues, list) or not issues:
        problems.append("issues 不是非空数组")
    else:
        for i, it in enumerate(issues):
            if not isinstance(it, dict):
                problems.append(f"issues[{i}] 不是对象")
                continue
            if it.get("issue_code") not in ISSUE_CODES:
                problems.append(f"issues[{i}].issue_code={it.get('issue_code')!r}")
            if not isinstance(it.get("position"), str) or not it.get("position"):
                problems.append(f"issues[{i}].position 缺失")
            rv = it.get("reservation_value")
            if rv is not None and not isinstance(rv, (int, float)):
                problems.append(f"issues[{i}].reservation_value 类型={type(rv).__name__}")
            pr = it.get("priority")
            if not isinstance(pr, int) or isinstance(pr, bool) or not (1 <= pr <= 5):
                problems.append(f"issues[{i}].priority={pr!r}")

    w = obj.get("willingness_to_settle")
    if not isinstance(w, (int, float)) or isinstance(w, bool) or not (0 <= w <= 1):
        problems.append(f"willingness_to_settle={w!r}")

    if obj.get("emotional_state") not in EMOTIONS:
        problems.append(f"emotional_state={obj.get('emotional_state')!r}")

    return (len(problems) == 0), problems


def extract_json(text):
    """模型有时会包 ```json ... ```，剥掉再解析。这不算失败，但要记录。"""
    t = text.strip()
    stripped = False
    if t.startswith("```"):
        stripped = True
        t = t.split("\n", 1)[1] if "\n" in t else t
        if t.rstrip().endswith("```"):
            t = t.rstrip()[:-3]
        if t.lstrip().startswith("json"):
            t = t.lstrip()[4:]
    return json.loads(t.strip()), stripped


def one_call(model, case, use_json_mode):
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": USER_TEMPLATE.format(**case)},
    ]
    res = chat(model, messages, use_json_mode)
    out = {
        "model": model,
        "case": case["id"],
        "json_mode": use_json_mode,
        "latency": round(res["latency"], 2),
        "wall": round(res.get("wall", res["latency"]), 2),
        "retries": res.get("retries", 0),
        "http_ok": res["ok"],
        "parse_ok": False,
        "schema_ok": False,
        "needed_fence_strip": False,
        "finish_reason": None,
        "prompt_tokens": None,
        "completion_tokens": None,
        "problems": [],
        "raw_head": "",
    }
    if not res["ok"]:
        out["problems"].append(res["error"])
        return out

    p = res["payload"]
    ch = p["choices"][0]
    out["finish_reason"] = ch.get("finish_reason")
    usage = p.get("usage") or {}
    out["prompt_tokens"] = usage.get("prompt_tokens")
    out["completion_tokens"] = usage.get("completion_tokens")
    content = ch["message"].get("content") or ""
    out["raw_head"] = content[:200]

    try:
        obj, stripped = extract_json(content)
        out["parse_ok"] = True
        out["needed_fence_strip"] = stripped
    except Exception as e:
        out["problems"].append(f"JSON 解析失败: {e}")
        return out

    ok, probs = validate(obj)
    out["schema_ok"] = ok
    out["problems"].extend(probs)
    return out


def main():
    print("=" * 70)
    print("MaaS structured-output stability probe")
    print(f"models={len(MODELS)}  cases={len(CASES)}  runs/case={RUNS_PER_CASE}  temp={TEMPERATURE}")
    print("=" * 70)

    tasks = []
    for model in MODELS:
        for case in CASES:
            for _ in range(RUNS_PER_CASE):
                tasks.append((model, case, True))       # json_mode on
                tasks.append((model, case, False))      # json_mode off（对照）

    print(f"total calls = {len(tasks)}  (json_mode on/off 各一半)\n")

    results = []
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
        futures = [ex.submit(one_call, *t) for t in tasks]
        for i, f in enumerate(futures, 1):
            r = f.result()
            results.append(r)
            if i % 10 == 0:
                print(f"  ... {i}/{len(tasks)}")

    # ── 汇总 ──
    print("\n" + "=" * 70)
    hdr = (f"{'model':<20} {'json_mode':<10} {'http':>6} {'parse':>7} {'schema':>8} "
           f"{'p50 lat':>9} {'p50 wall':>10} {'retry':>6}")
    print(hdr)
    print("-" * 82)
    summary_rows = []
    for model in MODELS:
        for jm in (True, False):
            sub = [r for r in results if r["model"] == model and r["json_mode"] == jm]
            n = len(sub)
            http_ok = sum(r["http_ok"] for r in sub)
            parse_ok = sum(r["parse_ok"] for r in sub)
            schema_ok = sum(r["schema_ok"] for r in sub)
            lats = sorted(r["latency"] for r in sub)
            p50 = lats[len(lats) // 2] if lats else 0
            walls = sorted(r["wall"] for r in sub)
            p50w = walls[len(walls) // 2] if walls else 0
            rt = sum(r["retries"] for r in sub)
            print(f"{model:<20} {str(jm):<10} {http_ok:>3}/{n:<2} {parse_ok:>4}/{n:<2} "
                  f"{schema_ok:>5}/{n:<2} {p50:>8.1f}s {p50w:>9.1f}s {rt:>6}")
            summary_rows.append({
                "model": model, "json_mode": jm, "n": n,
                "http_ok": http_ok, "parse_ok": parse_ok, "schema_ok": schema_ok,
                "p50_latency": round(p50, 2), "p50_wall": round(p50w, 2),
                "fence_strip_count": sum(r["needed_fence_strip"] for r in sub),
                "retries_total": rt,
            })

    # 失败样本
    fails = [r for r in results if not r["schema_ok"]]
    if fails:
        print(f"\n--- 未通过 schema 校验的样本（共 {len(fails)} 条，列前 8）---")
        for r in fails[:8]:
            print(f"[{r['model']} json_mode={r['json_mode']} {r['case']}] finish={r['finish_reason']}")
            for p in r["problems"][:4]:
                print(f"    - {p}")

    # 成本
    tot_pt = sum(r["prompt_tokens"] or 0 for r in results)
    tot_ct = sum(r["completion_tokens"] or 0 for r in results)
    print(f"\ntokens: prompt={tot_pt}  completion={tot_ct}  (共 {len(results)} 次调用)")

    out_dir = ROOT / "experiments" / "runs"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    out_file = out_dir / f"json_stability_{stamp}.json"
    out_file.write_text(json.dumps({
        "meta": {
            "timestamp": stamp,
            "temperature": TEMPERATURE,
            "runs_per_case": RUNS_PER_CASE,
            "cases": len(CASES),
            "models": MODELS,
            "rate_limit_observed": "1 request/second (ModelArts.81101) — serial + 1.15s spacing",
        },
        "summary": summary_rows,
        "raw": results,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n结果写入: {out_file}")


if __name__ == "__main__":
    sys.exit(main())
