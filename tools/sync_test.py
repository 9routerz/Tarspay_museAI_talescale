#!/usr/bin/env python3
"""Manual one-time Sheets sync test: python sync_test.py"""
import os
from pathlib import Path

_env = Path(__file__).with_name(".env")
if _env.exists():
    for line in _env.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))

import sheets_sync
from tarspay_client import MAPPERS, TarspayClient

if __name__ == "__main__":
    print(sheets_sync.run_sync(TarspayClient(), MAPPERS))
