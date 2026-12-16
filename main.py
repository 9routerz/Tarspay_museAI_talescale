#!/usr/bin/env python3
"""
Your Python backend.

Frontend calls this, this logs in to Tarspay (or uses your token),
fetches LIVE data on every call, and returns clean JSON instantly.

    python3 main.py                 # http://127.0.0.1:8000
    MOCK=1 python3 main.py          # sample data, no Tarspay call

Endpoints for your frontend:
    GET /login                 (frontend login page)
    POST /api/login            (username/password -> session cookie)
    POST /api/logout
    GET /api/wallets
    GET /api/daily-statement
    GET /api/statistics
    GET /api/wallet-statistics
    GET /api/account
    GET /health

No pip installs needed - Python standard library only.
Secrets live in .env on this machine (see .env.example). Never commit .env.
"""

import hashlib
import hmac
import json
import os
import secrets
import time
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
# Dashboard login (set on Render; unset on PC = login page bypassed locally).
# The frontend shows a proper login page at /login instead of a browser popup.
DASHBOARD_USER = os.environ.get("DASHBOARD_USER", "zain")
DASHBOARD_PASSWORD = os.environ.get("DASHBOARD_PASSWORD", "")
SESSION_SECRET = os.environ.get("SESSION_SECRET", "")
SESSION_COOKIE = "tarspay_session"
SESSION_TTL_SECONDS = 7 * 24 * 60 * 60  # stay logged in for 7 days
_active_sessions = {}  # session id -> expiry epoch; logout/restart clears it

client = TarspayClient()

ROUTES = {
    "/api/wallets": "wallets",
    "/api/daily-statement": "daily_statement",
    "/api/statistics": "statistics",
    "/api/wallet-statistics": "wallet_statistics",
    "/api/account": "account",
}

FRONTEND_DIR = Path(__file__).with_name("frontend")
FRONTEND = FRONTEND_DIR / "index.html"
LOGIN_PAGE = FRONTEND_DIR / "login.html"

# Public PWA files (installable mobile app). No private data in these,
# so they are served before login - the login page needs them too.
STATIC_FILES = {
    "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
    "/sw.js": ("sw.js", "text/javascript; charset=utf-8"),
    "/pwa.js": ("pwa.js", "text/javascript; charset=utf-8"),
    "/icons/icon-192.png": ("icons/icon-192.png", "image/png"),
    "/icons/icon-512.png": ("icons/icon-512.png", "image/png"),
    "/icons/maskable-512.png": ("icons/maskable-512.png", "image/png"),
    "/icons/apple-touch-icon.png": ("icons/apple-touch-icon.png", "image/png"),
    "/favicon.ico": ("icons/icon-192.png", "image/png"),
}


class Handler(BaseHTTPRequestHandler):
    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", CORS_ORIGIN)
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-API-Key")

    def _json(self, code, obj, headers=None):
        data = json.dumps(obj).encode()
        self.send_response(code)
        self._cors()
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(data)

    def _redirect(self, location, headers=None):
        self.send_response(302)
        self.send_header("Location", location)
        self.send_header("Content-Length", "0")
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()

    def _html_file(self, path):
        data = path.read_bytes()
        self.send_response(200)
        self._cors()
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        return self.wfile.write(data)

    def _static_file(self, path):
        filename, content_type = STATIC_FILES[path]
        file_path = FRONTEND_DIR / filename
        if not file_path.exists():
            return self._json(404, {"error": "not found"})
        data = file_path.read_bytes()
        self.send_response(200)
        self._cors()
        self.send_header("Content-Type", content_type)
        if path in ("/sw.js", "/manifest.webmanifest", "/pwa.js"):
            self.send_header("Cache-Control", "no-cache")
        else:
            self.send_header("Cache-Control", "public, max-age=604800")
        if path == "/sw.js":
            self.send_header("Service-Worker-Allowed", "/")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        return self.wfile.write(data)

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.end_headers()

    # --- frontend login session ---
    def _session_secret(self):
        return (SESSION_SECRET or f"{DASHBOARD_USER}:{DASHBOARD_PASSWORD}").encode()

    def _make_session(self):
        expiry = int(time.time()) + SESSION_TTL_SECONDS
        session_id = secrets.token_hex(16)
        payload = f"{DASHBOARD_USER}.{expiry}.{session_id}"
        signature = hmac.new(
            self._session_secret(), payload.encode(), hashlib.sha256
        ).hexdigest()
        _active_sessions[session_id] = expiry
        return f"{payload}.{signature}"

    def _cookie_value(self, name):
        for part in self.headers.get("Cookie", "").split(";"):
            key, _, value = part.strip().partition("=")
            if key == name:
                return value
        return ""

    def _session_id_from_cookie(self):
        value = self._cookie_value(SESSION_COOKIE)
        try:
            user, expiry, session_id, signature = value.rsplit(".", 3)
            expiry = int(expiry)
        except Exception:
            return ""
        payload = f"{user}.{expiry}.{session_id}"
        expected = hmac.new(
            self._session_secret(), payload.encode(), hashlib.sha256
        ).hexdigest()
        if not hmac.compare_digest(user, DASHBOARD_USER):
            return ""
        if not hmac.compare_digest(signature, expected):
            return ""
        if expiry <= int(time.time()):
            _active_sessions.pop(session_id, None)
            return ""
        if _active_sessions.get(session_id, 0) <= int(time.time()):
            return ""
        return session_id

    def _session_cookie_header(self, value, max_age):
        secure = "; Secure" if self.headers.get("X-Forwarded-Proto") == "https" else ""
        return (
            f"{SESSION_COOKIE}={value}; Path=/; Max-Age={max_age}; "
            f"HttpOnly; SameSite=Lax{secure}"
        )

    def _dashboard_authorized(self):
        if not DASHBOARD_PASSWORD:
            return True
        # Only the frontend-login session cookie counts. Browser-cached
        # Basic Auth credentials from the old popup must NOT log the user
        # back in after Logout (that made Logout appear broken).
        return bool(self._session_id_from_cookie())

    def _require_dashboard_auth(self):
        if self._dashboard_authorized():
            return True
        path = self.path.split("?")[0]
        if path.startswith("/api/"):
            self._json(401, {"error": "login required"})
        else:
            self._redirect("/login")
        return False

    def _read_json_body(self):
        length = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(length) or b"{}")

    def _authorized(self):
        return not API_KEY or self.headers.get("X-API-Key") == API_KEY

    def do_POST(self):
        path = self.path.split("?")[0]
        if path == "/api/login":
            try:
                body = self._read_json_body()
            except Exception:
                return self._json(400, {"error": "invalid JSON body"})
            if not DASHBOARD_PASSWORD:
                return self._json(200, {"ok": True, "login_required": False})
            user = str(body.get("username") or "")
            password = str(body.get("password") or "")
            if hmac.compare_digest(user, DASHBOARD_USER) and hmac.compare_digest(
                password, DASHBOARD_PASSWORD
            ):
                cookie = self._session_cookie_header(
                    self._make_session(), SESSION_TTL_SECONDS
                )
                return self._json(
                    200, {"ok": True}, headers={"Set-Cookie": cookie}
                )
            time.sleep(0.5)  # slow down password guessing
            return self._json(401, {"error": "Wrong username or password."})
        if path == "/api/logout":
            session_id = self._session_id_from_cookie()
            if session_id:
                _active_sessions.pop(session_id, None)
            cookie = self._session_cookie_header("", 0)
            return self._json(200, {"ok": True}, headers={"Set-Cookie": cookie})
        if not self._require_dashboard_auth():
            return
        if path not in ("/api/sheets/settings", "/api/sheets/sync-now"):
            return self._json(404, {"error": "not found"})
        if not self._authorized():
            return self._json(401, {"error": "missing or wrong X-API-Key"})
        try:
            body = self._read_json_body()
        except Exception:
            return self._json(400, {"error": "invalid JSON body"})
        if path == "/api/sheets/settings":
            sheets_sync.save_settings(body)
            return self._json(200, sheets_sync.public_settings())
        return self._json(200, sheets_sync.run_sync(client, MAPPERS))

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/health":
            return self._json(200, {"ok": True, "mock": client.mock})
        if path in STATIC_FILES:
            return self._static_file(path)
        if path in ("/login", "/login.html"):
            if self._dashboard_authorized():
                return self._redirect("/")
            if LOGIN_PAGE.exists():
                return self._html_file(LOGIN_PAGE)
            return self._json(404, {"error": "login page not found"})
        if not self._require_dashboard_auth():
            return
        if path == "/api/sheets/settings":
            if not self._authorized():
                return self._json(401, {"error": "missing or wrong X-API-Key"})
            return self._json(200, sheets_sync.public_settings())
        if path in ("/", "/index.html") and FRONTEND.exists():
            return self._html_file(FRONTEND)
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
