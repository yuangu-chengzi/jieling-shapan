# -*- coding: utf-8 -*-
"""Scan an HTML file for anchors whose text contains any keyword.

Usage: python scan_links.py <html_path> <keyword1,keyword2,...> [--url]
Prints: text | href | resolved-url(optional)
Decodes utf-8 first, then gbk/gb18030.
"""
import re
import sys
from urllib.parse import urljoin


def decode(path):
    raw = open(path, "rb").read()
    for enc in ("utf-8", "gb18030", "gbk"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "ignore")


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    path = sys.argv[1]
    keys = [k.strip() for k in sys.argv[2].split(",") if k.strip()]
    base = None
    if "--url" in sys.argv:
        base = sys.argv[sys.argv.index("--url") + 1]
    html = decode(path)
    seen = set()
    for m in re.finditer(r"<a\b[^>]*?href\s*=\s*(['\"])(.*?)\1[^>]*>(.*?)</a>", html, re.S | re.I):
        href = m.group(2).strip()
        text = re.sub(r"<[^>]+>", "", m.group(3))
        text = re.sub(r"\s+", " ", text).strip()
        if not text:
            title = re.search(r"title\s*=\s*(['\"])(.*?)\1", m.group(0), re.I)
            text = title.group(2).strip() if title else ""
        if not any(k in text for k in keys):
            continue
        url = urljoin(base, href) if base else href
        key = (text, url)
        if key in seen:
            continue
        seen.add(key)
        print(f"{text[:80]} | {url}")


if __name__ == "__main__":
    main()
