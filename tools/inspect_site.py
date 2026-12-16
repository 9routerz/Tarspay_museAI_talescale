#!/usr/bin/env python3
"""Inspect Tarspay's public web app bundle for API routes and auth mechanics.

Fetches only public pages/scripts (no login, no credentials) and prints:
- script bundle URLs
- every /api/... path found
- short context snippets around login / token / Authorization keywords
"""
import re
import urllib.request
from urllib.parse import urljoin

BASE = "https://supply.tarspay.com/"
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}


def fetch(url):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read().decode("utf-8", errors="replace")


html = fetch(BASE)
print("index.html bytes:", len(html))
scripts = re.findall(r'<script[^>]+src="([^"]+)"', html)
styles = re.findall(r'<link[^>]+href="([^"]+\.css[^"]*)"', html)
print("scripts:", scripts)
print("styles:", styles)

all_js = ""
for src in scripts:
    url = urljoin(BASE, src)
    try:
        js = fetch(url)
    except Exception as e:
        print("FAILED", url, e)
        continue
    print(f"bundle {url} bytes={len(js)}")
    all_js += "\n" + js

# Lazy-loaded chunks referenced inside bundles, e.g. assets/Login-abc123.js
chunks = sorted(set(re.findall(r'["\']([\w./-]+\.js)["\']', all_js)))
print("referenced js chunks:", chunks[:50])
for chunk in chunks:
    if chunk in scripts or chunk.endswith("index.js"):
        continue
    for candidate in {urljoin(BASE, chunk), urljoin(BASE, "assets/" + chunk.split("/")[-1])}:
        try:
            js = fetch(candidate)
        except Exception:
            continue
        print(f"chunk {candidate} bytes={len(js)}")
        all_js += "\n" + js
        break

api_paths = sorted(set(re.findall(r"/api/[A-Za-z0-9/_.\-]+", all_js)))
print("\n=== API paths found ===")
for p in api_paths:
    print(p)

print("\n=== keyword contexts ===")
for kw in ["login", "Login", "Authorization", "Bearer", "localStorage",
           "gaCode", "googleAuth", "authenticator", "token", "walletList"]:
    hits = [m.start() for m in re.finditer(re.escape(kw), all_js)]
    print(f"\n-- {kw}: {len(hits)} hits")
    shown = 0
    for pos in hits:
        snippet = all_js[max(0, pos - 120):pos + 160].replace("\n", " ")
        if "/api/" in snippet or "header" in snippet.lower() or kw in ("gaCode", "googleAuth"):
            print("  ...", snippet, "...")
            shown += 1
            if shown >= 6:
                break
