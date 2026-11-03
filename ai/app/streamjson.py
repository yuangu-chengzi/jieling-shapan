# -*- coding: utf-8 -*-
"""从**边到边流出来的 JSON** 里，把 `speech` 字段一个个字抠出来。

## 为什么需要这一层

一场预演里，当事人「说出口的话」是 JSON 里的一个字段：

    {"speech": "孙先生，这事儿…", "position": "…", "conceded": "无"}

直接把 JSON 流给用户看，屏幕上会出现 `{"speech": "孙先生，我…` —— 很难看。
用户要的是**看着对方把话说出来**，不是看程序在写文件。

所以：只把 `speech` 的值流出去，其余字段等整份 JSON 到齐了再解析。

## ⚠️ 前提：`speech` 必须是 JSON 里的第一个字段

如果模型先输出 `position`，那在 `speech` 出现之前这里什么都发不出来，
用户还是干等。提示词里 `speech` 一直排在第一位（见 `negotiate.USER_PARTY`），
**改提示词时别把它挪走**。

## 为什么不用增量 JSON 解析库

标准库没有，引一个只为这件事不值当。这里要处理的情况很窄：
一个字符串字段，带反斜杠转义。手写 30 行够了，而且出问题一眼能看懂。
"""

from __future__ import annotations

import json


def _decode_prefix(raw: str) -> str | None:
    """把「可能还没写完」的 JSON 字符串内容解成文本。

    结尾可能正好断在 `\\` 或 `\\u4e` 中间，那几个字符先不显示，
    等下一个 chunk 补齐 —— 比显示一个乱码方块体面。
    """
    for cut in range(0, min(len(raw), 8) + 1):
        piece = raw[: len(raw) - cut] if cut else raw
        try:
            return json.loads('"' + piece + '"')
        except json.JSONDecodeError:
            continue
    return None


class SpeechExtractor:
    """喂流式片段，吐出「目前为止说了什么」。

    返回 `None` 表示这一片没有新内容，调用方不用重绘。
    """

    def __init__(self) -> None:
        self._buf = ""
        self._start: int | None = None
        self._last = ""

    def feed(self, chunk: str) -> str | None:
        self._buf += chunk
        if self._start is None and not self._locate():
            return None
        raw = self._buf[self._start:]  # type: ignore[index]
        end = self._scan_end(raw)
        text = _decode_prefix(raw if end is None else raw[:end])
        if text is None or text == self._last:
            return None
        self._last = text
        return text

    def _locate(self) -> bool:
        """找到 `"speech"` 后面那个开引号。找不到返回 False（继续等）。"""
        i = self._buf.find('"speech"')
        if i < 0:
            return False
        j = self._buf.find(":", i + 8)
        if j < 0:
            return False
        k = self._buf.find('"', j + 1)
        if k < 0:
            return False
        self._start = k + 1
        return True

    @staticmethod
    def _scan_end(raw: str) -> int | None:
        """找这个字符串的收尾引号。转义里的引号不算。"""
        i, escaped = 0, False
        while i < len(raw):
            c = raw[i]
            if escaped:
                escaped = False
            elif c == "\\":
                escaped = True
            elif c == '"':
                return i
            i += 1
        return None


class JsonArrayExtractor:
    """从流里一个个抠出 `{"某个键": [ {...}, {...} ]}` 里的数组元素。

    方案起草是**一次调用写三份**（不是三次调用），所以「已完成 1/3」这种
    进度只能从流里数出来。写完一份就发一份，用户不用等三份全好。

    ⚠️ 只发**写完的**元素。半份方案拿去给人看，比不显示更糟 ——
    用户会以为那条款就是这么写的。
    """

    def __init__(self, key: str) -> None:
        self._key = f'"{key}"'
        self._buf = ""
        self._pos = 0
        self._started = False
        self._index = 0
        self._announced = -1
        self._done = False

    def feed(self, chunk: str) -> list[dict]:
        """喂一片，返回这一片产生的事件。

        `{"type":"writing","index":n}` —— 开始写第 n 份（还没写完）
        `{"type":"item","index":n,"value":{…}}` —— 第 n 份写完了
        """
        self._buf += chunk
        events: list[dict] = []
        if self._done:
            return events

        if not self._started:
            i = self._buf.find(self._key)
            if i < 0:
                return events
            j = self._buf.find("[", i + len(self._key))
            if j < 0:
                return events
            self._pos = j + 1
            self._started = True

        while True:
            # 跳过空白、逗号、以及数组结束
            while self._pos < len(self._buf) and self._buf[self._pos] in " \t\r\n,":
                self._pos += 1
            if self._pos >= len(self._buf):
                break
            if self._buf[self._pos] == "]":
                self._done = True
                break
            if self._buf[self._pos] != "{":
                # 不是对象，说明这个键底下不是对象数组 —— 放弃，交给整份解析
                self._done = True
                break

            if self._announced < self._index:
                self._announced = self._index
                events.append({"type": "writing", "index": self._index})

            end = self._match_object(self._pos)
            if end is None:
                break                      # 对象还没写完，等下一片
            try:
                value = json.loads(self._buf[self._pos:end + 1])
            except json.JSONDecodeError:
                self._done = True          # 拼出来的不是合法 JSON，别硬猜
                break
            events.append({"type": "item", "index": self._index, "value": value})
            self._index += 1
            self._pos = end + 1
        return events

    def _match_object(self, start: int) -> int | None:
        """找与 `start` 处 `{` 配对的 `}`。字符串里的花括号不算。"""
        depth, i, in_str, escaped = 0, start, False, False
        while i < len(self._buf):
            c = self._buf[i]
            if in_str:
                if escaped:
                    escaped = False
                elif c == "\\":
                    escaped = True
                elif c == '"':
                    in_str = False
            elif c == '"':
                in_str = True
            elif c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    return i
            i += 1
        return None
