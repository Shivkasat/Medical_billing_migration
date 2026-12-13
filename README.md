# Medical / pharmacy billing (Medverse)

Multi-tenant SaaS billing for medical stores (FastAPI backend + React frontend), plus a local-first Windows desktop product built from the same backend.

**Current desktop launch and migration reference:** [Cloudflare desktop pilot runbook](docs/local-first/runbooks/CLOUDFLARE_DESKTOP_PILOT.md). Start here for the live website, licence service, Windows 1.0.8, build/publish commands, backups and moving to another host. This is an internal operator guide, not customer-facing website content.

| Folder | What |
|---|---|
| `backend/` | FastAPI app, Alembic migrations, tests; desktop code in `backend/app/desktop`, `backend/app/licensing`, `backend/app/sync` |
| `frontend/` | React + Vite + TypeScript app |
| `website/` | marketing (landing) site |
| `license-worker/`, `admin-dashboard/` | deployed Cloudflare licensing API, D1 schema and owner dashboard |
| `installer/` | Windows installer (Inno Setup) |
| `license-server/`, `cloud-gateway/`, `sync-server/` | three separate service projects |
| `scripts/` | documentation tools (`check_doc_links.py`) |
| `docs/` | all documentation: start at [docs/README.md](docs/README.md) |

Root files: `Procfile` (hosting), `run_offline.bat` / `run_offline.ps1` (development launcher), `msg.txt` (commit message of the step being committed).

How to run things: [docs/local-first/runbooks/RUN_LOCAL.md](docs/local-first/runbooks/RUN_LOCAL.md). Current status: [docs/local-first/status/PROGRESS.md](docs/local-first/status/PROGRESS.md).
