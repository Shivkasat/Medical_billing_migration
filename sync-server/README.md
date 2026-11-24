# sync-server (Medverse Cloud Sync, step S5b)

Own FastAPI + SQLAlchemy 2 + PostgreSQL project, own Alembic chain, package `sync_server`. Imports nothing from `backend/` or `license-server/`.
It stores, per store (tenant), an ordered, idempotent log of domain events that desktop devices push and pull (ADR D4), checks a short-lived device token that the licence server signs, and enforces the per-store sync policy (D9).

Contract for the desktop agent: [docs/API_CONTRACT.md](docs/API_CONTRACT.md). AWS notes: [docs/AWS_DEPLOYMENT.md](docs/AWS_DEPLOYMENT.md).

## Run the tests (from this folder)
```
pip install -r requirements-dev.txt
python -m pytest                      # SQLite + everything that does not need a real server (pg tests are skipped)
SYNC_TEST_PG_BIN=/usr/lib/postgresql/16/bin python -m pytest      # also runs the real-PostgreSQL tests; must NOT be root
```
## Volume run (real PostgreSQL, 1 million events)
`SYNC_TEST_PG_BIN=... python -m scripts.volume --events 1000000 --json volume.json`

## Run the server
```
set SYNC_DATABASE_URL=postgresql+psycopg2://user:pass@host/sync
set SYNC_DEVICE_KEYS_FILE=keys\license_public_keys.json      (public keys only)
python -m sync_server.cli migrate
uvicorn sync_server.main:app_factory --factory --port 8490
```
Dev keys: `python -m sync_server.cli gen-keypair --kid k1 --purpose licence --out-public dev_pub.json --out-private dev_seed.txt` (DEV ONLY; keep the seed out of the repo).
