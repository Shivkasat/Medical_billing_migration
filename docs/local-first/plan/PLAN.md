# Medverse Local-First: Audit, Architecture and Session Plan

> **Docs layout note (docs step, 24 Nov 2026):** the old `PROGRESS.md` was split. Wherever this plan says "update / write PROGRESS.md", the pieces go to: `../status/PROGRESS.md` (current step, NOT RUN of the last step, next step), `../status/PENDING_MANUAL_TESTS.md`, `../status/OPEN_ISSUES.md`, `../history/PROGRESS_HISTORY.md` (detail) and `../history/CHANGELOG.md` (commit texts). See [../README.md](../README.md), section "Where updates go". The text below is unchanged except for corrected paths.

Prepared 10 Nov 2026 from repo_5f28beb.zip (419 files). This is a read-only audit and plan. No code was changed and no tests were run while preparing it. Everything below marked 'verified' was read in the code; everything else is a recommendation.

## 0. How to use this document

- Save this file as docs/local-first/plan/PLAN.md in the repo.
- Start every new Claude session by attaching: the latest repo zip and this PLAN.md (PROGRESS.md is inside the zip once Phase 0 creates it).
- Paste the MASTER CONTEXT block (section 7) first, then the prompt of the one step you are on (sections 8 and 9).
- Every step ends with Claude writing PROGRESS.md and printing the NEXT SESSION PROMPT, which includes a summary of the previous work so the next session can continue. Paste that into a fresh session. This is how work continues without Claude remembering anything.
- Windows-only things (service, firewall, installer, Nuitka on Windows, two-PC LAN tests) cannot be executed in Claude's sandbox. Those steps give you exact commands to run and tell you what to paste back.

**Starting point:** the first session (S0) needs nothing from earlier work: attach the repo zip and this file, paste the MASTER CONTEXT and the S0 prompt. From S1 onward, a new session reads PROGRESS.md itself, so you do not have to retell previous work; just attach the latest repo zip and PLAN.md.

## 1. Audit: what the repo actually is today

**It is a multi-tenant cloud SaaS, not a single-store app.** This matters more than anything else in the plan.

- Backend: FastAPI + SQLAlchemy 2.0 (sync, psycopg2-binary) + Alembic. About 60 tables, 23 revisions (0001 baseline to 0023 expenses). Routers cover billing, purchases, returns, batches/expiry, customers, doctors, reports (GST, profit, ageing, stock movement), expenses, branches, roles/permissions, audit logs.
- Frontend: React 18 + Vite + TypeScript + TanStack Query + Bootstrap. Three portals in one SPA: client portal, Super Admin portal (/superadmin), Sales Executive portal (/sales).
- Multi-tenancy: every business table has client_id; scoped() / TenantScope enforce it. Roles and permissions are per tenant. Branches (physical locations inside one tenant) already exist with per-branch stock (branch_stock) and stock transfers.
- Cloud-only product features already built into the same backend: public Storefront per shop (subdomains), Custom Website Manager (uploads a React site, builds it with a Node sandbox in the worker), marketing landing site, WhatsApp enquiry bot (Meta webhooks), Resend email + payment reminders, Gemini bill-scan OCR. API keys for these are read from backend/.env on the server.
- Background worker: app/worker.py (reminders, website builds). Uses FOR UPDATE SKIP LOCKED. Procfile runs uvicorn with 4 workers plus the worker.
- Existing 'offline' path: run_offline.bat / run_offline.ps1. It finds or creates a Python venv, builds the frontend if Node exists, and runs ONE uvicorn on 127.0.0.1 (-Lan binds 0.0.0.0). Your own docs record it working on your PC. It still needs Python, pip, a hand-edited .env and an existing PostgreSQL. It does not create the database, run migrations, open firewall ports or discover servers.
- Tenant/licence seed already exists: clients (client_code, plan_id, subscription_expiry, status, is_trial), subscription_plans (max_users, max_branches, ...), expired shop = read-only, force_logout_after, sales executives and commission. Useful as a model, but it lives inside the shipped backend, so it cannot be the licence authority for a desktop install.
- Nothing exists yet for: Nuitka/PyInstaller, installer, embedded PostgreSQL, Windows service, licence signing, updater, UUIDs, outbox/inbox, sync, device identity.

**Facts that directly constrain the new design (all verified in code):**

- All primary keys are auto-increment integers. The only UUID-like value is clients.client_code.
- Invoice numbers are INV-YYYYMMDD-NNNN per tenant, computed by reading the newest row (core/billing.py generate_invoice_no), made safe only by locking the shop's clients row in Postgres. That cannot work across two offline databases.
- Stock is an overwritten counter: products.stock_qty (shop total), branch_stock.qty, product_batches.qty_remaining. There is no append-only stock movement ledger. stock_movement.py is a report, and stock_transfers is an audit of transfers only. Cloud sync of stock is therefore impossible without adding a ledger.
- About 42 uses of row locks / Postgres-specific SQL across 10 routers (stock_transfers, sales, purchase_edit, purchase_bills, payments, refunds, branches, sale_edit, superadmin...). Staying on PostgreSQL is the correct call; a SQLite switch would be a rewrite, not a setting.
- config.py crashes at import without SECRET_KEY and DATABASE_URL, and loads .env from backend/.env (BASE_DIR based). In production mode the app refuses to start without Redis unless ALLOW_MEMORY_RATELIMIT=true. Session cookie is Secure whenever APP_ENV is not development, so plain-HTTP access from another PC on a LAN will silently lose its login cookie (your docs call this K37).
- CSP is connect-src 'self', so a browser loading the SPA from the server is fine. A thin client that serves its own copy of the SPA would not be.
- Alembic runs from .py revision files located on disk. Under Nuitka those files must be shipped as data or compiled as modules, so this needs a deliberate choice.
- Known open bugs worth fixing before sync work: K29 (two refunds on one day without an INV sale in between collide on the REF- number and return 500), K30 (backup import vs batches), and a few tests your docs list as failing before earlier changes.
- Test reality per your own PROJECT_DOCS: pytest runs on in-memory SQLite; PostgreSQL behaviour (locks, concurrency, to_char) has been spot-checked only; browser E2E is limited. Today's real pass count is unknown: the last recorded full run (1447 passed) predates modules 21 to 26.
- PROJECT_DOCS notes a real .env was once committed to the old Flask repo. Rotate those secrets regardless of this project.

## 2. Gap analysis against your target

- Single PC: needs embedded PostgreSQL manager, auto-migrate, Windows service, launcher, data folder outside the install folder, desktop feature flags (hide Super Admin, Sales Exec, Storefront, Website Manager, marketing site). Medium effort, low risk.
- LAN: Single PC plus bind/firewall/discovery/TLS decision, a thin client mode, reconnect UX and idempotent POSTs. Medium effort. Real risk is concurrency on PostgreSQL, which has not been tested.
- Cloud Sync: largest piece by far. Needs sync UUIDs, a stock movement ledger, outbox/inbox, device identity, collision-free invoice numbers, conflict rules, a cloud sync server, dashboard and a two-database test simulator. Treat as a mini-product.
- Licensing: new separate cloud service with Ed25519 signing, device binding, grace period, admin UI. Desktop side reuses the existing read-only-when-expired behaviour.
- Cloud-dependent features (OCR, email, WhatsApp): cannot ship API keys inside an installer. They need a small cloud gateway authenticated by the licence.
- Updater: separate small program, signed manifests, S3 + CloudFront, backup-before-migrate, rollback by restore (not by Alembic downgrade).
- Nuitka protection: realistic and worth doing, but not strong. Frontend JavaScript always reaches the browser; minify plus light obfuscation only deters casual reading.

## 3. Decisions to confirm before Phase 1 (my recommendation first)

- D1 Database: stay on PostgreSQL 16, bundled, private to the Medverse service. Dedicated port (for example 54329), listen on 127.0.0.1 only, random password kept in a ProgramData folder locked by ACL. No SQLite.
- D2 Desktop shell: backend as a Windows service (so a LAN server runs without anyone logged in), plus a small launcher that opens the app in an Edge WebView2 window, falling back to the default browser. Decide the exact tool in S2c.
- D3 LAN transport and cookies: preferred is HTTPS with a per-store local certificate authority created on the server and trusted by clients during client setup. Fallback: HTTP on the LAN with a LAN-only cookie policy (cookie_secure off) and a visible warning. This must be an ADR before S4a.
- D4 Sync model: domain-event outbox plus an append-only inventory_movements ledger. Keep integer primary keys; add a stable sync_uuid to synced tables; map foreign keys by UUID inside sync payloads. No row-level replication and no last-write-wins for money or stock.
- D5 Invoice numbering: Single PC and LAN keep INV-YYYYMMDD-NNNN exactly. Cloud Sync devices use INV-<DEVICE>-YYYYMMDD-NNNN (for example INV-A-20261110-0001). The same for REF- and purchase numbers.
- D6 Features that are not part of the desktop product: Super Admin portal, Sales Exec portal, Storefront, Website Manager and its Node build sandbox, marketing site. They stay in your cloud SaaS. They are switched off in desktop builds by a feature flag, not deleted.
- D7 Things you must obtain: a Windows code-signing certificate (OV or EV), an AWS account layout for licence + sync + gateway, domain names. Two separate Ed25519 key pairs: licence signing and update-manifest signing. Private keys stay in AWS (KMS or Secrets Manager; confirm Ed25519 support when building S3a).
- D8 Licence server is a new, separate project (license-server/), not code shipped in the desktop backend. The existing Super Admin UI is a design reference, not a dependency.
- D9 Cloud Sync data categories (default): synced = sales, sale items, sale payments, refunds, purchases, purchase bills/payments/returns, inventory movements, batches, customers, suppliers, doctors, products/prices/categories, expenses. Not synced by default = audit logs, drafts, reminders, WhatsApp/email config, device-local settings, backups. Configurable per store.
- D10 Existing cloud customers: not migrated in Phases 2 to 8. Optional Phase 9 builds a per-tenant export/import with rollback.

## 4. Proposed architecture

**Shared foundation (all modes):** one installer, one codebase, a DEPLOY_MODE setting (cloud | single | lan_server | lan_client | sync). Cloud SaaS behaviour stays the default and must stay byte-for-byte compatible. Program files go to Program Files; all customer data goes to %ProgramData%/Medverse/{data, config, license, backups, logs}. The updater never touches that tree.

**Mode A, Single PC:** Medverse service starts bundled PostgreSQL, runs Alembic programmatically, then runs one uvicorn process on 127.0.0.1. Launcher opens the UI. Licence and updates are the only internet needs.

**Mode B, LAN:** Server PC = Mode A with uvicorn bound to the LAN, a Windows Firewall rule scoped to Private profile and local subnet, server identity (store id, hostname, IP) and discovery (mDNS or UDP broadcast) with manual hostname/IP as the primary path. PostgreSQL stays on localhost. Client PCs run only the launcher/shell: no backend, no database. They store the server address, test it, show a connection banner, retry automatically, and refuse transactions while disconnected. POST /api/sales and other money-writing endpoints get an Idempotency-Key so a retry after a network drop cannot create a duplicate bill. Ethernet and Wi-Fi are the same thing to the app (plain TCP on the same reachable subnet). Prefer hostname and DHCP reservation over raw IPs.

**Mode C, Independent PCs + Cloud Sync:** each PC is a full Mode A install with a device_id and a device code. Domain writes (sale created, purchase created, payment added, refund, stock adjustment) write an outbox event in the same database transaction as the business rows. A sync agent pushes events to the cloud and pulls other devices' events. Apply side is idempotent by event_uuid and writes inventory_movements rows instead of overwriting stock; products.stock_qty and branch_stock become a cache recomputed from the ledger. Negative stock after merging is allowed and reported as a conflict, never silently clamped. Master data (customers, products, prices) uses per-field version + conflict log with a merge rule for duplicates. Tenant isolation is enforced in the cloud server by the licence-derived tenant id on every request.

**Cloud services (AWS):** licence server, sync server, cloud gateway (Gemini OCR, Resend email, WhatsApp), release hosting (S3 + CloudFront), optional encrypted backups, admin dashboard. Core billing never calls any of these.

## 5. Risks (ordered by how likely they are to hurt)

- R1 Sync correctness for stock and invoices: integer PKs, overwritten stock, last-row invoice numbering. Mitigation: ledger + device-prefixed numbers + simulator tests before any real store uses Mode C.
- R2 Antivirus / SmartScreen on a Nuitka exe: common. Mitigation: standalone folder (not onefile) as default, Authenticode signing of every exe/dll, submit builds to Microsoft, test on a clean Windows 10/11 VM with Defender.
- R3 Embedded PostgreSQL in a shop: power cuts, port conflicts, file permissions, disk full, Windows updates. Mitigation: fsync on, scheduled pg_dump backups, backup before every migration, service recovery options, health checks, a documented UPS recommendation.
- R4 LAN login cookies and TLS (D3). Not solving this early will make S4 look broken for no visible reason.
- R5 Concurrency has only been tested on SQLite. LAN with several billers hits the PostgreSQL lock paths for the first time. Mitigation: S4c runs real-PG concurrency tests.
- R6 Alembic and dynamic imports under Nuitka (uvicorn, SQLAlchemy dialects, reportlab fonts, tzdata, alembic revision files). Mitigation: S2d is a spike with an explicit data-file list and a smoke test that runs migrations from the compiled build.
- R7 Secrets in the client: Gemini, Resend, WhatsApp keys must never ship. Gateway first (S3d); until then those features are disabled in desktop mode.
- R8 Scope creep: removing SaaS-only modules from the desktop bundle instead of flagging them off. Flag, do not delete.
- R9 Clock problems: invoices use server-local date, sales use UTC. Mode C needs UTC everywhere plus clock-skew detection; licence grace needs rollback detection.
- R10 Verification gap: Claude cannot run Windows. Every Windows step is user-executed, with results pasted back. PROGRESS.md must keep a Verified / NOT RUN list so nothing is assumed.
- R11 Update safety: Alembic downgrades are unreliable for rollback. Rollback = restore previous app folder + pre-update database dump.
- R12 Docs drift: PROJECT_DOCS.md is large and partly historical. Phase 0 re-establishes the real baseline.

## 6. Phase map (do strictly in order; do not merge phases)

- Phase 0: Baseline and hygiene (S0)
- Phase 1: Architecture docs and decisions (S1) - docs only
- Phase 2: Single PC runtime, embedded PostgreSQL, service, Nuitka standalone, frontend build (S2a to S2e)
- Phase 3: Licence server, desktop activation, installer, cloud gateway (S3a to S3d)
- Phase 4: LAN server, LAN client, concurrency tests (S4a to S4c)
- Phase 5: Cloud Sync: schema prep, cloud server, agent, conflicts and numbering, dashboard and recovery, simulator tests (S5a to S5f)
- Phase 6: Release pipeline and updater (S6a, S6b, S6c)
- Phase 7: Admin dashboard and release management (S7; built, see D22: release management is a register, promote stays on the release PC)
- Phase 8: Security audit and full test matrix (S8a, S8b)
- Phase 9 (optional): Migrate existing cloud customers (S9)

Rule: a phase is closed only when its acceptance list is Verified. If something is NOT RUN, the next session starts by running it or by recording it as an open item.

## 6b. How one release reaches every customer

- You publish: run the release build (S6a). It makes ONE signed Medverse_Setup.exe that contains the Nuitka standalone build, plus a signed manifest (latest-stable.json) with version, hash, notes. Upload both to S3 behind CloudFront (releases/v1.1/Medverse_Setup.exe).
- New customers: your website Download button points to the latest stable installer. Same file.
- Existing customers: the updater reads latest-stable.json, sees v1.1 is newer, downloads the same installer, verifies hash and signatures, waits until no bill is in progress, backs up the database, runs the installer in silent upgrade mode, runs migrations, health-checks. On failure it restores the old app folder and the backup.
- Never uploaded: raw Nuitka output. Never touched by updates: ProgramData (database, config, licence, backups).
- v1 ships full installers only (no delta updates).

## 7. MASTER CONTEXT (paste at the start of every session)

```
You are continuing the Medverse Local-First Windows transformation.
Stack: FastAPI + SQLAlchemy 2 (sync) + Alembic + PostgreSQL, React 18 + Vite + TypeScript.
The repo is a multi-tenant cloud SaaS that is being turned into one common Windows
installer with three modes: Single PC, LAN (server + clients), Independent PCs + Cloud Sync.

FIRST, before any change: read docs/local-first/plan/PLAN.md, docs/local-first/status/PROGRESS.md and
docs/local-first/decisions/DECISIONS.md (if they exist), then the parts of PROJECT_DOCS.md that touch
your task. Inspect the real code you will change. Do not rely on memory of earlier sessions.
If a PREVIOUS WORK SUMMARY is pasted below, read it too and check it against PROGRESS.md and
the actual code; if they disagree, tell me before continuing.

RULES
1. Do only the step named below. Do not start the next step.
2. Database changes: new Alembic revision only, additive and reversible, nullable or defaulted
   columns, no data rewrite without a backup and a rollback path.
3. Cloud SaaS behaviour stays the default. New behaviour sits behind DEPLOY_MODE / feature flags.
   Do not delete SaaS modules; switch them off for desktop modes.
4. Never claim a test, build, install or run passed unless you executed it in this session and
   saw the output. Otherwise write NOT RUN. Windows-only items cannot run in your sandbox:
   give me exact commands to run and exactly what output to paste back.
5. No secrets, private signing keys or API keys in the repo, the installer or the logs.
6. Keep the existing pytest suite green; add tests for new logic. Report counts you really saw.
7. Prefer small, reviewable changes. Explain any file you touch outside the step's scope.
8. For every test I must run myself: give numbered, copy-paste steps for a non-developer
   (what to open, exactly what to type or click), what I should SEE if it works, what a
   failure looks like, and exactly which output or screenshot to bring back. One test at a
   time, in order. If I get stuck, I will paste the error and you help me from there.

AT THE END
- Update docs/local-first/status/PROGRESS.md: done / Verified / NOT RUN / open issues / decisions made.
- Print the NEXT SESSION PROMPT in one code block. It must contain, in this order:
  (a) this master context,
  (b) a PREVIOUS WORK SUMMARY of 10 to 20 lines: which steps are finished, what was built or
      changed this session (key files, migration revision numbers), what is Verified (command +
      real result) and what is NOT RUN, open bugs/risks, decisions made, and the current state
      of the repo (what I must attach: latest zip, PLAN.md, PROGRESS.md),
  (c) the next step's prompt, with any results I must paste filled in as placeholders,
  (d) the exact commands I must run on Windows before starting, if any.
  The prompt must work even if the next session only has the zip and this prompt.
```

**PROGRESS.md template (S0 creates it):** sections: Current phase/step; Done (with commit or zip name); Verified (command + result summary); NOT RUN; Open issues; Decisions (D1 to D10 answers); Files added/changed; Next step.

## 8. Session prompts: Phase 0 to Phase 2

### S0. Baseline and hygiene

```
STEP S0: Establish the real baseline. No feature work.
1. Create docs/local-first/ with PROGRESS.md (template from PLAN.md section 7) and BASELINE.md.
2. Run the full backend pytest suite (SQLite). Record exact pass/fail/skip counts and every
   failing test name. If your sandbox cannot install dependencies, stop and give me the exact
   Windows commands to run, and what to paste back.
3. Start a real PostgreSQL 16 (docker or local). Run: alembic upgrade head on an empty DB,
   alembic check, python -m scripts.seed, python -m scripts.e2e_live. Record results.
4. Frontend: npm ci, npm run typecheck, npm run build, npm test. Record results.
5. List which tests exercise Postgres-only code (with_for_update, skip_locked, to_char) and
   whether any run on Postgres today.
6. Fix ONLY: tests whose expectation is plainly wrong (listed in PROJECT_DOCS as known failing),
   and bug K29 (REF- number collision on two refunds in one day). Write a failing test first.
   Do not touch anything else.
7. Remind me to rotate any secret that was ever committed (do not print secrets).
ACCEPTANCE: BASELINE.md has real numbers; K29 fixed with a test; nothing else changed.
BRING BACK TO ME: the test counts, the failing list, and the commands I must run on Windows.
```

### S1. Architecture docs and decisions (docs only)

```
STEP S1: Write documentation only. No code.
My answers to decisions D1 to D10 in PLAN.md section 3: <FILL IN: accept all recommendations,
or list changes>.
1. Create docs/local-first/decisions/DECISIONS.md with one ADR per decision (context, decision,
   consequences, what would make us revisit).
2. Create docs/local-first/plan/ARCHITECTURE.md: current vs target, per-mode diagrams (mermaid),
   folder layout (Program Files vs ProgramData), port list, trust boundaries, data flow of a
   sale in each mode.
3. Create docs/local-first/plan/DATA_CATEGORIES.md for Cloud Sync: for every table, classify as
   synced-ledger / synced-master / local-only / cloud-only, with merge rule and reason.
   Base it on the real models in backend/app/models.
4. Create docs/local-first/testing/TEST_MATRIX.md: every test in PLAN.md section 10, with owner
   (Claude sandbox vs me on Windows), environment, and pass criteria.
ACCEPTANCE: documents consistent with the code; every table classified; open questions listed.
BRING BACK: list of open questions I must answer before S2a.
```

### S2a. Runtime config and deployment-mode flags

```
STEP S2a: Make the backend configurable for a desktop install without changing SaaS behaviour.
1. Add app/runtime.py: resolve directories (config, data, logs, backups, license) from
   %ProgramData%/Medverse, overridable by env for tests and dev.
2. config.py: load the env file from the config dir when DEPLOY_MODE is not cloud; keep the
   current backend/.env behaviour for cloud. Add DEPLOY_MODE (cloud|single|lan_server|
   lan_client|sync), default cloud. Generate and persist SECRET_KEY on first desktop run.
3. Feature flags driven by DEPLOY_MODE: do not register Super Admin, Sales Exec, Storefront,
   Website Manager/publish, marketing site, site gateway, or website build worker in desktop
   modes. Cloud mode must register exactly what it registers today (prove with a test that
   compares the route list).
4. Desktop modes: allow in-memory rate limiting without ALLOW_MEMORY_RATELIMIT, single
   uvicorn worker, cookie policy per ADR for D3.
5. Tests: route list per mode, config resolution, cloud-mode regression.
ACCEPTANCE: full pytest still green with real counts; DEPLOY_MODE=single runs from source
against a local Postgres and serves the client portal only.
BRING BACK: route diff per mode, test counts, anything that needed a judgement call.
```

### S2b. Embedded PostgreSQL manager, auto-migrate, backup/restore

```
STEP S2b: Database lifecycle for a desktop install.
1. Add app/desktop/pg_manager.py: given a path to PostgreSQL 16 binaries, initdb on first run
   (data dir under ProgramData), listen on 127.0.0.1 only on a dedicated port, create role and
   database with a random password stored under the ACL-protected config dir, start/stop,
   readiness check, detect port in use, clean handling of a stale postmaster.pid.
2. Auto-migrate on start by calling Alembic from Python (not the CLI). Take a pg_dump backup
   before any migration that changes schema. On failure: stop, keep the backup, report clearly.
3. Backup/restore functions and CLI: scheduled backup, retention, restore into a fresh DB,
   integrity check (row counts of key tables, alembic revision, pg_dump --schema-only sanity).
4. Connection recovery: engine must survive a PostgreSQL restart (pool_pre_ping exists; verify).
5. Provide scripts/dev_local_stack.ps1 that exercises all of it with a PostgreSQL zip I will
   download. Do not bundle PostgreSQL yet.
6. Unit tests with mocked subprocess; real behaviour verified only by me on Windows.
ACCEPTANCE: tests green; script is ready for me to run.
BRING BACK TO ME: Windows commands to run (fresh start, restart, kill -9 the server, restore)
and the outputs to paste into the next session.
```

### S2c. Supervisor, Windows service and launcher

```
STEP S2c: Run the whole stack as one product.
First: paste my Windows results of S2b below and fix whatever failed.
<PASTE S2b RESULTS>
1. Add a single entry point (medverse_service) that: starts PostgreSQL manager, migrates,
   starts uvicorn (one process, bind per mode), runs the allowed background jobs, writes
   rotating logs, shuts down cleanly.
2. Windows service wrapper: compare WinSW vs NSSM vs pywin32, pick one, justify, implement
   install/uninstall/start/stop with automatic recovery on failure.
3. Extend /healthz to report database status and app version (no secrets).
4. Launcher: tray/launcher that waits for health, then opens WebView2 (fallback: default
   browser). Single instance only.
5. Replace run_offline.ps1 usage in docs with the new flow; keep the old script working.
ACCEPTANCE: from source, service install, start, restart, kill, uninstall behave as described.
BRING BACK: exact commands for me to run, expected output, what to paste.
```

### S2d. Nuitka standalone build (spike)

```
STEP S2d: Compile the backend with Nuitka in STANDALONE mode only.
1. Create build/build_backend.ps1 (pin Python version, Nuitka version, compiler choice).
2. Explicitly include: uvicorn and its protocol/loop modules, sqlalchemy.dialects.postgresql,
   psycopg2, alembic and the revision files (decide: data files vs compiled; justify),
   tzdata, reportlab fonts/resources, bcrypt, cryptography, the built frontend dist, templates.
3. Make code not depend on __file__-relative paths that change in a compiled build.
4. Smoke test script: start the compiled exe, /healthz, run migrations on an empty DB, run
   python -m scripts.e2e_live against it. Record size and build time.
5. Confirm no .py source of the app is shipped except what step 2 justified.
6. Do NOT attempt onefile until standalone passes; then test onefile and report startup time,
   antivirus behaviour (what I observed) and recommend which to ship.
ACCEPTANCE: standalone build passes the smoke test on my Windows PC.
BRING BACK: build log summary, smoke test output, exe size, any Defender warnings.
```

### S2e. Frontend hardening and reproducible release build

```
STEP S2e: Frontend production hardening and one-command release build.
1. vite.config.ts: sourcemap off, minify on, hashed assets, no dev-only code.
2. Apply moderate JavaScript obfuscation to application chunks only (not vendor), measure
   bundle size, load time and any runtime breakage; keep CSP (script-src 'self', no eval)
   working. If a setting breaks CSP or the app, turn it off and say so.
3. build/build_release.ps1: clean build of frontend + backend + version stamp + SHA-256 list,
   same inputs give the same outputs (note any non-determinism honestly).
4. Add a check that fails the build if sourcemaps, .env files, keys or tests are in the output.
ACCEPTANCE: one command produces the release folder; app still works through the launcher.
BRING BACK: bundle sizes before/after, the check output, anything obfuscation broke.
```

## 9. Session prompts: Phase 3 to Phase 9

### S3a. Licence server (new separate project, cloud)

```
STEP S3a: Build the licence server as a NEW project in license-server/ (FastAPI + PostgreSQL).
It must not import code from the desktop backend.
1. Data model: customers, tenants (store id), licences (key, plan, device_limit, term
   monthly/annual, starts, expires, status), devices (fingerprint hash, name, first/last seen,
   version, status), activations (history), admin users, audit log.
2. Ed25519 signing: the PRIVATE key is read from env or a secret store at runtime and never
   written to the repo or logs; document how to generate and store it (AWS KMS or Secrets
   Manager; verify what is actually supported before choosing). Public key is exported for
   embedding in the desktop app.
3. API: activate, verify/refresh, deactivate device, renew, revoke. Signed response includes
   licence id, tenant id, device id, plan, limits, expiry, issued_at, offline_grace_days,
   nonce. Reject unknown/expired/revoked/over-limit with clear codes.
4. Admin API (auth + rate limits) for the later dashboard.
5. Tests: valid, invalid key, expired, revoked, device limit, deactivate and re-activate,
   replayed response, tampered signature.
6. Deployment notes for AWS (do not deploy anything).
ACCEPTANCE: tests green with real counts; no private key anywhere in the tree.
BRING BACK: the public key file, API contract summary, open questions on hosting.
```

### S3b. Desktop licence client and activation

```
STEP S3b: Activation inside the desktop app. Paste the licence server public key and
API contract from S3a: <PASTE>.
1. Embed only the public verification key (build-time config, not a secret).
2. Device fingerprint: stable, privacy-aware hash (machine id + a few stable parts), tolerant
   to one hardware change; no raw hardware ids sent.
3. Activation page (first run) and licence status page; signed licence file stored in
   ProgramData/license; verify signature on every start and periodically in the background.
4. Offline grace period (configurable, default 10 days, range 7 to 15). After grace or
   expiry: reuse the existing expired-shop READ-ONLY behaviour in core/deps.py; never block
   normal billing while the licence is valid or within grace.
5. Clock rollback detection (store last-seen trusted time; compare).
6. Map licence tenant id to the single local clients row (client_code); refuse a licence for
   another tenant.
7. Tests: valid, invalid, expired, device limit (against a fake server), grace, tampered file,
   clock rollback. Cloud mode must behave exactly as before.
ACCEPTANCE: pytest green; activation works against the S3a server running locally.
BRING BACK: test counts and the manual activation steps I must try on Windows.
```

### S3c. Windows installer and first-run wizard

```
STEP S3c: One common installer, Medverse_Setup.exe (Inno Setup unless you show a better reason).
1. Layout: app in Program Files, data in ProgramData/Medverse (never removed by uninstall or
   update), bundled PostgreSQL 16, service install, shortcuts.
2. Wizard pages: licence key (online activation, clear errors), mode choice (Single PC / LAN
   Server / LAN Client / Cloud Sync), mode-specific setup (client: server address; sync: device
   name and code). A LAN Client install must NOT install PostgreSQL or the backend.
3. Silent install switches and a log file for testing. Uninstall keeps data unless I tick a
   clearly worded box.
4. Signing step in the build script (certificate path and password from environment, never in
   the repo). If I have no certificate yet, build unsigned and say so loudly.
5. A Windows test script: fresh install, reinstall over existing install, uninstall, data kept.
6. ONE file for everything: the same Medverse_Setup.exe is used for a fresh install AND for an
   update. It must detect an existing install and switch to UPGRADE MODE: skip the wizard,
   keep the chosen mode, licence and ProgramData, stop the service, replace program files,
   restart the service. Provide and document a silent upgrade switch the updater (S6b) will
   call. The installer contains the Nuitka standalone build; raw Nuitka output is never the
   thing customers download.
ACCEPTANCE: installer builds; I can install on a clean Windows VM and start billing; running the
new installer over an old one upgrades without touching data.
BRING BACK: build output, installer size, and my VM test results next session.
```

### S3d. Cloud gateway for OCR, email and WhatsApp (DONE in the sandbox 15 Nov 2026; see PROGRESS_HISTORY.md "S3d" and DECISIONS D11, D12)

```
STEP S3d: Remove API keys from the desktop product.
1. New cloud-gateway/ project (can live beside license-server/): endpoints for bill-scan
   (Gemini), email (Resend), WhatsApp send. Authenticated by the signed licence token; per
   tenant quotas and rate limits; no business data stored beyond what is needed.
2. Desktop side: in desktop modes core/gemini_ocr.py, email_provider.py and the WhatsApp
   sender call the gateway instead of the vendor directly. Cloud mode unchanged.
3. When internet or gateway is down: clear message, local billing unaffected, queued emails
   keep their existing retry logic.
4. Inbound WhatsApp bot (webhooks need a public URL): do NOT build now. Write an ADR stating
   options (cloud mirror of selected stock vs disable in desktop) and my recommended default.
5. Tests with a fake gateway.
ACCEPTANCE: grep proves no vendor API key setting is read in desktop modes.
BRING BACK: gateway contract, quota defaults, the WhatsApp ADR for my decision.
```

### S4a. LAN server mode (DONE in the sandbox 15 Nov 2026; see PROGRESS_HISTORY.md "S4a", DECISIONS D3 addendum, LAN_RUNBOOK.md)

```
STEP S4a: LAN Server. First apply my D3 decision: <TLS with local CA | HTTP LAN cookie policy>.
1. Bind address and port settings; PostgreSQL stays on 127.0.0.1 and is never reachable from
   the network (add a test or script that proves it).
2. Server identity: store id, hostname, current IPs, app version, API compatibility version.
   Endpoint for client connectivity test (no sensitive data, safe pre-login).
3. Windows Firewall: rule created by the installer/elevated helper for the app port only,
   Private profile only, local subnet scope; a matching remove on uninstall; show clear steps
   if the PC network is set to Public.
4. Discovery: UDP broadcast or mDNS (pick, justify, check it compiles with Nuitka), always
   with manual hostname/IP fallback. Handle changing DHCP IPs by preferring hostname and
   showing the DHCP reservation instructions.
5. Authentication/sessions for multiple PCs: keep the existing per-shop users, roles,
   idle timeout; add a list of active sessions/devices for the owner, and logout-all.
6. Idempotency-Key support on money-writing endpoints (sales, payments, refunds, purchases):
   same key returns the original result, never a duplicate row.
ACCEPTANCE: tests green; I can open the server URL from a second PC with the documented steps.
BRING BACK: the two-PC steps I must run and the output to paste.
```

### S4b. LAN client mode (DONE in the sandbox 15 Nov 2026; see PROGRESS_HISTORY.md "S4b", DECISIONS D3 addendum 2, LAN_RUNBOOK.md section 7)

```
STEP S4b: LAN Client shell and connection experience. Paste my S4a two-PC results: <PASTE>.
1. Client setup: discover or type server, test connectivity, show server name/version,
   check API compatibility, store address; then open the server UI (no local backend, no DB).
2. Connection monitor: banner states (connected, reconnecting, server unreachable, version
   mismatch). Automatic reconnect with backoff. While disconnected: block billing and other
   writes with a clear message; never queue or fake a successful save.
3. In-flight request safety: use the Idempotency-Key from S4a for retries after a drop.
4. Backend-unavailable errors in the SPA (frontend/src/lib/api.ts) become friendly messages.
5. Frontend tests for the state machine; manual test list for me.
ACCEPTANCE: pulling the server's network cable and reconnecting shows the right banners and
no duplicate bill is created.
BRING BACK: results of the manual list; screenshots description if something looks wrong.
```

### S4c. LAN concurrency and failure testing (real PostgreSQL) (DONE in the sandbox 16 Nov 2026; see PROGRESS_HISTORY.md "S4c", DECISIONS D3 addendum 3, LAN_TEST_RUNBOOK.md)

```
STEP S4c: Prove LAN behaviour. No new features.
1. Write load/concurrency scripts against real PostgreSQL: N simultaneous billers creating
   sales; invoice number uniqueness; FEFO batch consumption races; refunds vs sales on the
   same product; concurrent purchase and sale; stock never negative unless allowed.
2. Fix real bugs they reveal (lock ordering, missing locks), each with a regression test.
3. Failure drills: server stop/start mid-billing, PostgreSQL restart, power-cut style kill,
   DHCP IP change. Record what happens to data.
4. Write docs/local-first/runbooks/LAN_TEST_RUNBOOK.md for my physical tests: two PCs on Ethernet, two
   on Wi-Fi, one Ethernet + one Wi-Fi, firewall off/on, wrong network profile, shutdown and
   restart of the main PC.
ACCEPTANCE: concurrency results with real numbers; runbook ready.
BRING BACK: results table; list of drills I must do on real hardware.
```

### S5a. Sync schema preparation (additive only) (DONE in the sandbox 18 Nov 2026; see PROGRESS_HISTORY.md "S5a", DECISIONS D4 addendum, DATA_CATEGORIES section 5)

```
STEP S5a: Prepare the database for Cloud Sync without changing behaviour.
Use DATA_CATEGORIES.md from S1.
1. New Alembic revisions: sync_uuid (UUID, unique per tenant, backfilled in batches) on
   synced tables; row_version/updated_at where missing; device_id on transactional rows;
   tables: device_info, sync_outbox, sync_inbox (event_uuid unique), sync_conflicts,
   sync_log, sync_state, tombstones for deletes.
2. inventory_movements ledger: movement_uuid, product, batch, branch, qty_delta, reason
   (sale, purchase, refund, purchase_return, adjustment, transfer, opening), source document
   uuid, device_id, created_at (UTC). Backfill an 'opening balance' movement from current
   stock so the ledger sums to today's stock_qty / branch_stock / batch qty_remaining.
3. Existing code paths (sales, refunds, purchases, returns, edits, transfers) also write a
   movement in the SAME transaction. Existing stock counters keep working; add an integrity
   check that ledger sum == counters.
4. Reversible migrations; test upgrade, downgrade and backfill on SQLite and real
   PostgreSQL with realistic data volume.
5. Do not enable any sync yet. Cloud and Single/LAN behaviour unchanged.
ACCEPTANCE: pytest green; ledger-vs-counter integrity check passes after the full e2e flows.
BRING BACK: migration timing on large data, the integrity check output, risks found.
```

### S5b. Cloud sync server

```
STEP S5b: sync-server/ project (FastAPI + PostgreSQL), separate from the desktop backend.
1. Auth: licence-signed device token; tenant id taken ONLY from the token, never from the
   request body. Every query scoped by tenant. Test that tenant A can never read or write
   tenant B.
2. Endpoints: push events (batch, idempotent by event_uuid), pull events since a cursor,
   register device, heartbeat/status, upload conflict reports.
3. Per-tenant ordered event log with server sequence numbers; payload size limits;
   category filter from the tenant's sync policy (D9).
4. Tests: duplicate push, out-of-order push, interrupted batch, tenant isolation, oversize,
   revoked device.
ACCEPTANCE: tests green with real counts.
BRING BACK: API contract and event schema for S5c.
```

### S5c. Device sync agent (outbox, inbox, retries)

```
STEP S5c: Sync agent inside the desktop backend (DEPLOY_MODE=sync). Contract from S5b: <PASTE>.
1. Transactional outbox: events written in the same DB transaction as the business rows.
2. Agent: background loop; push, then pull; exponential backoff with jitter; failed-event
   queue with retry count and manual retry; resume after interruption from the last
   acknowledged cursor; never blocks billing.
3. Inbox apply: idempotent by event_uuid; map foreign keys by sync_uuid; apply sales, items,
   payments, refunds, purchases (+bills/payments/returns), movements. Apply stock ONLY by
   adding movements; recompute counters from the ledger.
4. Triggers: on connectivity regained, on a timer, and manual 'Sync now'.
5. Sync log table written for every cycle.
ACCEPTANCE: two local databases exchange a sale and a purchase through a local sync server.
BRING BACK: test counts and a sample of the sync log.
```

### S5d. Device onboarding, merge, conflicts and collision-free numbering (REVISED 22 Nov 2026 by the owner: devices that join with local data are IN scope)
Do before: answer the D13 E / PostgreSQL version check and read `SYNC_RISKS.md`. Mandatory design inputs: DECISIONS D15 (the ten properties), D13 and D14 approvals.
1. **Device onboarding / join flow:** pairing code (`config\sync_pairing.code`) -> register -> decide the role of the device: FIRST device (publishes a snapshot), JOINER WITH NO DATA (pulls), JOINER WITH DATA (guided merge). A pre-join backup of the joiner is mandatory and restorable (rollback plan).
2. **Initial snapshot for joiners and a merge report:** match masters by business key (branch code, customer mobile, doctor registration, manufacturer code, product name + barcode, batch), show the owner a report of matches, new rows and conflicts BEFORE anything is published; publish the joiner's own documents and ledger with new event ids that cannot duplicate; stock is rebuilt from the merged ledger.
3. **Duplicate prevention:** documents by `sync_uuid`, movements by `movement_uuid`, masters by business key with alias; a detector for "same invoice twice" and "same movement twice"; tests with deliberate duplicates.
4. **Conflict resolution and safe merge:** field-level rules with a BASE version (never apply an update whose base is older than the local row, R3), recorded losers, an owner screen contract (S5e draws it), never overwrite valid local data with stale cloud data. Ledger documents voided, not deleted (R7).
5. **Collision-free numbering and separate display number:** `display_invoice_no` immutable once issued; internal identity = `sync_uuid`; device-prefixed numbers `INV-<DEV>-YYYYMMDD-NNNN` issued from a per-device counter that survives crashes; migration 0026 with backup, dry run on a copy, tested downgrade; local references (sale ids) stay stable.
6. **Device identity and recovery:** stable `device_id`; detect a restored old backup (R5); owner-confirmed recovery that pulls the device's own events; no automatic new identity.
7. **Consistency and recovery tools:** reconciliation sweep for rows without events (R6), repair of parked movements (R8), daily ledger-vs-counters check per device and between devices, `sync status` details for the owner.
8. **Event schema versioning rules** (D15.10) with a real v2 test, backward compatible; `shop_setting.changed`.
Mandatory tests (TEST_MATRIX S5d-*): retry and back-off, crash and restart at every step of onboarding, conflict cases, sync recovery after restore, duplicate injection, stale-write rejection, offline billing throughout, printed invoice numbers never change.
Not in S5d: screens (S5e), the 5-year archival (S5e/S6), real AWS (separate rehearsal).


### S5e. Sync dashboard, recovery and integrity

```
STEP S5e: Visibility and repair.
1. Local Sync page in the app: state, last sync, pending count, failed events with reason,
   conflicts, device list, 'Sync now', 'Retry failed'.
2. Integrity verification: per-tenant hash/count checks per table and ledger-vs-counter
   comparison between local and cloud; report differences without auto-fixing money.
3. Interrupted sync recovery: crash during push, during apply, during pull; each leaves a
   consistent database and resumes.
4. Cloud-side per-device status endpoint for the future admin dashboard.
ACCEPTANCE: simulated crashes at every step leave data consistent (tests).
BRING BACK: crash-test matrix with real results.
```

### S5f. Two-database simulator tests

```
STEP S5f: End-to-end proof for Mode C on real PostgreSQL.
Build a scripted simulator: two or three device databases + a sync server.
Scenarios: both offline billing; reconnect; duplicate delivery; interrupted sync; both sell
the last unit; both change the same customer; both create the same medicine; refunds across
devices; tenant isolation with two stores; large backlog; clock skew.
Fix real bugs found, each with a regression test. Write the result table honestly.
ACCEPTANCE: every scenario has a recorded result; ledger sum == counters on every device.
BRING BACK: the table, plus what I must still test on two real PCs.
```

### S6a. Release pipeline and hosting layout

```
STEP S6a: Repeatable release.
1. One command builds: frontend, Nuitka backend, installer, updater, signs, computes
   SHA-256, writes release metadata (version, channel, min supported version, DB schema
   revision, notes, size, hash, signature).
2. S3 layout: releases/v1.0/Medverse_Setup.exe etc.; channels latest-stable.json and beta.
   CloudFront in front; the website's download link points to latest stable.
3. Update-manifest signing with the SEPARATE update key (private key never in the repo).
4. Scripts to upload and to promote a release; do not run anything against AWS.
5. What gets uploaded is ONLY the signed Medverse_Setup.exe (which contains the Nuitka
   standalone build) plus its manifest. Never raw Nuitka output. The same file serves new
   customers (website download button) and existing customers (updater).
6. v1 policy: every release is a FULL installer. No delta/patch updates. Record this as an ADR
   with the reason (simplicity, safety) and when to revisit.
7. Write docs/local-first/runbooks/RELEASE_HOWTO.md: the exact steps I follow to publish v1.1 after v1.0.
ACCEPTANCE: dry run produces a complete release folder locally.
BRING BACK: the manifest example and the AWS setup checklist for me.
```

### S6b. Automatic updater

```
STEP S6b: Separate updater program (not inside the main exe).
1. Check for updates (compatibility with installed version and schema), show release notes,
   download with progress and resume, verify SHA-256, verify manifest signature, verify the
   installer's Authenticode signature.
2. Do not update while a bill is in progress or sync is mid-batch: add a backend 'safe to
   update' endpoint and defer otherwise.
3. Before install: pg_dump backup, keep previous app folder. Then run the downloaded
   Medverse_Setup.exe in the silent UPGRADE mode defined in S3c. After install: start, health
   check, migrations; on failure restore app folder + database and report.
4. Never touch ProgramData data, config, licence, backups or user files.
5. Update log file and a 'last update result' screen.
6. Tests with a fake release server for: success, bad hash, bad signature, interrupted
   download, failed migration, rollback.
ACCEPTANCE: tests green; Windows commands for me to run a real update v1.0 to v1.1 and a
forced failure.
BRING BACK: results of both Windows runs.
```

### S6c. Package the updater (added after S6b; PLAN had no S6c text, this is what the S6c prompt asked)

```
STEP S6c: Put the S6b updater on the customer PC. No new feature.
Nuitka target medverse_updater.exe; installer puts it in {app}\updater with the public update key;
updater.json written once (never overwritten on upgrade); self-replacement solved (the updater runs
from a copy); Start menu "Check for updates"; optional check-only schedule; "update available"
shown in the app; release manifest says updater.included.
ACCEPTANCE: tests green (Linux), Windows commands for Test 23. Nothing silent, ever.
```

### S7. Admin dashboard

```
STEP S7: Central admin dashboard for licences and fleet (React, served by the licence
server). Reuse the existing Super Admin screens only as visual reference.
Show: total customers, active/expired licences, registered devices, installed versions,
sync status and last sync per device, failed sync events, activate/deactivate devices,
subscription expiry and renewal, revoke, release management (upload metadata, promote
channel, minimum supported version). Admin auth with MFA if feasible, role separation, audit log.
No access to customers' local databases.
ACCEPTANCE: component and API tests; manual click-through list for me.
BRING BACK: what is built, what is deferred.
```

### S8a. Security audit

```
STEP S8a: Audit, then fix. Check: secrets in repo/installer/logs; licence signature and
replay handling; update signing; PostgreSQL exposure (port scan test); firewall scope; LAN
auth, session fixation, CSRF with the chosen transport; idempotency abuse; sync tenant
isolation; gateway abuse and quotas; path traversal in restore/import; installer and service
permissions (ACLs on ProgramData); dependency vulnerabilities (pip-audit, npm audit);
Nuitka build contents (no sources/maps/.env). Produce a findings list with severity and fix
each High finding with a test. Be explicit about residual risks (a determined attacker can
still reverse a compiled exe).
BRING BACK: findings table and remaining risks.
```

### S8b. Full test matrix and release candidate

```
STEP S8b: Execute the matrix in TEST_MATRIX.md. For each item: environment, who ran it,
result, evidence. Anything not executed is marked NOT RUN, not passed. Include: Single PC
(fresh install, offline billing, restart, backup/restore); LAN (Ethernet x2, Wi-Fi x2,
mixed, DHCP change, server shutdown/restart, firewall, auth, simultaneous billing,
concurrent inventory); Cloud Sync (two DBs, offline both, reconnect, duplicates,
interrupted, conflicting stock, simultaneous invoices, tenant isolation, integrity);
Licence and updates (valid, invalid, expired, device limit, grace, update, failed update,
rollback, database preserved). Produce the release-candidate go/no-go list.
```

### S9 (optional). Migrate existing cloud customers

```
STEP S9: Per-tenant export from the cloud SaaS database to a local install. Export by
client_id with referential integrity, import into a fresh local database via migrations,
verify row counts and money totals (sales, dues, stock) before and after, keep the cloud
copy untouched until the customer signs off, documented rollback. Dry-run mode first.
Use real tenants only after a rehearsal on a copy.
```

## 10. Test matrix (who runs what)

- Claude sandbox can run: backend pytest, SQLite and PostgreSQL integration and concurrency scripts, sync simulator, frontend typecheck/build/tests, mocked updater and licence tests.
- You must run on Windows: embedded PostgreSQL lifecycle, service install, Nuitka build and smoke test, installer on a clean VM, firewall and discovery, two-PC LAN tests (Ethernet, Wi-Fi, mixed, DHCP change, server shutdown), real update and rollback, antivirus/SmartScreen behaviour, power-cut drills.
- Every result goes into PROGRESS.md as Verified (command + output summary) or NOT RUN. Never as 'should work'.

## 11. What I need from you before S1

- Your answers to D1 to D10 (or 'accept all').
- Whether the code-signing certificate is bought or planned.
- Which AWS region and whether you already have a domain for licence/sync/downloads.
- A Windows 10/11 test PC or VM, and two extra PCs for LAN tests later.
- Confirmation that existing cloud customers stay on the SaaS until Phase 9.
