#!/usr/bin/env python3
import re, urllib.request
H = {"User-Agent": "Mozilla/5.0"}
js = urllib.request.urlopen(
    urllib.request.Request("https://supply.tarspay.com/assets/index-ETT8996o.js", headers=H),
    timeout=30).read().decode(errors="replace")
for kw in ["let b,m;if", "pageSize:a", "current:a"]:
    hits = [m.start() for m in re.finditer(re.escape(kw), js)]
    print(f"\n-- {kw}: {len(hits)} hits")
    for pos in hits[:6]:
        print("  ...", js[max(0, pos-100):pos+700].replace("\n", " ").encode("ascii", "replace").decode(), "...")
