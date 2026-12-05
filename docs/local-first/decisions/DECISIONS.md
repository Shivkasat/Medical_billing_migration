# DECISIONS - Architecture Decision Records (ADRs) for Medverse Local-First

Written in step S1 (documentation only, 10 Nov 2026). One ADR per decision D1 to D10 from PLAN.md section 3. Facts quoted from the code were checked against repo_s0b_local_first.zip (alembic head 0023, 58 tables).

## Index of decisions (added by the docs step; ids and text below are unchanged)

One file on purpose: the addenda of a decision sit next to it and the code, tests and other documents cite "DECISIONS.md D2 addendum" and the like; splitting into one file per id would break those citations. The D-ids D1 to D16 are unchanged.

- [0. Status of the owner's answers](#0-status-of-the-owners-answers)
- [D1. Database: bundled PostgreSQL 16, private to the Medverse service](#d1-database-bundled-postgresql-16-private-to-the-medverse-service)
- [D2. Desktop shell: Windows service + launcher (WebView2, browser fallback)](#d2-desktop-shell-windows-service--launcher-webview2-browser-fallback)
  - [D2 addendum (S2c, 12 Nov 2026): service wrapper = WinSW, launcher without tray](#d2-addendum-s2c-12-nov-2026-service-wrapper--winsw-launcher-without-tray)
- [D3. LAN transport and cookies: HTTPS with a per-store local certificate authority](#d3-lan-transport-and-cookies-https-with-a-per-store-local-certificate-authority)
- [D4. Sync model: domain-event outbox + append-only inventory ledger](#d4-sync-model-domain-event-outbox--append-only-inventory-ledger)
- [D5. Invoice numbering](#d5-invoice-numbering)
- [D6. Features not part of the desktop product are flagged off, not deleted](#d6-features-not-part-of-the-desktop-product-are-flagged-off-not-deleted)
  - [D6 addendum (S2d, 12 Nov 2026): how the Nuitka build keeps the panels out](#d6-addendum-s2d-12-nov-2026-how-the-nuitka-build-keeps-the-panels-out)
  - [D6 addendum (S2e, 13 Nov 2026): the frontend bundle](#d6-addendum-s2e-13-nov-2026-the-frontend-bundle)
- [D7. Things that must be obtained, and key custody](#d7-things-that-must-be-obtained-and-key-custody)
  - [D7 addendum (S3a, 13 Nov 2026): what was verified about AWS, and what was built](#d7-addendum-s3a-13-nov-2026-what-was-verified-about-aws-and-what-was-built)
- [D8. The licence server is a new, separate project](#d8-the-licence-server-is-a-new-separate-project)
  - [D8 addendum (S3a, 13 Nov 2026): the licence server as built](#d8-addendum-s3a-13-nov-2026-the-licence-server-as-built)
  - [D7/D8 addendum (S3b, 14 Nov 2026): the desktop licence client as built](#d7d8-addendum-s3b-14-nov-2026-the-desktop-licence-client-as-built)
- [D9. Cloud Sync data categories](#d9-cloud-sync-data-categories)
- [D10. Existing cloud customers are not migrated in Phases 2 to 8](#d10-existing-cloud-customers-are-not-migrated-in-phases-2-to-8)
- [D2 addendum (S3c): installer, upgrade mode and where the logic lives](#d2-addendum-s3c-installer-upgrade-mode-and-where-the-logic-lives)
- [D11. The cloud gateway (S3d): no vendor key in the desktop product](#d11-the-cloud-gateway-s3d-no-vendor-key-in-the-desktop-product)
- [D12. Inbound WhatsApp bot on a desktop (ADR for your decision; NOT built)](#d12-inbound-whatsapp-bot-on-a-desktop-adr-for-your-decision-not-built)
- [D3 addendum (S4a, 15 Nov 2026): how the LAN certificate step was built](#d3-addendum-s4a-15-nov-2026-how-the-lan-certificate-step-was-built)
- [D3 addendum 2 (S4b, 15 Nov 2026): the LAN client shell and connection experience](#d3-addendum-2-s4b-15-nov-2026-the-lan-client-shell-and-connection-experience)
- [D3 addendum 3 (S4c, 16 Nov 2026): what the real-PostgreSQL drills found and what was changed](#d3-addendum-3-s4c-16-nov-2026-what-the-real-postgresql-drills-found-and-what-was-changed)
- [D4 addendum (S5a, 18 Nov 2026): sync preparation as built](#d4-addendum-s5a-18-nov-2026-sync-preparation-as-built)
- [D13. The cloud sync server (S5b): tokens, atomicity, limits, policy, database version](#d13-the-cloud-sync-server-s5b-tokens-atomicity-limits-policy-database-version)
- [D14. The device sync agent (S5c): snapshot, deleted masters, poison events, merge, intervals](#d14-the-device-sync-agent-s5c-snapshot-deleted-masters-poison-events-merge-intervals)
- [Owner approvals of 22 Nov 2026 (D13 and D14) and D15: requirements for the rest of the sync series](#owner-approvals-of-22-nov-2026-d13-and-d14-and-d15-requirements-for-the-rest-of-the-sync-series)
  - [Approval of D13 (sync server, S5b)](#approval-of-d13-sync-server-s5b)
  - [Approval of D14 (device agent, S5c)](#approval-of-d14-device-agent-s5c)
  - [D15. Non-negotiable properties of the sync system (owner requirements)](#d15-non-negotiable-properties-of-the-sync-system-owner-requirements)
  - [Compatibility check of the cloud PostgreSQL (D13 E, do BEFORE migration 0025)](#compatibility-check-of-the-cloud-postgresql-d13-e-do-before-migration-0025)
- [Revised scope of S5d (owner decision: onboarding of devices WITH local data is in scope)](#revised-scope-of-s5d-owner-decision-onboarding-of-devices-with-local-data-is-in-scope)
- [D16. S5d decisions (device onboarding, safe merge, conflicts, numbering, recovery)](#d16-s5d-decisions-device-onboarding-safe-merge-conflicts-numbering-recovery)
- [D17. S5e decisions (Sync page, integrity check, scheduler, optional pairing check, crash safety)](#d17-s5e-decisions-sync-page-integrity-check-scheduler-optional-pairing-check-crash-safety)
- [D18. S5f decisions (proposed, owner approval pending: double refund, two wrong clocks, clock set back)](#d18-s5f-decisions-proposed-owner-approval-pending-nothing-below-is-built-the-code-behaves-as-described-in-today)
- [D19. S6a release pipeline (proposed, owner approval pending: full installers only, update key, channels, website download)](#d19-s6a-release-pipeline-proposed-owner-approval-pending-built-in-s6a-the-owner-has-not-approved-it)
- [D20. S6b updater (proposed, owner approval pending: separate program, safe-to-update rule, roll back policy)](#d20-s6b-updater-proposed-owner-approval-pending-built-in-s6b-the-owner-has-not-approved-it)
- [D21. S6c packaged updater (proposed, owner approval pending: run from a copy, installer writes updater.json once, check-only schedule, available.json)](#d21-s6c-packaged-updater-proposed-owner-approval-pending-built-in-s6c-the-owner-has-not-approved-it)
- [D22. S7 admin dashboard (proposed, owner approval pending: register-only releases, TOTP, live sync status, same-origin UI)](#d22-s7-admin-dashboard-proposed-owner-approval-pending-built-in-s7-the-owner-has-not-approved-it)

## 0. Status of the owner's answers

The S1 prompt arrived with the answer fields still as placeholders (`<FILL IN: ...>`). Under the owner's instruction not to ask extra questions, every decision below is recorded as **ACCEPTED (PLAN.md recommendation) - answer was blank, to be confirmed** (open question Q1 in ARCHITECTURE.md section 10). If the owner changes any of them, only that ADR and the steps that depend on it are redone. Nothing has been built on these decisions yet, so changing one now is cheap.

| ID | Decision (one line) | Status | Earliest step that depends on it |
|---|---|---|---|
| D1 | Bundled PostgreSQL 16, private, no SQLite | Accepted (default) | S2b |
| D2 | Windows service + launcher in WebView2 (tool chosen in S2c) | Accepted (default) | S2c |
| D3 | LAN = HTTPS with a per-store local CA; HTTP fallback only with a warning | Accepted (default) | S2a (cookie flag), S4a |
| D4 | Sync = domain-event outbox + append-only inventory ledger, integer PKs + sync_uuid | Accepted (default) | S5a |
| D5 | Invoice numbers: legacy format in Single/LAN, device-prefixed in Cloud Sync | Accepted (default) | S5d |
| D6 | SaaS-only modules are flagged off in desktop builds, never deleted | Accepted (default) | S2a |
| D7 | Obtain: signing certificate, AWS layout, domains, two separate Ed25519 key pairs | Accepted (default); items outstanding | S3a, S3c, S6a |
| D8 | Licence server is a separate project | Accepted (default) | S3a |
| D9 | Sync data categories (default list, configurable per store) | Accepted (default), refined in DATA_CATEGORIES.md | S5a |
| D10 | Existing cloud customers are not migrated until optional Phase 9 | Accepted (default) | S9 |

Section 11 answers from PLAN.md (code-signing certificate, AWS region and domain, Windows test PC/VM and two LAN PCs, existing customers stay on SaaS) were also blank. They are listed as open questions Q2 to Q5, none of them blocks S2a.

Format of each ADR: Context, Decision, Consequences, What would make us revisit.

---

## D1. Database: bundled PostgreSQL 16, private to the Medverse service

**Context (verified in the code).**
- The backend is SQLAlchemy 2 (sync) + psycopg2-binary + Alembic. 42 lines using `with_for_update`, `skip_locked`, `to_char` or `date_trunc` in 20 files (routers: sales, refunds, sale_edit, purchase_edit, purchase_returns, purchase_bills, payments, stock_transfers, branches, reports, superadmin*; core: batches, branch_stock, profit_report, reminders and the website/storefront modules).
- Billing correctness depends on row locks: `POST /api/sales` locks the shop's `clients` row, then products, then batches (D25/K4 in the code comments) so invoice numbers (`generate_invoice_no` reads the newest row) never collide.
- The test suite runs on SQLite, where `with_for_update` is a no-op. Row locks, `to_char` and `date_trunc` have never run on PostgreSQL in any automated test (S0 finding).
- `config.py` requires `DATABASE_URL` at import; `run_offline.ps1` already works against an existing PostgreSQL but does not create or manage one.

**Decision.** Ship PostgreSQL 16 inside the installer, owned and started by the Medverse service. It listens on 127.0.0.1 only, on a dedicated port (proposed 54329, to avoid a customer's own PostgreSQL on 5432), with a random password generated at install and stored in a file under `%ProgramData%\Medverse\config` protected by ACL. No SQLite mode.

**Consequences.**
- Installer grows by roughly the size of a PostgreSQL 16 Windows binary set (to be measured in S2b/S3c, not guessed here).
- We must own the database lifecycle: initdb, start/stop, stale `postmaster.pid`, port conflicts, disk full, backup before every migration, restore (S2b).
- PostgreSQL on Windows refuses to run under an account with administrator rights, so the service and its child postgres process must run under a non-admin service account (virtual account `NT SERVICE\Medverse` proposed). To be confirmed on Windows in S2b.
- All the existing PostgreSQL-specific code stays valid. SQLite stays a test-only database for now.
- Real-PostgreSQL concurrency testing becomes mandatory (S4c) because LAN mode exposes the lock paths for the first time.
- Backups are `pg_dump`, not the JSON export. The JSON export (`/api/backup/export`, version 3) omits batches, branch_stock, customers, doctors, purchase bills/payments/returns, expenses, branches and users, so it is not a safe backup for the desktop product (see also K30).

**Revisit if.** PostgreSQL proves unreliable on customer machines (repeated corruption, antivirus interference we cannot work around), or the installer size becomes a sales blocker, or a customer segment needs a zero-install tablet/phone mode. A SQLite rewrite would be a project, not a setting.

**What S2b implemented for D1 (11 Nov 2026; verified on Linux/PostgreSQL 16.15 only, Windows NOT RUN).**
- Data folder is `<data>\\pgdata` (not `<data>` itself, so later steps can keep other files in `data\\`). initdb writes to `pgdata.initializing` and the folder is renamed only when initdb succeeded: a power cut during initdb never leaves a half-made `pgdata`.
- Two roles, two password files in `config\\` (random, 64 hex characters, created once, never logged, passed to child programs in `PGPASSWORD`, never on a command line): bootstrap superuser `medverse_admin` (`pg_admin.key`, only for create/rename/drop of databases) and the application role `medverse` (`db.key`, NOSUPERUSER, owns database `medverse`). `config.py` builds `DATABASE_URL` from `db.key` in desktop modes when none is set explicitly. A lost `db.key` is repaired (ALTER ROLE with a new password); a lost `pg_admin.key` for an existing cluster is an error, never a silent new password.
- Listens on 127.0.0.1 only, port 54329 (env `MEDVERSE_PG_PORT`), no unix socket, scram-sha-256, fsync/synchronous_commit/full_page_writes on, weekday-rotating server log in `logs\\postgres\\`. If the port is taken by another program the start FAILS with a clear message (no silent port hopping, because the backend must know the port).
- Cluster locale: ICU `en-US` collation (names sort case-insensitively at the first level, like the cloud database) with a logged fallback to the C locale if the PostgreSQL build has no ICU. This cannot be changed later without a reindex: confirm it on the real Windows binaries (open question Q15).
- Backups: `pg_dump -Fc` + JSON manifest (revision, key-table row counts, sha256) taken inside one exported snapshot so the counts describe exactly what is in the file. Restore always goes into a FRESH database; "replace live" renames live to `medverse_before_restore_<time>` and the restored copy to `medverse` in ONE transaction and keeps the old data until someone drops it.
- Migrations run from Python with an Alembic `Config` built in code (no `alembic.ini`), because `env.py` calls `fileConfig()` for a config file and that would replace the service's own log handlers. A pre-migrate backup is mandatory unless the database is brand new; a failed upgrade rolls back as a whole (all pending revisions share one transaction) and the backup is kept.

---

## D2. Desktop shell: Windows service + launcher (WebView2, browser fallback)

**Context.**
- A LAN server must keep running when nobody is logged in to the server PC and must survive a user logging out.
- Today there is no service, no launcher, no tray. `run_offline.bat/.ps1` starts one uvicorn in a console window.
- The SPA is served by the backend itself (`core/spa.py` mounts `frontend/dist`), so a browser window is enough to use it.

**Decision.** The backend, PostgreSQL manager and background jobs run as one Windows service (`medverse_service`). A small separate launcher program waits for `/healthz`, then opens the app in an Edge WebView2 window; if WebView2 is missing or fails, it opens the default browser. Single instance only. The exact service wrapper (WinSW vs NSSM vs pywin32) and launcher technology are chosen and justified in S2c.

**Consequences.**
- Installing a service needs administrator rights at install time (fine for an installer).
- Two processes to ship and sign: service exe and launcher exe.
- `/healthz` must grow (database status, app version, no secrets) in S2c. Today it only does `SELECT 1`.
- LAN Client installs contain only the launcher (no backend, no database, no PostgreSQL).
- WebView2 Evergreen runtime is present on current Windows 10/11 but not guaranteed; installer must check and fall back to the default browser.

**Revisit if.** WebView2 causes support problems (cookies, certificate trust, printing) that a plain browser tab would not, or a customer needs a full kiosk shell.

---

### D2 addendum (S2c, 12 Nov 2026): service wrapper = WinSW, launcher without tray
Compared for ONE Python/uvicorn process that must run as a non-admin account with automatic recovery:

| | WinSW | NSSM | pywin32 service class |
|---|---|---|---|
| Maintained | yes (GitHub, signed releases) | last release 2014 (2.24; a 2.24-101 pre-release exists) | yes, but it is a Python library |
| Config | XML file, reviewable, generated by our script | registry values set by commands | Python code inside the app |
| Recovery | `<onfailure>` x3 then stop, `<resetfailure>`; writes the SCM recovery actions | per exit code actions (nicest feature) | `sc failure` set by hand |
| Graceful stop | `<stopexecutable>` runs our `medverse_service stop` (stop-request file), kill only after `<stoptimeout>` | sends Ctrl+C / WM_CLOSE | in-process `SvcStop` |
| Extra dependency in the app | none (one exe next to the service) | none | pywin32 + its post-install step, a Nuitka headache, service code tied to Python |
| Virtual account `NT SERVICE\Medverse` | `sc config obj=` after install | same | same |

Chosen: **WinSW**. Reasons: maintained; the service is a separate exe so our Python code stays a normal console program (the same process runs under pytest, in a terminal and as a service, which is what S2c tested on Linux); stop does not depend on the Windows service stop signal reaching Python; the XML is easy for a support person to read. NSSM's per-exit-code action would have let "database update failed" (exit 3) skip restarting; with WinSW the restart is bounded instead (10 s, 30 s, 60 s, then it stays stopped) and the supervisor leaves a clear message in `service_status.json` and `service.log`. Risk to verify on Windows: that WinSW really sets the SCM failure flag so a crash (taskkill /F) triggers the restart; the install script also runs `sc failureflag` itself.
Service account: virtual account `NT SERVICE\Medverse` (no password, not an administrator). `acl.harden_install_dirs` runs after the service exists (install script). The service folder (WinSW exe + XML) is writable only by SYSTEM and Administrators.
Single instance: an OS file lock in `data\run` (released by the OS after kill -9, so a crash never leaves a stale lock). Stop: a stop-request file, because a Windows service cannot count on getting Ctrl+C.
Launcher: window (pywebview / Edge WebView2, `gui="edgechromium"` only) or default browser; a named mutex gives one launcher per user. **No tray icon in S2c** (pystray + Pillow for little gain); add later if the owner wants one. The launcher imports no database library, so a LAN client PC can ship it alone.
Ordering rule kept from S2b: a failed database update never starts the application (exit 3, PostgreSQL stopped, status `blocked`).

## D3. LAN transport and cookies: HTTPS with a per-store local certificate authority

**Context (verified in the code).**
- `config.py`: `cookie_secure = not debug`. Any APP_ENV other than development/testing sets the session cookie `Secure`. A browser on another PC opening `http://192.168.x.x:PORT` silently drops a Secure cookie, so login appears to work and then every request is anonymous (your docs call this K37).
- Sessions are signed cookies (`core/session.py`, cookie names `client_session`, `sa_session`, `sales_session`), CSRF is a signed double-submit cookie (`core/csrf.py`). Both are keyed by `SECRET_KEY`, so `SECRET_KEY` must be generated once on the server and never change.
- `main.py` adds `Strict-Transport-Security: max-age=31536000; includeSubDomains` whenever not in debug.
- CSP and `Permissions-Policy` in `main.py` mention camera/microphone for OCR and voice billing, but a search of `frontend/src` found no `getUserMedia`, `SpeechRecognition` or CDN reference, so today no UI feature needs a browser secure context. That may change.

**Decision.**
- **Single PC:** plain HTTP on `127.0.0.1` only, `cookie_secure = false` in `single` mode (loopback is reachable only from the same PC).
- **LAN Server:** HTTPS. At first run of the server a per-store local CA is created; the server certificate is issued by it for the server hostname (and current IPs as SAN). Each LAN client PC installs that CA into the Windows trusted roots during client setup (admin prompt), so WebView2 and Edge trust the server with no warnings. `cookie_secure = true`.
- **Fallback:** HTTP on the LAN with `cookie_secure = false` and a permanent visible warning banner, only if the owner explicitly chooses it in the wizard.
- Non-secret mode settings live in the config file; the decision is exposed as a setting, not hard-coded.

**Consequences.**
- The CA private key stays on the server only (ACL protected). The CA should carry a name constraint limited to the store's hostname/IP range so a stolen CA cannot sign certificates for google.com. To be confirmed when building S4a.
- The server certificate must be renewed (proposed 2 years) and re-issued when the hostname or IP set changes; discovery must show a clear "certificate does not match" error.
- HSTS with `includeSubDomains` for a LAN hostname is sticky in browsers; in `lan_server` mode HSTS must be off or short-lived so a later change to HTTP is not bricked. Decide in S2a/S4a.
- Installing a root certificate on client PCs is the highest-friction part of client setup; S3c/S4b wizard must automate it and S4c runbook must test it.
- Port, hostname and cert settings are added to the port list in ARCHITECTURE.md section 6.

**Revisit if.** Installing a CA on client PCs is blocked by customer IT policy in a meaningful share of shops (then promote the HTTP fallback with warning), or browsers change rules for private-IP HTTPS.

---

## D4. Sync model: domain-event outbox + append-only inventory ledger

**Context (verified in the code).**
- Every primary key is an auto-increment integer: two offline devices will both create id 1. The only UUID-like value is `clients.client_code`.
- Stock is an overwritten counter in three places: `products.stock_qty`, `branch_stock.qty`, `product_batches.qty_remaining`. `core/stock_movement.py` is a report, not a ledger. Files that change stock today: `routers/sales.py`, `refunds.py`, `sale_edit.py`, `purchases.py`, `purchase_edit.py`, `purchase_returns.py`, `stock_transfers.py`, `products.py` (direct edits), `routers/export.py` (backup import), `core/batches.py`, `core/branch_stock.py`, plus `core/storefront_billing.py` (cloud only).
- A refund is a new negative `sales` row (`REF-`), not a table (`routers/refunds.py`).
- `core/branch_stock.mismatches()` already compares branch rows with the shop total; it is a starting point for the ledger-vs-counter integrity check.

**Decision.** Do not replicate rows. Each device writes a domain event (sale created, payment added, purchase created, refund, stock adjustment, master-data change) into a `sync_outbox` in the SAME database transaction as the business rows. An agent pushes events to the cloud sync server and pulls other devices' events. Applying an event is idempotent by `event_uuid` and writes `inventory_movements` rows; `stock_qty`, `branch_stock` and `qty_remaining` become caches recomputed from the ledger. Integer primary keys stay; synced tables get a stable `sync_uuid`; foreign keys inside payloads are sync_uuids. No last-write-wins for money or stock. Master data uses per-field version plus a conflict log.

**Consequences.**
- Every stock-changing code path in the list above must also write a ledger movement in the same transaction (S5a). That is the largest regression risk of the whole project; it needs the ledger-vs-counter integrity check after every e2e flow.
- Existing code paths keep working unchanged in Cloud/Single/LAN modes (the movement write is additive).
- `sale_edit` and `purchase_edit` (PUT on a saved bill) rewrite rows today; in sync mode they must emit compensating events instead (S5d).
- Negative stock after a merge is allowed and reported as a conflict, never clamped.
- Classification of every table is in DATA_CATEGORIES.md.

**Revisit if.** The simulator (S5f) shows the ledger approach cannot meet correctness or performance targets, or customers do not actually need independent offline PCs (then Mode C is dropped and LAN covers the need).

---

## D5. Invoice numbering

**Context (verified in the code).**
- `generate_invoice_no` (core/billing.py) returns `INV-YYYYMMDD-NNNN` per tenant: it reads the newest row of the day (highest id) and adds one. It is safe only because `POST /api/sales` locks the shop's `clients` row first (D25/K4).
- `generate_refund_no` (S0, K29 fix) uses the highest INV-/REF- sequence of the day plus one, also under that lock.
- `sales.invoice_no` is `UNIQUE (client_id, invoice_no)`, `String(50)`.
- The invoice date part uses the server-local date, the sale timestamp uses UTC (risk R9).

**Decision.**
- Single PC and LAN keep `INV-YYYYMMDD-NNNN` and `REF-YYYYMMDD-NNNN` exactly. One database, one lock, no collision.
- Cloud Sync uses `INV-<DEV>-YYYYMMDD-NNNN` (for example `INV-A-20261110-0001`) and the same for `REF-` and purchase-bill numbers. `<DEV>` is a short device code assigned by the sync server, unique per tenant.
- Cloud mode is untouched.

**Consequences.**
- `generate_invoice_no` and `generate_refund_no` both parse the last dash-separated segment and match on `LIKE 'INV-<day>-%'`; the device format needs a different prefix and the K29 logic must be re-checked (S5d).
- Existing reports and PDF/WhatsApp templates that show `invoice_no` need no change (string is opaque), but anything that parses it must be found by grep in S5d.
- Numbers are unique but no longer gap-free across devices. Tax rules that require a gap-free series per shop would need a per-device series registration; flagged as open question for the owner's accountant (Q13, ARCHITECTURE.md).
- Switching a shop from LAN to Sync mode mid-year: old numbers stay, new numbers carry the device code.

**Revisit if.** Indian GST rules or a customer's auditor require one continuous series across devices (then use device-reserved number blocks instead of a prefix).

---

## D6. Features not part of the desktop product are flagged off, not deleted

**Context (verified in the code).**
- `main.py` registers every router unconditionally and adds `CustomSiteGateway` and `MarketingSiteGateway` middleware. Super Admin (`routers/superadmin*.py`), Sales Executive (`sales_exec.py`), Storefront (`storefront_*.py`), Website Manager (`website_manager.py`, `website_publish.py`), WhatsApp webhook (`whatsapp.py`) and the website build worker (`worker.py` calls `website_build.tick`) are all part of one app.
- 24 of the 58 tables belong to these cloud-only features (DATA_CATEGORIES.md).

**Decision.** A `DEPLOY_MODE` setting (`cloud` default, `single`, `lan_server`, `lan_client`, `sync`) decides what is registered. Desktop modes do not register Super Admin, Sales Exec, Storefront, Website Manager/publish, marketing site, site gateway or the website build worker. Cloud mode must register exactly what it registers today, proven by a test that compares the route list (S2a). No module is deleted.

**OWNER RULE (permanent, set 10 Nov 2026).** Super Admin and Sales Exec code must NEVER reach a customer. The Super Admin and Sales Exec panels stay only with the owner, in the cloud SaaS. Desktop customers are managed by the separate licence server and admin dashboard (D8, S7), not by the old Super Admin. Enforcement, per step:
- **S2a** (done): their routes are not registered in desktop modes, and their modules are not even imported (lazy import in `main.py`); the SPA answers 404 for `/superadmin` and `/sales`.
- **S2d**: exclude the modules (superadmin, sales_exec, storefront, website manager, marketing/site gateway) from the Nuitka build.
- **S2e**: exclude their pages from the desktop frontend bundle.
- **Release check**: must FAIL if "superadmin" or "sales-exec" routes or files are found in a desktop build (TEST_MATRIX X-8 and X-8b).

**Implemented in S2a (what "flagged off" means in code).**
- Cloud-only routers: `superadmin`, `superadmin_branches`, `sales_exec`, `storefront_admin`, `storefront_public`, `storefront_superadmin`, `website_manager`, `website_publish` (column 2 of the `_ROUTERS` table in `main.py`), plus the `CustomSiteGateway` and `MarketingSiteGateway` middleware and the website build step of `worker.py`.
- Result: cloud 264 routes (identical to the pre-S2a snapshot `backend/tests/golden/cloud_routes.txt`); each desktop mode 161 routes = cloud minus 51 `/api/superadmin`, 12 `/api/sales-exec`, 39 `/api/storefront` and 1 `GET /api/auth/support-handoff/{token}`.
- **Judgement call 1, WhatsApp:** `whatsapp.py` is NOT in the owner's list, so it stays registered in desktop modes. Its platform secrets are blank there and the webhook fails closed. To remove it later, set its flag to `True` in `_ROUTERS` and update the counts in `tests/test_deploy_modes.py`. Open for the owner (Q14).
- **Owner decision, `GET /api/auth/support-handoff/{token}` (10 Nov 2026):** the receiving end of Super Admin "login as shop" lives inside `routers/auth.py`. The owner decided it must not exist on a desktop. `main.py` serves a COPY of the auth router without that one route in desktop modes (`_DESKTOP_EXCLUDED_ROUTES`); cloud is unchanged. The code of the handler still sits in `auth.py` and is removed from the build in S2d.

**Consequences.**
- The cloud-only tables still exist in a desktop database (same migrations) and stay empty. This is deliberate: one migration chain, one schema.
- A desktop owner has no Super Admin: first-run provisioning must reuse `core/provisioning.py` (creates Client, 4 roles, all permissions, Owner user, default branch MAIN) without the platform audit and plan pieces that need a Super Admin. Done in S3b/S3c.
- Nuitka bundle still contains the SaaS code unless excluded by import flags; that is an S2d decision, not S1.

**Revisit if.** The bundle size or attack surface of unused SaaS code becomes a problem, in which case split into packages while still keeping one repository.


### D6 addendum (S2d, 12 Nov 2026): how the Nuitka build keeps the panels out
- **Four layers.** (1) `backend/scripts/desktop_build/stage.py` copies `app/` + `alembic/` to a scratch folder and DELETES the 23 excluded modules there (`manifest.EXCLUDED_MODULES`: superadmin, superadmin_branches, sales_exec, storefront_*, website_*, site_gateway, marketing_site and the core modules only they use); (2) the compiler is told `--nofollow-import-to` for each of them; (3) the release check scans the staged source and the finished folder; (4) tests show a desktop process of every entry point never loads them. The repository is never edited.
- **Cut out of the staged copy (not the repo):** the cloud-only rows of `_ROUTERS`, the gateway middleware block and `_DESKTOP_EXCLUDED_ROUTES` in `main.py`; the website-build blocks of `worker.py`; the functions `consume_support_token` (support-handoff, answers the S2a question), `require_superadmin`, `require_sales_exec`, `start_superadmin_session`, `start_sales_session`; all docstrings of `app/` (they quote panel routes and would become strings in the binary). A rule that finds nothing fails the stage, so a source change cannot silently disable it.
- **Stays (D6: one schema):** models of the cloud-only tables, `core/session.py` cookie-routing prefixes, config settings, `PORTAL_*` labels. They are listed per file in `manifest.RESIDUAL_ALLOWED_FILES`; a new reference elsewhere fails the check and the list must equal reality (test). The bare prefixes `/api/superadmin` and `/api/sales-exec` are therefore NOT in the forbidden strings; every panel route (`/api/superadmin/...`) is. Owner can ask to remove the residuals too (small, needs a core/session.py change).
- **Release check rules:** B0 program present, B1 panel names in paths, B2 panel text in any file bytes, B3 sources/maps/.env/keys/caches/tests, B4 secret patterns (never printed), B5 Nuitka module list, B6 alembic data present; S1/S2/S4 for the staged source.
- **Nuitka 4.2.2 pinned** (22 Sep 2026, 7 weeks old; 4.3.x is newer and unproven). Standalone folder, not onefile. Python 3.12 64-bit on Windows. Compiler: MSVC 2022 Build Tools by default (fewer antivirus false positives than MinGW is the common experience, UNVERIFIED here); `-Compiler mingw64` is the fallback. `--lto=no` for the spike (faster builds). Two separate dist folders (service, launcher): the launcher needs no database libraries and has heavy GUI dependencies; multidist was not tried.
- **Data files:** `alembic/` (env.py, script.py.mako, versions) shipped as DATA and run from files, because Alembic loads revision files by path (compiling them would need a different mechanism); located through new `app/frozen.py` (`MEDVERSE_ALEMBIC_DIR` override). `app/_build_info.py` is a compiled module written by the stage (version only, no timestamp). No templates exist (email text is Python). reportlab and tzdata package data included. `sentry_sdk` and `redis` are not compiled in (desktop uses memory rate limit, no Sentry).
- **Outside the step (rule 7):** `app/frozen.py` new; `migrate.default_script_location()` and `main._frontend_dist()` call it (same result in a source checkout, tested).

### D6 addendum (S2e, 13 Nov 2026): the frontend bundle
- **Two bundles, one source tree.** `vite build` stays the cloud bundle. `vite build --mode desktop` writes `frontend/dist-desktop`: Vite replaces `__MEDVERSE_DESKTOP__` with `true`, so `flag ? null : lazy(() => import(...))` drops the Super Admin, Sales Executive and website-builder pages and their imports. A guard plugin makes the build FAIL (not just warn) if any panel source file is still in the bundle; the bare flag name is used in every condition (a re-exported constant is not folded across modules reliably).
- **Storefront too.** The owner rule names Super Admin and Sales Exec; the storefront / website builder is left out as well because D6 and release check X-8 already exclude it from the backend and its API does not exist on a desktop.
- **Release check, frontend part (X-8):** rules F0..F6 (real bundle, panel file names, panel strings, maps / env / keys / sources, secrets, minified, desktop marker). Chunk names are source names plus a hash, so panel pages such as `SaClientsPage` and `SalesApp` are found by stem patterns (`manifest.FRONTEND_PANEL_STEM_PATTERNS`); a test lists the source folders and fails when a new panel file is not matched. The frontend has no residual list: even the bare `/api/superadmin` is forbidden there.
- **Marker.** `<meta name="medverse-edition" content="desktop">` in index.html lets the check refuse a cloud bundle copied by mistake.
- **Not done:** obfuscation (PLAN S2e item 2) and `build_release.ps1`; minified only.

---

## D7. Things that must be obtained, and key custody

**Context.** The desktop product needs signing and cloud pieces that do not exist yet. PROJECT_DOCS records that a real `.env` was once committed to the old Flask repo.

**Decision.**
- A Windows code-signing certificate (OV or EV) for the installer and every exe/dll.
- An AWS account layout for licence server, sync server, cloud gateway, release hosting (S3 + CloudFront), plus domain names.
- **Two separate Ed25519 key pairs:** licence signing and update-manifest signing. Private keys live only in the cloud (AWS KMS or Secrets Manager; Ed25519 support must be checked against current AWS documentation when building S3a). Only public keys are embedded in the desktop app.
- No secret, private key or API key in the repo, installer or logs. Existing committed secrets must be rotated regardless of this project.

**Consequences.**
- Signing is external to the repo: certificate path and password come from environment variables at build time (S3c).
- Until a certificate exists, builds are unsigned and SmartScreen/Defender warnings are expected (risk R2).
- Compromise of the licence key would let anyone mint licences; compromise of the update key would let anyone push code to every install. They must be separate and separately rotatable; embedded public keys need a rotation plan (key id + list of accepted keys), to be designed in S3a/S6a.

**Revisit if.** AWS KMS cannot sign Ed25519 in the chosen region (then use Secrets Manager with in-memory signing, or a different signature scheme), or a hardware token becomes mandatory for the signing certificate (EV certificates usually are, which affects CI).

---

### D7 addendum (S3a, 13 Nov 2026): what was verified about AWS, and what was built
- **Verified in AWS documentation (not by calling AWS):** KMS supports Ed25519: key spec `ECC_NIST_EDWARDS25519` (signing and verification only), signing algorithms `ED25519_SHA_512` (needs MessageType RAW, message 0 to 4096 bytes) and `ED25519_PH_SHA_512` (needs DIGEST). Secrets Manager stores any secret up to 65,536 bytes but does no Ed25519 itself. Automatic rotation exists only for symmetric KMS keys, so rotation of this key is manual. NOT verified: availability of the key spec per region (Q3), `Sign` request quotas, prices, and the pinned `boto3` version.
- **Chosen:** KMS `ECC_NIST_EDWARDS25519` + `ED25519_SHA_512` + RAW for production (private key never leaves KMS); Secrets Manager (seed read into memory) as fallback; the `env` signer (variable or file outside the repo) for development and tests. All three behind one `Signer` protocol; the KMS and Secrets Manager code is tested only against FAKE clients (real AWS NOT RUN).
- **Two keys stay separate:** this server loads only the licence key. A public key file whose `purpose` is not `licence` is refused. Signatures carry a domain prefix per purpose (`medverse-licence-v1\0`, `medverse-keyset-v1\0`; the update manifest will use `medverse-update-v1\0` with its own key pair in S6a).
- **Rotation plan:** key id (`kid`) in every token header, a public key file with statuses `active` (exactly one) / `next` / `retiring`, embedded whole in the desktop app; five-step procedure and the emergency path are in `license-server/docs/KEYS_AND_ROTATION.md`. Start-up self-check: the signer must equal the active key of the file or the server does not start.
- **Token format:** hand-written JWS-like (`header.payload.signature`, Ed25519, algorithm and type pinned, no JWT library, no algorithm negotiation). Replay protection by a client nonce echoed inside the signed payload plus a server-side single-use nonce table.
- **The shipped public key file is a DEV key** (`lic-dev-1`, environment `dev`); its private half was made in the sandbox and is not delivered. A `LICENSE_ENV=prod` server refuses a dev file.

---

## D8. The licence server is a new, separate project

**Context (verified in the code).** Licensing-like data exists inside the SaaS backend: `clients` (client_code, plan_id, subscription_expiry, is_trial, status, force_logout_after), `subscription_plans` (max_users, max_branches, ...), and the expired/suspended = read-only rule in `core/deps.py` for every write method. That code lives in the same app that is shipped to customers, so it can be edited or bypassed locally.

**Decision.** Build `license-server/` as its own FastAPI + PostgreSQL project (S3a) that does not import desktop backend code. The existing Super Admin screens are a visual reference only. The desktop app reuses the read-only-when-expired behaviour of `core/deps.py`, but its source of truth is a signed licence file verified with the embedded public key.

**Consequences.**
- Two codebases to deploy and monitor. The licence API contract becomes a versioned interface.
- In desktop modes the local `clients` row and `subscription_plans` row are only a local mirror; limits come from the licence (S3b).
- The licence tenant id must equal the local `clients.client_code`; a licence for another tenant is refused.

**Revisit if.** Running a second service costs more than it saves for a small customer base (then start with licence checks on the existing cloud app but still keep the signing separate).

---

### D8 addendum (S3a, 13 Nov 2026): the licence server as built
- `license-server/` (package `license_server`, not `app`, so it cannot collide with the backend package): FastAPI + SQLAlchemy 2 + PostgreSQL, own Alembic chain (0001). Nothing imported from `backend/` (static scan, runtime import check and a grep are tests).
- **Tenant id = store id = `clients.client_code`** (D8): `tenants.store_id`, max 20 characters (the width of `clients.client_code`), default shape `CL-XXXXXXXX` like the SaaS generator. `tenant_id` in activate/refresh is optional (a first install has no local shop yet) and refused with `wrong_tenant` when it differs.
- **Judgement calls (all changeable):** (1) licence keys are stored only as SHA-256 hashes, shown once at creation (`MVLK-` + 100 random bits); (2) after activation the device authenticates with a per-device secret (hash stored), not with the licence key, so a leaked key alone cannot refresh or deactivate a running install; (3) a dead PC can only be deactivated by the vendor (admin API), no self-service yet (open question H5); (4) renewal counts from the later of old expiry and now; (5) `renew` and `revoke` are admin-only (the desktop picks up a renewal through `refresh`); (6) every activated device counts towards `device_limit` (Q6: LAN client PCs must not be activated, or a role field is added later); (7) `audit_log` is append-only through a PostgreSQL trigger; (8) rate limits live in the database so several tasks share them; (9) plan catalogue values are placeholders.
- No Super Admin / Sales Exec code, table or screen was reused (owner rule D6): the admin users, sessions, roles (owner / support / viewer) and audit log are new.

---

### D7/D8 addendum (S3b, 14 Nov 2026): the desktop licence client as built
Owner answers in this step: **licence is shop based, not PC based** (Standalone PC = 1 licence; Server + 2 / 5 / 10 LAN clients = 1 licence). Fingerprint tolerance: no answer, assumed (below).
- **LAN client PCs (Q6 / H9) settled:** only the server / standalone PC runs the licence client and is activated; LAN client PCs have no backend and are never activated, so the server needs no change and `device_limit` counts server PCs only.
- **Fingerprint = strict single hash (ASSUMPTION, owner left it open):** `HMAC-SHA256(pepper, v1 | machine id | CPU | board | arch)`, 64 hex. Windows MachineGuid / Linux machine-id is mandatory (no weak fallback such as the host name). A hardware change or Windows reinstall gives `fingerprint_mismatch` -> read-only -> the owner re-activates with the same key (new device row; the vendor may need to free a slot). Tolerance (2 of 3 parts) would need a server change and stays open. The parts are collected separately so that change is possible later.
- **Grace rule confirmed:** writable while `starts_at <= now < expires_at` AND `now <= issued_at(last good answer) + offline_grace_days` (clamped 7..15); grace never passes the expiry. Everything else is read-only (existing `core/deps.py` mechanism, 403 "... Read-only mode.").
- **Not a verdict (keeps the last token):** no network, timeout, non-JSON, 5xx, 429, `nonce_replayed` (one retry), unknown codes, and any answer that fails verification. **Verdict (stored, read-only until a refresh succeeds):** licence_revoked, licence_expired, licence_not_started, device_deactivated, device_unknown, device_auth_failed, fingerprint_mismatch, wrong_tenant. The last five (device_deactivated, device_unknown, device_auth_failed, fingerprint_mismatch, wrong_tenant) are terminal: the daily refresher stops, the owner re-activates.
- **Clock:** the desktop remembers the "last trusted time" (max of server `issued_at` and the PC time, saved at most every 5 minutes, also when the licence is not valid so a clock set back after the grace does not revive it). PC time more than 10 minutes behind it = `clock_rollback` = read-only. A good refresh replaces it with the server time (repairs a clock that once jumped forward); a refresh whose `issued_at` is more than 10 minutes ahead of the PC clock is refused (`issued_in_future`). A rollback state retries the refresh every 10 minutes.
- **Keys:** the embedded list (`embedded_keys.py`, from `license-server/keys/license_public_keys.json`) is the only root of trust; every listed kid (active / next / retiring) verifies; the signed key-set statement of `GET /v1/keys` is NOT used. A dev override file is accepted only if its `environment` is dev/test and the run is a development run (or `MEDVERSE_ALLOW_DEV_LICENCE_KEYS=1`). The shipped list is still the DEV key; a release must replace it (open item).
- **Storage:** `licence.json` in `<ProgramData>\Medverse\license` with `device_secret`, the signed token and the local state, MAC keyed from `SECRET_KEY`; atomic writes. A damaged / edited / foreign file = `tampered` = read-only until re-activation. The folder ACL comes from the installer / `app.desktop acl` (the service never changes ACLs itself, it could lock itself out).
- **Authorisation:** first activation (no local shop) = loopback only + shop data, creates the shop with `client_code = tenant_id`; later activation, refresh, deactivate = logged-in shop owner (these endpoints are NOT blocked by read-only mode); status = public minimal, details = any logged-in user. A failed shop creation after a good activation gives the device slot back.
- **No SaaS code reused (D6):** the router has its own owner check; `core/provisioning.py` is untouched (its shape is repeated in `localshop.py`, without the Super Admin audit row).
- **Open:** DEV key in the build (release check should refuse `dev`), fingerprint tolerance, certificate pinning, DPAPI for the device secret, activation pages (S3c).

## D9. Cloud Sync data categories

**Context.** PLAN.md D9 gave a default list. S1 checked it against all 58 tables.

**Decision.** Adopt PLAN.md D9 as the default, refined by DATA_CATEGORIES.md:
- Synced-ledger: sales (including REF- refund rows), sale_items, sale_payments, purchases, purchase_bills, purchase_payments, purchase_returns, stock_transfers, expenses, plus the new inventory_movements.
- Synced-master: products, product_categories, product_batches (identity only), customers, customer_contacts, doctors, manufacturers, suppliers, branches, shop_settings (3 keys).
- Local-only: draft_bills, tenant_audit_logs, reminder_* and notification_logs, branch_stock (derived cache), users/roles/permissions tables, clients and subscription_plans (singleton/seed), device-local settings and backups.
- Cloud-only: SaaS portals, storefront, website builder, WhatsApp bot (24 tables).
- Categories are configurable per store through the sync policy enforced by the sync server (S5b).

**Consequences.**
- Corrections to PLAN.md wording: "refunds" are rows in `sales`, "batches" sync as identity while their quantity is derived, and `branch_stock` is a derived cache, not synced data.
- Three choices were not given by the owner and default to local-only/sticky: staff logins (Q7), central audit trail (Q8), email opt-out (Q9).
- The counts (9 ledger, 10 master, 15 local-only, 24 cloud-only = 58) must stay true; S5a should add a test that fails when a new model is not classified.

**Revisit if.** The owner needs one shared staff login set across PCs (Q7) or a single audit trail (Q8).

---

## D10. Existing cloud customers are not migrated in Phases 2 to 8

**Context.** The repo is a live multi-tenant SaaS: every business table carries `client_id`, plans and expiry are enforced, and Cloud behaviour must stay byte-for-byte compatible (rule 3).

**Decision.** Existing SaaS customers stay on the cloud SaaS. Cloud mode remains the default and keeps being supported. An optional Phase 9 (S9) builds a per-tenant export/import with row-count and money-total verification and a documented rollback, rehearsed on a copy first.

**Consequences.**
- Every migration written for desktop modes (S5a especially) also runs on the cloud database and must be additive, reversible and safe on production-size data.
- Two products from one codebase for a long time: release process (S6a) must say which artefact goes where.
- No customer data leaves the cloud until S9.

**Revisit if.** Cloud customers ask to move earlier, or running two deployment types becomes too costly.

## D2 addendum (S3c): installer, upgrade mode and where the logic lives

**Decisions (assistant judgement calls, none needs an answer now except the first):**
1. **Licence key is typed on the first-run screen, not in the installer wizard** (deviation from PLAN S3c item 2; reasons and the alternative in OPEN_ISSUES.md). Default: as built.
2. **Inno Setup 6** (as PLAN said unless a better reason). One `Medverse_Setup.exe`; fresh vs upgrade is decided by the existence of `ProgramData\Medverse\config\install.json`, a marker with no secret in it. An existing marker ALWAYS means upgrade (a fresh install over an install would be the most dangerous path), mode is read from the marker, `/MODE=` is ignored.
3. **Decisions live in tested Python, not Pascal:** `installer_tool.py` (detect / configure / acl / service-xml), run from the installed exe (`medverse_service.exe tool ...`, and `medverse_launcher.exe tool ...` on a LAN client, which has no service exe). No new Nuitka target.
4. **Install type is fixed after install.** Changing it = uninstall (data kept) then install. The tool refuses a silent switch because a `lan_server -> single` flip would hide the shop's data from the other PCs.
5. **Service for an installed build runs the compiled exe** (new template `medverse-service-installed.xml.template`); the S2c template (python.exe) stays for developers. Same virtual account, recovery rule and stop-by-request as S2c.
6. **Uninstall:** data kept by default, also when silent. Deleting needs the unticked-by-default box plus a second question (default No), or `/REMOVEDATA=1` in a silent uninstall (for the VM test and for support). The licence slot is NOT freed automatically on uninstall (no internet or secret from the installer); the dialog tells the owner to deactivate in the app first.
7. **Signing:** certificate and password only from `MEDVERSE_SIGN_PFX` / `MEDVERSE_SIGN_PASSWORD`; without them the build says UNSIGNED in a banner. A failed signature fails the build.
8. **Secrets:** the sync pairing code travels in a file, never in a command line; the licence key is not handled by the installer at all.
9. **`/UPGRADE` is the interface for S6b** (`Medverse_Setup.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /UPGRADE /LOG=...`). The updater must check the exit code and `/healthz` afterwards and keep the old installer for a rollback.

**Consequences.** The installer can be tested only on Windows; the Python parts and the text of the scripts are tested here. Firewall and HTTPS of `lan_server` are S4a. A signing certificate is a purchase (H-list) still open.

## D11. The cloud gateway (S3d): no vendor key in the desktop product

**Status: ACCEPTED as built; three assumptions need your answer (marked ASSUMED).**

**Context.** R7: Gemini, Resend and WhatsApp keys must never ship in a desktop build. Bill scan, invoice e-mail, reminders and WhatsApp bills still have to work on a licensed desktop. D8 already gives every desktop a signed, short-lived licence token.

**Decision.**
1. A new project `cloud-gateway/` (package `cloud_gateway`, own tests, own Alembic chain, no import from `backend/` or `license-server/`; `verify.py` is a byte copy of the licence server's, like the desktop's). It holds the three vendor credentials and exposes `POST /v1/bill-scan`, `/v1/email/send`, `/v1/whatsapp/send`, `GET /v1/usage`, `/healthz`. Contract: `cloud-gateway/docs/API_CONTRACT.md`.
2. Authentication is the licence token only (Ed25519, same kid list as the desktop, tenant header must equal the token tenant, validity window, token age <= 72 h and <= the token's own offline grace). A stateless gateway cannot see revocations: the 72 h age limit (the licence server stops issuing tokens to a revoked licence), an operator denylist file and per-store quotas bound the exposure. A copied token is a bearer credential; a per-request MAC bound to the device is the documented future hardening (needs a licence-server change).
3. Limits per store in the gateway database (minute / day / month, one transaction, refunded when the provider did not process the request). Only counters are stored (`usage_counters`); no token, device id, IP, address, text, image or provider id.
4. Desktop modes call the gateway from the three existing choke points (`gemini_ocr.scan_bill`, `email_provider.send` and friends, WhatsApp invoice / reminder). The Gemini prompt and schema live in the gateway for desktop use (a shop can no longer send its own prompt through our key); a backend test keeps the two copies identical. Cleaning of the model answer stays in the desktop code. `config.py` reads no vendor variable in a desktop mode (`_vendor_env`), the desktop WhatsApp settings refuse a token (409), the enquiry bot is closed (D12). Cloud mode: same code path as before (golden route file, cloud tests unchanged).
5. WhatsApp from a desktop uses pre-approved TEMPLATES (`invoice`, `reminder`, 3 parameters). Reason: a free-form text is allowed only inside the 24 h window a customer opens, which needs the inbound webhook, which a desktop cannot have (D12). Templates must be approved by Meta (manual, NOT DONE).
6. E-mail keeps its queue and backoff: the gateway error code decides `transient` (no internet, provider busy, rate limit, stale token = retry; quota, refused address, licence problems = permanent with a clear text).

**ASSUMED (you did not answer; change by telling me):**
* **Hosting:** the gateway runs on the same AWS account and host family as the licence server (H1/H2 still open). Nothing is deployed; `MEDVERSE_GATEWAY_URL` is empty until you decide, and the desktop then says "cloud address is not set" for scan / e-mail / WhatsApp while billing is unaffected.
* **Quotas:** ONE default for every store (bill_scan 6/min 30/day 600/month; email 30/min 300/day 6000/month; whatsapp 30/min 200/day 4000/month); a per-store override exists, per-plan limits are not built (the token carries `plan`, so it is one lookup later).
* **S3c open question (licence key in the wizard vs first-run page):** your answer was a blank template (`<AS BUILT / MOVE TO WIZARD>`), so I kept AS BUILT (first-run page). Nothing in S3d depends on it.

**Consequences.** One more server to run (cost, patching, secrets). Cloud features pause when the licence server has been unreachable for more than the token age limit. WhatsApp and e-mail delivery status (read / delivered) cannot reach a desktop (no webhook): "sent" means "accepted by the provider". The shop's data in a scan photo goes to Google, e-mail content to Resend, bill text to Meta: the same as the cloud product, but it must be said in the privacy text. Revisit if the denylist becomes a daily chore (then add a signed revocation feed from the licence server).

## D12. Inbound WhatsApp bot on a desktop (ADR for your decision; NOT built)

**Status: PROPOSED. Recommended default: option A.**

**Context.** The enquiry bot (customer asks "Dolo 650 available?" and gets an answer) needs Meta to POST to a public HTTPS URL, and an access token stored per shop. A desktop has neither a public URL nor (after D11) any Meta token.

**Options.**
* **A. Disable the bot in desktop modes (built as the default behaviour).** The WhatsApp settings page says so; the webhook route fails closed (no app secret); outbound bills and reminders work through the gateway. Cost: nothing to build or operate. Loss: the bot, and any 24 h free-text window.
* **B. Cloud mirror of SELECTED stock.** The desktop pushes a small read-only snapshot (product name, pack, price, an in-stock yes/no or a rounded quantity band; only products the owner ticks) to the cloud when online; the gateway (or a sibling service) owns the Meta webhook, answers from the snapshot and logs enquiries for the desktop to fetch. Needs: a snapshot table per store in the cloud (new personal-data surface: customer phone numbers and questions), consent text, a data category in D9 (`cloud-mirror`), push/pull code, staleness text ("as of 10:15"), per-store number mapping, abuse limits. Roughly 2 steps of work plus Meta business verification for the shop number. Stock is only as fresh as the last sync.
* **C. Tunnel from the shop PC (Cloudflare tunnel, ngrok).** Rejected: exposes the shop PC, a third-party account per shop, breaks when the PC sleeps.
* **D. Full cloud bot with live stock queries to the PC.** Rejected: needs the PC online and reachable; same problem as C.

**Recommendation.** A for 1.0 (ships now, no new personal-data store). Offer B later as an opt-in paid add-on once the gateway is live and you have seen real demand; if you choose B, S3d's per-store sender mapping and quota table are already the base. **Your decision needed:** A only, or A now + B planned (and then which fields of stock may leave the PC).

**Consequences of A.** Existing cloud shops are unaffected. A shop that relies on the bot should stay on the cloud product (D10).

## D3 addendum (S4a, 15 Nov 2026): how the LAN certificate step was built

**Status: ACCEPTED as built.** Your D3 answer in the S4a prompt was an unfilled template (`<TLS with local CA | HTTP LAN cookie policy>`), so D3 stays as accepted earlier: HTTPS with a per-store local CA; the HTTP fallback is NOT built (it would need the owner-chosen wizard option and the permanent banner; say so if you want it).

1. **CA and certificate** (`app/desktop/lan_cert.py`, pure `cryptography`): ECDSA P-256; CA valid 10 years, server certificate 2 years; created on the first service start in `config\tls\` and renewed automatically (server < 30 days, CA < 90 days left); re-issued when the PC's IP set changes.
2. **Name constraint (the D3 "to be confirmed" point): built, critical.** The CA may sign only the PC's host name, `<name>.local`, `localhost` and the private IP ranges (10/8, 172.16/12, 192.168/16, 127/8, 169.254/16). Proven with a real TLS handshake: a leaf for `www.google.com` signed with the stolen CA key is refused by OpenSSL and by the independent verifier of the `cryptography` package. **Cost: a PC rename needs a new CA and every client re-trusts it** (runbook section 5). Alternative if that is too painful: drop the DNS constraint and keep only the IP constraint (weaker: a stolen CA could then sign google.com).
3. **HSTS stays off** in every desktop mode (decided in S2a, confirmed): a sticky HSTS for a LAN host name would brick a later change.
4. **Discovery = UDP broadcast, stdlib only** (`app/desktop/discovery.py`, port 8444). Justification: mDNS needs the third-party `zeroconf` package (one more thing to freeze with Nuitka), competes with Windows' own mDNS responder, and is often blocked on shop Wi-Fi where subnet broadcast works. The reply carries only PC name, addresses, port, versions and the CA fingerprint; rate limited (20 per second); manual host name / IP entry is always offered and the PC NAME is preferred over the IP (DHCP can change the IP). The Nuitka compile check is NOT RUN (only the standard library `socket` is used).
5. **Sessions:** stateless cookies stay; one extra key `sid` points at a row in `device_sessions`, so the owner can list and end sessions. Only in `lan_server`. Idle (30 min) and absolute (8 h) timeouts unchanged. A cookie without a registered `sid` is refused on a LAN server.
6. **Idempotency-Key** (`app/core/idempotency.py`, desktop modes only, innermost middleware): covers `POST /api/sales`, `/api/sales/{id}/refund`, `/api/sales/{id}/payments`, `/api/purchases`, `/api/purchases/bulk`, `/api/purchase-returns`, `/api/expenses`. Same key and same request returns the stored original answer with `Idempotent-Replay: true`; another request with the key = 422; still running = 409; failed request releases the key. Known gap (documented in the module): a crash between the endpoint's commit and the storing of the answer leaves a `pending` key, and the retry is answered 409 "unknown outcome, check the bill list" instead of running twice. Keys are kept 7 days.
7. **Schema:** migration `0024` adds two empty tables (`device_sessions`, `idempotency_keys`) to EVERY database including the cloud one (the chain is shared). Cloud code never reads or writes them; golden cloud routes and middleware are unchanged.
8. **Firewall:** inbound TCP 8443 + UDP 8444, `profile=private`, `remoteip=localsubnet`, created by the installer for `lan_server` only (`tool firewall add`), removed on uninstall; `status` detects a Public network and prints the exact steps. The Inno script was edited but NOT compiled.
9. **PostgreSQL** keeps `listen_addresses=127.0.0.1`; a check connects to every non-loopback address of the PC and must be refused (`app/desktop/exposure.py`).

## D3 addendum 2 (S4b, 15 Nov 2026): the LAN client shell and connection experience

**Status: ACCEPTED as built.**
1. **Where things live.** A LAN client PC has no backend (ADR D1), so setup is a small local window inside the launcher (`app/desktop/lan_shell.py`, pywebview `js_api`, Python logic in `app/desktop/lan_client.py`). After the server is confirmed the window opens the SERVER's own React screen. The connection strip, write pausing and retry logic are in the React desktop bundle (`frontend/src/lib/connection.ts`, `lanWrites.ts`, `lanMonitor.ts`, `layout/ConnectionBanner.tsx`, `lib/desktopRequest.ts`), so they also protect a browser on the server PC. The monitor asks `GET /api/lan/identity` (S4a): a 404 (single PC, cloud) switches it off and nothing changes there.
2. **Trust on first use, confirmed by the owner.** The CA file is downloaded unverified (nothing to verify against yet), but it is only kept when the owner types at least 12 hex characters of its SHA-256 fingerprint read from the server PC (48 bits; an attacker cannot practically grind a CA with that prefix, and the CA's name constraint limits the damage anyway). The CA must then verify the server's real certificate or it is deleted. It is added to the CURRENT USER's trusted roots (`certutil -user -addstore -f Root`, no administrator, Windows shows its own confirmation) so the WebView2 window trusts it too. Probes are always verified; the launcher's old unverified health check is not used for LAN clients.
3. **Addresses:** https only, PC name preferred, private IPv4 allowed, default port 8443, no paths or credentials; a public IP or `http://` gets a plain sentence.
4. **Compatibility:** `API_COMPAT_VERSION = 1` (`app/desktop/lan_identity.py`). A different version stops the connection and says which PC to update. While a page is open, a changed server API version shows a red strip and pauses saving until F5; a changed app version with the same API only shows an info note.
5. **States:** connecting, connected, reconnecting (first failure), unreachable (3 failures or 20 s), version_mismatch (sticky). Back-off 2, 4, 8, 15, then every 30 s, forever; poll every 10 s when healthy; "online" and window focus trigger an immediate check.
6. **Writes while not connected:** every POST / PUT / DELETE is refused before it leaves the PC with "Nothing was saved ... Nothing is kept for later". Nothing is queued, no local copy, no fake success (the module has no storage and a test proves it).
7. **Retries after a drop:** POSTs to the seven money endpoints carry an `Idempotency-Key`. A dropped request is retried automatically twice (1.5 s, 4 s) with the SAME key; if still down the owner is told the outcome is unknown, and pressing Save again with the same bill reuses the key (kept 10 minutes) so the server runs it once or replays the stored answer. A different bill gets a new key. A normal refusal (4xx) spends the key; a 409 "still processing" keeps it. A frontend test compares the endpoint list with the server's.
8. **Friendly errors in every desktop mode:** a fetch that cannot reach the backend becomes a plain sentence (no "Failed to fetch"), a proxy 502 / 503 / 504 too. The cloud bundle is unchanged: the new code sits behind the compile-time desktop flag and a grep of the cloud build finds none of it.
9. **Not built (listed in OPEN_ISSUES.md):** a "Change server" button, a sessions page and a "LAN server details" page in React, a client that follows the server's IP change by discovery, the Windows Credential/StartUp behaviour, Nuitka compile of the new launcher code.

## D3 addendum 3 (S4c, 16 Nov 2026): what the real-PostgreSQL drills found and what was changed

**Status: ACCEPTED as built; ONE item needs your decision (finding 1, cloud).**
The drills run the real service (`lan_server`, real HTTPS, licence gate on, store CA) against a real PostgreSQL 16 with several signed-in PCs (`backend/scripts/lan_load/`, `tests/test_lan_concurrency_real.py`). Results table: PROGRESS_HISTORY.md "S4c" and `docs/local-first/testing/evidence/lan_load_results.json`.

1. **FOUND: lost stock updates when a purchase races a sale (K26).** Single purchase, bulk purchase, purchase return and the product edit that changes stock took no shop lock (code comment K26, kept 1:1 with Flask in the cloud). 10 purchases + 40 sales at once ended with stock 52 and batches 80 instead of 110, with no error shown to anyone. **Fix (desktop modes only):** `app/core/stock_lock.py` takes the SAME shop lock as billing (D25), first, in those four writers: no new lock order, so no deadlock (0 deadlocks in all runs). **The cloud product still has K26 and the same race.** Making the lock unconditional is a one-line change (`lock_shop_for_stock` without the `is_desktop` test) and a behaviour change for cloud (a purchase waits for a running bill of the same shop). I did NOT do it because you asked for cloud behaviour unchanged: tell me if you want it.
2. **FOUND: a bill can be made twice after a database crash.** PostgreSQL killed between COMMIT and the reply: the commit was durable, the app saw an error, the middleware RELEASED the Idempotency-Key (it assumed a 5xx means nothing was written) and the retry made a second bill. **Fix:** a server error (5xx or an exception) now keeps the key as `unknown`; a retry gets `409 unknown_outcome` ("check the bill list; if the bill is not there, press Save again as a new bill"). The client spends the key at that point so a deliberate second Save is a NEW bill. A normal refusal (4xx) still releases the key.
3. **FOUND: after a kill -9 of the service every PC's last bill stayed "busy" for five minutes.** `busy` now means "this key is running in THIS process right now" (the desktop service runs exactly one uvicorn worker; a test pins it); a `pending` row of a dead process is `unknown` at once. The client waits and retries a real `busy` three times (0.7, 1.5, 3 s) with the same key, which turns a double click into the stored answer.
4. **FOUND: PostgreSQL crash recovery longer than 20 seconds made the service give up** ("did not accept connections within 20 seconds", exit code 1). `pg_manager.wait_until_ready` now keeps waiting while PostgreSQL answers "the database system is starting up", up to 15 minutes, and `start()` keeps waiting when `pg_ctl -w` gave up but the postmaster is alive. A server that does not answer at all still times out at the old limit. Crash recovery was fast in the drills (about 2 to 7 s); a recovery longer than 20 s was NOT reproduced on real PostgreSQL, only unit-tested with a fake clock.
5. **Observed, not changed:** the login rate limit (per address) stays on; a test pool of 12 PCs behind one address has to wait for it, real PCs have their own addresses. S1 numbers (8 PCs, real PostgreSQL, TLS, one sandbox machine): 31 to 43 bills per second.
6. **Not proven by the drills (needs hardware, LAN_TEST_RUNBOOK.md):** real cables, Wi-Fi, the Windows Firewall, a true power cut, DHCP changes on a real router, a crash recovery that takes minutes.
7. **"Stock never negative unless allowed":** the oversell race (12 PCs, 5 units) gives exactly 5 sales and 7 clean 400 refusals and no negative stock. The "allowed negative" setting was not exercised.

## D4 addendum (S5a, 18 Nov 2026): sync preparation as built

**Status: ACCEPTED as built. Nothing syncs yet; no behaviour of cloud, single PC or LAN changed.**
1. **Schema (migration 0025, additive).** `sync_uuid` (NOT NULL, unique per shop) on the 18 synced tables; `device_id` on the 9 ledger tables; `updated_at` and `row_version` on the master tables that lacked them; new tables `device_info`, `sync_outbox`, `sync_inbox`, `sync_conflicts`, `sync_log`, `sync_state`, `tombstones`, `inventory_movements` (full list and rules: DATA_CATEGORIES section 5). Integer keys stay. The migration is ONE chain for cloud and desktop: on the cloud database it adds the columns and backfills `sync_uuid` (one UPDATE per synced table, then a unique index per table) and writes the opening balance into an otherwise unused ledger. **It needs PostgreSQL 13+ for `gen_random_uuid()`** (desktop ships 16); check the cloud server's PostgreSQL version before deploying. Real PostgreSQL 16 timing, 1.5 million synced rows (100k products, 100k batches, 300k sales, 900k sale lines, 50k customers): **upgrade 34.8 s**, downgrade 0.2 s, downgrade + upgrade again 39.9 s, integrity check of the whole ledger 2.8 s, database 969 MB (`docs/local-first/testing/evidence/migration_0025_volume.json`). Run it with the cloud app stopped or in a maintenance window: the unique-index builds and the backfill UPDATEs lock the touched tables.
2. **The ledger is written where every stock change ends, not in each of the 12+ writers.** A SQLAlchemy session hook remembers every product whose counters were touched and, in `before_commit` (same transaction), inserts the movements that make `ledger sum = counter` for it (per product, per (product, branch), per batch). The amount is "counter now minus ledger sum", not the attribute history, so the lazily created branch rows that merely mirror existing stock (a legacy rule), direct edits of `stock_qty` and any other quirk produce exactly the right rows and no double count. Reason and source document are inferred from the documents in the same flush (sale, refund, purchase, purchase return, transfer, sale edit, purchase edit, product opening, stock edit); the movement carries the document's `sync_uuid`. A rolled-back request leaves nothing. **Trade-off:** counters stay the primary data in S5a, the ledger is derived from them; a path that bypasses the ORM (raw SQL, bulk update) leaves the ledger behind and is exactly what the integrity check reports (`ledger.integrity`, `tool ledger-check`, `ledger.reconcile_opening` repairs it and writes the opening balance, idempotent). S5c is where the ledger becomes the source for sync events.
3. **Switched on only in desktop modes** (or `MEDVERSE_LEDGER=1`). The cloud keeps its tables empty and bumps no `row_version` until S5b.
4. **Counters that disagree with each other stay visible** (shop total vs branch rows vs batches): reconcile fixes the ledger to the product total and the check then reports the branch-level disagreement instead of hiding it.
5. **No foreign keys from the ledger to products / batches / branches** (history survives a deleted master row; the delete is a `tombstones` row). A product delete therefore keeps working exactly as before.
6. **Proven on real PostgreSQL, not only SQLite:** the 12 LAN drills (S4c: 7 concurrency scenarios, kill -9 of the service, PostgreSQL stop and kill -9, power-cut style, IP change) now also audit the ledger against all three counters after every scenario: 12 of 12 pass, so a movement is committed or rolled back together with its stock change even when the process dies. `alembic check` on real PostgreSQL finds no drift between models and migrations.
7. **Not done in S5a (by plan):** device registration (`device_info` stays empty, `device_id` columns stay NULL), outbox / inbox writers, conflict handling, the sync server. The harness' zombie-process wait in drill D4 is a sandbox artifact (a killed postmaster can stay a zombie and `pg_ctl status` then says running), not a product change.



---

## D13. The cloud sync server (S5b): tokens, atomicity, limits, policy, database version

Numbering note: the S5b prompt asked for "D11", but D11 (cloud gateway) and D12 (inbound WhatsApp ADR) already exist, so this is **D13**.

**Status: APPROVED on 22 Nov 2026 with the conditions in the approvals section at the end of this file (E, the PostgreSQL version, is still OPEN). Built and tested as the defaults below.**

**Context.** S5a prepared the desktop; nothing syncs yet. S5b adds `sync-server/` (FastAPI + SQLAlchemy 2 + PostgreSQL, own Alembic chain, package `sync_server`, imports nothing from `backend/`, static scan + runtime check). It stores a per-store ordered event log (ADR D4), authenticates devices by a licence-server-signed token and enforces the D9 policy. Contract: `sync-server/docs/API_CONTRACT.md`.

**A. Token and revocation (default as proposed).**
- The licence server issues a **short-lived sync access token** (about 1 h) to an activated device. Ed25519, header typ `medverse-sync/1`, signed over its **own domain prefix** `medverse-sync-v1\0`. A licence token (`medverse-licence-v1\0`) is never accepted and a sync token is never accepted by the licence verifier, even with the same key pair: proven in both directions, also against the real `license_server/verify.py`.
- The sync server verifies **offline** with public keys only (`SYNC_DEVICE_KEYS_FILE`, the licence server's key file). It holds **no private key** and has no setting to load one. Tokens over 24 h lifetime are refused; `licence_expires_at` inside the token is enforced on every request.
- Revocation: the licence server **pushes** device / store status to the sync server's ops API (own domain `medverse-sync-ops-v1\0`, own key file, roles `licence-service` and `owner`); a revoked device is refused on every endpoint at once. If that push is late, the exposure is at most the token lifetime. The alternative (sync server calls the licence server on every register) would make sync depend on the licence server being up.
- **Tenant id comes only from the verified token** (body, query and headers are ignored; a test records every SQL statement of a request of store B and asserts that every statement on a tenant table is scoped by `tenant_id` and that store A's id never reaches the database). Device ids: the token carries the LICENCE device id; at registration the device tells its own `device_info.device_id`, the server binds the two, assigns the **device code** (A, B, ... for D5 numbers) and rejects events whose `device_id` is not the registered one.
- **Not built (needs a small licence-server change, listed in sync-server/docs/AWS_DEPLOYMENT.md section 4):** the licence server's `POST /v1/sync/token` and its revocation push. `tokens.encode_sync_token` is written to be copied there.

**B. Atomicity of a push batch (default).** Per event, with a per-event result list in request order (`accepted` / `duplicate` / `rejected` + code). Technically one database transaction per batch under a per-store row lock; a rejected event (policy, size, validation, id reused) never costs a sequence number and never stops the others; a server failure before commit stores nothing and burns no number. A client that never saw the answer simply sends the same events again.

**Sequence numbers.** `events.seq` is per store, issued from `tenants.last_seq` while the push holds that row locked until commit, so numbers are issued in commit order and a reader that has seen N has seen everything up to N (a bare BIGSERIAL cannot promise this). Pull reads the end of the log first and never returns beyond it. Different stores never block each other; writers of one store are serialised (about 100 ms per 500-event batch).

**C. Limits (defaults, environment variables).** Event 256 KB (canonical JSON), batch 500 events and 5 MB (refused before parsing, also when streamed without Content-Length), pull page 500, depth 24, movements 2000 per event, 200 conflicts per request.

**D. Where policy is edited (default).** Owner-only ops API (`PUT /v1/ops/tenants/{store}/policy`, role `owner`) in this step; the UI is S5e. Policy switches per entity group (6 ledger groups and 10 master groups = the D9 list, all ON by default); a disabled group is rejected per event with `category_disabled`; an event accepted earlier is still acknowledged as `duplicate` after a switch-off. Devices read the policy (`GET /v1/policy`, `policy_version` in heartbeat) and should not emit disabled groups. Note: D9 lists `inventory_movements` as a ledger table of its own; on the wire the movements travel INSIDE their document event (a sale event carries its movements), and the group `stock_adjustments` carries only the movements that belong to no document (opening balance, manual adjustment).

**E. PostgreSQL version (open, please answer).** The sync server's own migration needs nothing special and was tested on PostgreSQL 16.15. Migration 0025 of the SaaS database still needs 13+ (`gen_random_uuid()`). I do not know your real cloud version: **please tell me it**; also whether the sync database may share the RDS instance of the licence server (proposal: its own database, ideally its own instance).

**Rules enforced by the server (S5b).** Stock travels only as ledger movements (`payload.movements`, sync uuids only); counter values (`stock_qty`, `qty_remaining`, `branch_stock`, `branch_qty`, `latest_*`, `amount_paid`, `profit`) anywhere in a payload are rejected; integer ids inside a movement are rejected; the same `event_uuid` with different content is an ERROR (`event_uuid_reused`), never a silent skip; duplicate detection is per store, so one store cannot learn that an id exists in another.

**Consequences.** Mismatches between the contract and S5a's tables (11, listed in sync-server/docs/API_CONTRACT.md section 10 and machine-checked against `backend/app/models/sync.py`): the biggest is that `inventory_movements` keeps INTEGER product / batch / branch ids, which differ per device, so S5c must translate them to sync uuids when it builds events. `sync_outbox` has no `schema_version`, `sync_conflicts` has no stable id, `sync_inbox` has no server sequence column. No cloud SaaS behaviour changed; nothing in `backend/` or `frontend/` was touched.

**Revisit if.** One store's write rate makes the per-store lock a bottleneck (then batch more per request or shard the log per device with a merge on read); or a customer needs a gap-free per-device log for audit.


---

## D14. The device sync agent (S5c): snapshot, deleted masters, poison events, merge, intervals

**Status: APPROVED on 22 Nov 2026 with conditions (join flow is in scope of S5d; retry, conflict and recovery tests are mandatory; issued invoice numbers never change). See the approvals section at the end of this file.**

**Context.** S5a prepared the schema, S5b built the server. S5c writes the outbox from every business transaction, pushes and pulls, applies pulled events idempotently, publishes a
first snapshot, and gets sync tokens from the licence server. Payload shapes: `docs/local-first/sync/SYNC_EVENTS.md`. Cloud, single, lan_server and lan_client never import the agent
(subprocess tests per mode).

**How the capture works (not a choice, a consequence of the code base).** Sales, refunds, edits, purchases, returns, transfers, payments, expenses and masters are written from many
places, so the outbox is written by SESSION HOOKS in the same transaction (like the stock ledger of S5a), after the ledger rows exist. A problem while building an event is logged in
`sync_log` and billing still commits. Sale `amount_paid` / `profit` / `status` are not derivable from the rows alone (a bill paid by one mode has no payment rows), so one flag,
`paid_at_sale`, travels and the receiver recomputes the three.

**A. First snapshot (default).** Only the first device of a store (server log empty) that has data and an EMPTY outbox publishes it: masters as `.upserted` in dependency order, every
historical document without movements, and the WHOLE ledger as `stock.adjusted` chunks, with deterministic event ids so an interrupted snapshot restarts safely; the receiver rebuilds
the counters from the ledger. A device that joins a store that already has events does not publish its own data (it logs `joined_with_local_data`): the join flow (what to do with a
joiner's pre-existing data) is S5d.

**B. A movement of a deleted master (default).** The tombstone written at deletion keeps the old local id in its `reason` (`id:<n>`), so the uuid can still be found. If it cannot,
the event carries a null uuid, the server refuses it (`invalid_movements`), the agent parks it, `sync_log` and the status API show it. Billing never fails because of sync.

**C. Poison events (default).** Permanent server codes (`invalid_event`, `unknown_event_type`, `not_syncable`, `unsupported_schema_version`, `event_too_large`, `payload_too_deep`,
`counter_value_forbidden`, `invalid_movements`, `integer_id_forbidden`, `event_uuid_reused`, `device_mismatch`, `category_disabled`) park the event at once; other refusals after 10
tries. Parked events never block the ones behind them and are visible (`/api/sync/status`, `sync_log`). Network errors, 5xx and 503 busy never count as tries.

**D. Merge of masters in this step (default).** Last writer wins by `(updated_at, row_version)`; the losing remote update is recorded in `sync_conflicts`. Same-business-key rows created
on two devices (branch code, customer mobile, doctor registration, manufacturer code, batch) are the same thing: both keep their uuid and remember the other as an alias.
Ledger documents are never merged. An invoice number that clashes: SUPERSEDED BY D15.8 (the issuing device never changes an issued number; the incoming copy gets a marker for the unique key only). Real field-level conflict rules and numbering are S5d.

**E. Intervals (default, all configurable by environment):** push every 5 s when there is something, pull every 15 s, heartbeat every 60 s, back-off up to 300 s.

**Also decided here (smaller).** Sync token: `licence-server` got `POST /v1/sync/token` (same proof as refresh, own rate-limit bucket, TTL `LICENSE_SYNC_TOKEN_TTL_SECONDS`, default 3600)
and a durable revocation queue (`sync_notifications`, migration 0002, written in the same transaction as the status change, delivered with back-off by `deliver-sync-pushes`,
needs `LICENSE_SYNC_SERVER_URL`). The desktop gets the token through `LicenceManager.sync_token()` (not stored; the verdict of a refused token is stored like a refresh would).
The sync server must list the licence server's public key in its ops key file (purpose `sync-ops`). `core.billing` numbering ignores the `~xxxx` suffix. `ledger.py`: the hooks
are off while remote events are applied (`session.info["sync_applying"]`), because the apply recomputes the counters from the ledger itself.

**Revisit if.** A store has more than a few thousand documents per day (apply is about 170 events/s per device in the sandbox; batching the applier further is possible), or joiners
with local data become common (then the join flow cannot wait).


---

## Owner approvals of 22 Nov 2026 (D13 and D14) and D15: requirements for the rest of the sync series

**Status: APPROVED by the owner with the conditions below. Recorded BEFORE S5d starts. Nothing in this section was tested on Windows or on real AWS.**

### Approval of D13 (sync server, S5b)
| item | owner answer | consequence |
|---|---|---|
| A token + revocation | OK, default | built: licence server issues ~1 h sync tokens and pushes revocations through a durable queue (S5c) |
| B batch atomicity, C limits, D policy API | OK, defaults | 500 events / 5 MB / 256 KB / page 500; per-event results; policy API owner-only |
| E cloud PostgreSQL version | **UNKNOWN. The owner could not say. Verify the real AWS version before migration 0025 is run anywhere.** | OPEN, see "Compatibility check" below. I (Claude) cannot reach AWS; this must be run by the owner and the result pasted back |
| sync database placement | Separate sync DATABASE, initially on the SAME RDS instance if isolation and performance allow; the architecture must allow moving it to its own instance later | the sync server only reads `SYNC_DATABASE_URL`; nothing assumes the same host. Needs: own DB role and own connection pool limits (`SYNC_POOL_SIZE`), `statement_timeout`, and a documented move procedure (dump / restore or logical replication) |
| owner ops key | **Owner only.** A laptop, encrypted with a password, with a vault / password-manager backup. NO employee and NO client ever gets it | the licence server's own ops key (role `licence-service`) is a DIFFERENT key and is not the owner key; policy changes need the owner role only (already enforced). Key custody and backup written in sync-server/docs/AWS_DEPLOYMENT.md |
| event log retention | **5 years, with archival. Never permanent deletion.** Audit and recovery must be preserved | new work (S5e/S6): partition `events` by time, archive older partitions to cold storage (S3) with checksums and a tested restore; no DELETE path in the product; restore-from-archive test. Until then: no retention job exists and nothing is deleted |
| rate limiting | OK for now (WAF), BUT the architecture must account for application-level and per-device limits | design hook: the `Principal` (tenant, device) is already known on every request; per-device and per-tenant token buckets are to be added (S5e or earlier); events per device per minute and bytes per device per day; limits returned to the agent in `register` / `heartbeat` (already carry `limits`) |

### Approval of D14 (device agent, S5c)
| item | owner answer |
|---|---|
| A snapshot | Default approved, **but the join flow is NOT postponed**: later joining devices WILL hold local data. See D15 and the revised S5d |
| B deleted-master uuid, C poison events, D merge, E intervals | OK, defaults approved. **Retry, conflict and sync-recovery tests are MANDATORY** (listed in TEST_MATRIX under S5d) |
| 15 invoice numbers | OK with a hard rule: **a printed invoice number must NEVER change after it was issued to a customer.** Internal UUID and display invoice number are separate. Local database references stay stable |
| 16 event names | Approved. **Event schema versioning must be included** and stay backward compatible |
| 17 full document payload | Approved for now; keep schema versioning and backward compatibility |

### D15. Non-negotiable properties of the sync system (owner requirements)
1. **No silent data loss, ever.** Every event the device writes is either acknowledged by the server, or still in the outbox, or parked WITH a visible reason. Every pulled event is either applied, waiting (visible), or failed (visible). A refusal, a conflict, a rename or a skipped update always leaves a record (`sync_log`, `sync_conflicts`, outbox `last_error`, inbox `error`).
2. **Billing never stops**: no internet, AWS down or restarting, sync server unreachable, licence server unreachable, a crash of the PC, a crash in the middle of a sync: the shop can still bill. The agent is a background thread; the capture never fails a business commit (a capture error is logged and the bill still commits). Tested: offline billing, crash after commit before push, killed mid-apply.
3. **Idempotent and crash-safe** at every step (tested in S5c: lost answers, kill mid-apply, kill before the cursor moves, re-apply of the whole inbox and of the snapshot ledger).
4. **Device identity is stable.** `device_info.device_id` is created once and never regenerated by the agent; the server refuses a re-bind (`device_conflict`). A reinstall / disk replacement needs an explicit owner action (S5d device recovery), never an automatic new identity.
5. **No duplicate invoices and no duplicate stock movements.** Movements are unique by `movement_uuid` (database unique constraint + checked before insert); documents by `sync_uuid`. Duplicate invoice NUMBERS cannot be made impossible while two devices bill offline with the old numbering: S5d prevents them at issue time (device-prefixed numbers) and handles the legacy clash safely.
6. **Audit trail preserved.** `sync_log` and `sync_conflicts` are append-only in practice (no code path deletes them); the sync server's `audit_log` is append-only by trigger; the event log is never deleted (retention = archive, see above).
7. **Never overwrite valid local data with stale cloud data.** Masters: last writer wins by `(updated_at, row_version)` only when the REMOTE is newer; an older remote update is recorded as a conflict and NOT applied. Ledger documents are never overwritten by an older copy. S5d adds an explicit "base version" check so a device that was offline for weeks cannot overwrite newer data (see risks R3).
8. **Invoice numbers: display number and identity are separate.** The internal identity of a sale is `sync_uuid`; the printed number is data that, once issued, is immutable. **Interim rule implemented in S5c (replaces the earlier rename of the local row, which broke this rule and was removed):** the device that issued a number never changes it; an incoming sale with a number that already exists here is stored with a marker suffix `~xxxx` for the unique key only and a conflict `duplicate_invoice_number` is recorded. **Known limit:** on the OTHER device that sale shows the marked number. The real fix is S5d: a separate `display_invoice_no` (never changes, may repeat only for legacy clashes) plus a collision-free issue-time number, with a migration that has a backup and rollback plan.
9. **Every migration has a backup and rollback plan** (PITR / snapshot before, a tested downgrade or a documented restore, a copy-first dry run on a copy of the real database). Migration 0025 and the licence server's 0002 and any 0026 follow this. Nothing is run on the real cloud database before the PostgreSQL version is verified.
10. **Event schema versioning.** Every event has `schema_version` (now 1) and `payload.v`. Rules for S5d: a new version only ADDS optional fields; the server accepts all versions it lists; the receiver applies the versions it knows and parks (not drops) an unknown newer version as `waiting_for_upgrade`; a device never pushes a version the server did not announce in `limits`.

### Compatibility check of the cloud PostgreSQL (D13 E, do BEFORE migration 0025)
Run on the real AWS database with the account that will migrate, and paste the output:
```
SELECT version();
SHOW server_version_num;                      -- needs >= 130000
SELECT gen_random_uuid();                     -- must work without an extension on 13+
SELECT current_setting('max_connections'), pg_size_pretty(pg_database_size(current_database()));
SELECT extname, extversion FROM pg_extension;
```
RDS: `aws rds describe-db-instances --query "DBInstances[].[DBInstanceIdentifier,Engine,EngineVersion,DBInstanceClass,AllocatedStorage]"`. Then, before any migration: take a manual snapshot, restore it to a scratch instance, run 0025 there first (Test 15), time it and read the result, and only then plan the real window. Until this is done Test 15 stays NOT RUN.

## Revised scope of S5d (owner decision: onboarding of devices WITH local data is in scope)
S5d is no longer only "conflicts and numbering". It is: (1) device onboarding and join flow, (2) initial snapshot for joiners, (3) duplicate prevention, (4) conflict resolution and safe merge, (5) collision-free numbering with a separate display number, (6) device recovery and stable identity, (7) recovery tools. Details in PLAN.md (S5d, revised) and the mandatory tests in TEST_MATRIX (S5d-*).

## D16. S5d decisions (device onboarding, safe merge, conflicts, numbering, recovery)
Defaults applied because the owner said "default and record": change any of them by a new decision, not silently.

| # | Decision | Detail |
|---|---|---|
| A | **Schema 2 for master upserts and deletes, schema 1 still accepted.** | v2 adds optional `base_version`, `base` (old values of the changed fields) and `changed`. A receiver applies per field: equal -> nothing; local still equals the old value -> take the new one; otherwise a REAL conflict (local value stays, both recorded). The server lists `schema_versions: [1, 2]` in its limits; an agent whose server only lists 1 strips the base fields (v2 -> v1); an event of an unknown newer version is parked (`wait_upgrade` in the inbox, `wait_server_upgrade` in the outbox) and released after an upgrade - never dropped. Documents and movements stay v1 (they are never edited). |
| B | **Numbering `INV-<DEV>-YYYYMMDD-NNNN` (refunds `REF-...`), one counter per device per day, INV and REF share it.** | The counter row (`numbering_counters`) is written in the SAME transaction as the sale; the next number is `max(counter row, highest number found in sales) + 1`, so a lost or restored counter can never repeat a number. After a detected restore the device numbers from 9000 (`GAP_BASE`) until the owner has recovered. Legacy format until the device is registered; only in mode sync (or `MEDVERSE_SYNC_NUMBERING=1`). `sales.invoice_no` stays the internal unique key (it may carry the S5c `~xxxx` clash marker); `sales.display_invoice_no` is the printed number, immutable (ORM guard + database triggers, PostgreSQL and SQLite) once set. Migration 0026 backfills it. |
| C | **Void, never physical delete.** | `voided_at`, `voided_by_device`, `void_reason` on sales, purchase bills, purchases, expenses, sale payments (migration 0027). In mode sync a delete voids; every read hides voided documents (a central `do_orm_execute` filter; the applier, numbering and the duplicate detector read them with `include_voided`). Reports exclude them. A void is sticky: a later correction event does not resurrect it. Raw `text()` SQL is not covered by the filter (R7: a documented limit). |
| D | **The owner approves the merge report** before a joiner with data publishes or applies anything. | Mandatory pre-join backup first (tested restore). Nothing from the server is applied and nothing local is published until `POST /api/sync/merge/{id}/approve` (owner only). A cancelled report leaves everything as it was and a new one is made. |
| E | **A conflict that cannot be decided keeps BOTH values and is marked for the owner.** | Matched masters (same business key) become aliases of one row. Different FIELDS edited on two devices are merged field by field (three-way, by base values). The SAME field edited on two devices is a real conflict: BOTH values are kept on record in `sync_conflicts` (`base_conflict` where the local value won, `base_conflict_remote_newer` where the incoming one won) and the shop row follows the NEWER edit on every device, so the devices always converge (a first version of S5d kept each device's own value and they never agreed again; found in review, fixed, regression-tested). An event from a clock far off (`clock_suspect`) never wins. A real edit made without seeing a delete brings the row back on every device (schema 2); a schema-1 upsert never resurrects a deleted row. This REPLACES the S5c rule "last writer wins by updated_at/row_version" and the S5c test expectations for edit-vs-delete (updated). |
| F | **Rate limits** (server, per process, token bucket, burst = 2 minutes): **6,000 events/minute per device and 20,000 events/minute per store** (0 = unlimited; env `SYNC_RATE_DEVICE_PER_MIN`, `SYNC_RATE_TENANT_PER_MIN`). | A push of N events takes N tokens from both buckets, all or nothing. Answer: `429 rate_limited` with `Retry-After` and `details.retry_after`; the agent obeys it (cool-down) and keeps the outbox. Announced to devices in register / heartbeat (`limits.rate`). Memory only: with W workers the effective limit is W x rate (AWS_DEPLOYMENT). |

Further S5d decisions (no owner answer needed, recorded so nobody re-discovers them):
* **Pairing code.** `config/sync_pairing.code` is READ by the onboarding state machine, checked for shape (6-64 characters, no spaces), and the file is overwritten and deleted once the device is registered. It is never logged, stored or sent. The server's trust comes from the signed sync token of the licence, not from the code. (The code therefore proves "this install was paired by the installer", it does not authenticate to the server. If the owner wants a server-checked pairing code, that is a new server feature, not done here.)
* **Business keys for matching** (same rule in normal sync and in a join): branch code, customer mobile, doctor registration number, manufacturer code, supplier agency name + GST number, product name + barcode (name only when both have no barcode), batch product + branch + batch number. Same name with a DIFFERENT barcode is never merged automatically (reported as risky).
* **Join mechanics.** The server's events are pulled and kept `merge_hold`; the dry run reads them; approval releases them to the normal applier (twins become aliases); the three stock counters are rebuilt from the merged ledger; then the joiner's own history is published with deterministic event ids, capped to the rows that existed before the join. The joiner keeps its printed invoice numbers. A matched product/branch ends with the SUM of both ledgers (reported before approval).
* **Time never wins alone.** An event whose `occurred_at` is more than 24 h away from the server's `received_at` is accepted but flagged `clock_suspect`; v2 events are applied by base version, v1 events keep the local value.
* **Recovery is always owner-confirmed and never creates an identity.** See SYNC_RISKS R5 and the recovery module.
* **Retention** stays 5 years with archival, never permanent deletion: only a read-only hook exists (`GET /v1/ops/tenants/{t}/archive-candidates`); no route deletes events.
* **Migrations 0026 / 0027 (desktop) and 0002 (sync server)** run on SQLite and PostgreSQL 13+ (no feature newer than 13 is used). Each has a backup / dry-run-on-a-copy / downgrade plan in its docstring and is rehearsed by `scripts/migration_rehearsal.py` (timed). The real cloud PostgreSQL version is still UNKNOWN (R1, Test 17 NOT RUN) and nothing was run against the real cloud database.


## D17. S5e decisions (Sync page, integrity check, scheduler, optional pairing check, crash safety)
Defaults applied, safe when unused. The owner approves or changes any of them by a new decision. **Owner approval of D17: pending** (nothing in D17 changes behaviour for a store until the owner uses it, except the scheduler, which only reports).

| # | Decision | Detail |
|---|---|---|
| A | **Server-checked pairing code is OPTIONAL per store and gates only adding a NEW device.** | Closes R18 as an option, not as a rule. No code set = the S5d behaviour. The owner sets it with the ops key (`PUT /v1/ops/tenants/{t}/pairing`, owner role); there is no desktop screen to set it (the code is chosen at install time and set on the server by the owner, or by the later admin dashboard). Stored only as a salted scrypt hash, never logged or audited; 10 wrong codes in 15 minutes lock new registrations of the store for 15 minutes (counted in the audit log in its own transaction so the refusal does not erase it). Registered devices are not asked again, so setting a code later cannot lock a working shop out. The joiner's onboarding hands the code from the pairing file to the agent for ONE register call. A wrong or missing code is the owner's to fix, not a permanent block. Migration 0003 (new empty table). |
| B | **The integrity check REPORTS; it never fixes money or stock.** | Compares this device with the cloud log: per entity type (count + sha256 digest of the sorted uuids; differing types are listed page by page: up to 20 uuids named per side) and the stock ledger (movements de-duplicated by `movement_uuid`, per-product sums), plus this device's own counters against its own ledger. A remote uuid that this device holds as the SAME business thing under its own uuid (identity merge alias: the default branch MAIN of every device, a customer with the same mobile) counts as present. A difference while this device is not in step (events pending, parked, not pulled, not applied) is `inconclusive` with a note, not `mismatch`. Result: `match` / `mismatch` / `inconclusive`; one line is kept in `sync_state`. The repairs that already exist (sweep = publish missing rows; ledger repair = set counters from the ledger) stay separate buttons that ask first. Cost: one scan of the store's events per summary on the server, rate-limited like a push of 500 events (R22). |
| C | **Per-device status: one function, two views.** | `health` = `revoked` / `silent` (not seen for 10 minutes) / `behind` (lag > 0) / `ok`. The device view (`GET /v1/devices`, any registered device of the store) hides licence ids and marks `this_device`; the ops view (`GET /v1/ops/tenants/{t}/devices/status`, owner role) adds `device_id` and `licence_device_id` for rebind. |
| D | **Housekeeping scheduler: sweep (R7) and ledger check (R6) once every 24 h, reports only.** | Runs in the agent loop when `maintenance_seconds` (env `MEDVERSE_SYNC_MAINTENANCE_SECONDS`, default 86400, 0 = off) has passed since the last completed run; never while the agent is blocked or the join flow is not `live`. The sweep may ADD events (rows written outside the ORM are published); the ledger check runs WITHOUT fix: a wrong counter is logged and shown, never rewritten by the scheduler. An interrupted run is not marked done and repeats with the same deterministic event ids. |
| E | **The Sync page is the owner's and changes no business data by itself.** | Owner only (the routes and the page). "Seen" on a conflict only records `resolved_at` (the newer edit is already in use; both values stay in `sync_conflicts`; to use the other value the owner edits the item normally). "Retry stuck changes" gives parked outgoing events their attempts back and puts failed incoming events back to `received`; it does not release events held for the merge approval or waiting for a server upgrade. The cycle ("Sync now"), the background loop and the integrity check share one agent lock, so they never interleave. |
| F | **Crash safety is a tested contract.** | A crash (a killed process) at any named point of push, pull, apply or the scheduler leaves a consistent database and the restart finishes the work: the cursor moves only inside the transaction of its page; an event the server stored but the device did not mark is re-sent and acknowledged as a duplicate; nothing is double-counted. Proven in-process at every point and with real SIGKILL of a child process on SQLite files (see TEST_MATRIX). Not proven: real PostgreSQL, Windows, power loss. |
| G | **The 5-year archival job stays a plan.** | See `docs/local-first/plan/ARCHIVAL_PLAN.md`. It is NOT built because the integrity check reads existence from the log: archiving events without first writing a verified baseline would make the check wrong. Needs an owner decision (retention rules, cold storage) before any code. |

## D18. S5f decisions (proposed, owner approval pending: NOTHING below is built; the code behaves as described in "Today")

Found by the S5f simulator. Each item is a question the code cannot answer by itself. Until the owner approves an option, the behaviour stays as it is.

| # | Question | Today (tested, `tests/test_sync_s5f_simulator.py`) | Options | Recommendation (not a decision) |
|---|---|---|---|---|
| A | **The same sale refunded twice, on two devices offline (or twice on one device).** The refund route has no guard (kept 1:1 with Flask, noted in `routers/refunds.py`). | Both refunds stand, both printed `REF-` bills exist, every device agrees, ledger == counters, but the stock returned is MORE than was sold (scenario 7c: sold 3, back in stock 6). Nothing is flagged. | **A1** do nothing (Flask parity; the owner sees two REF bills). **A2** refuse a refund quantity larger than (sold - already refunded) on the device that makes it. This cannot stop two OFFLINE devices, so it also needs A3. **A3** when a merge makes refunded quantity of a sale exceed its sold quantity, record an `over_refund` conflict (like `negative_stock`) so the owner sees it; stock and bills are not changed. | A2 + A3 (A2 prevents the common single-device slip, A3 makes the offline case visible). Needs an owner choice because A2 changes what the cashier can do. |
| B | **Both devices' clocks are more than 24 h wrong at the same time** (one far ahead, one far behind) and both edit the same field. | Fixed in S5f for ONE wrong clock (B3: the real edit wins on both devices). With TWO wrong clocks every stamp is suspect, time cannot decide and each device keeps its own value: the devices differ (probe: `testing/evidence/s5f_probe_both_clocks_wrong.txt`: A='A+3d' B='B-3d'). Both values are on record. | **B1** leave as is, document (very rare: two PCs both more than a day wrong, same field, same offline window). **B2** deterministic tie-break that needs no clock (for example the order in which the server received the two events, or the larger event id) so both devices pick the same value; the other stays on record. **B3** block sync for a device whose clock is more than 24 h off from the server (its token/status page tells the owner to fix the clock first). | B3 (a wrong clock is a fault to fix, not to merge around), with B2 as the fallback. Owner decision. |
| C | **A device clock set back after a wrong forward jump (maintenance interval).** | FIXED in S5f (B4): a last-run time more than 5 minutes in the future counts as due. No decision needed; listed so the 5 minutes is visible. | - | - |


## D19. S6a release pipeline (proposed, owner approval pending: built in S6a, the owner has not approved it)

Built as `release/` (Python package `medverse_release`, tests in `release/tests`). Runbook: [RELEASE_HOWTO.md](../runbooks/RELEASE_HOWTO.md). D7 asked for two separate Ed25519 key pairs; this is the second one.

| # | Decision | Reason | Revisit when |
|---|---|---|---|
| A | **v1 releases are FULL installers only. No delta or patch updates.** | Simplicity: one file serves the website, the updater and a re-install; one hash, one signature, nothing to apply in the right order. Safety: a patch needs the exact installed base, so every install that drifted (partial update, manual repair, antivirus quarantine) is a new failure mode on a billing PC with no IT staff; a full installer always lands in a known state and the S3c installer already keeps ProgramData. The cost is download size (tens of MB, once per release), which is acceptable for a monthly or slower cadence. | The installer is above about 300 MB, or customers on slow links complain, or releases are more often than monthly, or after S6b has run in production for 6 months with the update-failure rate known. |
| B | **Update-manifest signing uses its own Ed25519 key** (not the licence key), signing domain `medverse-update-v1\0` (licence tokens use `medverse-licence-v1\0`, so a signature of one can never pass as the other; tested). The same Ed25519 pattern as the licence key (raw 32-byte seed or PKCS#8 PEM, `cryptography` library); no new algorithm. The private key comes only from `MEDVERSE_UPDATE_SIGNING_KEY_FILE` (a path outside the repo; the tool refuses a path inside it, also through a symlink) or `MEDVERSE_UPDATE_SIGNING_KEY_B64`, is never written by the tools except `gen-keypair --private-out` (outside the repo, mode 600, never overwritten) and never printed. The public key registry `release/keys/update_public_keys.json` (purpose `update`) is shipped in the updater. The file in the repo is a DEV key. | D7: one leaked key must not give an attacker both licences and updates. | When a key is rotated (the registry already holds several `kid`s; add the new key as `active`, mark the old `retired`, ship the updater first). KMS signing (as the licence server) is an option; not built. |
| C | **Manifest = signed JSON `{payload, signature}`.** Payload: typ, product, version, channel (`stable` or `beta`), min_supported_version, db_schema_revision (the Alembic head, read from `backend/alembic/versions`, today `0027`), notes, released_at, installer {file, path, size, sha256}, updater {included: false, reserved_for: S6b}, fake, authenticode. Verification (`release/medverse_release/update_verify.py`, stand-alone, copied into the updater in S6b): signature, alg pinned, channel, fake refused, `check_update` (an OLDER manifest never downgrades; installed below min_supported cannot update directly), SHA-256 and size of the download. | The updater must not trust a CDN or a bucket, only the signature. | S6b. |
| D | **Layout on S3 behind CloudFront:** `releases/vX/Medverse_Setup.exe`, `releases/vX/manifest.json` (immutable, a released version is never overwritten), `channels/beta.json`, `channels/latest-stable.json` (short cache), and `download/Medverse_Setup.exe` = a server-side COPY of the latest stable installer, made by `promote`, which the website Download button points at. | CloudFront cannot redirect to "the latest" without a function; a copy keeps the website link constant and the bytes identical (same SHA-256). | If the copy becomes a cost or confusion issue: a CloudFront Function or the website reading `latest-stable.json`. |
| E | **Promote beta to stable re-signs** the same installer description with `channel: stable` (it needs the update key on the release PC) instead of copying the beta file; it refuses a downgrade of the channel unless `--allow-rollback`. | The channel is inside the signed payload, so a beta file can never be served as stable. | - |
| F | **Only `Medverse_Setup.exe` + manifests are ever uploaded; dry run is the default; a real run needs `--execute`.** Refusals are tested (see RELEASE_HOWTO). A dry run on a machine without Windows makes a FAKE placeholder that the scripts refuse three independent ways. | PLAN 6b, S6a item 5. | - |
| G | **Authenticode check on Linux is only "a signature block exists"** (PE certificate table is non-empty). Validity is `signtool verify /pa` on Windows (and the updater, S6b). | Linux cannot verify Authenticode. | S6b / Test 21. |

Nothing here changes licence, LAN or sync behaviour.


## D20. S6b updater (proposed, owner approval pending: built in S6b, the owner has not approved it)

Built as `updater/` (`medverse_updater`), the backend gate `backend/app/desktop/update_gate.py`, the `db` command of `medverse_service.exe` and the owner's Updates page. How to run it: [RELEASE_HOWTO.md](../runbooks/RELEASE_HOWTO.md), section "Updater on a customer PC".

| # | Decision | Reason | Revisit when |
|---|---|---|---|
| A | **The updater is a separate program** (own process, standard library + `cryptography`), not part of the service or the launcher. It is started by a person (or later a schedule), never by the service itself. | The program that replaces the service files cannot be the service; a bug in the service must not be able to break the updater that repairs it. | S6c (packaging) or when auto-start is wanted. |
| B | **Trust chain, in this order, every step must pass:** HTTPS (plain http only to loopback, for tests) -> manifest Ed25519 signature with the shipped update key, pinned algorithm, expected channel, `fake` refused -> version rules (never older than installed; installed below `min_supported_version` = manual full install; database newer than the release = refused) -> download with size limit and resume -> exact size + SHA-256 -> **Authenticode status `Valid` AND signer thumbprint in the owner's pinned list** (a valid signature of some other publisher is refused; an empty list refuses everything). | The CDN, the bucket and the network are not trusted; only the signature is. | A hardware-token or Azure Trusted Signing certificate changes the thumbprint. |
| C | **"Safe to update" = the running Medverse says so:** no mutating request in progress and none finished in the last 3 seconds, and the sync agent is not inside a cycle (`GET /api/update/safe`, loopback only; a LAN client gets 403). If not safe the update is **postponed** (exit 10) with nothing changed. A bill that is only being typed in the browser is unknown to the server, so `apply` also asks the person "is all work saved?" (`--yes` skips). | Never stop the service in the middle of a save or a sync batch. | When the server can see open carts, or for LAN servers (clients connected). |
| D | **Before any change:** safety backup through the app's own `medverse_service.exe db backup` + `db verify`, and a full copy of the program folder under `updates\previous_app\<version>`; both must succeed or nothing happens. After the silent upgrade the updater waits (default 5 minutes) for `/healthz` to report the NEW version AND the NEW Alembic revision (so a migration that did not run counts as failure). | A failed update must always be undoable. | When program folder copies become too large (D19 A). |
| E | **Any failure after the backup rolls back:** stop the service, put the old program folder back, start PostgreSQL (`db start`), restore the safety backup (`db restore --replace-live --yes`), stop PostgreSQL, start the service, check health of the OLD version and the old revision. If that also fails the result is `rollback_failed` with the backup path and "do not reinstall". The database is always restored, because after a failed upgrade it may be half migrated and nobody writes while the service is down. | Priority is the shop's data. | Windows test 22 shows what really happens. |
| F | **The updater writes only under `<home>\updates\`, the program folder and (through the app's own backup) `backups\`; never `data`, `config`, `license`, `logs`.** Result of the last run: `updates\last_update_result.json` (shown to the owner in Updates), log `updates\update.log`, a lock prevents two runs. | An update must not be able to damage settings, licence or data. | - |
| G | **No silent installs:** `check` changes nothing; `apply` needs administrator rights and (unless `--yes`) the person's confirmation. Release notes are shown first. | A billing PC must not restart under the cashier. | When a schedule is added (S6c). |

Nothing here changes licence, LAN or sync behaviour. Known gaps: OPEN_ISSUES S6b (not packaged, never run on Windows).

## D21. S6c packaged updater (proposed, owner approval pending: built in S6c, the owner has not approved it)

Packages D20: Nuitka target `updater` (`medverse_updater.exe`), the installer entry, Start-menu shortcut, optional check-only schedule, "update available" in the app. D19 and D20 are not changed.

| # | Decision | Reason | Revisit when |
|---|---|---|---|
| A | **The updater never runs an update from `{app}\updater\`.** `apply` (and the "install now" answer of `update`) copies its whole folder to `<home>\updates\runner\<time>-<pid>\`, starts the copy with the same arguments plus `--from-runner` and **exits at once**; the copy works with its working folder under `updates\`. `check` and `status` run in place. If the copy cannot be made, the update stops with nothing changed (`runner_failed`); it is never run in place. | The Inno upgrade overwrites `{app}\updater\` and the roll back renames the whole program folder; Windows refuses both while a process of that folder runs or has it as working folder. Alternatives rejected: (1) a separate installer step that skips the updater folder (the updater would then never be updated; the next release could need a new updater), (2) `restartreplace` (replaces at the next reboot; silent, unverifiable, leaves an old updater running the new release), (3) a waiting stage 1 (keeps the folder in use). Price: the first process always exits 0 and the real result is the result file / the second window. | Test 23 (does the copy survive a real upgrade and a real roll back?); a second console window is a nuisance for the owner. |
| B | **The updater files and the public update key go into every install type** (also LAN Client); `updater.json`, the shortcut and the schedule only on a PC with a database (Single / LAN Server / Sync). | The installer's existing rule (S3c, tested statically) is that only backend pieces are conditional; a client has no `medverse_service.exe db ...` to back up with, so the updater is inert there (no `updater.json`). | LAN clients should update by themselves. |
| C | **`updater.json` is written by `medverse_updater.exe write-config`, not by the Pascal script, and only when it does not exist** (an existing file is kept byte for byte, even a broken one). A new file needs an https address, a channel and at least one 40-hex certificate thumbprint; `build_installer.ps1`, the release tool and the Inno compile all refuse an empty thumbprint list. The public update key is not in `updater.json`: the updater reads `update_public_keys.json` next to its own program (a copy carries its own). | The Pascal script cannot be tested here; the rules can. Never overwriting protects the owner's edits (channel, a new certificate pin). | When a certificate is rotated (the pin list in an existing file is NOT updated by an upgrade: add the new thumbprint by hand before shipping the first release signed with it). |
| D | **Schedule: optional (off by default, `/TASKS="schedcheck"` for a silent install), daily 13:00, as SYSTEM, runs `check` and nothing else.** `check` writes `<home>\updates\available.json` (version, installed version, channel, notes cut at 4000 characters, times); a failed check leaves it as it was; it is removed when the PC is up to date or an update succeeded. It is **not** written into `last_update_result.json`. `GET /api/update/last-result` adds an `available` object only when its version is newer than the running one; the app shows one line above the tabs (owner only) and a block on the Updates page. The line never offers to install. Start menu **Check for updates** = UAC, `update`: check, notes, "install now?", then "is all work saved?". | D20 G: no silent install. A separate file keeps a check from hiding a failed update. Comparing with the running version avoids a banner after a manual install. | An owner asks for an automatic install at night. |
| E | **Manifest:** `updater` = `{"included": true, "version": "<release version>", "location": ...}`. No size or SHA-256 of the updater: it is inside the installer, whose hash and signature cover it. | One signed object per release (D19). | The updater is released apart from the installer. |
| F | **Health timing:** `health_timeout_seconds` (30 to 1800, default 300) and `health_interval_seconds` (0.5 to 30, default 2) can be set in `updater.json`. The defaults are NOT changed in S6c because no Windows measurement exists (Test 22 was not reported). | Honest: a number without a measurement is a guess; a setting lets the first real run correct it without a new build. | After Test 22 / Test 23 report how long the service needs. |

Nothing here changes licence, LAN or sync behaviour; no migration. Known gaps: OPEN_ISSUES S6c.

## D22. S7 admin dashboard (proposed, owner approval pending: built in S7, the owner has not approved it)

D6 (owner-only admin rules), D7 (separate update key) and D19 to D21 are not changed. The licence server's admin API (S3a: roles, lock-out, audit log) is the base; S7 adds screens and the pieces the screens needed.

| # | Decision | Reason | Revisit when |
|---|---|---|---|
| A | **Release management is a REGISTER, not a controller.** The owner pastes a signed `manifest.json`; the server verifies it against the PUBLIC update keys (a byte copy of the release tool's verifier, drift-tested) and records it (table `releases`, append-only, audited). FAKE, unsigned, wrong-key, licence-signed or malformed manifests are refused. There is **no promote button, no upload, no channel pointer, no AWS call and no signing key on this server**. Promote and the minimum supported version stay commands on the release PC (`python -m medverse_release promote`; `--min-supported` at build time). The register feeds the fleet view ("behind", "too old"). | The prompt listed "upload metadata, promote channel, minimum supported version". Promoting means writing signed files to S3: the signing key and AWS credentials would have to live on an internet-facing server (D7, D19 keep them on the release PC). Recording what the release PC signed gives the dashboard what it needs without that. The owner approved this default in the chat. | The owner wants promote from the browser: it needs a separate, offline-signing design. |
| B | **Two-step sign-in (TOTP, RFC 6238, standard library only)** for admin users. Secrets are stored encrypted (Fernet key `LICENSE_MFA_KEY`), shown once at set-up; a code works once (last step stored) and one step of clock drift is allowed; a wrong code counts like a wrong password (same lock-out, same answer); enabling it ends the account's other sessions. `LICENSE_ADMIN_REQUIRE_MFA=1` makes it mandatory (an account without it can only reach set-up). No recovery codes: an owner resets a lost phone (`reset-mfa`, audited, ends that user's sessions). If the key is lost or changed, users with two-step sign-in get 503 and are NOT let in. | "MFA if feasible": it is, without a new dependency. Off by default so the existing S3a deployment keeps working until the owner sets the key. | Hardware keys (WebAuthn); recovery codes; e-mail. |
| C | **Sync status is asked live from the sync server, owner only, nothing stored.** The licence server signs a 60-second owner ops token for the signed-in owner and reads `/v1/ops/tenants/{store}/devices/status` (S5e). The sync server being down shows an error for that block only. The overview also counts waiting / failing revocation pushes (the S5c queue this server already owns). | The sync server is the only place that knows sync health; copying it here would create a second truth. | The sync server gets many tenants (needs a fleet-wide summary endpoint). |
| D | **Installed versions are what each computer reported** at its last activation / refresh (not a measurement), compared with the newest registered stable release (`current` / `behind` / `unsupported` = older than that release's minimum / `unknown`). Without a registered release everything is `current`. The "not seen for N days" list uses the same last-seen. | Honest labels; no new data collected from customers. | Heartbeat from the desktop app. |
| E | **The dashboard is served by the licence server under `/admin-ui/`** (`LICENSE_ADMIN_UI_DIR`), same origin: no CORS, a strict Content-Security-Policy (own script and style only, no framing), no-store on the page, only files inside the folder are served. The session token is kept in `sessionStorage`, sent as a Bearer header, never in a URL or a log (a test scans the source for that). Roles are enforced by the server; the page only hides what would answer 403. | One host, one certificate, nothing to configure for CORS; the token is not readable by other sites. | The dashboard moves to its own host or CDN. |
| F | **`update_verify.py` now exists in three places** (release tool, updater, licence server), byte-identical, with a test in each project that compares. Its docstring lost one path mention (`backend/app/...`) because a licence-server test forbids that text. | Projects stay independent; drift is caught. | A shared package. |

Nothing here reads a customer's local database. Known gaps: OPEN_ISSUES S7.
