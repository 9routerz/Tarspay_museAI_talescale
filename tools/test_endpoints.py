#!/usr/bin/env python3
"""Live-test remaining endpoints, printing summaries only (no amounts/numbers)."""
import os
from pathlib import Path

for line in Path(__file__).with_name(".env").read_text().splitlines():
    line = line.strip()
    if line and not line.startswith("#") and "=" in line:
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))

import json, sys
from datetime import datetime, timedelta
if len(sys.argv) > 1:
    days = int(sys.argv[1])
    start = (datetime.now() - timedelta(days=days)).strftime("%Y%m%d")
    end = datetime.now().strftime("%Y%m%d")
    os.environ["TARSPAY_PAYLOAD_STATISTICS"] = json.dumps({"startDate": start, "endDate": end})
    os.environ["TARSPAY_PAYLOAD_WALLET_STATISTICS"] = json.dumps(
        {"pageSize": 10, "pageNumber": 1, "startDate": start, "endDate": end})
    print("range", start, end)
from tarspay_client import MAPPERS, TarspayClient

client = TarspayClient()
for key in ["daily_statement", "statistics", "wallet_statistics"]:
    try:
        raw = client.fetch(key)
        mapped = MAPPERS[key](raw)
        records = mapped.get("records") or []
        nonzero = {
            k: (v not in (0, "0", None, ""))
            for k, v in mapped.items()
            if isinstance(v, (int, float, str))
        }
        print(key, "OK", "records:", len(records), "total:", mapped.get("total"),
              "nonzero:", nonzero)
        if records:
            print("  record keys:", list(records[0].keys()))
    except Exception as e:
        print(key, "FAILED:", e)
