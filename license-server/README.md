# Medverse licence server (step S3a)

A separate project (ADR D8): FastAPI + PostgreSQL. It imports nothing from `backend/` (the desktop/SaaS backend), has its own Alembic migrations and its own database, and shares no code with the Super Admin or Sales Exec panels (owner rule D6).
Package name is `license_server` on purpose (not `app`), so it can never collide with the backend's `app` package.

* API contract: `docs/API_CONTRACT.md` · keys, custody, rotation: `docs/KEYS_AND_ROTATION.md` · AWS notes and open hosting questions: `docs/AWS_DEPLOYMENT.md`
* Public key for the desktop app: `keys/license_public_keys.json` (DEV key `lic-dev-1`, its private half is NOT delivered)
* Stand-alone verifier to copy into the desktop app (S3b): `license_server/verify.py`

## Run the tests
```
cd license-server
python -m venv .venv && .venv\Scripts\activate        (Windows)   |   . .venv/bin/activate   (Linux)
pip install -r requirements-dev.txt
python -m pytest                                      # SQLite in memory: 8 PostgreSQL-only tests are skipped (and labelled in the header)
set LICENSE_TEST_DATABASE_URL=postgresql+psycopg2://postgres:PASSWORD@127.0.0.1:5432/licdb_test
python -m pytest                                      # PostgreSQL: schema built with the real Alembic migrations, the test DROPS and recreates schema "public" in that database
```
Never point `LICENSE_TEST_DATABASE_URL` at a database with data you want to keep.

## Run it locally (development)
```
python -m license_server.cli gen-keypair --kid lic-dev-2 --out-dir C:\secrets\medverse      # private seed OUTSIDE the repo, only the public key is printed
python -m license_server.cli public-key-add --kid lic-dev-2 --public-key-b64 <printed value> --status active --environment dev
set LICENSE_ENV=dev
set LICENSE_DATABASE_URL=postgresql+psycopg2://postgres:PASSWORD@127.0.0.1:5432/license
set LICENSE_SIGNER=env
set LICENSE_KEY_ID=lic-dev-2
set LICENSE_SIGNING_KEY_FILE=C:\secrets\medverse\lic-dev-2.private
python -m license_server.cli migrate
set LICENSE_ADMIN_PASSWORD=<12+ characters>        (or leave it out: you are asked)
python -m license_server.cli create-admin --username owner
python -m license_server                            # http://127.0.0.1:8480, /healthz
```
Then log in with `POST /admin/v1/auth/login`, create a customer, a tenant and a licence (the answer shows the licence key once), and activate with `POST /v1/licences/activate`.
`LICENSE_DOCS=1` (only with `LICENSE_ENV` dev or test) turns on `/docs` for exploring the admin API.

## Layout
```
license_server/  config, db, models, errors, keys (signers + registry + token encode), verify (stand-alone), ratelimit, crypto_util, plans
  services/      licences.py (activate / refresh / deactivate), admin.py, audit.py
  routers/       public.py (/v1), admin.py (/admin/v1), deps.py
  cli.py         gen-keypair, public-key-add, export-public-keys, create-admin, migrate, verify-token, prune
alembic/         own migration chain (0001 creates everything; PostgreSQL trigger makes audit_log append-only)
keys/            PUBLIC keys only
tests/           pytest (129 passed + 8 PostgreSQL-only skipped on SQLite, 137 passed on PostgreSQL)
```

## Not in S3a
Dashboard UI (S7), MFA, e-mailing licence keys, payment integration, the desktop client (S3b), a Dockerfile, any deployment.
