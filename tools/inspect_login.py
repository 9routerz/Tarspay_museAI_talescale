#!/usr/bin/env python3
"""Deep-inspect Tarspay login chunk: validate payload fields + token handling."""
import re
import urllib.request

HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
URLS = [
    "https://supply.tarspay.com/assets/login-D5dZUhxV.js",
    "https://supply.tarspay.com/assets/index-ETT8996o.js",
    "https://supply.tarspay.com/assets/index-Bos_ynPb.js",
]

for url in URLS:
    req = urllib.request.Request(url, headers=HEADERS)
    js = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", errors="replace")
    print(f"\n##### {url} bytes={len(js)}")
    for kw in ["validate", "loginToken", "setItem", "password", "username",
               "email", "account", "gaCode", "iToken", "countryCode"]:
        hits = [m.start() for m in re.finditer(re.escape(kw), js)]
        print(f"\n-- {kw}: {len(hits)} hits")
        for pos in hits[:8]:
            print("  ...", js[max(0, pos - 160):pos + 200].replace("\n", " "), "...")
