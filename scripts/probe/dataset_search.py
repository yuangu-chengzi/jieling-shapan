# -*- coding: utf-8 -*-
"""Probe public dataset sources (GitHub API / HF mirror API) for Chinese civil judgments.

Read-only search requests. No third-party code executed.
Usage: D:/python/python.exe -I dataset_search.py github "query"
       D:/python/python.exe -I dataset_search.py hf "query"
"""
import json
import sys
import time
import urllib.parse
import urllib.request

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

UA = "jieling-shapan-phase0-probe/0.1 (contact: local research)"


def get_json(url, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read()
        return r.status, json.loads(data.decode("utf-8", "replace"))


def github_search(q, per_page=20):
    url = "https://api.github.com/search/repositories?" + urllib.parse.urlencode(
        {"q": q, "per_page": per_page, "sort": "stars", "order": "desc"}
    )
    status, js = get_json(url)
    print(f"# GitHub search q={q!r} status={status} total={js.get('total_count')}")
    for it in js.get("items", []):
        print("-" * 70)
        print("full_name :", it["full_name"])
        print("stars     :", it["stargazers_count"], "| updated:", it["updated_at"])
        print("desc      :", (it.get("description") or "")[:300])
        print("license   :", (it.get("license") or {}).get("spdx_id"))
        print("html_url  :", it["html_url"])
        print("default_branch:", it.get("default_branch"))


def hf_search(q, limit=50):
    url = "https://hf-mirror.com/api/datasets?" + urllib.parse.urlencode(
        {"search": q, "limit": limit, "full": "false"}
    )
    status, js = get_json(url)
    print(f"# HF-mirror dataset search q={q!r} status={status} n={len(js)}")
    for it in js:
        print("-" * 70)
        print("id        :", it.get("id"))
        print("downloads :", it.get("downloads"), "| likes:", it.get("likes"), "| modified:", it.get("lastModified"))
        print("license   :", [t for t in it.get("tags", []) if t.startswith("license:")])
        print("langs     :", [t for t in it.get("tags", []) if t.startswith("language:")])
        desc = (it.get("description") or "").replace("\n", " ")
        print("desc      :", desc[:250])


if __name__ == "__main__":
    mode, q = sys.argv[1], sys.argv[2]
    if mode == "github":
        github_search(q)
    elif mode == "hf":
        hf_search(q)
    else:
        raise SystemExit("mode must be github|hf")
    time.sleep(1)
