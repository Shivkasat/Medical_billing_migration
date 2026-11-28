# RUN_LOCAL: how to run the cloud app and the desktop product

Written in the docs step (24 Nov 2026) by collecting commands from existing files; every source is named. **Nothing here was executed in the docs step.**
Status words: **UNVERIFIED** = copied from the source, not run by the assistant for this document; **sandbox-only** = the source itself says it was run only in the assistant's Linux sandbox.
In the docs step the assistant only checked that the files and modules named below exist in the repo (listed at the end). Windows was never used by the assistant.
All commands are PowerShell on Windows unless stated. `<repo>` is the folder that holds `backend/`, `frontend/`, `docs/`.

## A. Cloud (the hosted SaaS) on your PC, development: UNVERIFIED
Source: `backend/README.md` (sections Run, 2 and 1p), `frontend/README.md`.
Folder: `<repo>\backend` for the backend, `<repo>\frontend` for the frontend. Needs Python, PostgreSQL (or `DATABASE_URL=sqlite:///./dev.db` for a health check only), Node.js 20+.
```powershell
cd <repo>\backend
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt -r requirements-dev.txt
copy .env.example .env          # fill SECRET_KEY, DATABASE_URL, APP_ENV=development
uvicorn app.main:app --reload --port 8000     # http://localhost:8000/healthz
```
Frontend with hot reload (backend must already run on 8000): `cd <repo>\frontend ; npm install ; npm run dev` -> http://localhost:5173.
Whole app from one port (no Vite): `cd <repo>\frontend ; npm install ; npm run build ; cd ..\backend ; uvicorn app.main:app --port 8000`.
Migrations (Alembic lives in `backend/`): see `backend/README.md` section 1s. Take a backup first. Command order there is not repeated here.

## B. Cloud-style one-click launcher (development / single counter): UNVERIFIED
Source: `run_offline.ps1`, `run_offline.bat`, `backend/README.md` section 1q. Folder: repo root. The README says it was **not run** (no PowerShell in the sandbox).
```powershell
cd <repo>
.\run_offline.bat                 # or:  .\run_offline.ps1   (options -Port 9000, -Lan, -ForceBuild, -SkipBuild)
```
It builds `frontend\dist` if needed and starts one uvicorn on 127.0.0.1:8000. It does not create or migrate the database. First run stops after creating `backend\.env`; fill it and run again.

## C. Cloud on a hosting platform: UNVERIFIED
Source: `Procfile`: `web: cd backend && uvicorn app.main:app --host 0.0.0.0 --port $PORT --workers 4` and `worker: cd backend && python -m app.worker`. The README says the web command ran with `sh` in the sandbox (sandbox-only); no real platform was used.

## D. Desktop product (single / lan_server / sync)
### D1. Console run, no Windows service: UNVERIFIED
Source: `backend/app/serve.py` docstring and `backend/README.md` 1q-2. Folder: `<repo>\backend`. Ports are proposals (8470 single / sync, 8443 lan_server); override with `MEDVERSE_PORT`. `lan_server` needs `MEDVERSE_TLS_CERT` and `MEDVERSE_TLS_KEY`. `DEPLOY_MODE=cloud` is refused here on purpose.
```powershell
cd <repo>\backend
$env:DEPLOY_MODE="single"        # single | lan_server | sync
python -m app.serve              # needs an existing database (DATABASE_URL or the desktop settings)
```
Full desktop stack (PostgreSQL + migrate with backup + web server + jobs) in a console: `DEPLOY_MODE=single MEDVERSE_PG_BIN=<pg bin> python -m app.desktop.medverse_service run --console` (Ctrl+C stops it). `status` and `stop` use the same module. (sandbox-only for Linux; Windows UNVERIFIED)
Dev stack script with PostgreSQL 16 zip binaries: `cd <repo>\backend ; powershell -ExecutionPolicy Bypass -File .\scripts\dev_local_stack.ps1 -PgBin "<PGBIN>" -Fresh` (UNVERIFIED; Windows NOT RUN, Test 1 in [PENDING_MANUAL_TESTS.md](../status/PENDING_MANUAL_TESTS.md)).

### D2. As a Windows service + launcher window: UNVERIFIED
Source: `backend/README.md` 1q-2; Windows NOT RUN (Test 5 and 6). Administrator PowerShell; project NOT under `C:\Users`; Python installed for all users; PostgreSQL 16 zip unzipped; WinSW exe downloaded. Folder: `<repo>\backend`.
```powershell
.\scripts\service\medverse_service.ps1 -Action install -WinSwExe C:\tools\WinSW-x64.exe -PgBin C:\pgsql\pgsql\bin    # -Mode single|lan_server|sync
.\scripts\service\medverse_service.ps1 -Action start       # also: status | restart | stop | uninstall (uninstall keeps shop data)
.\.venv\Scripts\python.exe -m pip install -r requirements-desktop.txt      # normal user
.\.venv\Scripts\python.exe -m app.desktop.launcher                         # waits for the service, then opens the window
```
Settings for a desktop install: `backend/medverse.env.example` (non-secret; `DEPLOY_MODE` must be a real environment variable).

### D3. Windows installer: UNVERIFIED
Build and VM test steps are in `installer/README.md` and Test 10 of [PENDING_MANUAL_TESTS.md](../status/PENDING_MANUAL_TESTS.md). Never built or run by the assistant.

### D4. The Sync page and the housekeeping interval (S5e): UNVERIFIED on Windows
Desktop bundle, owner signed in: top bar **Sync** (`/sync`). It needs the desktop built with `npm run build:desktop` in `<repo>\frontend` (the cloud bundle does not contain it; checked by searching the cloud build for `api/sync`). The page calls `/api/sync/*` (backend `sync` mode). The housekeeping run (sweep + ledger check, reports only) happens every 24 h; change it with the environment variable `MEDVERSE_SYNC_MAINTENANCE_SECONDS` (0 = off), for example `$env:MEDVERSE_SYNC_MAINTENANCE_SECONDS="600"` before starting the service for a quick test. Sources: `backend/app/sync/factory.py`, `frontend/src/pages/SyncPage.tsx`. Test 19 in [PENDING_MANUAL_TESTS.md](../status/PENDING_MANUAL_TESTS.md).

## E. Satellite projects (each from its own folder)
- **Licence server**, tests: `cd <repo>\license-server ; pip install -r requirements-dev.txt ; python -m pytest`. Run locally: the command block in `license-server/README.md` ("Run it locally"; serves http://127.0.0.1:8480). UNVERIFIED
- **Sync server**, tests: `cd <repo>\sync-server ; pip install -r requirements-dev.txt ; python -m pytest`. Run: `set SYNC_DATABASE_URL=...` and `set SYNC_DEVICE_KEYS_FILE=keys\license_public_keys.json`, then `python -m sync_server.cli migrate`, then `uvicorn sync_server.main:app_factory --factory --port 8490` (source: `sync-server/README.md`). UNVERIFIED
- **Cloud gateway**, tests: `cd <repo>\cloud-gateway ; pip install -r requirements-dev.txt ; python -m pytest`. Run locally: `GATEWAY_ENV=dev GATEWAY_DATABASE_URL=sqlite:///gateway.db GATEWAY_PUBLIC_KEYS_FILE=<dev key file> python -m cloud_gateway serve` (source: `cloud-gateway/README.md`; shell syntax is bash, use `$env:` in PowerShell). UNVERIFIED

## F. Tests of the main backend: UNVERIFIED
`cd <repo>\backend ; pytest` (the README quotes counts per step; current counts live only in [PROGRESS.md](../status/PROGRESS.md) and [TEST_MATRIX.md](../testing/TEST_MATRIX.md)). Real-PostgreSQL files need `MEDVERSE_TEST_PG_BIN=<pg bin>` and a non-root user (not on Windows).

## Paths checked to exist in this repo (only that; not that the commands work)
`backend/app/main.py`, `backend/app/serve.py`, `backend/app/sync/factory.py`, `frontend/src/pages/SyncPage.tsx`, `backend/app/worker.py`, `backend/app/desktop/medverse_service.py`, `backend/app/desktop/launcher.py`, `backend/scripts/dev_local_stack.ps1`,
`backend/scripts/service/medverse_service.ps1`, `backend/requirements-desktop.txt`, `backend/medverse.env.example`, `run_offline.ps1`, `run_offline.bat`, `Procfile`,
`license-server/license_server/cli.py`, `sync-server/sync_server/cli.py`, `cloud-gateway/cloud_gateway/__main__.py`.
