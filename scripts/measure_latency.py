# -*- coding: utf-8 -*-
"""量一次「调解员实际等多久」—— 分阶段，不是总量。

## 为什么要这个脚本

用户的原话是「点一下等一会、再点一下再等一会，卡点太多」。
「等一会」到底是几秒、卡在哪一段，凭感觉说不清 —— 得量。

量的是**用户看得见的四个时刻**：
  1. 点下去 → 屏幕上出现第一个字（含思维链，界面显示「正在思考」）
  2. 点下去 → 第一条正文出来
  3. 点下去 → 这一屏出完
  4. 整条流程累计（起草 + 每轮预演 + 最终方案）

## 为什么用流式接口量

非流式接口只能量到「全部完成」。用户感受到的卡顿在第一段，
非流式看不见它 —— 拿非流式测，只会得出「反正都要等这么久」的错误结论。

跑法：
    python scripts/measure_latency.py            # 默认练琴噪音（P3）
    python scripts/measure_latency.py 漏水赔偿
"""

from __future__ import annotations

import json
import pathlib
import sys
import time
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parents[1]
BASE = "http://127.0.0.1:8100"
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def post(path: str, body: dict, stream: bool = False):
    req = urllib.request.Request(
        BASE + path,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    return OPENER.open(req, timeout=300)


def events(path: str, body: dict):
    """逐行读 NDJSON，每次返回 (事件, 距开始秒数)。"""
    t0 = time.monotonic()
    with post(path, body, stream=True) as resp:
        for raw in resp:
            line = raw.decode("utf-8", "replace").strip()
            if not line:
                continue
            try:
                ev = json.loads(line)
            except json.JSONDecodeError:
                continue
            yield ev, time.monotonic() - t0


def load_case(title: str) -> dict:
    data = json.loads((ROOT / "server/src/main/resources/seed/cases.json")
                      .read_text(encoding="utf-8"))
    for c in data["cases"]:
        if c["title"] == title:
            return c
    raise SystemExit(f"没有这个案子：{title}（可选："
                     + "、".join(x["title"] for x in data["cases"]) + "）")


def personas_of(case: dict) -> dict:
    return {p["role"]: {
        "name": p["name"],
        "role": p["role"],
        "position": p.get("position", ""),
        "bottom_line": p.get("bottom_line", ""),
        "life_situation": p.get("life_situation", []),
        "notes": p.get("notes", ""),
    } for p in case["parties"]}


def draft(case: dict) -> list:
    """起草方案。返回三份选项。"""
    body = {"case_id": case["case_id"], "summary": case["summary"],
            "parties": personas_of(case), "count": 3}
    first_text = None
    t = 0.0
    options, warnings = [], []
    for ev, t in events("/internal/plan-options-stream", body):
        if ev.get("type") == "option":
            if first_text is None:
                first_text = t
            print(f"    第 {ev.get('index', len(options)) + 1} 份出来      {t:5.1f}s"
                  f"  （{ev['option'].get('label', '')}，"
                  f"{len(ev['option'].get('clauses', []))} 条）")
        elif ev.get("type") == "done":
            options = ev.get("options", options)
            warnings = ev.get("warnings", [])
    print(f"  起草方案（三次调用，关掉思考）")
    print(f"    第一份方案出来    {first_text or 0:5.1f}s   ← 用户第一次看到东西")
    print(f"    三份全部出来      {t:5.1f}s")
    if warnings:
        print(f"    ⚠️ {len(warnings)} 条警告：{warnings[0][:40]}")
    return options, (t if options else 0.0)


def _speak(case: dict, plan: list, turns: list) -> tuple[dict | None, float, float]:
    """让下一个人说一句。返回 (turn, 第一个字秒数, 整句秒数)。"""
    body = {"case_id": case["case_id"], "summary": case["summary"],
            "plan": plan, "personas": personas_of(case),
            "turns": turns, "max_rounds": 6}
    first = None
    turn = None
    for ev, t in events("/internal/negotiate/step-stream", body):
        if ev.get("type") == "delta" and first is None:
            first = t
        elif ev.get("type") == "turn":
            turn = ev["turn"]
    return turn, first or 0.0, t


def one_round(case: dict, plan: list, turns: list, n: int) -> tuple[list, float, float]:
    """跑一轮 = 双方各说一句 = **两次串行调用**（B 要看 A 说了什么）。"""
    print(f"  第 {n} 轮（双方各一句，两次串行调用）")
    round_total = 0.0
    first_ever = None
    for _ in range(2):
        turn, first, dt = _speak(case, plan, turns)
        round_total += dt
        if first_ever is None:
            first_ever = round_total - dt + first
        print(f"    · {turn['speaker'] if turn else '？'} 开口 {first:4.1f}s，"
              f"说完 {dt:4.1f}s")
        if turn:
            turns = turns + [turn]
    print(f"    这一轮从点下去到看完    {round_total:5.1f}s")
    return turns, first_ever or 0.0, round_total


def finalize(case: dict, plan: list, turns: list) -> float:
    body = {"case_id": case["case_id"], "summary": case["summary"],
            "plan": plan, "personas": personas_of(case),
            "turns": turns, "max_rounds": 6}
    t0 = time.monotonic()
    try:
        with post("/internal/negotiate/finalize", body) as resp:
            json.load(resp)
    except urllib.error.HTTPError as exc:
        # 502 是服务端「模型没产出」的统一出口，真正的错误在 body 里
        print("  生成推荐方案失败：", exc.code,
              exc.read().decode("utf-8", "replace")[:300])
        return 0.0
    dt = time.monotonic() - t0
    print(f"  生成推荐方案（一次调用）      {dt:5.1f}s")
    return dt


def main() -> int:
    title = sys.argv[1] if len(sys.argv) > 1 else "练琴噪音"
    case = load_case(title)
    print(f"案子：{title}")
    print(f"（MaaS 限流 1 请求/秒，串行调用；下面每一段之间还有一个点击）\n")

    t_all = time.monotonic()
    options, t_draft = draft(case)
    if not options:
        return 1
    plan = [{"clause_id": c["clause_id"], "text": c["text"]}
            for c in options[0]["clauses"]]

    turns: list = []
    total_round = 0.0
    for n in (1, 2):
        turns, _, dt = one_round(case, plan, turns, n)
        total_round += dt
        print()

    dt_final = finalize(case, plan, turns)

    print("\n" + "=" * 52)
    print("用户实际经历：起草 → 等 → 第1轮 → 等 → 第2轮 → 等 → 推荐方案")
    print(f"  4 次点击、4 段等待，累计 {time.monotonic() - t_all:.0f} 秒")
    print(f"  其中：起草 {t_draft:.1f}s / 两轮 {total_round:.1f}s / 推荐 {dt_final:.1f}s")
    print("\n⚠️ 这段只是「模型推理」的时间，不含网络抖动和 429 重试。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
