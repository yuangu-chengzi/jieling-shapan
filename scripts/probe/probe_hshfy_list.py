"""Fetch the Shanghai court judgment list fragment via the page's own AJAX endpoint.

The page double-URI-encodes Chinese params before POSTing the query string.
Stdlib only, serial, 1s gaps.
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
AJAX = BASE + "/shfy/gweb2017/flws_list_content_c.jsp"


def dq(s):
    """Mimic JS encodeURI(encodeURI(s))."""
    return urllib.parse.quote(urllib.parse.quote(s, encoding="utf-8"), safe="")


def build(page=1, ay="相邻关系纠纷", ajlb="民事", wslb="判决书",
          jarqks="2024-01-01", jarqjs="2026-10-21", qwjs=""):
    parts = [
        ("fydm", "0"),
        ("ah", ""),
        ("ay", dq(ay)),
        ("ajlb", dq(ajlb)),
        ("wslb", dq(wslb)),
        ("title", ""),
        ("jarqks", jarqks),
        ("jarqjs", jarqjs),
        ("qwjs", dq(qwjs)),
        ("wssj", ""),
        ("yg", ""),
        ("bg", ""),
        ("spzz", ""),
        ("flyj", ""),
        ("pagesnum", str(page)),
        ("zbah", ""),
    ]
    return "&".join(f"{k}={v}" for k, v in parts)


cj = http.cookiejar.CookieJar()
opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
opener.addheaders = [("User-Agent", UA)]

with opener.open(BASE + "/shfy/web/cpws.html", timeout=30) as r:
    print("GET cpws.html:", r.status, len(r.read()))
time.sleep(1)

body = build(1).encode("ascii")
req = urllib.request.Request(AJAX, data=body, method="POST", headers={
    "Content-Type": "application/x-www-form-urlencoded",
    "Referer": BASE + "/shfy/gweb2017/flws_list_new.jsp",
    "Origin": BASE,
    "X-Requested-With": "XMLHttpRequest",
})
with opener.open(req, timeout=30) as r:
    raw = r.read()
    print("POST list:", r.status, len(raw), r.geturl())
open("hshfy_list_fragment.html", "wb").write(raw)

try:
    text = raw.decode("gb18030")
except UnicodeDecodeError:
    text = raw.decode("utf-8", "replace")
print("---- fragment (first 4000 chars) ----")
print(text[:4000])
