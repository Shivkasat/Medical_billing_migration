# Desktop launch report: independent re-audit

**Latest storage-security review:** [21 December installed-file audit](INSTALLED_STORAGE_SECURITY_2026-12-21.md).
The existing normal-user file boundary passed, but a legitimate TrustedInstaller
ACL false positive was reproduced in the updater's shared validator. Its fix and
the listed integrity/host-cleanup work remain planned. Earlier build/functional
passes below do not imply that those later security findings are resolved.

## 21 December: backup and recovery follow-up

Source now targets **1.0.12**. This does not change the installed 1.0.11 or the
public 1.0.8 download. The current owner workflow and support commands are in
[Backup and recovery](../local-first/BACKUP_RECOVERY.md); do not use historical
JSON import/export instructions as a recovery procedure.

- Reuses the existing PostgreSQL engine; removes the duplicate production
  prejoin adapter and retires destructive/incomplete JSON backup endpoints.
- Adds full catalog/content verification, encrypted portable bundles, external
  copy verification, owner status/history and supervised maintenance restores.
- Dedicated-shop scope, owner reauthentication, exact restore confirmation,
  durable failure records and invalidated restored sessions are enforced.
- A transient Windows file-lock failure found during regression was fixed with
  bounded atomic-publication retries; permanent failure preserves prior state.
- Corrected affected desktop regression: **258 passed, 3 skipped**. Dedicated
  owner/permission/deployment/retired-contract checks: **88 passed, 1 skipped**.
  These are affected-area runs, not a claim of a fresh full-repository test run.
- Real browser acceptance passed: 16 screens, recovery-key download, encrypted
  bundle, separate-database drill, explicit live restore on a disposable shop,
  forced re-login, selected-point data and offline loopback reads. No JavaScript
  exceptions or API server errors were recorded. Cloud and desktop builds pass.
- Real PostgreSQL snapshot/SQLite prejoin regression: **53 passed**; the
  separately enabled PostgreSQL sync/prejoin cases: **32 passed**. One POSIX
  signal scenario remains Windows-inapplicable.
- Native 1.0.12 service starts, stops and restarts in single, LAN and sync modes.
  Its actual virtual Windows service identity created a scheduled catalog/content
  backup and a verified encrypted external copy in an isolated ACL-controlled
  folder. Existing-log reconfiguration and retained-data uninstall/reinstall
  preserved the key; the temporary service registration was removed.
- Native WebView2 rendering, repeat-click restoration of a minimized window,
  close/reopen and scratch cleanup passed. Service/launcher/updater builds and
  payload release checks passed; compiled smoke verified version 1.0.12, schema
  0034, protected portal exclusions, clean stop and stopped PostgreSQL.

The locally packaged **1.0.12 beta/pilot installer** passed release verification:
`backend/build/pilot-1.0.12-20261221-212153/releases/v1.0.12/Medverse_Setup.exe`.
It is 95,294,816 bytes, signed by the existing **Medverse Local Pilot** certificate.
SHA-256: `7b5c062052446583095492af054110e3496992b85316ab74ee047d886a291435`.
The signed update manifest, exact test artifacts and source fingerprint are in
the accompanying evidence JSON. Build-machine signature validity does not imply
public publisher reputation. No paid signing service is required or enabled here.

The installer was **not installed on the real shop or publicly published**.
No live shop restore/deletion, customer email,
paid cloud service or public release is part of this verification. Physical USB
and clean replacement-PC acceptance remain distinct from isolated test folders.

## Historical 19–20 December launch findings

**Upgrade blocker reproduced after the candidate test:** the shipping 1.0.10
installer rejected an existing legitimate service-writable `logs` tree as unsafe
execution content and attempted to quarantine it; Windows refused the rename
with error 32. The installer had stopped the service and copied files before this
failure. Shop database/config/licence directories were retained. **Do not distribute
or retry the 1.0.10 candidate below.** The 1.0.11 correction separates runtime-log
identity validation from executable-tree validation, keeps executable protections,
and adds service reconfiguration after real log creation to the native upgrade drill.
The earlier successful fresh-service checks did not exercise this reinstall path.

The retained-data uninstall/reinstall case also needs the same service identity
before its registration is recreated. `LookupAccountNameW` returned error 1332
for an unregistered virtual service in the live Windows probe. The fix asks the
OS's `sc.exe showsid` (resolved from the Windows system directory) for that exact
`NT SERVICE` identity. It does not trust arbitrary SIDs found in directory ACLs;
unknown ordinary accounts and untrusted execution writers remain rejected.
Windows security regression: 23 passed; installer regression: 88 passed. The
native drill now also removes/recreates the service while retaining its data and
compares the existing session key.

Setup helper output capture uses the documented
[Inno Setup ExecAndLogOutput API](https://jrsoftware.org/inno-setup/documentation/topic_isxfunc_execandlogoutput.htm)
so a future refusal has its underlying message in the setup log.

**Latest update: 20 December 2026.** The corrected shipping installer successfully upgraded the real existing shop from 1.0.10 to **1.0.11**, exit 0. Health and installation marker both report 1.0.11, PostgreSQL revision 0034. Backup verification and a separate-database restore drill passed before upgrading. Existing session/database keys and all 16 key-table counts are unchanged; the existing production licence remains valid and writable. The public download is still 1.0.8. Final 1.0.11 binaries also passed three-mode lifecycle, virtual-account existing-log and retained-data reinstall, and native WebView2 rendering/minimize/restore/close/reopen checks. The historical 1.0.10 checks below did not catch the existing-log upgrade defect. Commercial sign-off still requires the explicitly listed clean-machine and physical-device checks.

All three final native targets compiled and passed their initial release checks.
The combined build's last folder check failed because parallel mode QA generated
35 Alembic bytecode cache files in the payload (70 folder/type findings). The QA
harness now suppresses bytecode; only those generated build caches were removed.
An isolated rerun using absolute executable paths passed every compiled smoke
check, including the final folder release check, with zero failures.

### Corrected installer 1.0.11

Packaging and signed-release verification passed. Candidate:
`backend/build/pilot-1.0.11-20261220-142510/releases/v1.0.11/Medverse_Setup.exe`
(95,023,608 bytes). SHA256:
`aed4f15909f9079754bde75bbe1af4a5fbef3c73a9717a933e727916d0458309`.
Publisher is the existing **Medverse Local Pilot**, locally verified; it is not
a publicly trusted commercial signing certificate. This is a beta candidate,
not a newly published website download or stable update feed.

`scripts/validate-installed-upgrade.ps1` verifies the pinned installer and its
ProductVersion, takes and verifies a manual backup, restores it into a separate
temporary database, checks the app is idle, then upgrades and compares the
session/database keys, production licence and all 16 expected key-table counts.
It never restores over or deletes the live shop. The first administrator launch
did not complete because its UAC prompt was not visible. A visible interactive
PowerShell helper let the user press Enter and approve Windows UAC. The actual
acceptance then **passed**: backup `medverse_20261220_090805_manual_r0034.dump`,
verified restore drill, setup exit 0, healthy installed 1.0.11, unchanged keys,
valid writable production licence and equal counts across all 16 expected
tables. Evidence: `backend/build/installed-upgrade-1.0.11-20.json` and
`backend/build/installed-upgrade-1.0.11.log`. The setup log records successful
execution-directory checks with `quarantined: []`; no protections were disabled.
Desktop and Start Menu shortcuts both target the installed native launcher with
no extra arguments. The desktop shortcut was launched after acceptance.

**Implementation follow-up:** the confirmed defects were subsequently addressed in the working tree. See [Fixes and validation](#fixes-and-validation) below. The original disposition table is the historical review of baseline `5f81380`, not the current remediation status. No customer installer or cloud deployment was published.

Review date: 19 December 2026 (India). Source baseline: `5f8138091557ac9e4dfa99867cd25f514619f0d6`.

This reviews the supplied **Medverse Desktop App — Line-by-Line Launch Readiness Audit**. Product code has not been changed for this review. Disposable tests used isolated databases, temporary files, a loopback TLS test server and simulated certificate-store failures. No installed shop records, Windows trusted roots, services or published releases were changed.

## Verdict

**There are real remaining defects, but the supplied report is not reliable as a literal implementation checklist.** It contains 17 grouped headings, including stale findings, incorrect PostgreSQL claims, conditional failure paths and product-policy choices. Its “14 Critical / High Day-1 blockers” count and universal failure claims are not independently established.

Do not clear commercial launch yet. Fix the confirmed relevant defects and validate the resulting installer on clean Windows machines. Passing source tests does not update an existing downloaded EXE. This review does not certify that every product file is bug-free.

## Disposition of every heading

“Confirmed source path” means the failure follows from inspected code; it does not mean a real customer encountered it. “Reproduced” identifies an isolated executed check. “Already fixed” refers to this source baseline, not every distributed installer.

| ID | Disposition | Evidence, impact and correction |
|---|---|---|
| D-1 | Real desktop throughput risk; scope overstated | `backend/app/config.py` defaults to 200/hour, enabled outside testing. `core/ratelimit.py:build_limiter` does not distinguish desktop. **Reproduced:** requests 1–200 to one normal endpoint succeed; request 201 returns 429; a different endpoint still returns 200. SlowAPI scopes defaults by endpoint/IP, not one shared app-wide pool. LAN identity already has an explicit 30/minute limit, so its 10-second polling is not evidence of this default-limit defect. A concrete ordinary-route example is Reminders: the UI polls `/api/email/gmail` every 15 seconds (240/hour), and that route has no explicit override. Preserve explicit authentication/recovery limits when changing ordinary desktop limits. Exact time until billing disruption depends on the affected route and activity. |
| D-2 | Incorrect; do not apply proposed fix | **Real PostgreSQL 16 restore-to-live passed**, including the current transactional two-database rename. The PostgreSQL transaction prohibition cited by the report concerns `SET TABLESPACE`; it does not establish a prohibition on `RENAME`. Removing the transactional rename would introduce an unnecessary partial-swap failure window. This test does not independently exercise every updater rollback path. |
| D-3 | Confirmed source path; permanent brick/slot leak overstated | `licensing/localshop.py:provision_first_install` commits before `licensing/router.py:activate` calls `commit_activation`. The file-save failure falls outside the provisioning error handler/compensation; the complete first-install flow is not serialized. A save failure can leave a committed shop with incomplete activation. Permanent loss and a permanently consumed slot were not reproduced. DB and filesystem are not one transaction: simply moving `db.commit()` after a save is not a complete atomicity fix. Use a recoverable activation state and tested compensation/retry semantics. |
| D-4 | Core claims already addressed in source; release drill outstanding | Native `desktop/windows_security.py` and the updater counterpart validate/pin execution paths, owners, DACLs and file handles. Installer secures the home before copies and quarantines unsafe execution subtrees without traversing them. Private-tree ACL handling is native/recursive; absence of `/T` in an older command is not evidence that current code leaves children exposed. Updater verifies downloaded content immediately before execution. Earlier audit records Windows ACL/handle tests. A clean elevated install/upgrade test and rebuilt artifact are still required. |
| D-5 | Reproduced error handling gap; race follows source | `desktop/svc_files.py:InstanceLock.acquire` opens the file before its OSError handler. **Reproduced:** permission denial escapes `is_held_by_someone`. Status probing briefly acquires the same exclusive lock used by startup, creating a race window. Handle inaccessible state explicitly; do not interpret every permission error as “service stopped.” This is a control/status defect, not proof that every normal billing request fails. |
| D-6 | Confirmed manual/configuration gap; normal service has mitigation | Service/CLI bootstrap resolves mode/paths before loading the per-PC env file. Installer configure omits the optional PostgreSQL-bin setting. However, `installer/service_setup.ps1` passes mode/home/PG-bin to service-XML generation, so the installed service receives explicit configuration. Manual CLI operations and env-only overrides need consistent bootstrap handling; this does not prove a universal installed-service startup failure. |
| D-7 | Credible source failure windows; power-cut incident not reproduced | PG `status()` can raise before `start()` reaches stale-PID cleanup. New secret files are created at the final path before content is fully written; interruption can leave an empty file. Actual zero-byte PID behavior and abrupt-power-loss durability need dedicated process tests. Publish new secrets atomically without overwriting an existing identity. Never silently regenerate an existing DB/encryption secret: that can destroy access to existing data. A free port alone is insufficient proof that deleting a PID file is safe. |
| D-8 | Reproduced write-gate error; persistence repair requires care | **Reproduced:** an OSError from `touch()` escapes `licensing/gate.py:write_block_reason`. Store replacement has no bounded Windows sharing-error retry. The state guard can reserve a DB revision before the file write; swallowing the exception alone does not repair that inconsistency. Token-to-client expiry mirroring logs failures while desktop authorization still checks the client expiry field. Add controlled unavailable/read-only responses and recoverable persistence; do not simply allow writes after a failed security checkpoint. |
| D-9 | Hardware-change/rebinding policy risk; blanket claims unproved | Binding is intentionally strict. A changed measured component can require reactivation. The report did not prove that every BIOS update changes those strings or that supported packaged upgrades always change architecture identity. A tolerant component-matching policy changes licensing semantics and must be a deliberate design decision. Validate supported hardware/Windows upgrade cases and provide an explicit recovery/rebind workflow. |
| D-10 | Mixed: shutdown responsiveness issue, several overstated claims | PG startup/readiness can block without consulting the supervisor stop event, including extended recovery waits. Migration's advisory-lock connection stays in a transaction while other work runs; avoiding that idle transaction is sensible hardening. But `_watch` exceptions reach the outer cleanup handler, and normal service-console startup installs signal handlers that set the stop event. The report's unconditional Ctrl+C/orphan claim is not established. Non-superuser restore with `--no-owner --no-privileges` works for managed app-owned objects: **the real restore tests passed**. |
| L-1 | Incorrect/stale | `frontend/src/main.tsx` calls `getLanMonitor().start()` and wires online/visibility nudges. Do not add a second startup subscription to fix a nonexistent omission. Monitor correctness under network changes remains a runtime test. |
| L-2 | Confirmed service integration gap; multi-NIC impact conditional | `serve.main()` starts discovery, but the Windows supervisor builds/runs the server directly and does not start the responder. Manual address entry is a workaround, not equivalent discovery. Discovery uses a single limited-broadcast target; adapter/routing behavior must be tested with VPN/virtual adapters. Integrate responder lifetime and test per-interface discovery for supported LAN configurations. Single-PC operation is not blocked by discovery alone. |
| L-3 | Reproduced | With a real temporary TLS server and simulated Windows certificate-store refusal, `trust_ca` returns `store_failed` but leaves `ca.pem`; the next Python probe succeeds. A simulated `certutil` timeout escapes as `TimeoutExpired`. Neither test modifies Windows roots. Python trust and WebView trust need consistent state and retry UI; preserve any previously valid pin during a failed replacement. Real WebView behavior still needs a Windows client test. |
| L-4 | Conditional LAN lifecycle/diagnostic gaps; hostname example misleading | TLS material is selected at startup, so changed IP SANs/expiry need lifecycle handling. Probe groups certificate verification failures into the same trust error, obscuring name/expiry problems. Stable hostname access can survive an IP change when name resolution updates; not every DHCP change breaks every client. The supplied space-containing Windows-name example is not proof of a normal supported hostname. Validate actual hostname/DNS behavior and offer a tested address fallback; silently changing certificate names does not repair DNS. |
| L-5 | Mixed: wrong examples/manual launch and UI gaps; shortcut claim stale | Setup examples mention 8470 where LAN uses HTTPS 8443. A bare launcher without arguments defaults to the single-PC URL. **Installed desktop/Start Menu/postinstall shortcuts already use `LauncherArgs` with `--url https://127.0.0.1:8443` for LAN server.** LAN shell lacks `open_google_consent`; frontend treats an existing bridge without this method as a browser-open failure if connect is offered. End-to-end LAN Gmail eligibility/connect behavior needs a test, not an unconditional broken-OAuth assertion. LAN session-management UI and shell sizing also need completion/review; backend identity is already used by the monitor. |
| S-1 | Main URL/rollback claims already fixed; interactive UX gap remains | Updater build reads install mode and selects LAN HTTPS/CA behavior. Rollback preserves/restores previous install-marker bytes and handles the matching launcher path. The absence of an explicit `local_url` alone does not prove failure. Two interactive confirmations have different purposes; closed stdin can raise EOFError and needs a controlled result. Earlier updater regression evidence is in the central audit. Fresh installed LAN upgrade/rollback is still required. |
| S-2 | Mixed confirmed UX/lifecycle gaps and intentional/stale behavior | Retaining install mode with retained data prevents accidental incompatible reconfiguration; changing it requires a supported migration/reset workflow, not blind marker deletion. Wizard device-name validation is weaker than backend validation. Recovery actions are conditionally hidden, pairing correction lacks a clear UI, sync thread shutdown sets stop without joining, and desktop navigation offers Sync outside sync mode. Validate recovery states before deciding which actions should be shown. Old `session_applying=False` and oversized pull-page claims are fixed on the matching source/server; platform ops `owner` is deliberately not a tenant shop token. Do not add a tenant restriction to that platform role under the guise of this fix. |

## Executed evidence

All nine checks passed. A passing defect reproduction means the undesirable behavior was observed, **not fixed**.

1. Real PostgreSQL first start: cluster, role and database on loopback.
2. Real PostgreSQL fresh migration to head, no schema drift.
3. Backup manifest and restore into a fresh database preserve expected data.
4. Restore-to-live swaps expected data and retains old data/safety backup.
5. Ordinary route quota is 200/hour per endpoint/IP, with another endpoint unaffected.
6. Windows trust refusal leaves the Python CA pin and allows a later Python probe.
7. Windows trust timeout propagates.
8. Lock-file open permission error propagates through status probing.
9. Licence checkpoint disk error propagates through the write gate.

Local ignored artifacts: `backend/build/desktop-reaudit-pg19.xml`, `backend/build/desktop-reaudit-probes19.xml`, `backend/build/desktop_reaudit_probes.py`. PG checks: 4 passed, 0 skipped, 0 failures (32.819s). Fault/behavior checks: 5 passed (12.92s), with one existing FastAPI/TestClient dependency deprecation warning.

Commands run from repository root:

```powershell
$env:MEDVERSE_TEST_PG_BIN = 'C:\Program Files\PostgreSQL\16\bin'
.\.venv\Scripts\python.exe -m pytest backend/tests/test_desktop_pg_real.py -k 'first_start_creates or fresh_database_migrates or backup_manifest_matches or restore_to_live_swaps' -q -p no:cacheprovider --basetemp=backend/build/desktop-reaudit-pg19 --junitxml=backend/build/desktop-reaudit-pg19.xml
.\.venv\Scripts\python.exe -m pytest -c backend/pytest.ini -p tests.conftest backend/build/desktop_reaudit_probes.py -q -p no:cacheprovider --basetemp=backend/build/desktop-reaudit-probes19 --junitxml=backend/build/desktop-reaudit-probes19.xml
```

For a rerun use new, unused `--basetemp` directories. The disposable probe file is local/ignored; the first four tests already exist in the tracked suite. PostgreSQL requires permission to start only the isolated test cluster. These commands must not be redirected to an installed shop database.

PostgreSQL reference: [ALTER DATABASE, PostgreSQL 16](https://www.postgresql.org/docs/16/sql-alterdatabase.html). The `SET TABLESPACE` restriction must not be generalized to `RENAME`.

## Work order before release

1. **Core desktop:** ordinary-route rate limits; recoverable/serialized activation; licence checkpoint persistence and expiry authority; safe status/stop/bootstrap; atomic new-secret publication and tested interrupted-start recovery.
2. **LAN, if included in launch:** service discovery lifecycle, trust-cancel/timeout consistency, certificate diagnostics/renewal, correct address examples, manual launch behavior and exposed session controls. Test Google consent only where supported; clearly disable it elsewhere.
3. **Sync, if included in launch:** capability-based navigation, matching wizard validation, actionable recovery states and orderly worker shutdown. Do not reopen the already-fixed or intentionally platform-scoped items above.
4. **Artifact acceptance:** rebuild from the verified commit; clean Windows install without developer tools; activation; existing-data upgrade; forced failed-upgrade recovery; offline transitions while running; printing/backup/restore; three-terminal stock/billing concurrency for LAN. Record logs and expected results for each supported mode.

Nothing in this review guarantees that existing public installers already contain baseline fixes. No new EXE was built/published, no cloud deployment was changed, and no Git commit/push was made by this review.

## Fixes and validation

The following source fixes were made after the review, at the user's request. These are not claims that the already-published installer has changed.

| Findings | Implemented behavior |
|---|---|
| D-1 | Desktop ordinary-route default quota removed; explicit authentication, recovery and LAN-identity limits remain enabled. Cloud ordinary-route quota stays intact. Regression checks confirm polling succeeds while explicit login limits still return 429. |
| D-3 | Entire first-activation flow serialized. Verified activation is persisted before creating a shop; provisioning failure rolls back SQL, invalidates incomplete local state and attempts remote deactivation. File-save and partially-flushed provisioning failures return actionable 503 responses and can retry with the same one-device licence. Existing-owner activation file errors also produce a controlled response. No claim that SQL, filesystem and a remote service form one atomic transaction. |
| D-5 | Status uses a read-only shared lock probe; service startup retries brief probe contention. Inaccessible status/lock paths produce a controlled service-control error rather than reporting a stopped service or leaking a traceback. |
| D-6 | Common bootstrap loads the anchored per-PC config before deriving dependent mode/paths, with process settings taking precedence and install-marker mode as fallback. Manual CLI errors are controlled. Installer supplies the bundled PostgreSQL bin path. Bare LAN-server launch selects HTTPS/8443. |
| D-7 | New secrets are completely written and fsynced in a private same-directory temporary file, then atomically published without replacing an existing key. Concurrent starters have one complete winner. Invalid PID files are quarantined only when no listener and no PostgreSQL process can be present; uncertainty refuses cleanup. Existing damaged secrets are deliberately not regenerated. |
| D-8 | Bounded retries for transient licence-file replacement denial. DB guard reserves a revision within a transaction that commits only after file publication; a failed file write rolls back the revision. Checkpoint storage failure returns controlled read-only behavior. Desktop expiry is decided by the verified licence rather than a possibly stale mirrored subscription date; explicit suspension remains enforced. |
| D-10 | PostgreSQL starts without blocking in `pg_ctl -w`; readiness/recovery wait observes the supervisor stop request. Watchdog readiness errors enter its bounded failure/restart policy. Unexpected KeyboardInterrupt invokes cleanup. Migration advisory-lock connection uses autocommit, retaining the session lock without an idle transaction. |
| L-2 | Windows supervisor owns discovery startup/shutdown. Client discovery also sends directed broadcasts for each detected private Windows IPv4 subnet, retaining limited broadcast/manual address fallback. |
| L-3/L-4 | Candidate CA is staged and verified before approval; rejected/timed-out Windows trust does not replace the previous pin. Timeout/filesystem errors are controlled. Certificate expiry/name errors have distinct instructions. Supervisor reissues/reloads managed TLS for address/expiry changes without restarting billing; supplied custom TLS remains operator-managed. |
| L-5 | LAN examples corrected to 8443; client discovery exposes the responding address when hostname resolution is unreliable. LAN shell grows to the normal application size and includes the existing validated external Google-consent browser bridge. Existing server-local Gmail-connect restriction stays enforced; a remote counter must connect Gmail from the server PC. Owner-only LAN details/device-session screen added, with certificate fingerprint and targeted/all-other-device sign-out. |
| S-1 | Closed stdin declines interactive update confirmation, rather than raising EOFError. Existing LAN updater URL and rollback-marker fixes retained. |
| S-2 | Wizard validation aligned with device-name/pairing constraints; failed setup no longer offers to launch. Sync navigation follows runtime capabilities. Recovery actions are accessible outside the `recovery.needed` flag, while backend preconditions still refuse unsafe operations. Owner can correct a pairing code before registration through the UI. Sync network calls observe stop requests, and shutdown joins the worker before enclosing lifespan cleanup with a bounded timeout. |

No compensating change was made for D-2 or L-1: they were incorrect findings. D-4 and the core S-1 rollback/URL points were already fixed. D-9 remains an explicit strict-binding policy; this patch does not silently relax licensing or claim that all BIOS updates change identity. Retained-data reinstall keeps its mode intentionally; deleting a marker is not a supported migration.

### Validation evidence

* Real PostgreSQL module: **21 passed, 1 platform-specific skip**. This covers actual startup, migration, backup, restore, swaps and the existing crash/restart drills on a disposable cluster.
* Final broad desktop/licensing/LAN/sync/installer run: **460 passed, 27 optional-platform/database skips**; its two stale route-contract failures were corrected and the complete route-contract module rerun: **41 passed**.
* Supervisor/launcher/backup follow-up: **132 passed, 3 optional-platform skips**.
* Final LAN/edge/frontend-release checks and previously failing CLI cloud-refusal case: **124 passed**.
* Business/auth regression: **292 passed**; its one stale purchase-response contract was corrected to include/check the existing `edit_token`, then rerun successfully with the final launch-fix tests: **19 passed**.
* Updater suite: **140 passed, 2 optional skips**, plus the new closed-stdin case: **1 passed**.
* Frontend: **77 passed**; TypeScript, cloud production build and desktop production build passed.
* Inno Setup 7 compiled the current installer script with dummy input fixtures. The fixture artifact was renamed `DO_NOT_INSTALL.compile-only.bin`; it is neither a real app build nor a distributable installer.

These counts overlap; do not add them as a unique-test total. Evidence is in ignored `backend/build/desktop-fixes19-*.xml`. `DESKTOP_LAUNCH_FIXES_2026-12-19.evidence.json` records runs and the latest outcome for each exercised test, including resolved earlier failures. No claim of a complete repository-wide test run is made.

The review also corrected test infrastructure: simulated test login now creates the server-side device session that real cloud/LAN login requires; environment/bootstrap and launcher tests are isolated from the installed shop. Old response/route golden expectations were updated only for verified existing idempotency/document-review behavior and the new pairing/capability API.

### Support and release boundaries

* Never delete a real `postmaster.pid` based only on a free port. If another PostgreSQL process exists or process inspection is inconclusive, automatic recovery refuses the operation. Resolve the running process/cluster identity before support intervention.
* Never regenerate an existing damaged `secret.key`, `db.key` or `pg_admin.key` to suppress a startup error. Restore the correct protected config backup or use a supported deliberate reset for an empty installation.
* A failed file write retains the old licence guard revision. If file publication succeeds but the subsequent DB commit fails, state verification fails closed; restore DB availability and activate online again. This exceptional failure does not grant billing access or silently reset trusted time.
* First activation interrupted after file publication but before shop creation can be retried online with the same key/hardware and shop details. A remote compensation outage may require licence-admin device reconciliation; it is logged without exposing credentials.
* Custom TLS files are not automatically replaced. Managed CA rotation (for example expiry/PC rename) requires counters to approve the new fingerprint. Neither Python nor WebView certificate validation is disabled.
* Automatic sync shutdown waits up to 45 seconds for the worker; sync-mode web-server shutdown allows 60 seconds. A remaining stuck worker becomes a logged shutdown error; PostgreSQL fast stop rolls back incomplete transactions. There is no infinite join.
* Clean Windows install/upgrade/failed-upgrade recovery, real WebView certificate prompts and physical multi-laptop/DHCP tests still need execution against the rebuilt candidate. Compiler checks and mocked OS failures do not substitute for those tests.
* No installed shop data was deleted. No new customer EXE was built or published, and no cloud service was deployed by this patch.

## Independent production recheck

Performed after the initial fixes at the user's request to audit every desktop mode, especially intermittent failure to open. This is a flow-based code review plus executed checks, not a guarantee that every line or possible hardware state is defect-free. Previous test counts above are historical and must not be interpreted as one fresh full-repository run.

### Installed application: observed facts

* Installed launcher and service file versions: **1.0.8.0** (13 December builds). Current source release constant: **1.0.9**; unbuilt source reports `0.0.0-dev` in desktop health. These are different artifacts.
* Installed `Medverse` service was running with automatic delayed start, as `NT SERVICE\Medverse`. Its live loopback health returned `status=ok`, `mode=single`, `version=1.0.8`.
* Installed licence status reported `valid`, `key_environment=prod`, server configured. This does not validate a new candidate's cloud activation/device-limit flows.
* Desktop and Start Menu shortcuts point to the installed launcher with empty arguments. Thus bare-launcher address detection matters in actual use.
* Launcher logs contain repeated `Another Medverse launcher is already running` exits and timeouts while the last status says `Medverse is running`. These corroborate the reported symptom. They do not establish the cause of every historical timeout.
* Service logs contain transient PostgreSQL-readiness warnings. No database crash/corruption conclusion is justified from those warning lines alone. The installed service was not restarted or reconfigured for this audit.
* Reading the protected installation marker was denied to the audit process while public service status was readable. That is a reason for the ordinary launcher to use public status, not a reason to expose private config.
* Installed inner launcher/service binaries report `NotSigned`. This alone does **not** establish the signature of the downloaded outer installer. Candidate installer publisher/signature and update trust must be checked separately.

### Additional defects found and corrected

| ID | Finding and corrected behavior |
|---|---|
| R-1 | The earlier bootstrap change reused private-config loading in the normal-user launcher. That was inappropriate: private config is intentionally protected. Bare launch now derives mode/port from validated public service-status fields, with explicit arguments/environment retaining precedence; it never needs to load `medverse.env` or database keys. |
| R-2 | LAN HTTPS health setup depended on reading CA PEM inside protected config. Health now creates a normal verified OS trust context first, optionally adds the local CA if readable, and retains OS verification when that file is inaccessible. TLS verification is never disabled. |
| R-3 | A second launch silently exited even when the first window was behind other windows or still starting. It now restores a known Medverse window belonging to the same OS-reported executable image; otherwise it explains that startup is already in progress. No launcher/service process is killed. Native Windows mutex ownership/release has a dedicated test with a unique test-only name. The subsequent frozen native run passed minimized-window restoration and close/reopen; see 20 December results below. |
| R-4 | Configuration/lock errors and some LAN-client opener failures could escape before a user-facing error. They now produce controlled messages and release only owned locks. Mutex-creation failure no longer silently permits a competing launcher. |
| R-5 | An old service error file could immediately abort a later healthy startup. Timestamped blocked/error status is authoritative only within a recent bounded window; health is still checked first. Malformed non-object status JSON is ignored safely. |
| R-6 | Desktop GET requests and the LAN monitor could await headers/body indefinitely. Desktop reads now have a 30-second deadline covering the complete body; connectivity probes use 8 seconds and CSRF preparation 6 seconds. Tests cover stalled headers and stalled body. Financial mutation/idempotency semantics were not replaced by blind timeout/retry behavior. Cloud request behavior remains unchanged. |
| R-7 | Licence shutdown discarded its thread reference after a five-second join even when a network refresh still ran. It now allows a bounded 20-second drain, retains the reference while still alive, and cancels late background-refresh state writes after stop. A real fixture refresh stopped during its response leaves local licence state unchanged. |

### Fresh validation from this recheck

| Area | Executed result | Limit |
|---|---|---|
| Single / LAN server / sync startup | **3 real-process tests passed**, each starts, gracefully stops and restarts a fresh production-config service with real PostgreSQL. | Python entry point, not frozen EXE/WinSW. New portable Windows-compatible suite added because the existing 14 POSIX-signal tests are skipped on Windows. |
| LAN concurrent billing | **5 integration gates passed** over real HTTPS: 30 sales from three sessions with FEFO, last-unit race, identical idempotency key across sessions, concurrent refund cap, stock/ledger invariants. Scratch service/database cleanup confirmed. | Simulated sessions, not three physical PCs. |
| Database migration | Fresh upgrade to 0034 and drift check passed; populated 0033 backup/copy/upgrade/downgrade/re-upgrade retained expected data hashes. Scratch cleanup confirmed. | Does not independently certify each historical installer version/schema hop. |
| Sync | **88 tests passed**, covering onboarding, recovery and concurrent document edits, with SQLite and isolated real PostgreSQL enabled. | Scratch sync server fixtures, not a new live-cloud candidate activation. Scratch sync tests use reduced durability settings for speed; they do not prove physical power-cut durability. |
| Launcher/licensing/LAN regression | **195 passed, 2 platform skips**. Additional final native-mutex, cancelled-refresh and built-frontend checks: **60 passed**. | These suites overlap; do not sum as unique checks. |
| Actual rendered desktop UI | Headless Chrome logged in through the real form and opened **16 screens**: dashboard, inventory, billing, print, history, ledger, purchases, expenses, reports, reminders, config, licence, updates, employees, branches and audit logs. No uncaught JS exceptions or API 5xx responses were observed in that run. | Disposable empty/test shop and Chromium browser, not native WebView2 or every button/action on every screen. |
| Offline boot/read | Fresh desktop page boot with `navigator.onLine=false` passed; loopback read still succeeded; single-PC mode hid sync/LAN navigation. | Simulated browser online state, not disabling a physical network adapter or testing sleep/resume. |
| Frontend | **80 Node tests passed**, including three new complete-read timeout cases. Cloud and desktop production builds passed. | Build success is not installer acceptance. |

Evidence: `backend/build/production-audit-startup19b.xml`, `production-audit-modes19b.xml`, `production-audit-sync19b.xml`, `production-audit-last19b.xml`; integration reports under `production-audit-lan19b`, `production-audit-db19b`, and `production-audit-browser19c`. The latter confirms graceful test-service shutdown and no remaining scratch PostgreSQL instance. The machine-readable audit evidence JSON links these runs.

Reproducible UI smoke command (run from `backend`, choose a new unused work directory):

```powershell
..\.venv\Scripts\python.exe -m scripts.validate_desktop_ui --work build/new-browser-audit --pg-bin 'C:\Program Files\PostgreSQL\16\bin' --chrome 'C:\Program Files\Google\Chrome\Application\chrome.exe'
```

### Frozen candidate validation — 20 December 2026

Candidate version: **1.0.10**. The user confirmed that only the existing
self-signed **Medverse Local Pilot** publisher certificate is available.
Production licence public keys are embedded; this does not make the publisher
publicly trusted. The candidate is not published to the website/update feed.

**Verified installer:**
`backend/build/pilot-1.0.10-20261220-020907/releases/v1.0.10/Medverse_Setup.exe`
(94,996,864 bytes).
SHA-256: `24d2c8a21b4c1c2de49a54e5a035df73f82a73d06e732945e36cecc8402e703e`.
Authenticode is **Valid on this build machine**, publisher `CN=Medverse Local Pilot`,
thumbprint `41D7CE849DCAD02F547D9460FF622D3434141A03`. A new customer's machine
does not inherit this machine's trust in the self-signed publisher; SmartScreen
or publisher warnings can remain. Release checksum and signed update-manifest
verification passed. The staged launcher hash matches the passing native test.

This is a **beta/pilot candidate**, not an automatically published stable release.
The packaging report says native compilation was not run *inside that helper*
because it received the already compiled folders with `--nuitka-done`; the native
builds and acceptance are evidenced separately above/below. Its legacy
`linux-real` phase label denotes platform-neutral packaging checks; this run was
on Windows. Do not turn those metadata labels into claims of a clean-machine test.

- Native service, launcher and updater compilation completed. The frozen service
  smoke passed: fresh migration to 0034, version/mode health, panel-route exclusion,
  duplicate-service refusal, no key/password in logs, graceful stop and PostgreSQL stop.
- All three frozen deployment modes passed isolated start/stop/restart/stop with
  real PostgreSQL: single (51.78 s), LAN server (44.84 s), sync (50.91 s).
- A real, uniquely named Windows service was installed with the candidate in a
  separate Program Files directory and a separate ProgramData home. Its virtual
  account, database initialization, health, graceful stop and restart passed.
  Its service registration was removed; QA data was retained as evidence. The
  installed Medverse 1.0.8 shop was not modified.
- Actual native WebView2 rendered the candidate activation screen without a
  certificate warning. Repeated-launch testing exposed a frozen-runtime identity
  comparison that skipped the known launcher window. The launcher now compares
  OS-reported module/process images and handles a verified restoration even when
  Windows denies foreground focus. The corrected frozen launcher passed page
  rendering, minimized-window restoration on a second click, clean close and
  rendering after reopening. The final run logged no WebView2 initialization
  failure and left no scratch PostgreSQL running. Superseded package attempts
  are marked `REJECTED_DO_NOT_INSTALL.txt`.
- Packaging now stages a clean copy excluding generated Python bytecode/cache
  directories. Migration smoke tests had generated those caches in the frozen
  data directory, correctly causing the release checker to refuse packaging.
  Other unexpected content is retained for the normal release checks to reject.
- Full backend regression collected **3,658** tests: initially **3,364 passed,
  11 failed, 283 skipped**. All 11 failures were addressed and retested: the
  paid-balance file passed 4/4; gateway/stock/crash suites passed **58 with 12
  optional skips**. This is reconciliation with targeted reruns, not a second
  clean full-suite run. The skips are not counted as passes.
- The failures comprised outdated partial-Split and cloud stock-lock test
  contracts, an outdated tenant-scoped email-idempotency expectation, gateway
  parser drift, and seven crash-test subprocesses resolving the installed home
  instead of their disposable test directory. Gateway parsing now matches the
  desktop parser, and the crash subprocesses explicitly use their test home.
- Cloud gateway regression: **128 passed**. Live Cloudflare checks passed for
  health, matching active production licence public keys (`lic-cloud-1`), and
  unauthenticated admin rejection (401). These read-only checks are not a new
  live activation/MFA/device-limit drill.

Evidence: `backend/build/smoke-report.txt`,
`compiled-modes-1.0.10-20/report.json`, `native-service-1.0.10-20c.json`,
`native-launcher-1.0.10-20e/report.json`,
`release-1.0.10-regression19/summary.json`,
`production-audit-regression-recheck20.xml`, `production-audit-paid-balance19.xml`,
`launcher-focus20.xml`, `launcher-os-image20.xml`, `cloud-gateway20.xml`,
`live-licence-readiness20.json`.

Repeat frozen-mode validation from `backend` with a fresh work directory:

```powershell
..\.venv\Scripts\python.exe -m scripts.validate_compiled_modes --exe build/dist-cloud-1.0.10/service/medverse_service.exe --pg-bin build/pgsql-pilot-runtime/bin --version 1.0.10 --work build/new-frozen-mode-check
```

Isolated service acceptance is `scripts/validate-native-service.ps1` (Administrator
PowerShell). It uses a unique QA service/program/data path and removes its own
registration. It is not an execution of the shipping installer. Exact fresh
installer acceptance remains `installer/test_installer.ps1` on a clean disposable
Windows machine; its guard refuses an existing shop.

Native-window acceptance (from `backend`; use a new work directory and close any
personal Medverse launcher first so the per-session singleton is available):

```powershell
..\.venv\Scripts\python.exe -m scripts.validate_native_launcher --service build/dist-cloud-1.0.10/service/medverse_service.exe --launcher build/dist-cloud-1.0.10/launcher/medverse_launcher.exe --pg-bin build/pgsql-pilot-runtime/bin --work build/new-native-window-check
```

Rebuild this version from the repository root after building the latest desktop
frontend. The source version and `-Version` must agree. This machine already has
the documented compiler, PostgreSQL runtime, public-key file and pilot certificate:

```powershell
$env:MEDVERSE_PRODUCTION_LICENSE_PUBLIC_KEYS_FILE = 'C:\secrets\medverse-cloud\license-public.json'
powershell.exe -NoProfile -ExecutionPolicy Bypass -File backend\scripts\build_desktop.ps1 -Target all -Compiler mingw64 -Jobs 2 -PythonExe C:\Python312\python.exe -Version 1.0.10 -Production -FrontendDist '..\frontend\dist-desktop' -PgBin 'build\pgsql-pilot-runtime\bin' -DistRoot 'build\dist-cloud-1.0.10'
```

After the checks pass, package the explicit version; this does not publish it:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts\package-cloud-pilot.ps1 -Version 1.0.10 -DistRoot 'backend\build\dist-cloud-1.0.10' -Notes 'Desktop startup, offline reads, licence persistence, LAN and sync reliability fixes.'
```

The packaging helper writes a timestamped `backend/build/pilot-1.0.10-*` folder,
exports the existing pilot certificate only temporarily, signs the installer and
update manifest, verifies the result, and removes its temporary PFX. Read the
successful output path; rejected/partial attempts are not customer installers.

### Production verdict and remaining gates

**No commercial release approval yet.** The source defects above were corrected and the exercised checks pass, but the installed 1.0.8 EXE does not contain them. Older 1.0.1–1.0.7 installers were not each executed/reinstalled. Do not claim every historical upgrade path is certified.

Before commercial approval, complete these remaining release gates:

1. A stable release built from its reviewed committed source and the intended publisher/trust policy. The pilot candidate's outer signature, checksum and update signature passed; pilot signing does not establish public publisher reputation. The existing unsigned inner binaries are an observation, not a substitute for checking the outer release artifact.
2. Clean standard-user Windows installation without developer tools; WebView2 availability; first activation against the production licence service; device limits and owner recovery on the candidate.
3. Desktop/Start Menu opening after reboot/delayed service start, sleep/resume and fault recovery. Native repeated-click/minimized-window restoration and close/reopen passed on the candidate; a physical reboot/sleep cycle was not performed on this shared machine.
4. Real LAN client certificate approval/cancellation, server-name/IP changes, Private-profile firewall, mobile scanner and physical network loss/reconnect on multiple laptops.
5. Actual printer/PDF/bulk-print acceptance; upgrade from installed 1.0.8 with shop-data preservation; intentionally failed upgrade and rollback using the frozen candidate.
6. Real external Gmail/provider behavior where enabled; the browser audit opened the configuration/reminder screens but did not send customer email or complete Google consent.

No customer data, installed certificate store, installed service configuration or public download was changed by this recheck. Test services, Chrome profiles and data were confined to scratch directories. No release was published or pushed to GitHub.
