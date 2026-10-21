"""Probe wenshu.court.gov.cn anonymously with stdlib only.

Purpose: characterise what an unauthenticated client gets.
No third-party code, no WAF reversing, no login.
"""
import json
import time
import urllib.request
import http.cookiejar

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
BASE = "https://wenshu.court.gov.cn"

cj = http.cookiejar.CookieJar()
opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
opener.addheaders = [
    ("User-Agent", UA),
    ("Accept", "application/json, text/javascript, */*; q=0.01"),
    ("Accept-Language", "zh-CN,zh;q=0.9,en;q=0.8"),
]


def cookies():
    return "; ".join(f"{c.name}={c.value}" for c in cj)


def req(method, path, body=None, extra=None):
    headers = {}
    if extra:
        headers.update(extra)
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json;charset=UTF-8"
    r = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    try:
        with opener.open(r, timeout=30) as resp:
            raw = resp.read()
            return resp.status, dict(resp.headers), raw
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


def show(tag, status, headers, raw):
    print(f"--- {tag}: HTTP {status}")
    print("  WZWS-RAY:", headers.get("WZWS-RAY"))
    print("  Set-Cookie:", headers.get("Set-Cookie"))
    print("  cookies now:", cookies()[:300])
    print("  body:", raw[:400].decode("utf-8", "replace"))


# 1. homepage -> whatever cookies WAF/app gives an anonymous browser
st, h, b = req("GET", "/")
show("GET /", st, h, b)
time.sleep(1)

# 2. anonymous search query, default shape copied from the site's own page config
body = {
    "pageId": "181217BMTKHNT2W0",
    "s8": "04",
    "sortFields": "",
    "ciphertext": "",
    "pageNum": 1,
    "pageSize": 5,
    "queryCondition": [{"key": "s11", "value": "相邻关系纠纷"}],
    "cfg": "com.lawyee.judge.dc.parse.dto.SearchDataDsoDTO@queryDoc",
    "wh": "",
}
st, h, b = req("POST", "/website/parse/rest.q4w", body,
               {"Referer": BASE + "/website/wenshu/181217BMTKHNT2W0/index.html?s8=04",
                "Origin": BASE,
                "X-Requested-With": "XMLHttpRequest"})
show("POST queryDoc #1", st, h, b)
time.sleep(1)

# 3. repeat with the session cookie the first POST returned
st, h, b = req("POST", "/website/parse/rest.q4w", body,
               {"Referer": BASE + "/website/wenshu/181217BMTKHNT2W0/index.html?s8=04",
                "Origin": BASE,
                "X-Requested-With": "XMLHttpRequest"})
show("POST queryDoc #2 (with session)", st, h, b)
time.sleep(1)

# 4. current-user probe: is there an anonymous identity at all?
st, h, b = req("POST", "/website/parse/rest.q4w",
               {"cfg": "com.lawyee.wbsttools.web.parse.dto.AppUserDTO@currentUser",
                "pageId": "181217BMTKHNT2W0"},
               {"Referer": BASE + "/website/wenshu/181217BMTKHNT2W0/index.html",
                "Origin": BASE,
                "X-Requested-With": "XMLHttpRequest"})
show("POST currentUser", st, h, b)
