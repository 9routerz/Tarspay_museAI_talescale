"""
Tarspay client: login + live data fetch + clean JSON mapping.

Everything secret comes from environment variables / .env on YOUR machine:
username, password, Google Authenticator secret, or a pasted token/cookie.
Nothing secret is hard-coded, and nothing is sent anywhere except
supply.tarspay.com itself.

Two auth modes:
  1. Token mode (works first): set TARSPAY_AUTH_HEADER_NAME and
     TARSPAY_AUTH_HEADER_VALUE in .env (copy the header from your browser
     DevTools into YOUR .env only - never send the value to anyone).
  2. Auto-login mode: set TARSPAY_USERNAME / TARSPAY_PASSWORD /
     TARSPAY_GA_SECRET plus the login endpoint details captured from
     DevTools (URL + payload field names). The client logs in, generates
     the GA code itself, extracts the token, and re-logs-in when the
     session expires.
"""

import base64
import hashlib
import hmac
import json
import os
import struct
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

BASE = os.environ.get("TARSPAY_BASE_URL", "https://supply.tarspay.com").rstrip("/")

ENDPOINTS = {
    "wallets": "/api/supply/walletList",
    "daily_statement": "/api/supply/pk/dailyStatement",
    "statistics": "/api/supply/supplyStatistics",
    "wallet_statistics": "/api/supply/walletStatisticsPage",
    "account": "/api/supply/detail",
}

# Payload templates (JSON). Confirm field names in DevTools -> Payload tab,
# then adjust in .env, e.g. TARSPAY_PAYLOAD_WALLETS={"pageNumber":1}
# Placeholders available: {today} = YYYY-MM-DD
# Date formats confirmed from the site bundle (2026-12-16):
# dailyStatement wants startDate/endDate as YYYY-MM-DD,
# statistics endpoints want them as YYYYMMDD.
DEFAULT_PAYLOADS = {
    "wallets": {},
    "daily_statement": {
        "startDate": "{month_start}",
        "endDate": "{today}",
        "pageNumber": 1,
        "pageSize": 20,
    },
    "statistics": {"startDate": "{month_start_compact}", "endDate": "{today_compact}"},
    "wallet_statistics": {
        "pageSize": 10,
        "pageNumber": 1,
        "startDate": "{month_start_compact}",
        "endDate": "{today_compact}",
    },
    "account": {},
}


def _env_json(name, default):
    raw = os.environ.get(name)
    if not raw:
        return default
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return default


def totp_code(secret_b32, at=None):
    """Google Authenticator 6-digit code, stdlib only."""
    key = base64.b32decode(secret_b32.replace(" ", "").upper())
    counter = int(at or time.time()) // 30
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    code = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return f"{code % 1_000_000:06d}"


def _dig(obj, path):
    """Read a dotted path like 'data.token' from nested dicts."""
    cur = obj
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


class TarspayError(RuntimeError):
    pass


class TarspayClient:
    def __init__(self):
        self._token = None
        self._lock = threading.Lock()
        self.mock = os.environ.get("MOCK", "") == "1"

    # ---------- low level ----------
    def _request(self, url, payload, extra_headers=None, method="POST"):
        headers = {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "Mozilla/5.0",
            "Origin": BASE,
            "Referer": BASE + "/",
        }
        if extra_headers:
            headers.update(extra_headers)
        body = json.dumps(payload).encode() if payload is not None else None
        req = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                return json.loads(resp.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as e:
            text = e.read().decode("utf-8", "replace")[:300]
            raise TarspayError(f"HTTP {e.code} from {url}: {text}") from e
        except urllib.error.URLError as e:
            raise TarspayError(f"Cannot reach {url}: {e.reason}") from e

    def _auth_headers(self):
        # Confirmed from the site's own JS bundle (2026-12-16):
        # header "iToken: <token>" plus "countryCode: pk".
        name = os.environ.get("TARSPAY_AUTH_HEADER_NAME", "iToken")
        headers = {"countryCode": os.environ.get("TARSPAY_COUNTRY_CODE", "pk")}
        value = os.environ.get("TARSPAY_AUTH_HEADER_VALUE")
        if value:
            headers[name] = value
            return headers
        if self._token:
            prefix = os.environ.get("TARSPAY_AUTH_HEADER_PREFIX", "")
            if prefix and not prefix.endswith(" "):
                prefix += " "
            headers[name] = f"{prefix}{self._token}"
        return headers

    # ---------- login ----------
    def login(self):
        """Auto-login, confirmed from the site's own JS bundle (2026-12-16).

        Step 1: POST /api/anon/auth/validate
                {"loginUserName": base64(username), "password": base64(password)}
                -> data.loginToken, data.hasBindGa
        Step 2: POST /api/anon/auth/gaCode/verify
                {"loginToken": ..., "gaCode": "123456"}
                -> data.iToken  (sent later as header "iToken")
        Only TARSPAY_USERNAME / TARSPAY_PASSWORD / TARSPAY_GA_SECRET
        are needed in .env.
        """
        username = os.environ.get("TARSPAY_USERNAME")
        password = os.environ.get("TARSPAY_PASSWORD")
        ga_secret = os.environ.get("TARSPAY_GA_SECRET", "")
        if not (username and password):
            raise TarspayError(
                "Auto-login not configured. Set TARSPAY_USERNAME, "
                "TARSPAY_PASSWORD, TARSPAY_GA_SECRET in .env."
            )
        step1 = self._request(
            BASE + "/api/anon/auth/validate",
            {
                "loginUserName": base64.b64encode(username.encode()).decode(),
                "password": base64.b64encode(password.encode()).decode(),
            },
        )
        if step1.get("code") != 0:
            raise TarspayError(
                f"Login step 1 failed: code={step1.get('code')} msg={step1.get('msg')}"
            )
        data = step1.get("data") or {}
        login_token = data.get("loginToken")
        if not login_token:
            raise TarspayError(f"Login step 1: no loginToken in response keys {list(data)}")
        if data.get("needChangePwd"):
            raise TarspayError("Tarspay asks to change password first - do it on the website.")
        if not ga_secret:
            raise TarspayError("TARSPAY_GA_SECRET missing in .env - needed for GA verify step.")
        step2 = self._request(
            BASE + "/api/anon/auth/gaCode/verify",
            {"loginToken": login_token, "gaCode": totp_code(ga_secret)},
        )
        if step2.get("code") != 0:
            raise TarspayError(
                f"GA verify failed: code={step2.get('code')} msg={step2.get('msg')}"
            )
        data2 = step2.get("data") or {}
        token = data2.get("iToken") or data2.get("itoken")
        if not token:
            raise TarspayError(f"GA verify: no iToken in response keys {list(data2)}")
        self._token = token
        return True

    def _ensure_auth(self):
        if os.environ.get("TARSPAY_AUTH_HEADER_VALUE"):
            return  # token mode
        if not self._token:
            self.login()

    # ---------- data ----------
    def fetch(self, key):
        """Live fetch from Tarspay, every call. Re-logins once on auth failure."""
        if self.mock:
            return MOCK_DATA[key]
        payload = _env_json(
            f"TARSPAY_PAYLOAD_{key.upper()}", DEFAULT_PAYLOADS[key]
        )
        now = datetime.now()
        payload = json.loads(
            json.dumps(payload)
            .replace("{today}", now.strftime("%Y-%m-%d"))
            .replace("{month_start}", now.strftime("%Y-%m-01"))
            .replace("{today_compact}", now.strftime("%Y%m%d"))
            .replace("{month_start_compact}", now.strftime("%Y%m01"))
        )
        url = BASE + ENDPOINTS[key]
        method = "GET" if key == "account" else "POST"  # detail is GET in the bundle
        if method == "GET":
            payload = None
        with self._lock:
            self._ensure_auth()
            result = self._request(url, payload, self._auth_headers(), method=method)
            if result.get("code") != 0 and not os.environ.get(
                "TARSPAY_AUTH_HEADER_VALUE"
            ):
                # session probably expired -> login again, retry once
                self._token = None
                self.login()
                result = self._request(url, payload, self._auth_headers(), method=method)
        if result.get("code") != 0:
            raise TarspayError(
                f"Tarspay error: code={result.get('code')} msg={result.get('msg')}"
            )
        return result


# ---------- clean JSON mapping ----------
def _iso(epoch):
    try:
        return datetime.fromtimestamp(int(epoch), tz=timezone.utc).isoformat()
    except Exception:
        return None


def _amount(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def map_wallets(raw):
    data = raw.get("data") or {}
    wallets = []
    for w in data.get("list") or []:
        state = w.get("cloudState")
        wallets.append(
            {
                "wallet_number": w.get("walletId"),
                "wallet_type": w.get("payWay"),
                "status": "Online" if state == 1 else f"Unknown({state})",
                "status_code": state,
                "status_since": _iso(w.get("cloudStateChangedAt")),
                "received_this_month": w.get("monthlyDepositUsed"),
                "remaining_limit_this_month": w.get("monthlyDepositRemaining"),
                "monthly_limit": (w.get("monthlyDepositUsed") or 0)
                + (w.get("monthlyDepositRemaining") or 0),
            }
        )
    return {
        "wallets": wallets,
        "summary": {
            "total": data.get("total"),
            "online": data.get("online"),
            "offline": data.get("offline"),
            "logging_in": data.get("loggingIn"),
        },
        "fetched_at": datetime.now(timezone.utc).isoformat(),
    }


def map_daily_statement(raw):
    data = raw.get("data") or {}
    return {
        "records": [
            {
                "date": r.get("date"),
                "wallet_number": r.get("walletId"),
                "wallet_type": r.get("payWay"),
                "received": _amount(r.get("payInAmount")),
                "paid_out": _amount(r.get("payOutAmount")),
            }
            for r in data.get("records") or []
        ],
        "page_number": data.get("pageNumber"),
        "page_size": data.get("pageSize"),
        "total": data.get("total"),
        "fetched_at": datetime.now(timezone.utc).isoformat(),
    }


def map_statistics(raw):
    d = raw.get("data") or {}
    return {
        "received": _amount(d.get("payInAmount")),
        "paid_out": _amount(d.get("payOutAmount")),
        "total_amount": _amount(d.get("totalAmount")),
        "total_count": d.get("totalCount"),
        "total_fee": _amount(d.get("totalFee")),
        "fetched_at": datetime.now(timezone.utc).isoformat(),
    }


def map_wallet_statistics(raw):
    d = raw.get("data") or {}
    return {
        "records": d.get("records") or [],
        "page_number": d.get("current"),
        "page_size": d.get("size"),
        "total": d.get("total"),
        "pages": d.get("pages"),
        "fetched_at": datetime.now(timezone.utc).isoformat(),
    }


def map_account(raw):
    d = raw.get("data") or {}
    return {
        "display_name": d.get("displayName"),
        "supply_name": d.get("supplyName"),
        "email": d.get("email"),
        "country_code": d.get("countryCode"),
        "currency": d.get("currencyUnit"),
        "timezone": d.get("timeZone"),
        "google_authenticator_bound": d.get("hasBindGa"),
        "fetched_at": datetime.now(timezone.utc).isoformat(),
    }


MAPPERS = {
    "wallets": map_wallets,
    "daily_statement": map_daily_statement,
    "statistics": map_statistics,
    "wallet_statistics": map_wallet_statistics,
    "account": map_account,
}

# Masked sample data for MOCK=1 testing (no Tarspay call, no real numbers)
MOCK_DATA = {
    "wallets": {
        "code": 0,
        "data": {
            "list": [
                {
                    "cloudState": 1,
                    "cloudStateChangedAt": 1797246017,
                    "id": 7507,
                    "monthlyDepositRemaining": 423,
                    "monthlyDepositUsed": 1999577,
                    "payWay": "jazzcash",
                    "walletId": "*******6624",
                },
                {
                    "cloudState": 1,
                    "cloudStateChangedAt": 1797336747,
                    "id": 7614,
                    "monthlyDepositRemaining": 1492302,
                    "monthlyDepositUsed": 507698,
                    "payWay": "jazzcash",
                    "walletId": "*******0099",
                },
            ],
            "loggingIn": 0,
            "offline": 0,
            "online": 2,
            "ownedCount": 2,
            "serverTime": 1797417091,
            "total": 2,
        },
        "msg": "SUCCESS",
    },
    "daily_statement": {
        "code": 0,
        "data": {
            "hasCards": True,
            "pageNumber": 1,
            "pageSize": 20,
            "records": [
                {
                    "date": "2026-12-16",
                    "payInAmount": "556053.54",
                    "payOutAmount": "273981.00",
                    "payWay": "jazzcash",
                    "walletId": "*******6624",
                }
            ],
            "total": 1,
        },
        "msg": "SUCCESS",
    },
    "statistics": {
        "code": 0,
        "data": {
            "payInAmount": "0",
            "payOutAmount": "0",
            "totalAmount": "0",
            "totalCount": 0,
            "totalFee": "0",
        },
        "msg": "SUCCESS",
    },
    "wallet_statistics": {
        "code": 0,
        "data": {
            "current": 1,
            "pages": 0,
            "records": [],
            "size": 20,
            "total": 0,
        },
        "msg": "SUCCESS",
    },
    "account": {
        "code": 0,
        "data": {
            "countryCode": "pk",
            "currencyUnit": "PKR",
            "displayName": "C9",
            "email": "z***@example.com",
            "hasBindGa": True,
            "supplyName": "C9",
            "timeZone": "Asia/Karachi",
        },
        "msg": "SUCCESS",
    },
}
