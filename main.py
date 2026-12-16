#!/usr/bin/env python3
"""
Your Python backend.

Frontend calls this, this logs in to Tarspay (or uses your token),
fetches LIVE data on every call, and returns clean JSON instantly.

    python3 main.py                 # http://127.0.0.1:8000
    MOCK=1 python3 main.py          # sample data, no Tarspay call

Endpoints for your frontend:
    GET /api/wallets
    GET /api/daily-statement
    GET /api/statistics
    GET /api/wallet-statistics
    GET /api/account
    GET /health

No pip installs needed - Python standard library only.
Secrets live in .env on this machine (see .env.example). Never commit .env.
"""

import base64
import hmac
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import sheets_sync
from tarspay_client import MAPPERS, TarspayClient, TarspayError

# --- tiny .env loader (KEY=value lines) ---
_env_file = Path(__file__).with_name(".env")
if _env_file.exists():
    for line in _env_file.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))

PORT = int(os.environ.get("PORT", "8000"))
HOST = os.environ.get("HOST", "127.0.0.1")
CORS_ORIGIN = os.environ.get("CORS_ORIGIN", "*")  # set to your site in production
API_KEY = os.environ.get("BACKEND_API_KEY", "")  # optional X-API-Key check
# Optional dashboard password (set on Render; unset on PC = no change).
DASHBOARD_USER = os.environ.get("DASHBOARD_USER", "zain")
DASHBOARD_PASSWORD = os.environ.get("DASHBOARD_PASSWORD", "")

client = TarspayClient()

ROUTES = {
    "/api/wallets": "wallets",
    "/api/daily-statement": "daily_statement",
    "/api/statistics": "statistics",
    "/api/wallet-statistics": "wallet_statistics",
    "/api/account": "account",
}

FRONTEND = Path(__file__).with_name("frontend") / "index.html"


class Handler(BaseHTTPRequestHandler):
    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", CORS_ORIGIN)
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-API-Key")

    def _json(self, code, obj):
        data = json.dumps(obj).encode()
        self.send_response(code)
        self._cors()
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.end_headers()

    def _dashboard_authorized(self):
        if not DASHBOARD_PASSWORD:
            return True
        auth = self.headers.get("Authorization", "")
        if not auth.startswith("Basic "):
            return False
        try:
            user, _, password = base64.b64decode(auth[6:]).decode().partition(":")
        except Exception:
            return False
        return hmac.compare_digest(user, DASHBOARD_USER) and hmac.compare_digest(
            password, DASHBOARD_PASSWORD
        )

    def _require_dashboard_auth(self):
        if self._dashboard_authorized():
            return True
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="Tarspay Dashboard"')
        self.send_header("Content-Length", "0")
        self.end_headers()
        return False

    def _authorized(self):
        return not API_KEY or self.headers.get("X-API-Key") == API_KEY

    def do_POST(self):
        if not self._require_dashboard_auth():
            return
        path = self.path.split("?")[0]
        if path not in ("/api/sheets/settings", "/api/sheets/sync-now"):
            return self._json(404, {"error": "not found"})
        if not self._authorized():
            return self._json(401, {"error": "missing or wrong X-API-Key"})
        length = int(self.headers.get("Content-Length") or 0)
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except Exception:
            return self._json(400, {"error": "invalid JSON body"})
        if path == "/api/sheets/settings":
            sheets_sync.save_settings(body)
            return self._json(200, sheets_sync.public_settings())
        return self._json(200, sheets_sync.run_sync(client, MAPPERS))

    def do_GET(self):
        path = self.path.split("?")[0]
        if path != "/health" and not self._require_dashboard_auth():
            return
        if path == "/api/sheets/settings":
            if not self._authorized():
                return self._json(401, {"error": "missing or wrong X-API-Key"})
            return self._json(200, sheets_sync.public_settings())
        if path == "/health":
            return self._json(200, {"ok": True, "mock": client.mock})
        if path in ("/", "/index.html") and FRONTEND.exists():
            data = FRONTEND.read_bytes()
            self.send_response(200)
            self._cors()
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            return self.wfile.write(data)
        key = ROUTES.get(path)
        if not key:
            return self._json(404, {"error": "not found", "routes": list(ROUTES)})
        if API_KEY and self.headers.get("X-API-Key") != API_KEY:
            return self._json(401, {"error": "missing or wrong X-API-Key"})
        try:
            raw = client.fetch(key)  # live Tarspay call, every request
            result = MAPPERS[key](raw)
            # Add client sheet reference (e.g. Waqar JC-B) to each row.
            for row in result.get("wallets", []) + result.get("records", []):
                row["sheet_name"] = sheets_sync.sheet_name_for(row.get("wallet_number"))
                # Sheet Total Limit if matched; blank/unmatched = default 2M.
                total = sheets_sync.total_limit_for(row.get("wallet_number")) or 2000000
                if total:
                    received = float(row.get("received_this_month") or 0)
                    row["total_limit"] = total
                    row["monthly_limit"] = total
                    row["remaining_limit_this_month"] = total - received
                    row["percent_used"] = round(received / total * 100, 1) if total else None
            return self._json(200, result)
        except TarspayError as e:
            return self._json(502, {"error": str(e)})
        except Exception as e:
            return self._json(500, {"error": f"backend error: {e}"})

    def log_message(self, fmt, *args):
        print(f"{self.address_string()} {fmt % args}")


if __name__ == "__main__":
    print(f"Backend running: http://{HOST}:{PORT}  mock={client.mock}")
    print("Frontend example: open the URL above in your browser")
    sheets_sync.start_background_sync(client, MAPPERS)  # pushes limits to Google Sheets every 60s
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
