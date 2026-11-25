# Medical / pharmacy billing (Medverse)

Multi-tenant SaaS billing for medical stores (FastAPI backend + React frontend), plus a local-first Windows desktop product built from the same backend.

| Folder | What |
|---|---|
| `backend/` | FastAPI app, Alembic migrations, tests; desktop code in `backend/app/desktop`, `backend/app/licensing`, `backend/app/sync` |
| `frontend/` | React + Vite + TypeScript app |
| `website/` | marketing (landing) site |
| `installer/` | Windows installer (Inno Setup) |
| `license-server/`, `cloud-gateway/`, `sync-server/` | three separate service projects |
| `scripts/` | documentation tools (`check_doc_links.py`) |
| `docs/` | all documentation: start at [docs/README.md](docs/README.md) |

Root files: `Procfile` (hosting), `run_offline.bat` / `run_offline.ps1` (development launcher), `msg.txt` (commit message of the step being committed).

How to run things: [docs/local-first/runbooks/RUN_LOCAL.md](docs/local-first/runbooks/RUN_LOCAL.md). Current status: [docs/local-first/status/PROGRESS.md](docs/local-first/status/PROGRESS.md).
