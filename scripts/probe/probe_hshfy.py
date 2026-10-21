"""Probe Shanghai High Court public judgment search (no login).

GET the search page for cookies, then POST the documented form.
All requests serial, 1s apart. Stdlib only.
"""
import sys
import time
import urllib.parse
import urllib.request
import http.cookiejar

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
BASE = "https://www.hshfy.sh.cn"

cj = http.cookiejar.CookieJar()
opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
opener.addheaders = [("User-Agent", UA)]

# 1. form page (cookie + referer)
with opener.open(BASE + "/shfy/web/cpws.html", timeout=30) as r:
    html = r.read()
print("GET cpws.html:", r.status, len(html), "cookies:", [c.name for c in cj])
time.sleep(1)

# 2. POST search: cause of action = 相邻关系纠纷, judgments only
form = {
    "fydm": "0",
    "ah": "",
    "ajlb": "民事",
    "wssj": "",
    "yg": "",
    "bg": "",
    "wslb": "判决书",
    "title": "",
    "jarqks": "2024-01-01",
    "jarqjs": "2026-10-21",
    "s_ay": "相邻关系纠纷",
    "ay": "相邻关系纠纷",
    "qwjs": "",
    "flyj": "",
    "spzz": "",
}
body = urllib.parse.urlencode(form, encoding="gbk").encode("ascii")
req = urllib.request.Request(
    BASE + "/shfy/gweb2017/flws_list_new.jsp",
    data=body,
    headers={
        "Content-Type": "application/x-www-form-urlencoded",
        "Referer": BASE + "/shfy/web/cpws.html",
        "Origin": BASE,
    },
    method="POST",
)
with opener.open(req, timeout=30) as r:
    raw = r.read()
    print("POST flws_list_new.jsp:", r.status, len(raw), r.geturl())
open("hshfy_result.html", "wb").write(raw)

# decode for a quick look
for enc in ("gb18030", "utf-8"):
    try:
        text = raw.decode(enc)
        used = enc
        break
    except UnicodeDecodeError:
        continue
else:
    text = raw.decode("utf-8", "replace")
    used = "utf-8-replace"
print("decoded as", used, "chars", len(text))
import re
m = re.search(r"<title[^>]*>(.*?)</title>", text, re.S | re.I)
print("title:", m.group(1).strip() if m else "")
# show text around result markers
for kw in ["共", "条记录", "相邻", "暂无", "文书"]:
    idx = text.find(kw)
    if idx >= 0:
        snippet = re.sub(r"\s+", " ", text[max(0, idx - 200):idx + 300])
        print(f"-- {kw}: {snippet}")
        break
links = re.findall(r'href="([^"]*flws[^"]*)"[^>]*>(.*?)</a>', text, re.S | re.I)
print("flws links:", len(links))
for href, t in links[:20]:
    t = re.sub(r"<[^>]+>", "", t).strip()
    print("  ", t[:60], "->", href[:160])
