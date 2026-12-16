#!/usr/bin/env python3
"""Add one sheet link to backend settings and sync: python add_sheet.py <link>"""
import json
import sys
import urllib.request

BASE = "http://127.0.0.1:8000"


def call(path, body=None):
    req = urllib.request.Request(
        BASE + path,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Content-Type": "application/json"},
        method="POST" if body is not None else "GET",
    )
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read().decode())


if __name__ == "__main__":
    link = sys.argv[1].strip()
    settings = call("/api/sheets/settings")
    links = settings.get("sheet_links", [])
    if link not in links:
        links.append(link)
    call("/api/sheets/settings", {"sheet_links": links})
    print("total sheets:", len(links))
    print(call("/api/sheets/sync-now", {}))
