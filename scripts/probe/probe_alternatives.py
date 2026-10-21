"""Probe candidate official/open sources for full judgment text.

One GET per site, 1s apart, stdlib only. Saves status/title to stdout.
"""
import re
import time
import urllib.request
import urllib.error

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

SITES = [
    ("chinacourt", "https://www.chinacourt.org/"),
    ("rmfyalk", "https://rmfyalk.court.gov.cn/"),
    ("gongbao", "https://gongbao.court.gov.cn/"),
    ("bjcourt", "https://www.bjcourt.gov.cn/"),
    ("bjcourt_spsh", "https://bjgy.bjcourt.gov.cn/"),
    ("hshfy", "https://www.hshfy.sh.cn/"),
    ("court_gov", "https://www.court.gov.cn/"),
    ("12348", "https://www.12348.gov.cn/"),
]


def get(url):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    })
    try:
        with urllib.request.urlopen(req, timeout=25) as r:
            raw = r.read(200000)
            return r.status, r.geturl(), dict(r.headers), raw
    except urllib.error.HTTPError as e:
        return e.code, url, dict(e.headers), e.read(20000)
    except Exception as e:
        return None, url, {}, str(e).encode()


for name, url in SITES:
    st, final, h, raw = get(url)
    body = raw.decode("utf-8", "replace")
    m = re.search(r"<title[^>]*>(.*?)</title>", body, re.S | re.I)
    title = re.sub(r"\s+", " ", m.group(1)).strip() if m else ""
    print(f"[{name}] {url}\n  status={st} final={final} bytes={len(raw)} title={title!r}")
    print(f"  server={h.get('Server')} waf={h.get('WZWS-RAY') or h.get('Set-Cookie','')[:80]}")
    time.sleep(1)
