#!/usr/bin/env python3
"""
Google Sheets limit sync.

Frontend saves client sheet links once -> stored in sheets_settings.json
(next to this file, on Zain's machine only).

Every 60 seconds (background thread) the backend fetches live Tarspay
wallets and POSTs them to a Google Apps Script Web App that Zain deploys
once (see apps_script.gs). The script runs as Zain, opens each saved
sheet, matches wallet numbers against the "Account Number" column, and
writes "Limit Remaining" + "% Used" into the Online row for that number
(or the latest matching row if none is Online).

No Google Cloud project / service account needed. The Apps Script URL
and shared token live only in sheets_settings.json on this machine and
are never returned to the frontend (only "configured: true/false").
"""

import json
import os
import re
import threading
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

SETTINGS_FILE = Path(__file__).with_name("sheets_settings.json")
SYNC_INTERVAL = 60  # seconds

_lock = threading.Lock()
_status = {"last_sync_at": None, "last_result": None, "last_error": None, "running": False}
_wallet_sheets = {}  # normalized wallet number -> [sheet names], from last sync
_wallet_total_limits = {}  # normalized wallet number -> real Total Limit from sheet


def normalize_number(v):
    d = re.sub(r"\D", "", str(v or ""))
    if d.startswith("92") and len(d) == 12:
        d = "0" + d[2:]
    if d.startswith("01"):
        d = "03" + d[2:]
    return d


def total_limit_for(wallet_number):
    """Real Total Limit from the client sheet (not Tarspay's 2,000,000)."""
    return _wallet_total_limits.get(normalize_number(wallet_number))


def sheet_name_for(wallet_number):
    """Client sheet name(s) this wallet matched in, e.g. 'Waqar JC-B'."""
    return ", ".join(_wallet_sheets.get(normalize_number(wallet_number), []))


def load_settings():
    settings = {"sheet_links": [], "apps_script_url": "", "apps_script_token": ""}
    if SETTINGS_FILE.exists():
        try:
            settings.update(json.loads(SETTINGS_FILE.read_text()))
        except Exception:
            pass
    # Render/cloud: filesystem is temporary, so env vars win when set.
    # SHEET_LINKS = comma- or newline-separated sheet links.
    env_links = os.environ.get("SHEET_LINKS", "").strip()
    if env_links:
        settings["sheet_links"] = [
            s.strip() for s in re.split(r"[,\n]", env_links) if s.strip()
        ]
    if os.environ.get("APPS_SCRIPT_URL"):
        settings["apps_script_url"] = os.environ["APPS_SCRIPT_URL"].strip()
    if os.environ.get("APPS_SCRIPT_TOKEN"):
        settings["apps_script_token"] = os.environ["APPS_SCRIPT_TOKEN"].strip()
    return settings


def save_settings(data):
    links = []
    for line in data.get("sheet_links", []):
        line = str(line).strip()
        if line and line not in links:
            links.append(line)
    current = load_settings()
    settings = {
        "sheet_links": links,
        "apps_script_url": str(data.get("apps_script_url", "")).strip()
        or current.get("apps_script_url", ""),
        # empty token in the form means "keep the saved one"
        "apps_script_token": str(data.get("apps_script_token", "")).strip()
        or current.get("apps_script_token", ""),
    }
    SETTINGS_FILE.write_text(json.dumps(settings, indent=2))
    return settings


def public_settings():
    s = load_settings()
    return {
        "sheet_links": s.get("sheet_links", []),
        "apps_script_configured": bool(s.get("apps_script_url")),
        "token_configured": bool(s.get("apps_script_token")),
        "sync_interval_seconds": SYNC_INTERVAL,
        "status": dict(_status),
    }


def spreadsheet_id(link):
    m = re.search(r"/spreadsheets/d/([A-Za-z0-9_-]+)", link)
    return m.group(1) if m else link.strip()


def build_payload(settings, wallets):
    return {
        "token": settings.get("apps_script_token", ""),
        "spreadsheet_ids": [spreadsheet_id(l) for l in settings.get("sheet_links", [])],
        "wallets": [
            {
                "wallet_number": str(w.get("wallet_number", "")),
                "status": w.get("status", ""),
                "received_this_month": w.get("received_this_month"),
                "remaining_limit_this_month": w.get("remaining_limit_this_month"),
                "monthly_limit": w.get("monthly_limit"),
            }
            for w in wallets
        ],
    }


def sync_once(client, mappers):
    """Fetch live wallets and push them to the Apps Script. Returns result dict."""
    settings = load_settings()
    if not settings.get("sheet_links"):
        raise ValueError("No sheet links saved yet. Add them in the dashboard Sheets section.")
    if not settings.get("apps_script_url"):
        raise ValueError("Apps Script URL not saved yet. Deploy apps_script.gs and paste its Web App URL.")
    raw = client.fetch("wallets")
    wallets = mappers["wallets"](raw).get("wallets", [])
    payload = json.dumps(build_payload(settings, wallets)).encode()
    req = urllib.request.Request(
        settings["apps_script_url"],
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        result = json.loads(resp.read().decode() or "{}")
    if result.get("error"):
        raise ValueError(f"Apps Script error: {result['error']}")
    # Remember which client sheet each wallet matched in, for the dashboard.
    mapping = {}
    for entry in result.get("report", []):
        for num in entry.get("wallets", []):
            names = mapping.setdefault(normalize_number(num), [])
            if entry.get("sheet") and entry["sheet"] not in names:
                names.append(entry["sheet"])
    limits = {}
    for entry in result.get("report", []):
        for d in entry.get("details", []):
            try:
                limits[normalize_number(d.get("wallet_number"))] = float(d.get("total_limit"))
            except (TypeError, ValueError):
                pass
    if mapping:
        with _lock:
            _wallet_sheets.clear()
            _wallet_sheets.update(mapping)
            _wallet_total_limits.clear()
            _wallet_total_limits.update(limits)
    return result


def _record(result=None, error=None):
    with _lock:
        _status["last_sync_at"] = datetime.now(timezone.utc).isoformat()
        _status["last_result"] = result
        _status["last_error"] = error


def run_sync(client, mappers):
    try:
        result = sync_once(client, mappers)
        _record(result=result)
        return {"ok": True, "result": result}
    except Exception as e:
        _record(error=str(e))
        return {"ok": False, "error": str(e)}


def start_background_sync(client, mappers):
    """Every 60s: if sheets + Apps Script are configured, push live limits."""
    if _status["running"]:
        return
    _status["running"] = True

    def loop():
        while True:
            time.sleep(SYNC_INTERVAL)
            s = load_settings()
            if s.get("sheet_links") and s.get("apps_script_url"):
                run_sync(client, mappers)

    threading.Thread(target=loop, daemon=True, name="sheets-sync").start()
