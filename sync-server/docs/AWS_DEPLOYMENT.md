# Sync server on AWS next to the licence server (PROPOSAL ONLY: nothing was deployed, run or tested on AWS)

Labels: **PROPOSAL** = my design, **TESTED** = proven by a test in this repo (sandbox), **NOT RUN** = needs your AWS account.

## 1. Shape (PROPOSAL)
```
desktop apps --HTTPS--> Route 53 (sync.<domain>) --> ALB (ACM cert, TLS 1.2+) --> ECS Fargate service "sync-server" (2+ tasks, uvicorn :8490)
                                                                                      |-- RDS PostgreSQL (its OWN database, private subnets, encrypted, Multi-AZ)
licence.<domain> (licence server, S3a) --- signs sync tokens (KMS) ---> desktop ---> presents them here
licence server --ops token (HTTPS)--> sync.<domain>/v1/ops/...   (device / store revocation, decision A)
```
* Two services, two databases, two images. The sync server imports nothing from the licence server or the desktop backend (TESTED, static scan + runtime check).
* Tasks are stateless; ordering of one store's log is done by a row lock in PostgreSQL, so several tasks are safe (TESTED: 4 threads on the same batch, 2 writers + reader on one store, writers of 4 stores, on real PostgreSQL 16).
* Health check: `GET /healthz`. Start command: `uvicorn sync_server.main:app_factory --factory --host 0.0.0.0 --port 8490`.
* Run `python -m sync_server.cli migrate` as a one-off task BEFORE a new version takes traffic (not at start: two tasks would race). Own Alembic table in the sync database.

## 2. Configuration: environment / secret store only (names are the real settings of `config.py`)
| variable | value |
|---|---|
| `SYNC_ENV` | `prod` (refuses a key file marked dev; API docs always off) |
| `SYNC_DATABASE_URL` | Secrets Manager via ECS `secrets:`, `postgresql+psycopg2://sync_app:...@<rds>/sync?sslmode=require` |
| `SYNC_DEVICE_KEYS_FILE` | the licence server's PUBLIC key file (`license_public_keys.json`, purpose `licence`); public data, may be baked into the image or mounted |
| `SYNC_OPS_KEYS_FILE` | PUBLIC key file of the ops key(s), purpose `sync-ops`. Unset = ops API off (`503 ops_disabled`) |
| `SYNC_MAX_EVENT_BYTES`, `SYNC_MAX_BATCH_EVENTS`, `SYNC_MAX_BATCH_BYTES`, `SYNC_MAX_PULL_PAGE` | decision C defaults 262144 / 500 / 5242880 / 500 |
| `SYNC_TOKEN_MAX_LIFETIME_SECONDS` | 86400 (tokens living longer are refused) |
| `SYNC_LOCK_TIMEOUT_MS`, `SYNC_STATEMENT_TIMEOUT_MS`, `SYNC_POOL_SIZE` | 10000 / 60000 / 10 |

## 3. Keys: no private key is ever in this repo or on this server
* **This server holds only PUBLIC keys.** There is no setting that loads a private key (TESTED: a test scans `config.py`, and the repo for key files / PEM blocks).
* Device access tokens are signed by the **licence server** with its KMS key (`ECC_NIST_EDWARDS25519`), under the sync domain `medverse-sync-v1\0` and typ `medverse-sync/1`. Same key pair as the licence tokens is fine because the domain prefix separates them (TESTED both ways, including the real `license_server/verify.py`). Alternative (PROPOSAL): a separate KMS key for sync tokens; then publish it in a key file with purpose `licence`... or change the purpose name; say if you prefer that.
* Ops tokens (`medverse-sync-ops-v1\0`) are signed by (a) the licence server for revocation pushes (role `licence-service`) and (b) your own owner key, kept offline or in KMS, for policy changes (role `owner`). Put their public keys in `SYNC_OPS_KEYS_FILE`. Rotation: list the new key as `next`, switch the signer, drop the old key later (same file format and rules as the licence server's `KEYS_AND_ROTATION.md`).
* Key files are checked at start (purpose, no `private/secret/seed` field, in prod `environment` must be `prod`): a wrong file stops the server (TESTED).

## 4. What the licence server must do (NOT BUILT in S5b; a small change to the licence server, listed for S5c / S3 follow-up)
1. `POST /v1/sync/token` (auth: the per-device secret, like refresh): returns `encode_sync_token(...)` for an ACTIVE device of an ACTIVE, unexpired licence; lifetime ~1 h. `tokens.encode_sync_token` in this project is written to be copied.
2. On revoke / deactivate / licence revoke: call `POST /v1/ops/tenants/{store}/licence-devices/{device}/status` and `/status` of the store (role `licence-service`), retry until 200. If this push is delayed, the damage is bounded by the token lifetime (decision A).
3. The desktop agent (S5c) refreshes the sync token like the licence refresh and sends it as Bearer.

## 5. IAM, network, database (PROPOSAL)
* Task role: Secrets Manager `GetSecretValue` for the database secret only. No KMS permission at all (it never signs).
* Two PostgreSQL roles: `sync_owner` (migrations, owns tables) and `sync_app` (DML only; cannot drop the `audit_log` append-only trigger). The role split is NOT exercised by tests (they run as a superuser).
* Security groups: ALB 443 from the internet; tasks 8490 from the ALB only; RDS 5432 from the tasks only.
* Put the `/v1/ops/*` path behind an ALB listener rule limited to the licence server's addresses / a WAF allow-list (defence in depth: the ops token is already required).
* Never log bodies on the ALB / WAF: events contain sales data. The server logs only exception type names (TESTED for unhandled errors and validation errors: no input echoed).
* No rate limiting is built in S5b. Use WAF rate rules per IP; a per-device limit can be added in S5c/S5e if needed (NOT BUILT).

## 6. Capacity and storage (measured in the sandbox on PostgreSQL 16, see docs/local-first/testing/evidence/sync_server_volume.json)
Events are stored as JSONB (about 1.1 KB per test event, about 1.5 KB per row with indexes). 1 million events is about 1.5 GB; the log is append-only and per store. No archiving or deletion exists (NOT BUILT: retention policy is an owner decision; a store that needs a fresh start needs a snapshot design, S5e).
Writers of one store are serialised by design (one lock per store, held for one batch, about 100 ms for 500 events in the sandbox); different stores do not block each other.

## 7. Backups and failure
* RDS automated backups + snapshot before each migration. A restore to an older point makes a device's cursor larger than the log: `409 cursor_ahead` (TESTED), which the agent must treat as "ask the owner" because the devices still hold events the server lost (they are re-pushed idempotently, so a normal resync repairs it; the agent must not simply restart from 0 without keeping its outbox).
* A crash in the middle of a push stores nothing and burns no sequence number (TESTED on real PostgreSQL).

## 8. Open questions (need your answers)
E. **Cloud PostgreSQL version** (decision E): migration 0025 of the SaaS database needs 13+ (`gen_random_uuid()`); the sync server's own migration needs nothing special and was tested on 16. Please tell me the REAL version of the production database server(s) and whether the sync database may live on the same RDS instance (PROPOSAL: separate database, ideally separate instance).
H1/H2/H3 from the licence server notes apply here too (region, domain, compute).
S1. Retention / archiving of the event log; S2. one shared AWS account for both services?; S3. who may use the owner ops key (policy edits), and where is it kept.

## 9. S5d additions: rate limits, recovery, retention hooks
* **Rate limits** are token buckets held in the memory of each server process (default 6,000 events/min per device, 20,000/min per store, burst two minutes). With several ECS tasks or workers the effective limit is tasks x limit, and a restart gives full buckets. Set `SYNC_RATE_DEVICE_PER_MIN` / `SYNC_RATE_TENANT_PER_MIN` (0 = off). Keep the WAF per-IP rule as well; the application limit protects against a misbehaving device behind a legitimate licence, not against the internet. A bytes-per-day budget is NOT built.
* **Migration 0002** (`devices.events_pushed`): take the RDS snapshot first, rehearse on a restored copy (`alembic upgrade head` then `downgrade 0001`, then upgrade again), record the time. It adds one column with a default and one UPDATE that counts events per device; on a log of several million events run it in a quiet moment. PostgreSQL 13+; NOT run against any real AWS database.
* **Recovery runbook (owner only, ops key).** (1) A computer was replaced: `GET .../devices` to find the old device id, then `POST .../devices/{device_id}/rebind` with the new licence device id; on the new computer the shop owner chooses "recover this device" with that device id (`POST /api/sync/recovery/identity`). (2) The server database was restored to an older point: every device stops with `cursor_ahead`; on each device the owner confirms `POST /api/sync/recovery/server-restore` (cursor back to 0, outbox re-sent; duplicates are acknowledged by the server). Events of a device that is gone for good cannot be re-sent by anyone else. The ops key must never be given to an employee, a client or a device.
* **Retention hook.** `GET /v1/ops/tenants/{tenant}/archive-candidates` is read-only. The archival job (5 years online, then cold storage with checksums, never permanent deletion) is a later step; before it exists nothing may DELETE from `events` (no route does, tests prove it). Partition `events` by `received_at` before the log passes about 50 million rows.

## 10. S5e additions: migration 0003, pairing code, integrity cost
* **Migration 0003** (new empty table `tenant_pairing`): take the RDS snapshot first, rehearse on a restored copy (`alembic upgrade head`, then `downgrade 0002`, then upgrade again), record the time. It only creates a table, so it is instant. PostgreSQL 13+; NOT run against any real AWS database (the SQLite path is tested).
* **Pairing code (optional, per store, R18).** Nothing changes until the owner sets a code with the ops key (owner role): `PUT /v1/ops/tenants/{tenant}/pairing` body `{"code": "..."}`. From then on a NEW computer cannot register without it; computers that are already registered are not affected. `DELETE` removes the check. Give the code to the shop owner, not to staff. The code is stored only as a salted scrypt hash.
* **Integrity reads the whole event log of one store per call** (`GET /v1/integrity/summary`), rate-limited like a push of 500 events. It is an owner action and a once-a-day maintenance step per computer, not a per-sync call. Expect seconds on a log of a few hundred thousand events; it is not measured on millions (R22). Partitioning `events` (section 9) helps it too.
* **Device status for the dashboard:** `GET /v1/ops/tenants/{tenant}/devices/status` (owner role).
