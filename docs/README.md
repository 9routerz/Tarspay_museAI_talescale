# Tarspay Python Backend

Your frontend calls this Python backend. The backend logs in to Tarspay,
fetches **live** data on every call, and returns clean JSON instantly.

```
Frontend  --GET /api/wallets-->  Python backend  --POST walletList-->  Tarspay
          <-- JSON ------------                  <-- JSON -------------
```

No pip installs. Python 3.10+ standard library only.

## Run

```bash
# 1) test with sample data first
MOCK=1 python3 main.py
# open http://127.0.0.1:8000  (frontend example)
# API:  http://127.0.0.1:8000/api/wallets

# 2) live: copy .env.example to .env, fill it, then
python3 main.py
```

Windows: use `py main.py` and set mock with `set MOCK=1` first.

## Your API (what the frontend calls)

| Endpoint | Returns |
|---|---|
| `GET /api/wallets` | wallet_number, wallet_type, status, received_this_month, remaining_limit_this_month, monthly_limit + summary |
| `GET /api/daily-statement` | date, wallet_number, wallet_type, received, paid_out |
| `GET /api/statistics` | received, paid_out, total_amount, total_count, total_fee |
| `GET /api/wallet-statistics` | paged records (fields TBD, capture was empty) |
| `GET /api/account` | display_name, currency PKR, timezone, GA bound |
| `GET /health` | `{"ok": true}` |

Frontend example is in `frontend/index.html` — it fetches `/api/wallets`
and renders the table, auto-refreshing every 60 seconds. Copy that fetch
pattern into your own website; set `API_BASE` to the backend URL if the
frontend is hosted elsewhere, and set `CORS_ORIGIN` in `.env` to your
site's origin.

## Auth: two modes

**Token mode (start here).** DevTools → `walletList` request → Request
Headers: find the auth header name (`Authorization`, `Cookie`, or custom).
Put the name and value into your `.env` as `TARSPAY_AUTH_HEADER_NAME` /
`TARSPAY_AUTH_HEADER_VALUE`. The value stays on your machine. When the
token expires, paste a fresh one.

**Auto-login mode (fully automatic).** Capture the login request in
DevTools (URL + payload field names + where the token is in the
response), fill `TARSPAY_LOGIN_URL`, `TARSPAY_LOGIN_PAYLOAD`,
`TARSPAY_TOKEN_PATH`, plus your username/password/GA secret in `.env`.
The backend then logs in itself, generates the Google Authenticator
code itself, and re-logs-in automatically when the session expires.

## Still needed from DevTools to go live

1. `walletList` **Payload** field names (Payload tab screenshot)
2. **Request Headers** names — `Authorization` or `Cookie`? (values blurred)
3. **Login request** URL + payload field names + token location in response

## Security notes

- `.env` holds your password / GA secret / token. Keep it only on your
  PC/server, never in git, never send it to anyone (including Muse).
- Do not expose this backend publicly without protection: anyone who can
  call `/api/wallets` sees your wallet numbers and limits. Keep
  `HOST=127.0.0.1`, or put your own login / `BACKEND_API_KEY` in front.
  Note a key inside public frontend JavaScript is visible to visitors —
  for a public website, gate the data behind your users' login session
  on the backend instead.
- This uses Tarspay's internal dashboard API, not a public API. It may
  change without notice, and automated access may conflict with
  Tarspay's terms — the account risk is yours to judge.
