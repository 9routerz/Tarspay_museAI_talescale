# Tarspay Project Structure

Code is working perfect — do not move the root files. The backend expects
them exactly here (imports, .env, sheets_settings.json, frontend path,
scheduled task run_backend.bat).

## Root (live backend — do not move)
- main.py               Backend server (run this / run.bat)
- tarspay_client.py     Tarspay login + live data client
- sheets_sync.py        Google Sheets 60-second sync engine
- sheets_settings.json  Saved sheet links + Apps Script URL/token (secret)
- .env                  Tarspay credentials (secret, never share/screenshot)
- run.bat               Run backend manually (with pause)
- run_backend.bat       Run backend via scheduled task TarspayBackend
- backend.log           Live backend log

## Subfolders
- frontend/index.html   Dashboard (wallets, Daily Statement, Add sheet)
- apps-script/          Google Apps Script code (deployed as Tarspay Sheets Sync)
- tools/                Helper/test scripts (add_sheet, sync_test, inspect_*, test_endpoints)
- docs/                 README
- logs/                 Old logs and inspection outputs
- config/               .env.example template (blank)

## Rules in effect
- Only Online-status sheet rows are updated
- 01 and 03 number prefixes are the same account
- Limit Remaining is comma-formatted, % Used beside it
- Sync runs every 60 seconds for all saved client sheets
