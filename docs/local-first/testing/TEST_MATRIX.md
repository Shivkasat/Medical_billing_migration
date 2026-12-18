# TEST_MATRIX - every test in PLAN.md section 10 and S8b

> **Final routine result (14 December 2026): 3,288 passed, 277 explicitly skipped, zero failures/errors.** Local 1.0.9 QA installer is timestamp-signed and verified; clean-machine/physical/commercial-signing gates remain open. Full commands, evidence hashes and limits are in the validation record linked below.

> **13-14 December 2026 - Current execution evidence:** [Current execution evidence](RELEASE_VALIDATION_2026-12-13.md). That record supersedes older current-status claims below. Older dated milestones are historical, not evidence that all current release gates passed. Public pilot remains 1.0.8; 1.0.9 is a validation candidate.

Written in step S1 (documentation only, 10 Nov 2026). This is the plan for what gets tested, by whom, where, and what counts as a pass. **Nothing in this file was executed in S1.** The Status column is the truth as of the end of S1; later steps update it and `PROGRESS.md` mirrors it. Rule (PLAN.md section 10 and master rule 4): a result is **Verified** only with a command and the output seen in that session; otherwise **NOT RUN**. "Should work" is never a status.

## 0. How to read it

**Owner** = who executes it.
- **Sandbox** = Claude in its Linux sandbox (Python, Node, Docker/PostgreSQL if available).
- **You-Win** = you, on Windows, following numbered copy-paste steps that the step prompt gives (what to open, what to type, what you should SEE, what failure looks like, what to bring back). One test at a time, in order.
- **Both** = Sandbox first, then you run it once on your PC.

**Environment codes**
- E1 = Linux sandbox, pytest on SQLite (in-memory)
- E2 = Linux sandbox, real PostgreSQL 16
- E3 = Linux sandbox, Node (frontend)
- E4 = your Windows 10/11 PC (development machine)
- E5 = clean Windows 10/11 VM with Defender on (no Python, no Node, no PostgreSQL)
- E6 = two or more Windows PCs on one shop LAN (Ethernet and Wi-Fi variants)
- E7 = AWS or local simulation of the cloud services (never real production)

Status values: **Verified** (with date and where), **NOT RUN**, **Blocked by Qn** (needs an answer from ARCHITECTURE.md section 10).

## 1. Baseline (exists today)

| ID | Test | Step | Owner | Env | Command / how | Pass criteria | Status at end of S1 |
|---|---|---|---|---|---|---|---|
| B1 | Full backend suite on SQLite | every code step | Both | E1, E4 | `cd backend; python -m pytest -q` | 0 failed. Expected after S0b: 2134 passed, 1 skipped (unconfirmed). Counts recorded exactly as seen | Sandbox before S0b: 2134 passed, 10 failed, 1 skipped (2145). After S0b the 8 affected files: 150 passed, 0 failed. **Full suite after S0b: NOT RUN** |
| B2 | Alembic upgrade + drift check on empty PostgreSQL 16 | S0, every migration | Sandbox | E2 | `alembic upgrade head` then `alembic check` | Reaches 0023, "No new upgrade operations detected" | Verified in S0 (sandbox) |
| B3 | Live end-to-end flows on PostgreSQL | S0, regressions | Sandbox | E2 | `python -m scripts.e2e_live` | 7/7 pass | Verified in S0 (sandbox) |
| B4 | Frontend typecheck, build, unit tests | S0, every UI step | Sandbox | E3 | `npm ci; npm run typecheck; npm run build; npm test` | typecheck ok, build ok, 5/5 tests | Verified in S0 (sandbox). NOT RUN on Windows |
| B5 | Existing test suite on PostgreSQL (today only SQLite) | S4c | Sandbox | E2 | Run pytest with `DATABASE_URL` pointing to PostgreSQL | Every test that passes on SQLite passes on PostgreSQL, or each difference is explained and fixed | NOT RUN |
| B6 | Postgres-only SQL smoke: `with_for_update`, `skip_locked`, `to_char`, `date_trunc` (42 lines in 20 files) | S4c | Sandbox | E2 | Scripts exercising each router/report that contains them | Each runs without SQL error; results equal the SQLite results for the same data | NOT RUN |

## 2. Single PC (Phase 2)

| ID | Test | Step | Owner | Env | Pass criteria | Status |
|---|---|---|---|---|---|---|
| S2a-1 | Cloud route list unchanged | S2a | Sandbox | E1 | A test compares the full route list in `DEPLOY_MODE=cloud` with a stored snapshot: identical (method, path) set | Verified 10 Nov 2026 sandbox E1: `test_deploy_modes.py` compares 264 routes + middleware with `tests/golden/cloud_routes.txt` (snapshot taken from the untouched `main.py`); 8 deliberate breakages caught |
| S2a-2 | Route list per desktop mode | S2a | Sandbox | E1 | `single/lan_server/sync` expose the client portal only; no `/api/superadmin`, `/api/sales-exec`, `/api/storefront`, website manager, marketing/site gateway (WhatsApp stays, owner list; Q14) | Verified 10 Nov 2026 sandbox E1: 161 routes per desktop mode = cloud minus 103 (51 superadmin, 12 sales-exec, 39 storefront, 1 support-handoff), same order, nothing added |
| S2a-3 | Config resolution | S2a | Sandbox | E1 | Directories resolve under `%ProgramData%\Medverse` by default, overridable by env; `SECRET_KEY` generated once and reused; cloud still reads `backend/.env` | Verified 10 Nov 2026 sandbox E1 (`test_runtime_config.py`). Windows `%ProgramData%` path itself NOT RUN (E4) |
| S2a-4 | `DEPLOY_MODE=single` from source on local PostgreSQL | S2a | Both | E2 then E4 | App starts, client portal loads, login works, one sale saves | PARTLY Verified 10 Nov 2026 sandbox E2 (PostgreSQL 16.15, from source, `python -m app.serve`): alembic 0023 + check clean, `/login` shell 200, `/superadmin` 404, cloud-only API 404, owner login + `/api/auth/me` OK, cookie without `Secure`, loopback only. NOT RUN: saving one sale (`e2e_live` needs a Super Admin login, cannot run in desktop mode); E4 Windows |
| S2a-5 | Desktop policy: cookie per mode, HSTS off, in-memory rate limit, one worker, SPA 404 for `/superadmin` + `/sales`, `app/serve.py` ports + TLS requirement, worker skips website build | S2a | Sandbox | E1 | Policy unit tests pass; `lan_server` over a throwaway self-signed certificate serves HTTPS only with `Secure` cookie and no HSTS | Verified 10 Nov 2026 sandbox E1 + manual curl. Real LAN certificate NOT RUN (S4a) |
| S2b-1 | pg_manager unit tests (mocked subprocess) | S2b | Sandbox | E1 | initdb-once, start, stop, port-in-use, stale `postmaster.pid`, readiness, password file written | Verified 11 Nov 2026 sandbox: `tests/test_desktop_pg_manager.py` 68 passed (mocked subprocess/psycopg2/sockets); 11 deliberate breakages all caught |
| S2b-2 | Auto-migrate with backup-first | S2b | Sandbox | E1/E2 | Backup taken before a schema-changing migration; on failure it stops, backup kept, clear error | Verified 11 Nov 2026 sandbox: mocked decisions (`tests/test_desktop_backup_migrate.py`) + REAL PostgreSQL 16.15 (`tests/test_desktop_pg_real.py`): backup+verify before a behind-head upgrade, failing revision rolled back with backup kept and clear error, data from a newer version refused. Windows: NOT RUN |
| S2b-3 | Backup, retention, restore, integrity check | S2b | Sandbox | E2 | Restore into a fresh DB gives equal row counts for key tables and same alembic revision | Verified 11 Nov 2026 sandbox on real PostgreSQL 16.15: backup manifest = restore row counts, restore into a fresh DB, restore drill (counts + `pg_dump --schema-only` equal), tampered file refused, restore-to-live swap keeps old data + safety backup, retention. Windows: NOT RUN |
| S2b-4 | Real PostgreSQL lifecycle: fresh start | S2b | You-Win | E4 | `dev_local_stack.ps1` creates the data dir, database, role, migrates to 0023, `/healthz` ok | NOT RUN on Windows (script `backend/scripts/dev_local_stack.ps1` written, step 1; see PENDING_MANUAL_TESTS.md). Linux equivalent Verified 11 Nov 2026: initdb, start, role/db, migrate to 0023, `/healthz` ok |
| S2b-5 | Restart | S2b | You-Win | E4 | Stop then start: data intact, no re-initdb | NOT RUN on Windows (script step 6). Linux Verified 11 Nov 2026: stop/start and restart keep data, no second initdb |
| S2b-6 | Hard kill of PostgreSQL / server (`taskkill /F`) mid-use | S2b | You-Win | E4 | Next start recovers on its own; the last committed sale is present; no corruption message | NOT RUN on Windows (script step 7). Linux Verified 11 Nov 2026 with `kill -9` of the postmaster: next start removes the stale pid file, crash recovery runs, the committed row is present |
| S2b-7 | Restore from backup | S2b | You-Win | E4 | After restore, sales and stock equal the values noted before | NOT RUN on Windows (script steps 10-11). Linux Verified 11 Nov 2026: restore into a new DB and replace-live, marker/counts equal |
| S2b-8 | Engine survives a PostgreSQL restart (pool_pre_ping) | S2b | Both | E2, E4 | After restart the next request succeeds without restarting the app | PARTLY Verified 11 Nov 2026 sandbox E2: the real `app.database.engine` recovers an idle pooled connection after two real PostgreSQL restarts; a transaction open during the restart fails once (expected) and the next request works. Windows: NOT RUN (script step 9) |
| S2b-9 | Non-admin service account can run postgres | S2b | You-Win | E4 | postgres starts under the chosen account (PostgreSQL refuses to run as administrator on Windows) | NOT RUN (needs the service account of S2c; `app/desktop/acl.py` + CLI `acl` written). The script run from a normal non-admin PowerShell is the first approximation |
| S2c-1 | Service install / start / restart / kill / uninstall | S2c | You-Win | E4 | Each command gives the documented output; after killing the process the service recovers automatically; uninstall leaves ProgramData | NOT RUN on Windows (`scripts/service/medverse_service.ps1` + `service_check.ps1` written, steps W1-W10; PENDING MANUAL TESTS Test 5). Static checks of the files pass (`test_desktop_service_files.py`). Linux equivalent Verified 12 Nov 2026 (S2c-4) |
| S2c-2 | `/healthz` content | S2c | Sandbox | E1 | Returns status, database status, app version, no secrets | Verified 12 Nov 2026 sandbox: `tests/test_healthz_modes.py` 9 passed (cloud answer byte-for-byte `{"status":"ok"}`; desktop: version, mode, database status + revision; 503 without secrets) and the real service run on PostgreSQL 16.15 |
| S2c-3 | Launcher: waits for health, WebView2, fallback to default browser, single instance | S2c | You-Win | E4 | Second launch focuses the first; with WebView2 absent the default browser opens | Logic Verified 12 Nov 2026 sandbox (`tests/test_desktop_launcher.py` 31 passed: waiting, blocked/error status, fallback order, one instance by file lock, no DB library imported). Window, mutex, message box: NOT RUN on Windows (PENDING MANUAL TESTS Test 6). Second launch EXITS quietly (it does not focus the first window) |
| S2c-4 | Supervisor on real PostgreSQL: start, health, SIGTERM clean stop, kill -9 recovery, PostgreSQL killed under it, update failure blocks the app, busy port, config errors, second instance | S2c | Sandbox | E2 | Documented exit codes (0/1/2/3/4), data kept, no postgres left after a clean stop, app never started after a failed update | Verified 12 Nov 2026 sandbox (Linux, PostgreSQL 16.15, as non-root): `tests/test_desktop_supervisor_real.py` 14 passed (3 runs). Windows: NOT RUN |
| S2c-5 | Supervisor logic with fakes: order of start and stop, one failing stop step does not skip the rest, watchdog, lock, stop file, status file, log rotation, signals, CLI | S2c | Sandbox | E1 | All pass; deliberate breakages caught | Verified 12 Nov 2026 sandbox: `tests/test_desktop_supervisor.py` 37 passed; 10 of 10 deliberate breakages caught |
| S2c-6 | Service runs as a non-admin virtual account; PostgreSQL starts under it; `acl` run after the service exists | S2c | You-Win | E4 | postgres.exe owner = `NT SERVICE\MedverseCheck`; folders not readable by Users (also covers S2b-9, X-5) | NOT RUN (check script steps W3 and W9) |
| S2d-1 | Nuitka standalone smoke test | S2d | You-Win | E4 | Compiled service starts, `/healthz` ok with the build version, migrations reach the newest shipped revision from the compiled program, panel URLs 404, second copy exit 4, `stop` exit 0, release check passes (`python -m scripts.desktop_build smoke`; `scripts.e2e_live` cannot run: it needs a Super Admin login, S2a) | Linux compile cut off by the sandbox (no finished build): NOT RUN. Windows: NOT RUN (Test 7) |
| S2d-2 | No app `.py` source shipped except justified Alembic files | S2d | Both | E4 | Release check rule B3 fails on any `.py` outside `alembic/env.py` and `alembic/versions/` | Rule + tests Verified (sandbox); real Windows folder NOT RUN (Test 7) |
| S2d-3 | Onefile spike: startup time and antivirus behaviour | S2d | You-Win | E4/E5 | Start time and Defender result written down; recommendation recorded | NOT RUN |
| S2d-4 | Staged desktop source = desktop app: same routes and middleware as source `single` mode, no excluded module loaded, every Python file compiles | S2d | Sandbox | E1 | `test_staged_app_has_exactly_the_routes_and_middleware...` | Verified 12 Nov 2026 sandbox |
| S2d-5 | PowerShell build/service scripts parse with the real PowerShell parser | S2d | Sandbox | E1 | `test_powershell_scripts_parse...` (pwsh 7.7.0) | Verified 12 Nov 2026 (parse only; execution NOT RUN) |
| S2e-1 | Release build is reproducible and clean | S2e | Both | E3, E4 | Same inputs give same SHA-256 list (non-determinism noted honestly); check fails the build if sourcemaps, `.env`, keys or tests are in the output | Clean-output part Verified 13 Nov 2026 sandbox (`check --frontend`, 5 of 5 breakages caught, F3/F5 rules); SHA-256 list and reproducibility NOT BUILT / NOT RUN |
| S2e-2 | Obfuscated frontend still works under CSP | S2e | Both | E3, E4 | App loads, login and one sale work, no CSP violation in the console; if not, obfuscation is turned off and noted | Obfuscation NOT BUILT (minified only). Desktop bundle loads, login form shows, panel URLs and `/website` give "Page not found", no panel API call (Chromium, mock API, no CSP header in that run): sandbox only; real backend / WebView2 / one sale NOT RUN |
| S2e-3 | Desktop bundle has no Super Admin / Sales Exec / storefront page; cloud bundle unchanged | S2e | Sandbox | E1 | `npm run build:desktop` passes `check --frontend`; the cloud build fails it; cloud chunk set identical before / after the change; `tests/test_desktop_frontend_check.py` | Verified 13 Nov 2026 sandbox (cloud 66 files before and after, +38 bytes; desktop 40 files) |
| SP-1 | Single PC: fresh install to first bill | S3c, S8b | You-Win | E5 | Install, activate, create shop, sell one item, print/preview invoice | NOT RUN |
| SP-2 | Single PC: offline billing | S8b | You-Win | E5 | Unplug network: sale, refund, purchase all work; licence status shows within grace | NOT RUN |
| SP-3 | Single PC: restart and power-cut style kill | S8b | You-Win | E5 | After hard power-off or kill, data present and app starts | NOT RUN |
| SP-4 | Single PC: backup then restore on a second PC | S8b | You-Win | E5 | Totals (sales, dues, stock) equal before and after | NOT RUN |

## 3. Licence, activation, installer, updates (Phases 3 and 6)

| ID | Test | Step | Owner | Env | Pass criteria | Status |
|---|---|---|---|---|---|---|
| L-1 | Licence server unit tests | S3a | Sandbox | E1/E7 | Valid, invalid key, expired, revoked, device limit, deactivate and re-activate, replayed response, tampered signature all give the documented result/code | Verified 13 Nov 2026 sandbox: `license-server` pytest on PostgreSQL 16.15 137 passed; on SQLite 129 passed, 8 skipped (the PostgreSQL-only ones); 14 of 14 deliberate breakages caught; real server run on PostgreSQL (activate, verify with the shipped public key file, limit refusal). Windows NOT RUN (PENDING_MANUAL_TESTS Test 8) |
| L-2 | No private key in the tree | S3a | Sandbox | E1 | Repo-wide secret search finds none | Verified 13 Nov 2026 sandbox: grep for key blocks / key files / the dev seed value in the tree finds none; `test_no_private_key_material_anywhere_in_the_tree` + `test_license_server_imports_nothing_from_backend` pass. Repeat on your PC (Test 8) |
| L-3 | Desktop licence client tests (fake server) | S3b | Sandbox | E1 | Valid, invalid, expired, device limit, grace, tampered file, clock rollback; cloud mode unchanged; wrong tenant refused | Verified 14 Nov 2026 sandbox: 99 passed (48 client + 29 units + 22 API) against the REAL S3a server in-process (no network); also revoked, tampered signature, replayed answer, key rotation (two kids), network/5xx are not verdicts; 23 of 23 deliberate breakages caught; affected existing tests 365 passed, 4 skipped. Windows NOT RUN (PENDING_MANUAL_TESTS Test 9) |
| L-4 | Activation against local licence server | S3b | You-Win | E4 | Activation accepts a valid key, rejects a bad one with a clear message; licence file appears in ProgramData\license | NOT RUN (Test 9 steps 4-5; done through the command line `python -m app.licensing`, the activation PAGE is not built until S3c) |
| L-5 | Offline grace and read-only after expiry | S3b, S8b | You-Win | E4/E5 | Within grace billing works; after expiry writes are refused with the read-only message, reads work | Logic Verified in the sandbox with a fake clock (grace 7/10/15 day boundary to the second, expiry to the second, revoked, clock set back); on a real PC NOT RUN (Test 9 steps 6-9) |
| L-6 | Gateway tests with a fake gateway | S3d | Sandbox | E1 | OCR/email/WhatsApp go through the gateway in desktop modes; down gateway gives a clear message and billing is unaffected | NOT RUN |
| L-7 | No vendor API key read in desktop modes | S3d | Sandbox | E1 | `grep` proves `GEMINI_API_KEY`, `RESEND_API_KEY`, WhatsApp secrets are not read when `DEPLOY_MODE != cloud` | NOT RUN |
| I-1 | Installer builds | S3c | You-Win | E4 | `Medverse_Setup.exe` produced; size noted; signed or loudly unsigned | NOT RUN |
| I-2 | Fresh install on a clean VM | S3c | You-Win | E5 | Wizard runs, shop created, first bill saved | NOT RUN |
| I-3 | Reinstall/upgrade over existing install | S3c | You-Win | E5 | Wizard skipped, mode/licence/data kept, service restarted, data unchanged | NOT RUN |
| I-4 | Uninstall keeps data by default | S3c | You-Win | E5 | `ProgramData\Medverse` still there; removed only when the clearly worded box is ticked | NOT RUN |
| I-5 | Silent install and silent upgrade switches | S3c | You-Win | E5 | Documented switches work and write a log | NOT RUN |
| I-6 | LAN Client install does not install PostgreSQL or backend | S3c | You-Win | E5 | No `postgres` folder, no service | NOT RUN |
| I-7 | SmartScreen / Defender behaviour | S2d, S3c, S8b | You-Win | E5 | Warnings seen are written down (signed vs unsigned) | NOT RUN, Blocked by Q2 for the signed case |
| U-1 | Release dry run | S6a | Sandbox | E1 | Complete local release folder: installer, manifest, SHA-256, signature | NOT RUN |
| U-2 | Updater tests with a fake release server | S6b | Sandbox | E1 | Success, bad hash, bad signature, interrupted download (resume), failed migration, rollback all behave as specified | NOT RUN |
| U-3 | Safe-to-update endpoint | S6b | Sandbox | E1 | Returns not-safe while a bill is in progress or sync is mid-batch | NOT RUN |
| U-4 | Real update v1.0 to v1.1 | S6b | You-Win | E5 | Backup taken, installer runs in upgrade mode, health ok, database preserved | NOT RUN |
| U-5 | Forced failed update then rollback | S6b | You-Win | E5 | Old app folder and pre-update dump restored, app works, failure reported | NOT RUN |
| U-6 | Updater packaged: Nuitka `medverse_updater.exe`, installer puts it in `{app}\updater` with `updater.json` written once (an upgrade keeps the owner's file) | S6c | You-Win | E5 | Release check `updater` passes; Inno refuses an empty thumbprint list; file and settings as documented | NOT RUN (Test 23); Linux part (stage, command plan, release check, `write-config`, static installer checks) Verified 29 Nov 2026 |
| U-7 | Self-replacement: the updater runs from `updates\runner`, the installer replaces `{app}\updater`, the roll back renames the program folder | S6c | You-Win | E5 | No "file in use"; `rolled_back` also works when started from Program Files | NOT RUN (Test 23); Linux `/proc` stand-in Verified |
| U-8 | Start-menu "Check for updates" and the optional daily check: check only, banner from `available.json`, nothing installed silently | S6c | You-Win | E5 | Task `Medverse\Check for updates` runs `check` only; banner appears and disappears; uninstall removes the task | NOT RUN (Test 23); banner logic and endpoint Verified (sandbox) |

## 4. LAN (Phase 4)

| ID | Test | Step | Owner | Env | Pass criteria | Status |
|---|---|---|---|---|---|---|
| N-1 | Idempotency-Key tests | S4a | Sandbox | E1/E2 | Same key twice on sales, payments, refunds, purchases returns the original result and creates one row | Sandbox part Verified 15 Nov 2026 (`test_lan_server.py`: replay, different request 422, in-progress 409, failed request releases the key, per-shop keys, bad key format, sales / payments / refunds / purchases covered, not installed in cloud); real two-PC retry NOT RUN |
| N-2 | Server identity and pre-login connectivity endpoint | S4a | Sandbox | E1 | Returns store id, hostname, version, API compatibility, no sensitive data | Sandbox Verified 15 Nov 2026 (identity page public, no secret, matches CA fingerprint; routes only in lan_server) |
| N-3 | PostgreSQL listens on 127.0.0.1 only | S4a | Both | E1 (config test), E6 (real) | From a second PC the PostgreSQL port is closed | Config part Verified 15 Nov 2026 (listen_addresses=127.0.0.1 only; real-socket exposure check detects a wrongly bound listener); the real check from a second PC NOT RUN |
| N-4 | Open the server URL from a second PC | S4a | You-Win | E6 | HTTPS page loads without a certificate warning, login works and stays logged in (cookie accepted) | NOT RUN (runbook `LAN_RUNBOOK.md` written; Test 12) |
| N-5 | Firewall rule scope | S4a, S8a | You-Win | E6 | Rule exists for the app port only, Private profile, local subnet; on Public profile the clear instructions appear | Command construction Verified 15 Nov 2026 (inbound, Private, LocalSubnet, no any; Public network detection and steps; Inno script edited, NOT compiled); real firewall NOT RUN |
| N-6 | Discovery and manual fallback | S4a/S4b | You-Win | E6 | Server found automatically or by typing hostname/IP | UDP broadcast discovery Verified 15 Nov 2026 over real loopback sockets (garbage ignored, rate limit); real LAN broadcast NOT RUN; client wizard is S4b |
| N-7 | Client state machine (frontend tests) | S4b | Sandbox | E3 | Connected, reconnecting, unreachable, version mismatch transitions covered by tests | Verified 15 Nov 2026 (frontend tests) |
| N-8 | Pull the server's network cable and reconnect | S4b | You-Win | E6 | Correct banners; writes blocked while disconnected; no duplicate bill after reconnect | Software part Verified (client retries, unknown outcome, same key); the real cable pull NOT RUN (Test 13 / LAN_TEST_RUNBOOK.md) |
| N-9 | N simultaneous billers, unique invoice numbers | S4c | Sandbox | E2 | N sales in parallel: all INV- numbers unique, none skipped, no 500 | Verified 16 Nov 2026 on real PostgreSQL 16 (S1: 8 PCs, 100 bills, 100 distinct invoice numbers, no 5xx; S6: 160 requests / 80 bills) |
| N-10 | FEFO batch consumption race | S4c | Sandbox | E2 | Parallel sales of one batch never oversell; remaining quantity equals the sum of ledger of sales | Verified 16 Nov 2026 on real PostgreSQL (S1: batches A and B emptied first, C has 20 left; ledger audit clean after every drill) |
| N-11 | Refund vs sale on the same product (lock order BranchStock vs Batch) | S4c | Sandbox | E2 | No deadlock over a long parallel run; if a deadlock appears it is fixed with a regression test | Verified 16 Nov 2026 on real PostgreSQL (S3: 20 refunds + 20 sales at once, stock exactly 280, 0 deadlocks in the PostgreSQL logs of all runs) |
| N-12 | Purchase vs sale concurrency | S4c | Sandbox | E2 | Stock counters equal the arithmetic result | Verified 16 Nov 2026 on real PostgreSQL (S4 found a REAL lost-update bug, K26; fixed for desktop modes; now 110 = 110, one batch row) |
| N-13 | Stock never negative unless allowed | S4c | Sandbox | E2 | Parallel oversell attempts rejected | Verified 16 Nov 2026 on real PostgreSQL (S2: 12 PCs for 5 units = exactly 5 sales, 7 clean refusals, stock 0); the "allowed negative" setting NOT exercised |
| N-14 | Failure drills: server stop/start mid-billing, PostgreSQL restart, kill, DHCP IP change | S4c | Both | E2, E6 | Each outcome recorded in the results table; committed sales survive | Software drills Verified 16 Nov 2026 on real PostgreSQL (D1 service kill -9, D2 PostgreSQL stopped, D3 PostgreSQL kill -9, D4 power-cut style, D5 IP change; no duplicates, no lost bills); real hardware NOT RUN (LAN_TEST_RUNBOOK.md) |
| S4a-1 | Per-store CA + server certificate: created once and stable, re-issued on IP change, new CA on rename, renewal before expiry, rotate, damaged / swapped files repaired, unusable names refused, keys owner-only, public describe has no key | S4a | Sandbox | E1 | `test_lan_server.py` certificates block | Verified 15 Nov 2026 sandbox |
| S4a-2 | Real TLS handshakes (ssl sockets): trusted by name, by IP and `.local`; wrong name refused; a leaf for www.google.com signed with the stolen CA key refused (OpenSSL and the cryptography verifier); CA is a constrained path-length-0 CA | S4a | Sandbox | E1 | same file | Verified 15 Nov 2026 sandbox; Windows / Edge / WebView2 trusting the CA NOT RUN (S4a-5) |
| S4a-3 | serve bind / port rules (MEDVERSE_BIND, port range, single and sync never listen outside), automatic store certificate, discovery optional | S4a | Sandbox | E1 | `test_lan_server.py`, `test_runtime_config.py` | Verified 15 Nov 2026 sandbox |
| S4a-4 | Sessions: owner list / revoke / logout-all, cookie without sid refused on a LAN server, cloud and single unaffected, route sets (cloud golden file unchanged) | S4a | Sandbox | E1 | `test_lan_server.py`, `test_deploy_modes.py` | Verified 15 Nov 2026 sandbox |
| S4a-5 | Two real PCs: install the CA on the second PC, padlock without warning, sign in, discovery line, Public network hides the server, rename / IP change behave as the runbook says | S4a | You-Win | E6 | `LAN_RUNBOOK.md` sections 2 and 3, output listed in section 6 | NOT RUN (Test 12) |
| S4a-6 | Installer: LAN Server install creates the firewall rules and the certificate on first start; uninstall removes the rules; silent install; upgrade keeps the CA | S4a | You-Win | E4 | rules visible in `wf.msc`, `tool lan-cert show` | NOT RUN (Inno not compiled) |
| S4a-7 | Nuitka build still compiles with the new modules (cryptography x509, socket UDP) and the frozen service starts in lan_server mode | S4a | You-Win | E4 | frozen exe serves HTTPS, certificate created | NOT RUN |
| S4b-1 | Client address rules, verified probe over REAL TLS, untrusted certificate never accepted silently, fingerprint confirmation (12 characters), a CA that does not belong to the server is discarded, certutil current-user command, version / kind judgement, settings file | S4b | Sandbox | E1 | `backend/tests/test_lan_client.py` | Verified 15 Nov 2026 sandbox |
| S4b-2 | Setup window API (test, discover, trust, save and open), page is self-contained; launcher decisions (saved server opens, installer address remembered, unusable server shows the window, no WebView2 gives a plain message, second instance) | S4b | Sandbox | E1 | same file | Verified 15 Nov 2026 sandbox; the real pywebview window NOT RUN |
| S4b-3 | Connection state machine, back-off, banners, version mismatch sticky, write blocking, friendly messages; monitor with fake timers (unplug / replug, single PC switch-off) | S4b | Sandbox | E1 | `frontend/tests/connection_logic.test.mjs`, `lan_monitor.test.mjs` | Verified 15 Nov 2026 sandbox |
| S4b-4 | Safe writes: same Idempotency-Key after a drop, unknown-outcome message, key reuse for the same bill only, expiry, 4xx spends the key, 409 keeps it, non-money writes get no key, nothing queued; endpoint list equals the server's | S4b | Sandbox | E1 | `frontend/tests/lan_writes.test.mjs` | Verified 15 Nov 2026 sandbox |
| S4b-5 | `tsc`, `npm test`, cloud build and desktop build; cloud bundle contains none of the LAN code; desktop release check passes | S4b | Sandbox | E1 | command output | Verified 15 Nov 2026 sandbox |
| S4b-6 | ACCEPTANCE on two real PCs: pull the server's network cable and plug it back: right banners in the right order, saving paused, NO duplicate bill when Save is pressed again | S4b | You-Win | E6 | `PENDING_MANUAL_TESTS.md` Test 13 | NOT RUN |
| S4b-7 | Client install: LAN client type creates the shortcut with `--lan-client`, first start shows the window, trust flow with the Windows confirmation, WebView2 opens the server without a certificate warning, address remembered | S4b | You-Win | E4 | Test 13 steps | NOT RUN |
| S4c-1 | Concurrency on real PostgreSQL: 8 PCs x 100 bills, last-unit race, refunds + sales, purchases + sales, one key 12 times at once, every bill double-clicked, owner ends one session while 7 PCs bill | S4c | Sandbox (real PG16) | E2 | `tests/test_lan_concurrency_real.py` or `python -m scripts.lan_load` | Verified 16 Nov 2026 (7 of 7) |
| S4c-2 | Failure drills on real PostgreSQL: service kill -9, PostgreSQL stopped, PostgreSQL kill -9, power-cut style (everything killed), IP change; invariants after each (no duplicate invoice, no negative stock, stock = received - sold + refunded, stock = batches, no sale without lines, bills the PCs saw = bills in the database) | S4c | Sandbox (real PG16) | E2 | same | Verified 16 Nov 2026 (5 of 5) |
| S4c-3 | Stock lock helper: desktop modes only; every stock writer takes it before its first read; cloud tests unchanged | S4c | Sandbox | E1 | `test_lan_concurrency_real.py` (first two tests), existing purchase / stock tests | Verified 16 Nov 2026 |
| S4c-4 | Idempotency 5xx keeps the key as unknown, 4xx releases it, busy vs unknown codes, one worker pinned; client: unknown_outcome spends the key, busy is waited out | S4c | Sandbox | E1/E3 | `test_lan_server.py`, `frontend/tests/lan_writes.test.mjs` | Verified 16 Nov 2026 |
| S4c-5 | PostgreSQL recovery-aware wait (fake clock: long "starting up" ok, hard cap, silent server times out normally, pg_ctl gives up but postmaster alive) | S4c | Sandbox | E1 | `test_desktop_pg_manager.py` | Verified 16 Nov 2026; a real recovery longer than 20 s NOT reproduced |
| S4c-6 | Hardware drills: Ethernet / Wi-Fi / mixed, firewall off / on, wrong profile, server restart, power cut, client power cut, DHCP change | S4c | You-Win | E6 | `LAN_TEST_RUNBOOK.md` | NOT RUN (Test 14) |
| S5a-1 | Ledger equals all three counters after purchase, sale, FEFO across batches, refund, branch transfer (lazy branch rows), purchase return, sale edit, stock edit, direct ORM edit; failed request leaves no movement; clean rows per request (no +/- trail); document linked by sync_uuid | S5a | Sandbox | E1 | `backend/tests/test_ledger.py` (17 tests) | Verified 18 Nov 2026 |
| S5a-2 | Integrity check reports a raw-SQL bypass; reconcile repairs it and is idempotent; opening balance for a database that never had a ledger; counters that disagree stay visible | S5a | Sandbox | E1 | same | Verified 18 Nov 2026 |
| S5a-3 | Cloud mode: ledger off, no movements, no row_version bump, golden cloud routes and the cloud purchase / sales / products / stock tests unchanged | S5a | Sandbox | E1 | `test_ledger.py`, `test_deploy_modes.py`, 258 + 295 + 487 affected tests | Verified 18 Nov 2026 |
| S5a-4 | Migration 0025 on REAL PostgreSQL 16: unique sync_uuid on every synced row, opening ledger sum = stock, second reconcile inserts nothing, downgrade and upgrade again, `alembic check` no drift; 1.5 million rows | S5a | Sandbox (real PG16) | E2 | `tests/test_sync_migration_real.py`, `python -m scripts.lan_load.migration_volume --products 100000 --sales 300000` | Verified 18 Nov 2026 (upgrade 34.8 s) |
| S5a-5 | Ledger audit inside the 12 LAN drills (concurrency, kill -9, PostgreSQL kill, power cut): ledger = counters after each | S5a | Sandbox (real PG16) | E2 | `python -m scripts.lan_load` | Verified 18 Nov 2026 (12 of 12) |
| S5a-6 | Migration 0025 on a COPY of the owner's real cloud database (PostgreSQL version, duration, lock time while the app runs) | S5a | You-AWS | E7 | `alembic upgrade head` on a restored copy; then `tool ledger-check` equivalent | NOT RUN |
| S5a-7 | Windows desktop: upgrade of an existing desktop database, `tool ledger-check` on the PC after a day of billing | S5a | You-Win | E4 | output of `medverse_service.exe tool ledger-check --home C:\ProgramData\Medverse` | NOT RUN |
| LAN-1 | Two PCs on Ethernet | S4c, S8b | You-Win | E6 | Both bill at the same time, no duplicates | NOT RUN (LAN_TEST_RUNBOOK.md section 1a and 2) |
| LAN-2 | Two PCs on Wi-Fi | S4c, S8b | You-Win | E6 | As LAN-1 | NOT RUN (LAN_TEST_RUNBOOK.md 1b) |
| LAN-3 | One Ethernet plus one Wi-Fi | S4c, S8b | You-Win | E6 | As LAN-1 | NOT RUN (LAN_TEST_RUNBOOK.md 1c) |
| LAN-4 | DHCP address change on the server | S4c, S8b | You-Win | E6 | Client reconnects by hostname, or shows the clear instructions | Certificate / address part Verified in the sandbox (D5); real router NOT RUN (LAN_TEST_RUNBOOK.md 5) |
| LAN-5 | Firewall off / on / wrong network profile | S4c, S8b | You-Win | E6 | Behaviour matches the runbook | NOT RUN (LAN_TEST_RUNBOOK.md section 3) |
| LAN-6 | Server shutdown and restart | S4c, S8b | You-Win | E6 | Clients reconnect without re-install; no data loss | Software kill / restart Verified (D1, D4); real Windows restart NOT RUN (LAN_TEST_RUNBOOK.md 4) |
| LAN-7 | Auth: roles/permissions and idle timeout across PCs, logout-all | S4a, S8b | You-Win | E6 | Cashier cannot open owner pages; idle timeout works; logout-all kills other sessions (depends on Q12) | API Verified 15 Nov 2026 (list, revoke one, logout-all, owner-only, shop isolation, ended session refused); React page and two real PCs NOT RUN |
| LAN-8 | Simultaneous inventory changes from two PCs | S8b | You-Win | E6 | Counters equal on both screens after refresh | NOT RUN |

## 5. Cloud Sync (Phase 5)

| ID | Test | Step | Owner | Env | Pass criteria | Status |
|---|---|---|---|---|---|---|
| C-1 | Migrations up, down, backfill with large data | S5a | Sandbox | E1, E2 | Upgrade, downgrade and backfill succeed; timings recorded on realistic volume | NOT RUN |
| C-2 | Ledger equals counters | S5a and after every flow | Sandbox | E1, E2 | For every product, branch and batch: sum of `inventory_movements` equals `stock_qty`, `branch_stock.qty`, `qty_remaining` after all e2e flows | NOT RUN |
| C-3 | Every model classified | S5a | Sandbox | E1 | A test fails if a table is missing from DATA_CATEGORIES.md (recommended, to be added) | NOT RUN |
| C-4 | Sync server: duplicate push, out-of-order push, interrupted batch, oversize, revoked device | S5b | Sandbox (real PG16) | E1/E7 | `sync-server/tests/test_push_pull.py` (28), `test_auth_and_devices.py` (36), `test_concurrency_pg.py` (6): each case has a test; see S5b additions | Verified 21 Nov 2026 (sandbox; real AWS NOT RUN) |
| C-5 | Tenant isolation | S5b | Sandbox (real PG16) | E1/E7 | Tenant A can never read or write tenant B; tenant id taken only from the token | Verified 21 Nov 2026: `test_isolation.py` 10 tests x SQLite and real PostgreSQL |
| C-6 | Two local databases exchange a sale and a purchase | S5c | Sandbox (real PG16) | E2 | Both databases end with identical sales, purchases and stock | Verified 22 Nov 2026: `backend/tests/test_sync_agent.py` (sale, due, split, refund, edit, delete, payments, bill, expense; two real PostgreSQL desktop databases + real sync server). Windows NOT RUN |
| C-7 | Idempotent apply, retry/backoff, resume from cursor | S5c | Sandbox (real PG16) | E2 | Applying the same event twice changes nothing; resume after kill works | Verified 22 Nov 2026 (same file): lost answer, kill mid-apply, kill before the cursor, whole inbox and snapshot ledger re-applied. Back-off timing of the loop itself NOT RUN (loop is tested in pieces) |
| C-8 | Numbering example INV-A-001 / INV-B-001 syncs both ways | S5d | Sandbox | E2 | Both numbers exist on both devices, no collision | pass (`test_sync_s5d_numbering.py`, display number `INV-<DEV>-YYYYMMDD-NNNN`) |
| C-9 | Conflict rules | S5d | Sandbox | E2 | Each rule in DATA_CATEGORIES.md section 6 has a unit test (duplicate product, same field changed, negative stock, clock skew, tombstone delete) | pass (`test_sync_s5d_conflicts.py`) |
| C-10 | Crash during push, apply, pull | S5e | Sandbox | E2 | Each leaves a consistent database and resumes | NOT RUN |
| C-11 | Integrity verification local vs cloud | S5e | Sandbox | E2 | Differences are reported, money is never auto-fixed | NOT RUN |
| C-12 | Simulator: both offline billing then reconnect | S5f | Sandbox | E2 | Result recorded | NOT RUN |
| C-13 | Simulator: duplicate delivery | S5f | Sandbox | E2 | No duplicate rows | NOT RUN |
| C-14 | Simulator: interrupted sync | S5f | Sandbox | E2 | Resumes consistently | NOT RUN |
| C-15 | Simulator: both sell the last unit | S5f | Sandbox | E2 | Sales kept, negative stock conflict raised | NOT RUN |
| C-16 | Simulator: both change the same customer / create the same medicine | S5f | Sandbox | E2 | Flag and merge per the approved rule | NOT RUN |
| C-17 | Simulator: refunds across devices | S5f | Sandbox | E2 | Refund on B of a sale made on A restores stock once | NOT RUN |
| C-18 | Simulator: two stores, tenant isolation | S5f | Sandbox | E2 | No leakage | NOT RUN |
| C-19 | Simulator: large backlog and clock skew | S5f | Sandbox | E2 | Completes in the recorded time; skew flagged | NOT RUN |
| C-20 | Real two-PC sync: offline both, reconnect, duplicates, interruption, conflicting stock, simultaneous invoices, integrity | S5f, S8b | You-Win | E6 + cloud | Results table filled; ledger equals counters on each PC | NOT RUN |

### S5b additions (21 Nov 2026), all in `sync-server/tests/`; "x2" = runs on SQLite and on real PostgreSQL 16 (non-root)
| ID | Test | Step | Owner | Env | Result |
|---|---|---|---|---|---|
| S5b-1 | Tokens: good, expired, future, over-long, licence ended, tampered tenant, wrong key / kid, malformed, alg none / HS256, bad tenant claims; ops vs device token both ways; licence token with the same key refused; REAL `license_server/verify.py` refuses a sync token and the sync verifier refuses a real licence token | S5b | Sandbox | E1 | `test_tokens.py` 25 passed |
| S5b-2 | Auth: 6 device endpoints x no / bad / foreign token; expired token; wrong-domain token; licence end date per request; revoked device on every endpoint (others unaffected, reversible); revoked before registration; suspended store; unregistered device; ops disabled / owner-only | S5b | Sandbox | E1 | `test_auth_and_devices.py` 36 passed (x2 where marked) |
| S5b-3 | Registration: codes A,B,Z,AA; idempotent; reinstall conflict; device id taken; 6 devices registering at once get A..F (real PG; found and fixed a stale-counter bug) | S5b | Sandbox (real PG) | E2 | same file |
| S5b-4 | Push / pull: round trip; duplicate; same uuid twice in a batch; out-of-order; interrupted batch resumed; server failure before commit (SQLite and real PG: nothing stored, no seq hole); bad events cost no seq; oversize event; oversize batch by count, by bytes, streamed without Content-Length; same uuid with other content (5 variants) = error; counters / integer ids / malformed movements refused; depth; page clamp; own-event tail; cursor ahead | S5b | Sandbox | E1/E2 | `test_push_pull.py` 28 passed |
| S5b-5 | Policy: default D9 list; every catalogued event type accepted; disabled group rejected per event, rest of batch goes on; category switch + entity back on; per store; already-accepted event still `duplicate`; validation; owner-only | S5b | Sandbox | E1 | `test_policy.py` 14 passed |
| S5b-6 | Isolation: read, write, event-uuid scope, same licence/device ids in two stores, tenant id in body / query / headers on every endpoint, conflicts, policy, forged token, SQL-level property test (every statement scoped, A's id never bound), audit rows | S5b | Sandbox | E1/E2 | `test_isolation.py` 20 passed (10 x2) |
| S5b-7 | Concurrency on real PG: 2 writers + 1 reader (1000 events): reader saw exactly 1..N once in order, no skip, no repeat; same batch from 4 threads stored once; 4 stores in parallel gapless; store lock held elsewhere -> `503 busy` after the lock timeout, not a hang; crash before commit; pull never returns events committed after it read the end of the log (deterministic race) | S5b | Sandbox (real PG16) | E2 | `test_concurrency_pg.py` 6 passed |
| S5b-8 | Migration: SQLite up / down / no drift; real PG no drift (`compare_metadata`), downgrade + upgrade, audit trigger refuses UPDATE / DELETE | S5b | Sandbox | E1/E2 | `test_migration.py` 2 passed |
| S5b-9 | Independence and secrets: no import of backend / license_server (AST scan + runtime), no key files or PEM blocks, no private-key setting, config rules, prod refuses dev keys, health, docs off | S5b | Sandbox | E1 | `test_static_and_config.py` 7 passed |
| S5b-10 | Contract vs S5a: every column of SyncOutbox / SyncInbox / InventoryMovement / SyncConflict mapped; MOVEMENT_REASONS equal; field lengths | S5b | Sandbox | E1 | `test_contract_vs_s5a.py` 7 passed |
| S5b-11 | Volume: 1,000,000 events into one store (+50k second store, +40k concurrent) on real PG16 | S5b | Sandbox (real PG16) | E2 | `docs/local-first/testing/evidence/sync_server_volume.json`: push 4,281 events/s (batch of 500: p50 88 ms, p95 229 ms, max 703 ms, flat from first to last 100 batches); full pull 10,047 events/s (page of 500: p50 38 ms, p95 90 ms); 10 new events at the end of a 1M log 5 ms; 1.4 GB |
| S5b-12 | Deliberate breakages: 12 of 12 caught (pull without tenant filter, duplicate check across tenants, policy off, same-uuid skip, store lock removed, licence domain accepted, revoked check removed, batch limit removed, counter keys allowed, pull without the committed bound, licence expiry ignored, stale counters after lock wait) | S5b | Sandbox | E2 | recorded in PROGRESS_HISTORY.md |
| S5b-13 | Real AWS (ALB, ECS, RDS, KMS-signed tokens from the real licence server), Windows run of `sync-server/tests` against a Windows PostgreSQL | S5b | You-AWS / You-Win | E7 / E4 | NOT RUN |

### S5c additions (22 Nov 2026). `backend/tests/test_sync_agent.py` (26 scenarios, each on SQLite and on real PostgreSQL = 52), `test_sync_wiring.py` (7), `test_sync_licence_chain.py` (3), `license-server/tests/test_sync_token.py` (10)
| ID | Test | Env | Result |
|---|---|---|---|
| S5c-1 | Sale on A appears on B, stock / profit / amount_paid / status equal, ledger integrity true, branch identity merged | E2 | pass (SQLite + real PG) |
| S5c-2 | Lost answer after the server stored the batch: resend acknowledged as duplicates, one sale on B | E2 | pass |
| S5c-3 | Payment before sale, refund, edit, delete, due + part payments, purchase bill with payments, expense converge | E2 | pass |
| S5c-4 | Two devices sell the same product at once: same stock, ledger integrity | E2 | pass |
| S5c-5 | Issued invoice number is NEVER changed on the issuing device; incoming duplicate stored with a marker + conflict (D15.8) | E2 | pass. Known limit: other device shows the marker (R2, S5d) |
| S5c-6 | Masters: last writer wins + loser recorded; delete + tombstone; late edit does not resurrect; same customer on two devices merged | E2 | pass |
| S5c-7 | Offline billing continues, 40 sales catch up in batches of 17; poison event parked and does not block; policy off (server side, then device side); revoked device stops and says why, others continue; cursor_ahead blocks and does not reset; expired token refreshed | E2 | pass |
| S5c-8 | Crash points: kill mid-apply, kill before the cursor is saved (page, rows and cursor are ONE transaction), crash after commit before any push, re-apply of the whole inbox and of the snapshot ledger adds nothing | E2 | pass |
| S5c-9 | Snapshot: history made before sync is published and the next device starts equal; run twice publishes nothing twice; a joiner with data does not publish (log) | E2 | pass |
| S5c-10 | Unresolved movement id: parked, billing unaffected, shown in status; status API content | E2 | pass |
| S5c-11 | Real billing API (sale + refund through the HTTP routes) feeds the outbox and another device converges | E2 | pass |
| S5c-12 | Mode gating: cloud, single, lan_server, lan_client never import or register the agent; sync mode registers `/api/sync/status` only; deploy-mode route pins updated | E1 | pass |
| S5c-13 | Real licence server issues the sync token (`LicenceManager.sync_token`) that the real sync server accepts; deactivating a device queues, delivers and revokes it at the sync server; every token outcome incl. a stored verdict | E2 | pass |
| S5c-14 | licence-server: token verified by the real sync verifier (loaded by path), refused by the licence verifier and the reverse; same proof as refresh; queue, back-off, no URL = waits | E1 | pass (10); the whole licence-server suite also exit 0 on real PG with migration 0002 |
| S5c-15 | Deliberate breakages: 15 of 15 caught (capture payments, paid_at_sale, policy; apply recompute, movement uuid, identity merge, invoice clash, tombstone; agent ack, cursor order, blocked, poison parking; snapshot ledger; ledger hooks while applying; billing suffix) | E2 | 3 were missed first, tests added |
| S5c-16 | Volume, real PG16, two desktop DBs + sync server: 30,000 events: push 843 events/s, pull + apply 216 events/s, states equal, integrity true, second cycle a no-op (`docs/local-first/testing/evidence/sync_agent_volume.json`). 100,000 events: push 697 events/s measured, apply phase killed by the environment: NOT recorded | E2 | partial |
| S5c-17 | Windows, real AWS, real network / TLS, real desktop hardware, scheduler for `deliver-sync-pushes` | E4 / E7 | **NOT RUN** |

### S5d mandatory tests (owner, 22 Nov 2026). Results of 24 Nov 2026 (sandbox). Numbering and conflict tests were written red-first; migration, onboarding, merge and recovery tests were written alongside or after the code (said plainly)
| ID | Test | Result |
|---|---|---|
| S5d-1 | Retry and back-off: server down, 5xx, 503 busy, slow answers, token refresh failing: billing continues, outbox grows, everything catches up, no duplicate | pass (E2): `test_sync_agent.py` (3 S5c pins changed to the S5d back-off rules), `test_sync_s5d_onboarding.py`; back-off with cool-down and Retry-After, billing continues, outbox grows, catch-up without duplicates |
| S5d-2 | Crash and restart at every step of onboarding / join (pairing, register, pre-join backup, report, publish, rebuild stock) and at every step of a normal sync | pass (E2): crash (`Crash(BaseException)`) at every onboarding state and merge step resumes from the persisted state (`test_sync_s5d_onboarding.py`, 64 tests) |
| S5d-3 | Conflicts: same master edited on two devices (field level, base version), stale update rejected, delete vs edit, clock far in the past / future, recorded losers, no silent loss | pass (E2): `test_sync_s5d_conflicts.py` (46 tests): three-way field merge, stale update, edit vs delete (a real v2 edit resurrects), clock flags, losers kept in `sync_conflicts`, convergence after a conflict |
| S5d-4 | Sync recovery: restored old desktop backup, wiped device with the same identity, server restored from backup (`cursor_ahead`), owner-confirmed recovery pulling the device's own events | pass (E2): `test_sync_s5d_recovery.py` (18 tests): restored backup detected, owner-confirmed recovery with `include_own`, counter restored (`GAP_BASE` 9000), `cursor_ahead` rewind, server owner-only rebind |
| S5d-5 | Join with local data: matching by business key, no duplicate master, no duplicate document, no duplicate movement, stock = merged ledger, rollback to the pre-join backup | pass (E2): matching by business key, no duplicate master / document / movement, stock = merged ledger, rollback to the pre-join backup (restore tested). Volume 50,000 + 50,000 on SQLite: completed, stock = ledger = 20,096,000 on both sides (`sync_s5d_volume.json`) |
| S5d-6 | Duplicate injection: same event, same document under a new event id, same movement, same invoice number from two devices | pass (E2): same event, same document under a new event id, same movement, same invoice number from two devices |
| S5d-7 | Printed invoice numbers never change: before and after sync, merge, recovery and migration 0026; display number separate from the internal identity; local references stable | pass (E2): `test_sync_s5d_numbering.py` (20 tests): printed number never changes through sync, merge, recovery and migration 0026; display number separate |
| S5d-8 | Offline billing all through: no internet, AWS down / restarting, licence server down, PC crash in the middle of a sync, billing never blocked and never loses a bill | pass (E2) in the sandbox: no internet, server down, crash in the middle of a sync: billing never blocked, no bill lost. Real AWS restart and real licence server down: NOT RUN |
| S5d-9 | Reconciliation sweep finds rows written outside the ORM; ledger vs counters daily check | pass (E2): `test_sync_s5d_consistency.py` (44 tests): sweep finds raw-SQL rows, ledger vs counters check with `fix`, parked movements repaired. Run on demand, NOT scheduled |
| S5d-10 | Schema versioning: a real v2 event, an older device keeps working, an unknown newer version is parked not dropped | pass (E2): real v2 event, older device keeps working, unknown newer version parked in the inbox (`inbox_waiting_upgrade`), not dropped |
| S5d-11 | Migration 0026 and 0025: backup, dry run on a copy, downgrade or restore tested, timing recorded | pass on SQLite and real PostgreSQL 16 (E2): 0026/0027 backup -> copy -> upgrade -> downgrade -> upgrade (small copy 2,008 sales: upgrade 0.10 s, downgrade 0.03 s, restore 0.43 s). 300,000-row rehearsal: NOT RUN. Real cloud copy: NOT RUN (Test 15 / 17) |

## 6. Security, release candidate (Phase 8)

| ID | Test | Step | Owner | Env | Pass criteria | Status |
|---|---|---|---|---|---|---|
| X-1 | Secrets in repo, installer and logs | S8a | Both | E1, E5 | None found | NOT RUN |
| X-2 | Dependency audit | S8a | Sandbox | E1, E3 | `pip-audit` and `npm audit` results listed; each High fixed or justified | NOT RUN |
| X-3 | Path traversal in restore/import | S8a | Sandbox | E1 | Malicious paths rejected | NOT RUN |
| X-4 | Licence replay and signature handling, update signing | S8a | Sandbox | E1 | Replayed or tampered responses rejected | Server side Verified 13 Nov 2026 sandbox (replayed response, replayed request, tampered payload/signature, other-purpose signature, pinned algorithm, key rotation); desktop side Verified 14 Nov 2026 sandbox (S3b-2: replayed refresh and activation answers, tampered payload and signature, unknown kid, answer for another device, fresh nonce each request); update signing is S6a: NOT RUN |
| X-5 | ACLs on ProgramData, service permissions | S8a | You-Win | E5 | Standard user cannot read secrets or the database folder | NOT RUN (code written in S2b: `app/desktop/acl.py`, CLI `acl` / `acl-show`; script step 12 with -WithAcl; final check is S8a) |
| X-6 | Port scan: only the app port reachable | S8a | You-Win | E6 | PostgreSQL and any other port closed from another PC | NOT RUN |
| X-7 | CSRF, session fixation, idempotency abuse over the chosen LAN transport | S8a | Both | E6 | Findings table, High items fixed with a test | NOT RUN |
| X-8 | Nuitka output contains no sources, maps or `.env`, and (OWNER RULE D6) no Super Admin / Sales Exec code: the release check FAILS if a `superadmin` or `sales-exec` module, route string or frontend page is found in the desktop build (also storefront, website manager, marketing/site gateway) | S2d, S2e, S8a | Both | E4 | File listing clean; the check demonstrably fails on a build that contains one of them | Check + 93-test file Verified on fake folders and on the staged source (sandbox); real compiled folder: NOT RUN (Linux build cut off; Windows Test 7) (Test 7); frontend part (rules F0..F6) Verified 13 Nov 2026 on the real `dist-desktop` and on fake bad bundles (sandbox); on a Windows build folder NOT RUN |
| X-8b | Desktop route check at source level: no `/api/superadmin` or `/api/sales-exec` route in `single`, `lan_server`, `sync`; cloud-only modules not imported in a desktop process | S2a | Sandbox | E1 | `test_desktop_mode_has_no_superadmin_or_sales_exec_route`, `test_desktop_process_never_imports_the_cloud_only_modules` pass | Verified 10 Nov 2026 sandbox E1 |
| RC-1 | Execute the whole matrix and produce the go/no-go list | S8b | Both | all | Every row has environment, who ran it, result, evidence; anything not executed is NOT RUN, not passed | NOT RUN |

### S3a additions (13 Nov 2026)

| ID | Test | Step | Owner | Env | Pass criteria | Status |
|---|---|---|---|---|---|---|
| S3a-1 | Migrations equal the models; downgrade/upgrade round trip; audit_log refuses UPDATE/DELETE/TRUNCATE | S3a | Sandbox | E2 | `alembic check`-equivalent finds no difference; trigger raises `append-only` | Verified 13 Nov 2026 (PostgreSQL 16.15, sandbox). Windows PostgreSQL NOT RUN |
| S3a-2 | Concurrency: 8 simultaneous activations of a 2-device licence give exactly 2 successes; same nonce 6 times gives 1; same device 6 times gives 1 row | S3a | Sandbox | E2 | counts as stated | Verified 13 Nov 2026 (threads, PostgreSQL). Breakage "no row lock" is caught |
| S3a-3 | KMS and Secrets Manager signers | S3a | Sandbox (fake clients) / You (real AWS) | E1 / E7 | RAW + ED25519_SHA_512, key spec and usage checked, 4096-byte limit, errors without key material | Fake-client tests Verified; REAL AWS NOT RUN (no AWS access, Q3 region open) |
| S3a-4 | Rate limits and lock-out | S3a | Sandbox | E1/E2 | 429 with Retry-After; window resets; spoofed X-Forwarded-For ignored unless the proxy is trusted; 5 failed logins lock 15 min | Verified 13 Nov 2026 (frozen clock) |
| S3a-5 | Live server run with the shipped public key file | S3a | Sandbox | E2 | token from a real uvicorn process verifies with `keys/license_public_keys.json`; logs contain no key, password or seed | Verified 13 Nov 2026 once, by hand. Windows NOT RUN (Test 8) |
| S3a-6 | AWS deployment | S3a | You | E7 | nothing deployed in S3a | NOT RUN by design; notes in `license-server/docs/AWS_DEPLOYMENT.md`, questions H1..H12 |

### S3b additions (14 Nov 2026)

| ID | Test | Step | Owner | Env | Pass criteria | Status |
|---|---|---|---|---|---|---|
| S3b-1 | First install creates the shop from the token; wrong tenant refused; re-activation needs the owner | S3b | Sandbox | E1 | `clients.client_code == tenant_id`, 4 roles, owner, branch MAIN; other shop's licence refused with `wrong_tenant`; anonymous re-activation 403 | Verified 14 Nov 2026 sandbox (tests/test_licence_api.py). Windows NOT RUN (Test 9) |
| S3b-2 | Nonce and answer checks | S3b | Sandbox | E1 | every request has a new nonce; replayed / tampered / other-device / unknown-kid answers are refused and change nothing | Verified 14 Nov 2026 sandbox (tests/test_licence_client.py) |
| S3b-3 | Network errors and 5xx are not verdicts | S3b | Sandbox | E1 | no network, 500, 503, 429, HTML 200, unknown code, invalid_request, nonce_replayed twice: token kept, still writable | Verified 14 Nov 2026 sandbox. Real Windows network / TLS NOT RUN |
| S3b-4 | Fingerprint | S3b | Sandbox / You-Win | E1 / E4 | 64 hex, stable, every part changes it, raw parts never in the hash or the request, no machine id = refusal | Sandbox Verified (Linux branch only); Windows registry reads NOT RUN (Test 9 step 2) |
| S3b-5 | No secret in logs, status, errors | S3b | Both | E1 / E5 | licence key, device secret, token, fingerprint, password absent from logs and answers | Sandbox Verified (caplog at DEBUG, API and CLI); Windows service log search NOT RUN (Test 9 step 5) |
| S3b-6 | Cloud unchanged | S3b | Sandbox | E1 | no `app.licensing` import in a cloud process, no `/api/license` route, gate never called in cloud, cloud read-only message identical, golden cloud route file unchanged | Verified 14 Nov 2026 sandbox |
| S3b-7 | Licence file folder ACL | S3b, S8a | You-Win | E5 | standard user cannot read `ProgramData\Medverse\license\licence.json` | NOT RUN (Test 9 step 5) |
| S3c-1 | Installer builds, signed or loudly unsigned | S3c | You-Win | E5 | `Medverse_Setup.exe` + SHA-256, release check of both folders first, signing only from environment variables | Text checked in sandbox (static tests); NOT RUN (Test 10 step 1) |
| S3c-2 | Fresh install starts billing | S3c | You-Win | E5 | files in Program Files, service `NT SERVICE\Medverse` auto-start, `/healthz`, first screen = activation, activation then login | NOT RUN (Test 10 step 3) |
| S3c-3 | Install over existing = upgrade | S3c | You-Win | E5 | wizard skipped, mode / licence / `secret.key` / database files kept, service back, same shop, no second activation | `configure --upgrade` Sandbox Verified; installer NOT RUN (Test 10 step 3) |
| S3c-4 | Uninstall keeps data; box deletes it | S3c | Both | E5 | data kept by default (also silent), `/REMOVEDATA=1` or ticked box + second question deletes it | Logic checked in text (static tests, mutations caught); NOT RUN (Test 10 steps 3, 5) |
| S3c-5 | LAN Client installs no backend | S3c | Both | E5 | no `service\`, `pgsql\`, `winsw\`, no service, no data folders, no env file | Sandbox Verified (`configure` writes only `install.json`; static check that those files need `HasBackend`); installer NOT RUN (Test 10 step 4) |
| S3c-6 | Silent switches + log, no secret in log | S3c | You-Win | E5 | `/VERYSILENT /LOG`, pairing code only through a file, key / password absent from setup log | Pairing path Sandbox Verified; NOT RUN (Test 10 step 3) |
| S3c-7 | Install helper rules | S3c | Sandbox | E1 | bad server addresses refused, damaged marker refused, mode switch refused, env file never overwritten, ACL on the four data folders, service XML valid and escaped | Verified 14 Nov 2026 sandbox (31 tests, 6 of 6 breakages caught) |
| S3c-8 | Activation / licence pages (desktop only) | S3c | Both | E1 / E5 | first run -> `/activate`, banner and Licence page follow the state, cloud bundle has no `api/license` and no new chunk | Logic 11 node tests, tsc, both builds, release check Verified; NOT opened in a browser (Test 10 steps 3, 6) |
| S3c-9 | Wizard click-through, four install types | S3c | You-Win | E5 | each path installs what it should; Inno script compiles | NOT RUN (Test 10 steps 1, 4) |
| S3d-1 | Gateway authenticates by the licence token: valid, expired, not started, stale (72 h), future, wrong kid, right kid wrong private key, tampered payload / expiry, alg none / HS256, wrong typ, wrong domain, garbage, wrong / missing / malformed tenant header, denylist (tenant, licence, device, damaged file keeps last list), failed-auth throttle, validation after auth | S3d | Sandbox | E1 | `cloud-gateway/tests/test_auth.py` | Verified 15 Nov 2026 sandbox (36 tests) |
| S3d-2 | Rate limit per minute, daily and monthly quota, reset at UTC midnight / month, tenants and services isolated, per-store override, refund on provider failure, skipped mail not counted, 12 concurrent requests cannot overshoot, `/v1/usage` | S3d | Sandbox | E1 | `cloud-gateway/tests/test_limits.py` | Verified 15 Nov 2026 sandbox on SQLite (12 tests); concurrency on PostgreSQL NOT RUN (S3d-11) |
| S3d-3 | Provider errors (Gemini, Resend, Meta) become clean codes; vendor text and keys never reach the shop; validation (photo, address, header injection, attachments, template parameters, body caps) | S3d | Sandbox | E1 | `cloud-gateway/tests/test_services.py`, fake provider HTTP | Verified 15 Nov 2026 sandbox (63 tests with S3d-2); real providers NOT RUN (S3d-9) |
| S3d-4 | Stored data is exactly `usage_counters`; no token / address / text / image / IP in the table; no secret in any log line with the redaction filter switched OFF; no private or vendor key in the project; no import from backend / license-server; `verify.py` identical to the licence server copy; Alembic 0001 matches the model | S3d | Sandbox | E1 | `cloud-gateway/tests/test_privacy.py` | Verified 15 Nov 2026 sandbox (14 tests; the log test was shown to fail when a token is deliberately logged) |
| S3d-5 | Desktop through the gateway (REAL licence server + licence client + gateway in-process, fake providers): scan, e-mail, WhatsApp template and invoice / reminder; expired, revoked (refresh and denylist), wrong tenant, unknown kid, tampered, stale token (one refresh, then retry), quota, rate limit, internet down (clear messages, billing unaffected), queued e-mail retry and backoff, no secret in logs | S3d | Sandbox | E1 | `backend/tests/test_gateway_desktop.py` | Verified 15 Nov 2026 sandbox (48 tests) |
| S3d-6 | ACCEPTANCE: no vendor key setting read in desktop modes: env ignored in all four desktop modes, grep of env names, AST proof that every read is behind a desktop guard or fails closed on a blank value, direct Gemini / `send_text` calls refused, token entry refused (409), bot closed | S3d | Sandbox | E1 | same file, first block | Verified 15 Nov 2026 sandbox |
| S3d-7 | Cloud behaviour unchanged: golden cloud route file, cloud import check, cloud scan / e-mail / WhatsApp / reminder tests, cloud still reads vendor env and never touches the gateway | S3d | Sandbox | E1 | `test_deploy_modes.py`, `test_email_reminders.py`, `test_client_purchase_scan.py`, `test_whatsapp_*`, licence tests | Verified 15 Nov 2026 sandbox (392 passed together with S3d-5) |
| S3d-8 | Gateway deployed on AWS behind HTTPS, `migrate`, `check`, secrets from Secrets Manager, WAF / ALB rate rule | S3d | You-AWS | E7 | `/healthz` ok, one bill scan, one e-mail, one WhatsApp template from a real desktop | NOT RUN (hosting H1/H2 open) |
| S3d-9 | Real providers: Gemini bill scan, Resend e-mail from the verified domain, Meta template messages approved and delivered | S3d | You-AWS | E7 | one real answer from each; templates `medverse_invoice`, `medverse_payment_reminder` approved | NOT RUN |
| S3d-10 | Windows desktop talks to the real HTTPS gateway (TLS, proxy, firewall, licence refresh on a stale token) | S3d | You-Win | E5 | scan / e-mail / WhatsApp work; unplug network gives the clear messages | NOT RUN |
| S3d-11 | Gateway quota and rate limit on PostgreSQL under real concurrency | S3d | You-AWS | E7 | same result as the SQLite test | NOT RUN |

## 7. Who runs what (summary of PLAN.md section 10)

- **Sandbox can run:** backend pytest, SQLite and PostgreSQL integration and concurrency scripts, the sync simulator, frontend typecheck/build/tests, mocked updater and licence tests.
- **You must run on Windows:** embedded PostgreSQL lifecycle, service install, Nuitka build and smoke test, installer on a clean VM, firewall and discovery, two-PC LAN tests (Ethernet, Wi-Fi, mixed, DHCP change, server shutdown), real update and rollback, antivirus/SmartScreen behaviour, power-cut drills.
- Every result goes into `PROGRESS.md` as Verified (command plus output summary) or NOT RUN.

Row counts: baseline 6, Single PC 29 (S2c-4..6 added), licence/installer/updates 19, LAN 22, Cloud Sync 20, security/RC 10 = 106 rows (+ 6 S3a rows in a separate table above, 112). Statuses updated in S2a (10 Nov 2026), S2b and S2c (12 Nov 2026) for the rows they touched.

### S5d additional results (24 Nov 2026)
| ID | Test | Result |
|---|---|---|
| S5d-12 | Whole runs: backend on SQLite + real PostgreSQL 16 as a non-root user: 642 passed, 1 skipped (16m39s). sync-server (incl. real PG): 165 passed | pass (E2) |
| S5d-13 | Deliberate breakages: 18 mutations (`scripts/s5d_breakages.py`). First run 13 of 18 caught; the 5 survivors (number-changed-after-issue, stale-update-applied, duplicate-movement, stock-not-rebuilt-after-merge, rebind-open-to-support) had weak tests or bad anchors, were fixed and each re-run caught. Clean full re-run: 18 of 18 caught | pass (E2) |
| S5d-14 | Server: per-device and per-tenant token buckets (limits returned to the agent), owner-only recovery endpoint, no DELETE for events | pass (E2); per process only (R20) |
| S5d-15 | Windows, real AWS, real cloud PostgreSQL, real hardware, scheduler for sweep / ledger check, 300,000-row migration rehearsal | **NOT RUN** |

## S5e results (25 Nov 2026, sandbox: Linux, SQLite; no PostgreSQL available, so every PostgreSQL variant is skipped = NOT RUN)

| id | what | result |
|---|---|---|
| S5e-1 | Server: per-device status (health levels, lag, revoked, device view hides licence ids, own store only), optional pairing code (off by default, new device needs it, registered device does not, hash only and never logged, lockout after 10 wrong codes, owner only, per store), integrity (live masters, documents, de-duplicated ledger, paging, isolation, read-only, rate limit), migration 0003. `sync-server/tests/test_s5e_server.py` | 14 passed, 12 skipped (PostgreSQL) |
| S5e-2 | Desktop: conflicts list and Seen (no data changed), stuck events and Retry (merge-held and upgrade-waiting left alone), device list, integrity (match after a normal sync; names a row that never reached the cloud and changes nothing; missing local movement; wrong counter alone; inconclusive when not in step; refused when blocked or offline), server pairing code end to end, scheduler (due / not due / off / blocked / joining / env), agent lock, routes, status block, entity lists equal on both sides (R23). `backend/tests/test_sync_s5e_ops.py` | 18 passed, 16 skipped (PostgreSQL) |
| S5e-3 | Crash matrix in the process (a BaseException at: push before send / after reply / before mark / between batches / answer lost; pull after fetch / after store / after apply / before commit; apply event 3 of a page; second page; scheduler after sweep; both devices in turn). After each: both desks identical, ledger intact, nothing unpushed or unapplied, ledger check 0, integrity `match`, every event once on the server. `test_sync_s5e_crash.py` | 14 passed, 13 skipped (PostgreSQL) |
| S5e-4 | Crash matrix with REAL process kills (SIGKILL, exit -9 checked) on SQLite files, three processes per case: push after reply, push before mark, the server inside its commit of a push, pull after store, after apply, before commit, scheduler after sweep; then a fresh process finishes and verifies as in S5e-3. `test_sync_s5e_kill.py` | 8 passed (7 cases + the matrix print) |
| S5e-5 | Whole runs. backend: all 100 test files one by one: 3082 passed, 10 failed, 210 skipped; the 10 = 1 route list of mine (fixed, 41 passed) + 9 that fail the same on the S5d tree I was given (`test_desktop_backup_migrate` 1, `test_desktop_build` 2, `test_migrations` 1, `test_models` 1, `test_sync_s5d_migration` 4). sync-server: 127 passed, 64 skipped. license-server: 139 passed, 8 skipped. cloud-gateway: 126 passed. | as stated; 9 old failures not fixed |
| S5e-6 | Frontend: `tsc --noEmit` clean; `vite build` (cloud) and `vite build --mode desktop` pass; the cloud bundle contains no `api/sync`; `npm test` 57 passed (7 of them for `sync.ts`) | pass (E1) |
| S5e-7 | Deliberate breakages (`scripts/s5e_breakages.py`, 24): first run 20 caught; the 4 survivors were two equivalent / weak breakages of mine and two weak spots (a wrong counter alone was not tested; the pairing tests were not all selected); after fixing, 24 of 24 caught | pass (E1) |
| S5e-8 | Windows, the Sync page in a browser, real AWS, real PostgreSQL (any S5e variant), a 24 h scheduler run, power-loss crashes, integrity timing on a large store, migration 0003 on a real database | **NOT RUN** (Test 19) |

## S5f results (28 Nov 2026, sandbox)
Evidence files: `evidence/s5f_scenarios.json` (every scenario, per backend), `evidence/s5f_breakage_results.json`, `evidence/s5f_probe_both_clocks_wrong.txt`. Numbers (N passed) live only here and in PROGRESS.md.

**Tests (sandbox; real PostgreSQL 16 for the first time):** sync-server SQLite 127 passed / 64 skipped / 0 failed (baseline 127 / 64); sync-server PostgreSQL 191 passed / 0 skipped / 0 failed (0 skipped; before: 64 skipped). Backend SQLite, whole suite file by file (105 files): 3133 passed / 9 failed / 268 skipped (S5e baseline 3082 / 10 / 210; +49 passed and +57 skipped come from the S5f files, a +/-1 to 2 difference is not reconciled; the 9 failures are exactly the 9 old known ones; 4 files needed `argon2` in my venv and were run separately). Backend with `SYNC_TEST_PG_BIN` (25 files, all S5d, S5e, S5f sync tests plus the 5 old failing files): 585 passed / 9 failed / 8 skipped; the 9 failures are the same 9 old ones (they run on SQLite whatever the environment); the 8 skips are the S5D_VOLUME and S5D_MIG_ROWS opt-in rehearsals, 4 `pwsh` tests and, in `test_sync_migration_real.py`, a different variable (`MEDVERSE_TEST_PG_BIN`: 2 passed, 1 warning in 6.06s). Skipped before / after for the backend S5d + S5e sync files: 155 / 2 (table in TEST_MATRIX). Frontend `npm test` 57 passed with the portable runner (sandbox Node 22; Windows not verified). `check_doc_links.py`: 0 broken (run after the S5f documents were written).

| scenario | SQLite | PostgreSQL 16 |
|---|---|---|
| S5f-1 both bill offline, reconnect, converge | pass (2 dev, 20 events) | pass (2 dev, 20 events) |
| S5f-1b three devices bill offline at once | pass (3 dev, 21 events) | pass (3 dev, 21 events) |
| S5f-2 duplicate delivery (batch twice, page twice, cursor rewound) | pass (2 dev, 14 events) | pass (2 dev, 14 events) |
| S5f-3 interrupted sync: A dies at push:after_reply, B and C also billed | pass (3 dev, 18 events) | pass (3 dev, 18 events) |
| S5f-3 interrupted sync: A dies at push:before_mark, B and C also billed | pass (3 dev, 18 events) | pass (3 dev, 18 events) |
| S5f-3 interrupted sync: A dies at push:before_send, B and C also billed | pass (3 dev, 18 events) | pass (3 dev, 18 events) |
| S5f-3 interrupted sync: C dies at pull:after_apply pulling A's and B's bills | pass (3 dev, 15 events) | pass (3 dev, 15 events) |
| S5f-3 interrupted sync: C dies at pull:after_fetch pulling A's and B's bills | pass (3 dev, 15 events) | pass (3 dev, 15 events) |
| S5f-3 interrupted sync: C dies at pull:after_store pulling A's and B's bills | pass (3 dev, 15 events) | pass (3 dev, 15 events) |
| S5f-3 interrupted sync: C dies at pull:before_commit pulling A's and B's bills | pass (3 dev, 15 events) | pass (3 dev, 15 events) |
| S5f-3 interrupted sync: lost answers and a flapping link | pass (2 dev, 18 events) | pass (2 dev, 18 events) |
| S5f-4 both sell the last unit (stock -1, both bills stand, conflict recorded) | pass (2 dev, 13 events) | pass (2 dev, 13 events) |
| S5f-4b negative stock repaired by a purchase | pass (2 dev, 15 events) | pass (2 dev, 15 events) |
| S5f-4c three devices sell the last unit (stock -2) | pass (3 dev, 15 events) | pass (3 dev, 15 events) |
| S5f-5a same customer, different fields | pass (2 dev, 11 events) | pass (2 dev, 11 events) |
| S5f-5b same customer, same field | pass (2 dev, 11 events) | pass (2 dev, 11 events) |
| S5f-5c same customer created on both devices | pass (2 dev, 10 events) | pass (2 dev, 10 events) |
| S5f-6a same medicine, same barcode (identity merge) | pass (2 dev, 16 events) | pass (2 dev, 16 events) |
| S5f-6b same name no barcode merges; different barcode stays two | pass (2 dev, 16 events) | pass (2 dev, 16 events) |
| S5f-7a refund on B of a sale made on A (online) | pass (2 dev, 11 events) | pass (2 dev, 11 events) |
| S5f-7b refund on B of A's sale, offline, with other bills | pass (2 dev, 13 events) | pass (2 dev, 13 events) |
| S5f-7c both devices refund the same sale offline | pass (2 dev, 13 events) | pass (2 dev, 13 events) |
| S5f-8 tenant isolation: store 1 (A, B) | pass (2 dev, 10 events) | pass (2 dev, 10 events) |
| S5f-8 tenant isolation: store 2 (X, Y) | pass (2 dev, 11 events) | pass (2 dev, 11 events) |
| S5f-9 large backlog (20000 events from one device) | pass (3 dev, 20009 events) | pass (3 dev, 20009 events) |
| S5f-10a clocks +6 h and -5 h: numbering, ordering, convergence | pass (3 dev, 18 events) | pass (3 dev, 18 events) |
| S5f-10b same field, clock 6 h ahead (converges; both values on record) | pass (2 dev, 11 events) | pass (2 dev, 11 events) |
| S5f-10c clock 3 days ahead: flagged, never wins alone | pass (2 dev, 11 events) | pass (2 dev, 11 events) |
| S5f-10d clock jumps forward 2 days, back 3, numbers never repeat | pass (2 dev, 12 events) | pass (2 dev, 12 events) |
| S5f-10e maintenance interval with a clock that was wrong | pass (2 dev, 8 events) | pass (2 dev, 8 events) |

Scenario 9: SQLite: 20000 events from one device: generate 167.3 s, push 26.0 s, pull (two devices) 214.7 s, integrity summary 1.0 s; PostgreSQL 16: 20000 events from one device: generate 257.8 s, push 38.6 s, pull (two devices) 349.7 s, integrity summary 1.0 s.

| backend file | SQLite: passed / skipped | PostgreSQL 16: passed / skipped |
|---|---|---|
| test_sync_agent | 26 / 26 | 52 / 0 |
| test_sync_s5d_api | 2 / 0 | 2 / 0 |
| test_sync_s5d_conflicts | 23 / 23 | 46 / 0 |
| test_sync_s5d_consistency | 22 / 22 | 44 / 0 |
| test_sync_s5d_migration | 0 / 3 | 2 / 1 |
| test_sync_s5d_numbering | 10 / 10 | 20 / 0 |
| test_sync_s5d_onboarding | 32 / 32 | 64 / 0 |
| test_sync_s5d_recovery | 9 / 9 | 18 / 0 |
| test_sync_s5d_volume | 0 / 1 | 0 / 1 |
| test_sync_s5e_crash | 14 / 13 | 27 / 0 |
| test_sync_s5e_kill | 8 / 0 | 8 / 0 |
| test_sync_s5e_ops | 18 / 16 | 34 / 0 |
| test_sync_wiring | 7 / 0 | 7 / 0 |
| **backend S5d + S5e sync files, skipped** | **155** | **2** |

**Owner-reported (Windows, run by the owner, NOT verified by me):** backend 5 files (`test_sync_s5e_ops`, `_crash`, `_kill`, `test_deploy_modes`, `test_sync_s5d_api`): 76 passed, 29 skipped, 7 failed, all 7 in `test_sync_s5e_kill.py` (no `signal.SIGKILL` on Windows). The rest passed on Windows. Link checker 0 broken; `tsc` and both vite builds passed; `npm test` failed with `Could not find tests\**\*.test.mjs` (the shell glob). After S5f: `die()` uses `os._exit(137)` when there is no SIGKILL and the kill test accepts -9 or 137; `frontend/scripts/run_node_tests.mjs` finds the tests itself. Both are **unverified on Windows**: the owner must run them again.

## S6a results (28 Nov 2026, sandbox: Linux, Python 3.12, SQLite; no PostgreSQL, no Windows, no AWS)

| Item | Result | Command (from repo root) |
|---|---|---|
| Release tests: manifest sign / verify (good, tampered payload x5, tampered hash, wrong key, unknown kid, alg none, licence-domain signature, signature without domain, downgrade, same version, below min supported, prerelease order, wrong channel, fake, malformed, registry purpose, update key differs from every licence key, verifier stand-alone) | pass | `cd release && python -m pytest -q` |
| Release tests: upload / promote refusals (FAKE three ways, unsigned, manifest says signed but PE has no certificate table, tampered installer / manifest, wrong key, channel file elsewhere, raw Nuitka `*.dist`, `.env`, `.env.production`, venv, node_modules, `.git`, `__pycache__`, `*.pem` / `*.key` / `*.pfx`, source file, unexpected file, two releases in one folder, key allowlist 5 accepted / 11 refused, overwrite of a released version, hand-made plan with a forbidden key, dry run is the default and never imports boto3, `--execute` without bucket / without boto3, promote re-sign + copy + invalidation, promote downgrade, promote of fake / unsigned) | pass | same |
| Release tests: key custody (env key, key file inside repo / through a symlink refused, key never in an error, `gen-keypair` refuses repo path and overwrite and writes mode 600, no private key material in the repo, build output never holds the seed) | pass | same |
| Release tests: build (FAKE dry run: Windows steps NOT RUN, marker, `fake: true`, `authenticode: not_run`, Alembic head `0027` from the real migrations, Linux without `--fake-windows` refuses, rebuild in place refused, Windows branch: command construction only, `_run` replaced, nothing executed) | pass (93 passed in total) | same |
| Deliberate breakages `scripts/s6a_breakages.py` (40) | 36 caught; 4 equivalent mutants (labelled in the script); 2 test gaps found and closed first (domain prefix, two releases in one folder) | `python scripts/s6a_breakages.py <copy of the repo>`; evidence `evidence/s6a_breakage_results.json` |
| sync-server SQLite, 11 files | 127 passed / 64 skipped / 0 failed (S5f baseline 127 / 64) | `cd sync-server; python -m pytest tests/<file>` per file |
| sync-server PostgreSQL | **NOT RUN** (no PostgreSQL in the sandbox; code untouched; S5f: 191 passed) | - |
| backend SQLite, 105 files one by one | 3133 passed / 9 failed / 268 skipped (S5f baseline 3133 / 9 / 268). The 9 are the old ones: test_desktop_backup_migrate 1, test_desktop_build 2, test_migrations 1, test_models 1, test_sync_s5d_migration 4 | `cd backend; python -m pytest tests/<file> -q` per file |
| license-server, cloud-gateway suites | **NOT RUN** (not touched; their requirements were installed so `argon2` exists for the backend files) | - |
| frontend `tsc`, `npm test` | **NOT RUN** (frontend not touched) | - |
| check_doc_links | 0 broken | `python scripts/check_doc_links.py` |
| Windows: npm build, Nuitka, Inno, signtool, silent upgrade, `release` tests on Windows | **NOT RUN** (Test 21) | - |
| AWS: real upload, promote, CloudFront, IAM | **NOT RUN** (Test 21, step 7) | - |

## S6b results (28 Nov 2026, sandbox: Linux, Python 3.12, SQLite; no Windows, no PostgreSQL, no AWS)

| Item | Result | Command (from repo root) |
|---|---|---|
| Updater flow scenarios against a real local HTTP server: success (data, config, licence byte for byte unchanged), bad signature, tampered manifest, fake / wrong channel, 404, downgrade, below min supported, database newer than release, missing install marker, bad hash (file deleted), interrupted download resumed with `Range`, server ignores `Range`, server sends too much, Authenticode refused, disk full, not safe (postponed, nothing changed), waits for idle, silent safe endpoint, person says not yet, backup failure, failed migration rolls back, installer exit code, health never arrives, wrong version running, migration not done, roll back order, rolled-back version unhealthy, failed roll back names the backup, only `updates\` / program folder / app backup change, second updater refused | pass | `cd updater && python -m pytest -q` (63 passed with the unit tests below) |
| Updater units: https-only URLs, size limits, Authenticode rules and pin, PowerShell command (path in environment, not in the command line), silent installer command, backup / restore command construction and parsing, `sc.exe` state, lock, result file, CLI exit codes, `verify.py` byte-identical to the release tool's file | pass (command construction only; nothing executed) | same |
| Backend: `/api/update/safe` (loopback only, busy reasons, real slow POST counted, sync cycle lock), `/api/update/last-result` (owner, fields filtered), absent in cloud; `medverse_service.exe db` forwards to the CLI | 15 passed | `cd backend && python -m pytest tests/test_update_gate.py tests/test_service_db_passthrough.py -q` |
| `test_deploy_modes.py` with the two new routes pinned | pass (counts 161 / 166 / 103 unchanged) | `cd backend && python -m pytest tests/test_deploy_modes.py -q` |
| Frontend `tsc --noEmit`, `npm test` (62), `vite build --mode desktop`, cloud `vite build` without update page / `/api/update` | pass (`npm ci` worked this time) | `cd frontend && npx tsc --noEmit && npm test && npx vite build --mode desktop` |
| Deliberate breakages `scripts/s6b_breakages.py` (51) | 49 caught; 2 equivalent mutants labelled; 4 test gaps found and closed | `python scripts/s6b_breakages.py <copy of the repo>`; evidence `evidence/s6b_breakage_results.json` |
| Backend SQLite, 107 files one by one | 3148 passed / 9 failed / 268 skipped (S6a 3133 / 9 / 268 + 15 new); the 9 are the old ones, untouched | `cd backend; python -m pytest tests/<file> -q` per file |
| `release/tests` | 93 passed (owner Windows run before the fix: 90 passed, 2 failed, see OPEN_ISSUES) | `cd release && python -m pytest -q` |
| sync-server (SQLite, PostgreSQL), license-server, cloud-gateway | **NOT RUN** (not touched in S6b) | - |
| `check_doc_links` | 0 broken | `python scripts/check_doc_links.py` |
| Windows: service, PostgreSQL, `sc.exe`, `db restore` on roll back, Inno silent upgrade, Authenticode via PowerShell, packaging | **NOT RUN** (Test 22) | - |

## S6c results (29 Nov 2026, sandbox: Linux, Python 3.12, SQLite; no Windows, no Nuitka-Windows, no Inno Setup, no signtool, no PostgreSQL, no AWS)

| Item | Result | Command |
|---|---|---|
| `updater/tests` (S6b 63 + 46 new: self-copy and relaunch, loop guard, copy / spawn failure leaves nothing changed, `check` in place, `update` asks, public keys next to the running program, health settings and bounds, `write-config` never overwrites and refuses bad input, `available.json` written / cleared / kept, fake installer vs a live copy using a `/proc` scan, with a control that proves the scan can fail) | 109 passed | `cd updater && python -m pytest -q` |
| `release/tests` (S6a 93 + 6; two existing tests edited for the now required update address and thumbprints, see PROGRESS) | 99 passed | `cd release && python -m pytest -q` |
| Backend new files `test_update_available.py` 24, `test_desktop_build_updater.py` 33, `test_installer_updater_static.py` 14 | 71 passed | `cd backend && python -m pytest tests/test_update_available.py tests/test_desktop_build_updater.py tests/test_installer_updater_static.py -q` |
| Backend SQLite, 110 files one by one | 3220 passed / 9 failed / 267 skipped (71 new tests). The 9: `test_desktop_backup_migrate` 1, `test_desktop_build` 1, `test_migrations` 1, `test_models` 1, `test_sync_s5d_migration` 4 (old) + `test_desktop_frontend_check` 1 (MarketingPage.tsx has no desktop guard: **already failing in the uploaded zip**, not S6c). The second old `test_desktop_build` failure did not fail in this sandbox | `cd backend; python -m pytest tests/<file> -q` per file |
| Frontend `tsc --noEmit`, `npm test` (Node 22), desktop and cloud `vite build`; the cloud bundle has no update page, banner or `/api/update`; desktop bundle passes the frontend release check | 73 passed / 0 failed | `cd frontend && npx tsc --noEmit && npm test && npm run build:desktop` |
| Deliberate breakages `scripts/s6c_breakages.py` (72) | 71 caught; 1 equivalent mutant labelled (atomic write of `available.json`); 1 test gap found and closed (a test that passed for the wrong reason) | `python scripts/s6c_breakages.py <copy of the repo>`; evidence `evidence/s6c_breakage_results.json` |
| Local dry run `python -m medverse_release build --fake-windows ...` | folder as documented, `updater.included: true`, no placeholder file | see PROGRESS |
| sync-server, license-server, cloud-gateway | **NOT RUN** (not touched) | - |
| `check_doc_links` | 0 broken | `python scripts/check_doc_links.py` |
| Windows: Nuitka updater build, Inno compile, install, shortcut, `schtasks`, self-replacement, upgrade keeps `updater.json`, service timing | **NOT RUN** (Test 23). Owner results of Test 21 / 22 were not reported | - |

## S7 results (30 Nov 2026, sandbox: Linux, Python 3.12, SQLite; no browser, no PostgreSQL, no real sync server, no AWS)

| Item | Result | Command |
|---|---|---|
| `license-server/tests` (baseline 139 passed + 8 skipped in the uploaded zip; S7 adds fleet, releases, sync proxy, UI mount, TOTP, migration, CLI tests) | **199 passed / 8 skipped (PostgreSQL-only)** | `cd license-server && python -m pytest -q` |
| TOTP against the RFC 6238 test vectors (5 times), drift window, replay, encrypted secret | passed (inside the 199) | `tests/test_s7_mfa.py` |
| Migration 0003 up, down, models = migrated schema, existing admins kept (SQLite) | passed; **PostgreSQL NOT RUN** | `tests/test_s7_migration_cli.py` |
| `admin-dashboard` `tsc --noEmit`, `npm run build`, `npm test` (helpers + source rules: no localStorage, no console output, no token in a URL, only `lib/api.ts` calls `fetch`, no promote / upload request) | clean / built / **22 passed** | `cd admin-dashboard && npm run build && npm test` |
| Built dashboard served by the licence server: page, JS, CSS fetched with the right types, security headers, traversal refused | passed (script + tests); **no browser click-through: NOT RUN** | see Test 24 |
| Deliberate breakages `scripts/s7_breakages.py` (51) | **49 caught**, 2 equivalent mutants labelled (constant-time compare; no-store already set by a global middleware); 1 real test gap found (version table counted deactivated computers) and closed with a test | `python scripts/s7_breakages.py <copy of the repo>`; evidence `evidence/s7_breakage_results.json` |
| `updater/tests`, `release/tests` after the `update_verify` docstring edit | 109 passed, 99 passed | as in S6c |
| Backend, sync-server | NOT RUN again (not touched in S7; S6c numbers above stand) | - |
| `check_doc_links` | 0 broken | `python scripts/check_doc_links.py` |
| Real browser, PostgreSQL run of the licence-server suite, real sync server, production update key | **NOT RUN** (Test 24) | - |
