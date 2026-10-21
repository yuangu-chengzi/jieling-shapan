# -*- coding: utf-8 -*-
"""Minimal stdlib downloader for public dataset files (no third-party code).

Usage:
  D:/python/python.exe -I download_file.py URL OUT_PATH [max_bytes] [range_start range_end]

Prints status / content-range / bytes written. Follows redirects. Serial use only.
"""
import os
import sys
import time
import urllib.error
import urllib.request

UA = "jieling-shapan-phase0-probe/0.1 (research; polite single-threaded fetch)"


def main():
    url = sys.argv[1]
    out = sys.argv[2]
    max_bytes = int(sys.argv[3]) if len(sys.argv) > 3 else 0
    range_hdr = None
    if len(sys.argv) > 5:
        range_hdr = f"bytes={sys.argv[4]}-{sys.argv[5]}"

    headers = {"User-Agent": UA, "Accept": "*/*"}
    if range_hdr:
        headers["Range"] = range_hdr
    req = urllib.request.Request(url, headers=headers)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    tmp = out + ".part"
    written = 0
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            print("status:", r.status)
            print("content-type:", r.headers.get("Content-Type"))
            print("content-length:", r.headers.get("Content-Length"))
            print("content-range:", r.headers.get("Content-Range"))
            with open(tmp, "wb") as f:
                while True:
                    chunk = r.read(65536)
                    if not chunk:
                        break
                    f.write(chunk)
                    written += len(chunk)
                    if max_bytes and written >= max_bytes:
                        print("reached max_bytes guard, stopping read")
                        break
                    if written % (1024 * 1024) < 65536:
                        print(f"  ... {written/1048576:.1f} MiB")
        os.replace(tmp, out)
        print("saved:", out, "bytes:", written)
    except urllib.error.HTTPError as e:
        print("HTTPError", e.code, e.reason)
        print("headers:", dict(e.headers))
        raise
    finally:
        if os.path.exists(tmp) and not os.path.exists(out):
            print("partial left at:", tmp, "bytes:", written)


if __name__ == "__main__":
    main()
    time.sleep(1)
