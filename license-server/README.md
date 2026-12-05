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
  services/      licences.py (activate / refresh / deactivate), admin.py, audit.py, mfa.py (TOTP), fleet.py (read-only fleet views), releases.py (release register), sync_status.py
  routers/       public.py (/v1), admin.py (/admin/v1), deps.py
  update_verify.py  stand-alone verifier of signed UPDATE manifests (byte copy of release/medverse_release/update_verify.py; a test enforces that)
  cli.py         gen-keypair, public-key-add, export-public-keys, create-admin, migrate, verify-token, prune, gen-mfa-key
alembic/         own migration chain (0001 creates everything; PostgreSQL trigger makes audit_log append-only; 0003 = S7 two-step sign-in + releases register)
keys/            PUBLIC keys only (licence_public_keys.json; update_public_keys.json for the release register)
tests/           pytest (S7: 197 passed + 8 PostgreSQL-only skipped on SQLite; the PostgreSQL run is the owner's)
```

## The admin dashboard (S7)
A small React app in `../admin-dashboard/` (own `package.json`; `npm install && npm run build` makes `dist/`). The licence server serves it under **`/admin-ui/`** when `LICENSE_ADMIN_UI_DIR` points at that `dist` folder (same origin as the API: no CORS; strict Content-Security-Policy; not framable).
Settings (all optional):

| variable | meaning |
|---|---|
| `LICENSE_ADMIN_UI_DIR` | folder with the built dashboard (`index.html` required, or the server refuses to start) |
| `LICENSE_MFA_KEY` | Fernet key that encrypts the admin two-step secrets: make one with `python -m license_server.cli gen-mfa-key`, keep it in the secret store (losing it locks two-step users out until an owner resets them) |
| `LICENSE_ADMIN_REQUIRE_MFA=1` | every admin must set up two-step sign-in; until then the account can only reach Account (needs `LICENSE_MFA_KEY`) |
| `LICENSE_UPDATE_PUBLIC_KEYS_FILE` | PUBLIC update keys used to verify a release manifest before it is registered (default `keys/update_public_keys.json`; replace the DEV key before real use) |
| `LICENSE_SYNC_SERVER_URL` | already used for revocation pushes; the dashboard also asks it for per-shop sync health (owner only, live, nothing stored) |

What it does and does not do: see [docs/API_CONTRACT.md](docs/API_CONTRACT.md) (new rows) and DECISIONS D22. It never touches a customer's local database, never signs an update and never promotes a channel (that stays a command on the release PC).

## Not built
E-mailing licence keys, payment integration, a Dockerfile, any deployment, MFA recovery codes (an owner resets a lost phone), WebAuthn / hardware keys.
