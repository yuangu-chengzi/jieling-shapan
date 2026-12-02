"""用本机 Chrome 无头截图，并能在页面上点按钮。

为什么需要它：这个环境里没有 playwright / puppeteer，
但 UI 改完**总要真的看一眼** —— jsdom 冒烟测试只能保证不白屏，
保证不了气泡好不好看、头像和尾巴对不对齐。

实现上不装任何依赖：Chrome 自带 DevTools 协议，
Python 这边只用现成的 `websockets`。用完就把 Chrome 关掉。

用法：
    python scripts/shot.py <输出路径.png> [--url ...] [--wait 秒]

默认流程走的是「打开案子 → 开沙盘推演 → 跑 3 轮 → 截图」，
这就是调解员真实看到的那一屏。
"""

from __future__ import annotations

import base64
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

from websockets.sync.client import connect

CHROME_CANDIDATES = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
]

VIEWPORT = (1600, 1000)


def find_chrome() -> str:
    for p in CHROME_CANDIDATES:
        if os.path.exists(p):
            return p
    raise SystemExit("没找到 Chrome / Edge，装一个再跑")


def free_port() -> int:
    """每次换一个端口。端口被上一轮没死透的 Chrome 占着时，会连到旧实例上，
    截图截的是空白页 —— 这种错很难看出来，不如一开始就避开。"""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def kill_by_profile(profile: str) -> None:
    """按 --user-data-dir 找进程杀掉。

    ⚠️ **不能用 Popen 的 pid。** Windows 上 Chrome 的启动器会先退出，
    真正的浏览器进程在别处 —— `taskkill <启动器 pid>` 什么也杀不到。
    之前就是这样漏了 152 个无头进程和一堆临时目录，直到关服务时才发现。

    用临时的 profile 路径当指纹：这是本次运行独有的，不会误杀用户自己的 Chrome。
    """
    script = (
        "Get-CimInstance Win32_Process -Filter \"Name='chrome.exe'\" "
        f"| Where-Object {{ $_.CommandLine -like '*{profile}*' }} "
        "| Select-Object -ExpandProperty ProcessId"
    )
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", script],
                             capture_output=True, text=True, timeout=30).stdout
    except Exception:
        return
    for line in out.splitlines():
        pid = line.strip()
        if pid.isdigit():
            subprocess.run(["taskkill", "/F", "/T", "/PID", pid],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class Browser:
    def __init__(self) -> None:
        self.proc = None
        self.ws = None
        self.port = 0
        self.profile = ""
        self._id = 0

    def __enter__(self) -> "Browser":
        self.port = free_port()
        self.profile = tempfile.mkdtemp(prefix="jieling-shot-")
        self.proc = subprocess.Popen(
            [find_chrome(), "--headless=new", f"--remote-debugging-port={self.port}",
             f"--user-data-dir={self.profile}", "--no-first-run", "--no-default-browser-check",
             "--disable-gpu", "--hide-scrollbars", "about:blank"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        # 等 DevTools 端口起来
        deadline = time.time() + 30
        target = None
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(
                        f"http://127.0.0.1:{self.port}/json/list") as r:
                    tabs = json.loads(r.read().decode())
                pages = [t for t in tabs if t.get("type") == "page"]
                if pages:
                    target = pages[0]["webSocketDebuggerUrl"]
                    break
            except Exception:
                pass
            time.sleep(0.3)
        if not target:
            self.__exit__(None, None, None)
            raise SystemExit("Chrome 的调试端口没起来")
        self.ws = connect(target, max_size=None)
        self.send("Page.enable")
        self.send("Runtime.enable")
        self.send("Emulation.setDeviceMetricsOverride",
                  {"width": VIEWPORT[0], "height": VIEWPORT[1],
                   "deviceScaleFactor": 1, "mobile": False})
        return self

    def __exit__(self, *exc) -> None:
        try:
            if self.ws:
                self.ws.close()
        except Exception:
            pass
        if self.profile:
            kill_by_profile(self.profile)
            time.sleep(0.8)   # 等它把文件句柄放开，否则 rmtree 静默失败
            shutil.rmtree(self.profile, ignore_errors=True)

    def send(self, method: str, params: dict | None = None) -> dict:
        self._id += 1
        mine = self._id
        self.ws.send(json.dumps({"id": mine, "method": method, "params": params or {}}))
        while True:
            msg = json.loads(self.ws.recv())
            if msg.get("id") == mine:
                if "error" in msg:
                    raise RuntimeError(f"{method} 失败：{msg['error']}")
                return msg.get("result", {})

    def ev(self, expr: str):
        r = self.send("Runtime.evaluate",
                      {"expression": expr, "returnByValue": True, "awaitPromise": True})
        return r.get("result", {}).get("value")

    def goto(self, url: str) -> None:
        self.send("Page.navigate", {"url": url})
        self.wait("document.readyState === 'complete'")

    def wait(self, expr: str, timeout: float = 40, what: str = "") -> None:
        end = time.time() + timeout
        while time.time() < end:
            try:
                if self.ev(expr):
                    return
            except Exception:
                pass
            time.sleep(0.3)
        raise SystemExit(f"等不到：{what or expr}")

    def click(self, text: str, timeout: float = 40) -> None:
        """点第一个正文包含 text 的按钮。找不到就报错，不静默跳过。"""
        # 先等它出现 —— 页面拉数据是异步的
        self.wait(f"""[...document.querySelectorAll('button')]
            .some(x => x.textContent.trim().includes({json.dumps(text)}))""",
                  timeout=timeout, what=f"「{text}」按钮")
        ok = self.ev(f"""(() => {{
            const b = [...document.querySelectorAll('button')]
                .find(x => x.textContent.trim().includes({json.dumps(text)}));
            if (!b) return false;
            b.click(); return true;
        }})()""")
        if not ok:
            raise SystemExit(f"页面上没有「{text}」这个按钮")

    def shot(self, path: str, clip: tuple | None = None, scale: float = 1) -> None:
        params = {"format": "png"}
        if clip:
            params["clip"] = {"x": clip[0], "y": clip[1], "width": clip[2],
                              "height": clip[3], "scale": scale}
        data = self.send("Page.captureScreenshot", params)["data"]
        with open(path, "wb") as f:
            f.write(base64.b64decode(data))
        print("截图已存：", path)


def flow_law(b: "Browser", query: str) -> None:
    """查法条对话框。

    ⚠️ Element Plus 的输入框是受控组件：直接改 `input.value` 不会触发 Vue 的
    更新，必须在原生 setter 之后补一个 input 事件 —— 否则点了「查」发出去的是空串。
    """
    b.goto("http://127.0.0.1:8101/")
    b.wait("!!document.querySelector('.case-card')", what="案子列表")
    b.ev("document.querySelector('.case-card').click()")
    b.wait("!!document.querySelector('.panel-hd')", what="工作台")
    b.click("查法条")
    b.wait("!!document.querySelector('.el-dialog input')", what="查询输入框")
    b.ev("""(() => {
        const el = document.querySelector('.el-dialog input');
        const set = Object.getOwnPropertyDescriptor(
            window.HTMLInputElement.prototype, 'value').set;
        set.call(el, %s);
        el.dispatchEvent(new Event('input', { bubbles: true }));
    })()""" % json.dumps(query))
    b.ev("""(() => {
        const btn = [...document.querySelectorAll('.el-dialog button')]
            .find(x => x.textContent.trim() === '查');
        if (btn) btn.click();
    })()""")
    b.wait("!!document.querySelector('.el-dialog .card')", what="检索结果")


def pick_start_plan(b: "Browser") -> None:
    """把起点方案选起来。

    ⚠️ 2026-11-19：界面**故意不自动选中最新版本**（起点必须由调解员自己定），
    所以脚本得自己拉开下拉框选一个 —— 不选的话「开始沙盘推演」是禁用的，
    这个脚本会卡在「等不到：方案快照条」，看起来像产品坏了。
    """
    b.ev("document.querySelector('.el-select')?.click()")
    time.sleep(0.5)
    b.ev("document.querySelector('.el-select-dropdown__item')?.click()")
    time.sleep(0.5)


def flow_live(b: "Browser", wait_s: float) -> None:
    """截「正在说」那一刻：点完下一轮就等一小会儿，不等它说完。

    ⚠️ 流式效果**只能这样验** —— 等句子说完再截，看到的是最终气泡，
    跟非流式长得一样，等于没验。
    """
    b.goto("http://127.0.0.1:8101/")
    b.wait("!!document.querySelector('.case-card')", what="案子列表")
    b.ev("document.querySelector('.case-card').click()")
    b.wait("!!document.querySelector('.panel-hd')", what="工作台")
    pick_start_plan(b)
    b.ev("""[...document.querySelectorAll('button')]
        .find(x => x.innerText.includes('开始沙盘推演'))?.click()""")
    b.wait("!!document.querySelector('.chat')", what="对话区")
    b.ev("""[...document.querySelectorAll('button')]
        .find(x => x.innerText.includes('下一轮'))?.click()""")
    time.sleep(wait_s)
    b.shot(sys.argv[1], clip=None, scale=1.0)


def main() -> None:
    out = sys.argv[1] if len(sys.argv) > 1 else "shot.png"
    url = "http://127.0.0.1:8101/"
    rounds = 3
    clip = None
    scale = 1.0
    flow = "neg"
    query = "楼上空调外机滴水，墙面渗水，邻居不管"
    for i, a in enumerate(sys.argv):
        if a == "--url":
            url = sys.argv[i + 1]
        if a == "--rounds":
            rounds = int(sys.argv[i + 1])
        if a == "--clip":
            clip = tuple(float(x) for x in sys.argv[i + 1].split(","))
        if a == "--scale":
            scale = float(sys.argv[i + 1])
        if a == "--flow":
            flow = sys.argv[i + 1]
        if a == "--query":
            query = sys.argv[i + 1]

    if flow == "law":
        with Browser() as b:
            flow_law(b, query)
            b.shot(out, clip=clip, scale=scale)
        return

    if flow == "live":
        with Browser() as b:
            flow_live(b, 2.5)
        return

    with Browser() as b:
        b.goto(url)
        b.wait("!!document.querySelector('.case-card')", what="案子列表")
        # 进第一个案子
        b.ev("document.querySelector('.case-card').click()")
        b.wait("!!document.querySelector('.panel-hd')", what="工作台")
        pick_start_plan(b)
        b.click("开始沙盘推演")
        b.wait("!!document.querySelector('.snap')", what="方案快照条")

        for i in range(rounds):
            b.click("下一轮")
            # ⚠️ 别盯气泡数：流式气泡也算一条，会在第一句还**没说完**时就满足条件，
            # 于是下一次点击落在按钮禁用期间，被静默吞掉 —— 表现为卡在「第 3 轮」。
            # 盯控制条上的轮次文字才可靠（它是本轮两句话都结束后才变的）。
            b.wait(f"document.querySelector('.neg-bar').innerText.includes('第 {i + 1} /')",
                   timeout=180, what=f"第 {i + 1} 轮")
        b.shot(out, clip=clip, scale=scale)

        # 顺手再来一张放大图：气泡尾巴、头像这种细节，整页缩略图里看不清
        if out.endswith(".png") and not clip:
            box = b.ev("""(() => {
                const els = [...document.querySelectorAll('.msg')];
                if (!els.length) return null;
                const a = els[Math.max(0, els.length - 2)].getBoundingClientRect();
                const z = els[els.length - 1].getBoundingClientRect();
                const x = Math.min(a.left, z.left) - 12;
                const y = Math.min(a.top, z.top) - 12;
                const r = Math.max(a.right, z.right) + 12;
                const bt = Math.max(a.bottom, z.bottom) + 12;
                return [x, y, r - x, bt - y];
            })()""")
            if box:
                b.shot(out[:-4] + "-zoom.png", clip=tuple(box), scale=2)


if __name__ == "__main__":
    main()
