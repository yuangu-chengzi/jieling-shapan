# -*- coding: utf-8 -*-
"""人设检查：底线写得太模糊时提醒一句。

## 为什么需要这个（2026-11-15 实测）

这个产品的核心输出是**接受区间**，但人设只能写一句话。写「赔偿可以让」，
系统就只能猜「让多少」。

实测三个案子，规律很清楚：

| 案子 | 人设底线 | 让步占发言比 |
|---|---|---|
| P1 | 「低于 **18000** 我不接受」 | **33%** |
| P2 | 「至少要有**大部分**回来」 | 75% |
| P3 | 「赔偿可以让，**甚至不要都行**」 | **83%** |

P3 里甲方四轮把赔偿从 2000 让到 0 —— 一开始我以为是「模型太容易让步」，
后来看了人设原话：**它明说了「甚至不要都行」**。模型是照着做的。

**人设给数字，模型就在数字附近谈；人设模糊，模型自己编一个，而且编到极端。**

## 判定规则（纯代码，不问模型）

一条底线**算模糊**，要同时满足：

1. 一个阿拉伯数字都没有（1～3 位以上，排除「一」这类中文数词——
   见下方说明）；
2. 含模糊词：可以让 / 都行 / 大部分 / 看情况 / 好说 / 无所谓 …

**只有同时满足才提醒。** 只满足一条不提醒：
「绝不道歉」没有数字，但不模糊；「低于 18000」有数字，不提醒。

⚠️ 宁可少提醒，也别误报 —— 项目的老规矩：工具老喊狼来了，用户就不看了。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

#: 没有具体数字、又用了这些词，模型就只能自由发挥
_VAGUE = ("可以让", "都行", "大部分", "看情况", "好说", "无所谓",
          "适当", "一些", "差不多", "随便", "能接受就行")

#: 有阿拉伯数字就算「说清楚了」。不认中文数词 —— 「一分钱都不给」里的「一」
#: 不是边界，认了反而会漏掉真正模糊的句子。
_DIGIT = re.compile(r"\d")


@dataclass
class PersonaHint:
    role: str
    name: str
    message: str

    def as_dict(self) -> dict:
        return {"role": self.role, "name": self.name, "message": self.message}


def check_one(role: str, name: str, bottom_line: str) -> PersonaHint | None:
    line = (bottom_line or "").strip()
    if not line:
        return None
    if _DIGIT.search(line):
        return None                      # 有数字，说清楚了
    hit = next((w for w in _VAGUE if w in line), None)
    if hit is None:
        return None                      # 没有模糊词，比如「绝不道歉」
    return PersonaHint(
        role=role, name=name,
        message=(f"{role}「{name}」的底线里有「{hit}」，但没有任何具体数字 —— "
                 "模型会自己编一个，而且往往编到极端。"
                 "建议补上具体数额，比如「可以让，但至少要 1500」。"))


def check(personas: dict) -> list[PersonaHint]:
    out: list[PersonaHint] = []
    for role, p in personas.items():
        bottom = getattr(p, "bottom_line", "") or (
            p.get("bottom_line", "") if isinstance(p, dict) else "")
        name = getattr(p, "name", "") or (p.get("name", "") if isinstance(p, dict) else role)
        h = check_one(role, name or role, bottom)
        if h is not None:
            out.append(h)
    return out
