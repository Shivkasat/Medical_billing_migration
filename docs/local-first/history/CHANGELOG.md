# CHANGELOG - commit texts of every step (S0 to S5d)

> Moved from the old `msg.txt` (which had collected the text of every step). Order = step order. Path references inside the text point to the current locations of the documents (they were `docs/local-first/<NAME>.md` when the text was written). `msg.txt` in the repo root now holds only the commit message of the step that is being committed.

```text
feat(local-first): S0 baseline + K29 fix, S0b stale tests, S1 architecture docs, S2a DEPLOY_MODE runtime config, S2b database lifecycle, S2c service/launcher, S2d Nuitka build tooling, S2e desktop frontend bundle, S3a licence server, S3b licence client, S3c installer

S0 (baseline and hygiene)
- core/billing.py: generate_refund_no() - REF number = highest INV-/REF- sequence of the day + 1 (K29: two refunds with no INV sale between no longer collide / HTTP 500)
- routers/refunds.py: uses generate_refund_no
- tests: K29 regression test (failed first), test_models (+expenses), test_deploy_files (worker: line allowed)
- PROJECT_DOCS K29 row marked fixed
- docs/local-first/: PLAN.md, BASELINE.md, PROGRESS.md

S0b (tests only, no app code, no migration)
- all 10 remaining failures were stale tests (evidence per test in docs/local-first/testing/BASELINE.md); by owner decision they are DELETED, not rewritten:
  branch_scope dashboard count, ledger balance + total_due (#19b), profit permission message,
  refund lock order (D38 BranchStock), reset storefront slug (UNIQUE), sales list keys (doctor_*),
  tenancy audit fake request headers (D39), history_edit payload key name

S1 (documentation only, no code, no migration)
- docs/local-first/decisions/DECISIONS.md: ADR for each of D1-D10 (recorded as accepted defaults, owner answers were blank)
- docs/local-first/plan/ARCHITECTURE.md: current vs target, mermaid diagrams per mode, folder layout, ports, trust boundaries, sale data flow per mode, findings, open questions Q1-Q13
- docs/local-first/plan/DATA_CATEGORIES.md: all 58 tables classified (9 ledger, 10 master, 15 local-only, 24 cloud-only)
- docs/local-first/testing/TEST_MATRIX.md: 101 planned tests with owner, environment, pass criteria
- docs/local-first/status/PROGRESS.md updated

S2a (backend configurable for a desktop install; cloud behaviour unchanged, no migration)
- app/runtime.py (new): DEPLOY_MODE (cloud default | single | lan_server | lan_client | sync), %ProgramData%\\Medverse directories (env-overridable), SECRET_KEY generated once and persisted (damaged file = error, never a silent new key), cookie/HSTS policy per mode (ADR D3), single-worker check
- config.py: cloud still loads backend/.env exactly as before; desktop modes load <config dir>/medverse.env, not backend/.env; DEPLOY_MODE in backend/.env is refused; Settings.deploy_mode/hsts_enabled/is_desktop
- main.py: routers in one ordered table; cloud-only ones (superadmin, superadmin_branches, sales_exec, storefront_*, website_manager, website_publish) plus site gateway + marketing middleware are imported lazily and only in cloud (OWNER RULE D6: Super Admin / Sales Exec never reach a customer); create_app(deploy_mode=...); in-memory rate limit allowed in desktop modes; GET /api/auth/support-handoff/{token} (Super Admin login-as-shop receiver) filtered out of the auth router in desktop modes only; HSTS only in cloud
- core/spa.py: desktop modes answer 404 for /superadmin and /sales shells; worker.py: no website build in desktop modes
- app/serve.py (new): one uvicorn worker; single/sync 127.0.0.1:8470 HTTP; lan_server 0.0.0.0:8443 HTTPS only (needs cert files); backend/medverse.env.example
- tests: tests/test_deploy_modes.py, tests/test_runtime_config.py, tests/_routes.py, tests/golden/cloud_routes.txt (264 cloud routes + middleware, snapshot of the untouched main.py). Desktop = cloud minus 103 routes (51 superadmin, 12 sales-exec, 39 storefront, 1 support-handoff) = 161 per mode
- docs: DECISIONS D6 (owner rule + what S2a implemented), TEST_MATRIX (S2a-1..5, X-8, X-8b), PROGRESS

Verification: pytest (SQLite) 8 affected files 150 passed; before S0b 2134 passed, 10 failed, 1 skipped; PostgreSQL 16 alembic upgrade/check ok, e2e_live 7/7; frontend typecheck/build/npm test ok. Full suite after S0b + S2a: see S2a verification below. S1 docs checked: 58 tables match the models, 9 mermaid diagrams render.

S2a verification (sandbox): full pytest on SQLite 2227 passed, 0 failed, 1 skipped (run before the last small change, the support-handoff route removal in desktop modes; after it only targeted tests were run: 212 passed); new tests 94 passed (41 + 53), 8 deliberate breakages all caught; DEPLOY_MODE=single from source on PostgreSQL 16: alembic 0023 + check clean, client portal served, /superadmin and cloud-only APIs 404, login works, loopback only; lan_server HTTPS with throwaway cert ok. NOT RUN: Windows, pytest on PostgreSQL, saving a sale in single mode.

S2b (database lifecycle for a desktop install; no migration, cloud behaviour unchanged)
- app/desktop/pg_manager.py (new): embedded PostgreSQL 16 from a given bin folder: initdb into data\\pgdata (scratch folder + rename), 127.0.0.1 only on port 54329, scram, random passwords in config\\pg_admin.key + db.key (never logged), start/stop/restart/status, readiness, port-in-use error, stale postmaster.pid removal, create/drop/swap databases
- app/desktop/migrate.py (new): Alembic from Python (Config in code), verified pg_dump backup before any schema change on a non-empty database, failure = MigrationFailed with backup path, newer-version data refused, advisory lock
- app/desktop/backup.py (new): snapshot-consistent pg_dump -Fc + manifest, verify, retention, scheduler, restore into a fresh DB, restore-to-live (safety backup + one-transaction swap, old data kept), integrity check (revision, key-table counts, schema-only dump equal), restore drill
- app/desktop/acl.py (new, Windows icacls, NOT RUN) and app/desktop/cli.py: python -m app.desktop up|start|stop|restart|status|migrate|backup|verify|drill|restore|dbs|drop-db|acl|...
- config.py: desktop modes use the managed database (db.key) when DATABASE_URL is not set; medverse.env.example comments
- scripts/dev_local_stack.ps1 + dev_marker.py + dev_engine_probe.py: Windows test script (NOT RUN)
- tests: test_desktop_pg_manager.py (68), test_desktop_backup_migrate.py (50), test_desktop_pg_real.py (22, needs MEDVERSE_TEST_PG_BIN)
- docs: DECISIONS D1 addendum, TEST_MATRIX S2b-1..9 and X-5, PROGRESS (PENDING MANUAL TESTS)

S2b verification (sandbox, Linux, PostgreSQL 16.15): new mocked tests 118 passed; real-PostgreSQL tests 21 passed, 1 skipped (3 runs); targeted set 349 passed; 11 of 11 deliberate breakages caught; initdb/start/role/migrate/backup/restore/restore-to-live/restart/kill -9/stale pid/port clash verified; the real app engine survives two PostgreSQL restarts; app.serve works on the managed database. Found + fixed by the real tests: port_in_use failed after a restart (TIME_WAIT). NOT RUN: everything on Windows, full pytest suite.

S2c (run the whole stack as one product; no migration, cloud behaviour unchanged)
- app/desktop/supervisor.py + medverse_service.py (new): one entry point (python -m app.desktop.medverse_service run|stop|status): DEPLOY_MODE, single-instance lock, PostgreSQL + migrate (a failed update never starts the app, exit 3), one uvicorn, worker desktop subset, BackupScheduler, rotating service.log, service_status.json, PostgreSQL watchdog, clean shutdown order (uvicorn, jobs, scheduler, PostgreSQL fast stop), stop-request file
- app/desktop/svc_files.py, app/version.py (new); app/worker.py: run_loop(); app/main.py: /healthz reports version, mode and database status in desktop modes (cloud answer unchanged)
- app/desktop/launcher.py (new): waits for health, WebView2 window (pywebview) with browser fallback, one instance; requirements-desktop.txt
- scripts/service/: WinSW template, medverse_service.ps1 (install/uninstall/start/stop/restart/status, virtual account, recovery, acl after install), service_check.ps1 (Windows check, NOT RUN)
- app/runtime.py: fix a race in load_or_create_secret_key (a second starter could read the key file before it was written)
- tests: test_desktop_supervisor (37), test_desktop_launcher (31), test_healthz_modes (9), test_desktop_service_files (14), test_desktop_supervisor_real (14, needs MEDVERSE_TEST_PG_BIN)
- docs: DECISIONS D2 addendum (WinSW), TEST_MATRIX S2c-1..6, PROGRESS (PENDING MANUAL TESTS Test 5, 6), backend/README 1q-2, MIGRATION_README

S2c verification (sandbox, Linux, PostgreSQL 16.15): targeted set 380 passed; real supervisor file 14 passed (3 runs); S2b real-PG file 21 passed, 1 skipped; 10 of 10 deliberate breakages caught; full suite NOT RUN; everything on Windows NOT RUN.

Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_01QpXBNrpTSwSbHgwgZsaRMw

S2d (Nuitka standalone spike; no migration, cloud behaviour unchanged)
- scripts/desktop_build/ (new, not shipped): manifest.py (Nuitka 4.2.2 pin, excluded modules, forbidden strings, residual list), stage.py (copy app+alembic, DELETE superadmin/sales_exec/storefront/website/marketing/gateway modules, cut cloud-only rows from main.py, support-handoff handler and Super Admin helpers, docstrings; write app/_build_info.py), release_check.py (FAILS on panel code/routes/files, sources, maps, .env, keys, secrets), nuitka_cmd.py, smoke.py (compiled-service smoke test), __main__.py
- scripts/build_desktop.ps1: Windows build (stage -> stage check -> Nuitka standalone -> release check -> optional smoke); NOT RUN on Windows
- app/frozen.py (new): install dir / alembic dir / frontend dir for a compiled build; migrate.default_script_location and main._frontend_dist use it (same result from source)
- tests/test_desktop_build.py: staging, release check on fake bad/clean folders, staged app == desktop app, entry points never load excluded modules, Nuitka command, pwsh parse
- docs: DECISIONS D6 addendum, TEST_MATRIX S2d-1..5 + X-8, PROGRESS

S2e (desktop frontend bundle; no migration, no backend app code, cloud bundle behaviour unchanged)
- frontend/vite.config.ts: `vite build --mode desktop` (npm run build:desktop) -> dist-desktop: no Super Admin / Sales Exec / storefront pages (flag __MEDVERSE_DESKTOP__ + guard plugin that fails the build), sourcemap off, minify on, desktop marker in index.html; cloud build unchanged
- frontend/src: App, main, lib/nav, lib/branch, layout/AppLayout, pages/StatusPage behind the flag; src/medverse-env.d.ts; tests/desktop_flag.test.mjs
- scripts/desktop_build: manifest + release_check.py frontend rules F0..F6 (`check --frontend`, also run on <dist>/frontend); build_desktop.ps1 checks -FrontendDist before the compile
- tests/test_desktop_frontend_check.py (new), docs: DECISIONS D6 addendum, TEST_MATRIX S2e-1..3 + X-8, PROGRESS, .gitignore
- Verified in the sandbox only: tsc ok, npm test 7/7, cloud bundle same chunk set, desktop bundle passes the check (cloud bundle fails it), 5 of 5 breakages caught, Chromium run on a mock API; 172 backend tests passed, 4 skipped; full suite NOT RUN; Windows, real backend, obfuscation, SHA-256 release script NOT RUN / NOT BUILT

S3a (licence server: new separate project license-server/, FastAPI + PostgreSQL; no change to backend/ or frontend/, no import from backend/, no migration of the cloud database)
- license_server package (not "app"): data model of 10 tables with its own Alembic chain (0001; audit_log append-only by PostgreSQL trigger), Ed25519 signing (env / AWS KMS ECC_NIST_EDWARDS25519 + ED25519_SHA_512 RAW / Secrets Manager; private key never in repo, logs or test output; licence key separate from the update-manifest key by public-key-file purpose and signature domain prefix; start-up check signer == active key), hand-written JWS-like token with pinned algorithm, stand-alone verify.py for the desktop app, rotation plan (kid, active/next/retiring, signed key-set statement)
- public API: activate, refresh (verify + refresh), deactivate, GET /v1/keys; signed payload has licence id, tenant id (= clients.client_code), device id, plan, limits, starts/expires/issued_at, offline_grace_days, nonce (echo of the request nonce); error codes licence_unknown, licence_expired, licence_not_started, licence_revoked, device_limit_reached, wrong_tenant, device_unknown, device_auth_failed, device_deactivated, fingerprint_mismatch, nonce_replayed, rate_limited, invalid_request; per-device secret, single-use request nonces, database-backed rate limits
- admin API for S7: Argon2id login, revocable sessions, lock-out, roles owner/support/viewer, customers, tenants, licences (key shown once, only a hash stored), renew, revoke, reinstate, device deactivation, audit log, summary; no Super Admin / Sales Exec code reused (D6)
- CLI (gen-keypair refuses folders inside the repo), docs (API_CONTRACT, KEYS_AND_ROTATION, AWS_DEPLOYMENT with open questions H1..H12; nothing deployed), DECISIONS D7 + D8 addenda, TEST_MATRIX L-1, L-2, X-4, S3a-1..6, PROGRESS (Test 8)
- Verified in the sandbox only: license-server pytest on PostgreSQL 16.15 137 passed, on SQLite 129 passed + 8 skipped (PostgreSQL-only); alembic upgrade/check/downgrade/upgrade ok; 14 of 14 deliberate breakages caught; real server run verified a token with the shipped DEV public key file; greps find no private key and no import from backend/. NOT RUN: Windows, real AWS (KMS/Secrets Manager tested with fake clients), the backend suite (nothing in backend/ changed), the desktop client (S3b)

S3b (desktop licence client in backend/app/licensing/, desktop modes only; no migration, cloud behaviour unchanged)
- app/licensing/: verify.py (byte copy of the server reference), embedded_keys.py + keys.py (every listed kid accepted, dev override only for dev/test key files), fingerprint.py (HMAC-SHA256, 64 hex, no weak fallback), store.py (licence.json in ProgramData\Medverse\license, atomic, MAC), rules.py (grace 7..15 days from the last good answer, expiry, clock rollback, stored verdicts), transport.py (stdlib, https only except localhost, no redirects), manager.py (activate / refresh / deactivate, fresh nonce and expected_nonce / device / tenant on every answer, network and 5xx are not verdicts, daily refresher), localshop.py (client_code == tenant_id, first-install shop in one transaction, limits and expiry mirrored), gate.py, factory.py, router.py (/api/license/*), cli.py (python -m app.licensing)
- core/deps.py: one desktop-only branch calls the licence gate in require_client (fails closed); main.py: one desktop-only block installs the router; tests/test_deploy_modes.py: 5 desktop-only licence routes
- tests: licence_harness.py runs the REAL license_server in-process (fake clock, no network); test_licence_client.py, test_licence_units.py, test_licence_api.py
- docs: DECISIONS D7/D8 addendum S3b (LAN clients never activate, fingerprint strict assumed, grace confirmed), TEST_MATRIX L-3..L-5, S3b-1..7, PROGRESS (Test 9)
- Verified in the sandbox only: 99 new tests passed; affected existing tests 365 passed, 4 skipped; 23 of 23 deliberate breakages caught; staged release check passed. NOT RUN: Windows, a real HTTPS licence server, real AWS, the full suite. NOT BUILT: activation / status pages in the React app (S3c)

S3c (Windows installer, first-run wizard, React activation / licence pages; desktop only, no migration, cloud behaviour unchanged)
- installer/: medverse.iss (one Medverse_Setup.exe for fresh install and upgrade; four install types; LAN client installs no PostgreSQL / backend / service; uninstall keeps data unless the box is ticked), service_setup.ps1, build_installer.ps1 (signing from environment variables, loud UNSIGNED banner), test_installer.ps1 (Windows VM test), README
- app/desktop/installer_tool.py + scripts/service/medverse-service-installed.xml.template; `tool` passthrough in launcher.py and medverse_service.py; licensing/router.py: refresh answers success true with the result in `outcome`
- frontend (desktop bundle only): lib/licence.ts, FirstRunGate, ActivationPage, LicencePage, LicenceBanner, owner Licence button; tests/licence_logic.test.mjs
- tests: test_installer_tool.py, test_installer_static.py; docs: DECISIONS D2 addendum S3c, TEST_MATRIX S3c-1..9, PROGRESS (Test 10)
- Verified in the sandbox only: installer tests passed, tsc / npm test / both builds / release check; the Inno script, PowerShell scripts and the new pages in a browser were NOT run.

S3d (cloud gateway: new separate project cloud-gateway/; desktop modes only on the desktop side; no migration; cloud behaviour unchanged)
- cloud-gateway/: FastAPI service holding the Gemini, Resend and WhatsApp credentials; POST /v1/bill-scan, /v1/email/send, /v1/whatsapp/send, GET /v1/usage, /healthz; auth = signed licence token (copy of verify.py, same kids, tenant header, validity window, token age limit 72 h) plus operator denylist; per-store minute/day/month limits with refund; only usage_counters stored; log redaction; Alembic 0001; docs API_CONTRACT, README, gateway.env.example
- backend: app/gateway (client, errors, factory), LicenceManager.gateway_credentials, config reads no vendor variable in desktop modes (gateway_url added), gemini_ocr / email_provider / whatsapp / whatsapp_invoice / reminders desktop branches (WhatsApp as approved templates), WhatsApp token entry refused and bot closed in desktop, notifications checks, medverse.env.example
- tests: cloud-gateway/tests (126), backend/tests/gateway_harness.py + test_gateway_desktop.py (48; real licence server + gateway in-process, fake providers); docs: DECISIONS D11 (gateway) and D12 (WhatsApp inbound ADR, proposed), TEST_MATRIX S3d-1..11, PLAN, PROGRESS (Test 11)
- Verified in the sandbox only: 126 + 392 affected backend tests passed, 97 passed / 4 skipped desktop build and deploy files; Windows, AWS, real Gemini / Resend / Meta, PostgreSQL concurrency NOT RUN


S4a (LAN Server; lan_server mode only; one additive migration 0024; cloud behaviour unchanged)
- backend: app/desktop/lan_cert.py (per-store CA with name constraint + server certificate, auto-renew), serve.py (MEDVERSE_BIND, port range, automatic store certificate, UDP discovery start), desktop/discovery.py, lan_identity.py, firewall.py, exposure.py, installer_tool (firewall, lan-cert, lan-check), routers/lan.py (identity, CA download, sessions list / revoke / logout-all), core/device_sessions.py (+ login / logout / require_client hooks), core/idempotency.py (desktop modes only), models/lan.py, alembic 0024 (device_sessions, idempotency_keys)
- installer/medverse.iss: firewall rules for lan_server, removed on uninstall (not compiled)
- tests: backend/tests/test_lan_server.py (63); updated test_runtime_config (store CA), test_deploy_modes (five /api/lan routes), test_desktop_build (head 0024); S3d test fixes from the Windows run (loopback in the no-network guard, as_posix)
- docs: LAN_RUNBOOK.md, DECISIONS D3 addendum, TEST_MATRIX S4a-1..7 + N-1..6 / LAN-7, PLAN, PROGRESS (Test 12)
- Verified in the sandbox only: 733 passed / 4 skipped in the affected set (one pin fixed), gateway 126; Windows, two real PCs, Inno compile, Nuitka, PostgreSQL migration run NOT RUN

S4b (LAN client shell and connection experience; launcher + desktop bundle only; no migration; cloud bundle unchanged)
- backend: app/desktop/lan_client.py (address rules, verified probe, CA trust with fingerprint confirmation, settings), lan_shell.py (setup window + js_api), launcher.py (--lan-client, run_client); installer/medverse.iss (client shortcut passes --lan-client, not compiled)
- frontend (desktop flag only): lib/connection.ts, lanWrites.ts, lanMonitor.ts, desktopRequest.ts, apiError.ts, layout/ConnectionBanner.tsx; api.ts routes requests through desktopRequest in the desktop bundle; AppLayout and main.tsx mount / start the monitor; tsconfig allowImportingTsExtensions
- tests: backend/tests/test_lan_client.py (49); frontend/tests connection_logic, lan_writes, lan_monitor (29)
- docs: LAN_RUNBOOK section 7, DECISIONS D3 addendum 2, TEST_MATRIX S4b-1..7, PLAN, PROGRESS (Test 13)
- Verified in the sandbox only: 437 passed / 4 skipped (Python affected set), frontend 47 passed, tsc clean, cloud and desktop builds, cloud bundle free of LAN code, desktop release check passed; Windows, two real PCs, real cable, WebView2 NOT RUN

S4c (LAN concurrency and failure drills on real PostgreSQL 16; four real bugs fixed; cloud behaviour unchanged)
- scripts/lan_load/ (real service in lan_server mode + real PostgreSQL, 7 concurrency scenarios and 5 failure drills with invariant audits), tests/test_lan_concurrency_real.py
- fixes: core/stock_lock.py + one call in routers purchases / purchase_returns / products (desktop modes only: purchase vs sale lost updates); core/idempotency.py (5xx keeps the key as unknown, busy only for a request running in this process, codes busy / unknown_outcome); desktop/pg_manager.py (wait while PostgreSQL says it is starting up after a crash); frontend lib/lanWrites.ts, apiError.ts, api.ts, desktopRequest.ts (unknown_outcome spends the key, busy is waited out)
- docs: LAN_TEST_RUNBOOK.md (hardware drills), LAN_RUNBOOK section 8, DECISIONS D3 addendum 3, TEST_MATRIX S4c-1..6 + N-7..N-14 + LAN-1..6, lan_load_results.json, PLAN, PROGRESS (Test 14)
- Verified in the sandbox only: real PostgreSQL 16 run 14 passed (12 of 12 scenarios), Python affected set 1036 passed / 16 skipped, gateway 126, frontend 50; hardware, Windows, real power cut NOT RUN

S5a (sync preparation: additive schema + inventory ledger; nothing syncs; cloud behaviour unchanged)
- alembic 0025: sync_uuid (NOT NULL, unique per shop) on 18 synced tables, device_id, updated_at / row_version, tables device_info, sync_outbox, sync_inbox, sync_conflicts, sync_log, sync_state, tombstones, inventory_movements; opening balance
- backend: app/models/sync.py, app/core/ledger.py (session hooks write movements at commit in the same transaction, integrity check, idempotent reconcile; on in desktop modes only), main.py registers it, installer_tool ledger-check; scripts/lan_load ledger audit + migration_volume.py + zombie-safe power-cut drill
- tests: tests/test_ledger.py (17), tests/test_sync_migration_real.py (real PostgreSQL); test_desktop_build head pin 0025
- docs: DECISIONS D4 addendum, DATA_CATEGORIES section 5, TEST_MATRIX S5a-1..7, migration_0025_volume.json, PLAN, PROGRESS (Test 15)
- Verified in the sandbox only: real PostgreSQL 16 migration on 1.5 million rows (upgrade 34.8 s, integrity ok, no drift), 12 of 12 LAN drills with ledger audit, Python affected set 1040 passed / 18 skipped; cloud database copy and Windows NOT RUN

Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_01QpXBNrNNZKcZPS5X4G5FHP

S5b (cloud sync server, new project sync-server/, nothing else changed)
- sync-server/: FastAPI + SQLAlchemy 2 + PostgreSQL, own Alembic chain, package sync_server, imports nothing from backend/ or license-server/
- device token (Ed25519, own signing domain, licence token and sync token refuse each other), tenant id only from the verified token, revocation by ops API, public keys only
- endpoints: register, heartbeat, policy, push (per-event results, idempotent by event_uuid), pull (per-store seq in commit order, gapless for readers), conflicts, healthz, ops (status, policy)
- limits 256 KB / 500 events / 5 MB / page 500, policy per entity group (D9 default), counters / integer ids / malformed movements refused, same event_uuid with other content is an error
- sync-server/docs/API_CONTRACT.md (event schema for S5c, 11 mismatches with S5a), sync-server/docs/AWS_DEPLOYMENT.md, docs/local-first DECISIONS D13, TEST_MATRIX C-4 C-5 S5b-1..13, PROGRESS, sync_server_volume.json
- tests: 145 passed on real PostgreSQL 16 as non-root (101 passed + 44 pg-only skipped as root); 1M-event volume run recorded

S5c (device sync agent, licence-server sync token, owner approvals, risks)
- backend/app/sync: capture (outbox in the same transaction), apply (idempotent, counters recomputed from the ledger), agent (register, push, pull, conflicts, blocked states), snapshot, status, transport; mode sync only, /api/sync/status
- licence-server: POST /v1/sync/token, durable revocation queue (migration 0002), deliver-sync-pushes
- ledger hooks off while remote events are applied; billing numbering ignores the ~xxxx suffix; an issued invoice number is never changed on the issuing device
- docs: DECISIONS D14 + owner approvals + D15, SYNC_EVENTS, SYNC_RISKS, PLAN S5d revised, TEST_MATRIX S5c and mandatory S5d tests, PROGRESS
- tests: 62 new desktop tests on SQLite + real PostgreSQL, 10 licence-server tests, 15/15 deliberate breakages caught; Windows, real AWS and the cloud PostgreSQL version NOT RUN


S5d (device onboarding, safe merge, conflicts, collision-free numbering, recovery, repair, schema v2, server limits)
- backend/app/sync: onboarding (persisted state machine, pre-join backup with tested restore, owner approval of the merge report, rollback), merge (dry run by business key, held events, deterministic ids, stock rebuilt from the merged ledger), recovery (restored-backup detection, owner-confirmed recovery with include_own, counter gap), consistency (sweep, ledger-vs-counters check, repair of parked movements), apply (three-way v2 merge, newer edit wins, loser kept in sync_conflicts), agent back-off, 16 owner-only routes + richer /api/sync/status
- numbering: display number INV-<DEV>-YYYYMMDD-NNNN, counter row in the sale's transaction, printed number never changes; migrations 0026 (numbering) and 0027 (void markers); void instead of delete (expenses, receiver); migration_rehearsal.py (backup, copy, upgrade, downgrade, upgrade, timed)
- sync-server: per-device and per-tenant token buckets (limits returned to the agent), owner-only recovery endpoint, no DELETE for events, archival hooks only (5 years, never permanent deletion), migration 0002 (devices.events_pushed)
- docs: DECISIONS D16, SYNC_RISKS (R18..R21), SYNC_EVENTS (schema 2, shop_setting.changed), API_CONTRACT section 11, AWS_DEPLOYMENT section 9, TEST_MATRIX S5d-1..15, PROGRESS (Test 18)
- changed S5c pins: LWW -> converge on the newer edit, edit vs delete -> resurrect on a real v2 edit; deploy-mode route pin; migration_volume drift check at head
- tests: backend 642 passed / 1 skipped on SQLite + real PostgreSQL 16 (non-root), sync-server 165 passed, 50k + 50k volume completed (stock = ledger), 18 deliberate breakages (first run 13 caught, survivors fixed, clean re-run 18 of 18)
- NOT RUN: Windows, real AWS, the real cloud PostgreSQL (version unknown; migrations are written for 13+, verified on 16), real hardware, scheduler, 300,000-row rehearsal. Not committed by Claude.

Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_01QpXBNtD71eEsw5E2KCa6Ab

--- DOCS step (24 Nov 2026), appended after its commit ---
docs: reorganise documentation into docs/ (documents only; no code, test, script or migration changed)

Structure
- docs/README.md (index: owner, developer, support), docs/INVENTORY.md (every document: old path -> new path, type, project, read by test or script, delete candidates)
- docs/cloud-saas/ (old root-level SaaS docs: website, whatsapp, email, permissions, migration-history), docs/legacy/ (superseded copy)
- docs/local-first/{plan,decisions,status,history,testing,risks,sync,runbooks}/ plus README.md (overview, reading order, where updates go)
- old PROGRESS.md split (nothing deleted): docs/local-first/status/PROGRESS.md (one screen), docs/local-first/status/PENDING_MANUAL_TESTS.md (Tests 1..18, numbers unchanged, none marked passed), docs/local-first/status/OPEN_ISSUES.md, docs/local-first/history/PROGRESS_HISTORY.md
- old msg.txt text moved to docs/local-first/history/CHANGELOG.md; msg.txt now holds only this message
- evidence json files moved to docs/local-first/testing/evidence/
- new: docs/local-first/runbooks/RUN_LOCAL.md (commands collected from existing files, marked UNVERIFIED), root README.md (one page), DECISIONS.md index of D1..D16 (ids unchanged)
- license-server/docs, sync-server/docs, cloud-gateway/docs stay with their code
- scripts/check_doc_links.py (stdlib only) + scripts/check_doc_links_allowlist.txt (every entry has a reason)

Content rules kept: no document deleted; text unchanged except corrected paths and references, "superseded / outdated" banners, a layout note in PLAN.md, indexes.
Moves were made without git (the zip has no .git); the old -> new mapping is in docs/INVENTORY.md.

Checks run for this step: python scripts/check_doc_links.py -> 0 broken. Tests that read documents or doc-like files, unchanged results before and after the move:
backend (test_deploy_modes, test_deploy_files, test_desktop_service_files, test_runtime_config) 116 passed; sync-server tests/test_static_and_config.py 7 passed;
cloud-gateway tests/test_privacy.py 14 passed; license-server tests/test_security.py 14 passed.
The full backend suite was NOT run: no code changed.
NOT RUN / not verified: every command in RUN_LOCAL.md; Windows; real AWS; real hardware. Nothing was committed by Claude.

Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>
```
