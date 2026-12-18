# Release validation - 13-14 December 2026

**Local QA candidate: 1.0.9. Routine backend result: 3,288 passed, 277 skipped, zero failures/errors.** The candidate installer is built, timestamp-signed and verified. **This is not a commercial release clearance:** clean Windows, physical devices/printing and real upgrade/rollback gates remain unverified.

The public download remains 1.0.8. No installed shop data or production cloud customers/licences were changed for this validation. Test shops, PostgreSQL clusters and licences were disposable fixtures.

[Machine-readable results, skip reasons and evidence hashes](RELEASE_VALIDATION_2026-12-13.json). For live infrastructure, secrets backup and migration instructions, use the [Cloudflare desktop pilot runbook](../runbooks/CLOUDFLARE_DESKTOP_PILOT.md).

## Candidate installer

- File: `backend/build/pilot-1.0.9-20261214-214720/releases/v1.0.9/Medverse_Setup.exe`
- Size: 94,729,592 bytes.
- SHA-256: `2620702fb97bdb07353a911aae2e8e097907fa682c805bee26ee432f36f4e1f1`
- Authenticode verification: Valid on this build PC; RFC3161 timestamp present.
- Publisher certificate: existing **self-signed pilot certificate**, not a commercially trusted publisher. SmartScreen/publisher reputation is not cleared by this result.
- Release tool verified layout, checksum and signed update manifest. Version 1.0.9, channel beta, Alembic head 0034.
- The service was compiled with `-Production` and the external production **public** licence registry (`lic-cloud-1`). Pilot release metadata still classifies the package with `production_licensing: false`; do not confuse pilot classification with public Windows publisher trust or claim commercial production clearance.

## Monday-Sunday gates

| Gate | Observed result | Status |
| --- | --- | --- |
| Monday: regression/migrations/builds | Entire routine backend collection: 3,565 tests; 3,288 passed, 277 explicitly skipped, zero failures/errors. Final run uses 1,000 sync backlog events. Fresh PostgreSQL to 0034 and populated 0033 -> 0034 -> 0033 -> 0034 pass; business hashes unchanged and both drift checks pass. SQLite migration tests pass. Frontend typecheck and cloud/desktop builds pass. | ROUTINE AUTOMATED PASS; skipped environments/large volume not certified |
| Tuesday: billing | Mixed 5%/12% GST, discounts, paise-conserving partial/repeat returns, numbering, ledger, due settlement, invoice/PDF, stock and cash closing verified. Owner-approved due-first return policy implemented and tested. | AUTOMATED PASS; physical print verification not run |
| Wednesday: inventory/LAN | Strips/loose units, batches, supplier orders and branch tests pass. Three independent HTTPS sessions on real PostgreSQL pass FEFO, 30 unique bills, last-unit race, idempotent replay, concurrent refund cap and stock/ledger audit. | CURRENT AUTOMATED PASS; physical terminals/network changes not run; older anomaly remains open |
| Thursday: licensing | Live cloud health/key endpoints return 200, anonymous admin customer/release API returns 401. Signed public-key statement verifies against candidate production public key. Enabled cloud owner has MFA configured. Worker negative/race tests pass; backend licence tests cover tampering, fingerprint changes, expiry, clock rollback and grace boundaries. | PARTIAL: actual candidate activation/copy test on another PC and commercial signing not certified |
| Friday: Windows | Service/launcher/updater compiled as 1.0.9; final service source hashes remained unchanged during compilation. Native single-mode smoke, migration, version, second-instance rejection, clean stop and release audit pass. Final Inno installer compiled, signed and manifest verified. | LOCAL BUILD PASS; clean-PC install/activation/upgrade/injected-failure rollback NOT RUN |
| Saturday: pharmacy day | Real HTTPS/PostgreSQL API rehearsal completes purchase, cash/due billing, split collection, return, PDF, expense, cash closing and backup restore to a copy. | SIMULATION PASS; live pharmacy day conditional on remaining critical gates |
| Sunday: evidence/tracker | Current report, machine-readable evidence, test matrix and tracker pointers updated. Historical November claims are labelled historical. | DONE for performed work; unperformed milestones remain open |

## Approved return policy and corrections

Owner selected: **returns reduce unpaid debt first; only the remaining paid amount is refunded.**

- Rs.20 unpaid invoice, Rs.10 return: Rs.10 due, Rs.10 return credit, zero payout.
- Rs.20 invoice with Rs.15 paid, Rs.10 return: Rs.5 debt adjustment, Rs.5 payout, zero remaining due.
- Refund dialog selects Cash/UPI/Card/Bank. Credit notes show debt adjustment and payout separately; original invoices keep their issued tax totals and show return credit applied.
- Non-cash `Return credit` journal entries settle the original invoice, so ledger, ageing, reminders, dashboard and sync use the existing shared balance rules. They are excluded from cash/other receipts.
- Legacy paid-at-sale balances are preserved before journal rows are added; subsequent payments cannot discard those old payments. Return-adjusted debt cannot be over-collected, and manual payment entry cannot create reserved return credits. Credit notes cannot receive payments.
- Cash closing defaults to recorded cash payouts and rejects a lower value. Non-cash payouts do not reduce the cash drawer. Older manual cash-refund overrides remain available.
- Existing fields/tables are reused; **no migration beyond 0034** is required. Historical returns are not silently reclassified as debt credits: some may already have been paid out in cash.

Other defects corrected during this task:

1. Legacy bill-level refunds could restock beyond units sold. Remaining quantities are now tracked for every bill; repeated exhausted refunds and refunding credit notes are rejected; duplicate payload lines cannot restock twice. Historical unlinked returns require review instead of guessed quantities.
2. Multiple partial refunds could return Rs.0.03 for a Rs.0.02 discounted bill. Cumulative paise allocation now preserves original discount/tax totals. Zero, fractional and boolean quantities cannot trigger an unintended whole return.
3. SQLite migration 0025 used unsupported direct column alteration, UUID binds and timestamp defaults. Its SQLite path now uses batch recreation and compatible values. PostgreSQL's existing path is retained.
4. Restore comparison falsely rejected an equivalent PostgreSQL varchar-array/text-array cast after pg_restore. Narrow normalization preserves values, order, types and other SQL; changed values/types still fail. Real restore-to-copy rehearsal passes.
5. Desktop Marketing queried a cloud-only storefront route. Desktop compilation now disables/removes that query; both frontend bundles were rebuilt.
6. LAN-server setup now validates/trusts only its generated constrained local Medverse CA after service readiness. Uninstall removes only the recorded certificate. Validation tests reject unconstrained/expired/future CAs. Actual trust-store behavior on a clean PC remains a manual gate; no certificate-error bypass was added.
7. Destructive VM installer drill now exits before installation if any existing application directory, data directory or service is present. It must not run on a real shop PC.
8. Stale route/model/branding/verifier regression expectations were updated for intentional features. Historical 0025 migration fixtures use reflected historical schema instead of newer model defaults. Recovery test dates are frozen so a suspended laptop/midnight cannot invalidate expected invoice strings.
9. Windows crash-test capture uses files and bounds its own child process tree on timeout. The kill/restart matrix ran in the final routine suite.
10. Initial packaging stopped at an unavailable timestamp server. Signing now retries transient failures and still fails closed; the final setup signed and verified successfully.

## Test coverage and honest limits

- Final backend: **3,288 passed / 277 skipped / 0 failed / 0 errors**, four isolated processes, complete files kept together, no password-hashing cost reduction.
- The 277 skips include 210 optional sync PostgreSQL cases, 37 optional desktop PostgreSQL cases, POSIX-only signal/permission/toolchain cases, PowerShell 7 cases and opt-in volume tests. Exact reasons/counts are in the JSON summary. **These tests are not claimed as passed.** Separate real PostgreSQL migration, LAN and operating-day runners cover the stated scenarios.
- Sync catch-up in the final routine run uses **1,000 events**, explicitly recorded in its manifest. Earlier 20,000-event attempts were interrupted while processing the backlog; no 20,000-event performance pass is claimed. Use `--backlog 20000` for that separate stress run.
- Frontend: typecheck, cloud build, desktop build and 76 unit tests pass.
- Release tooling: 101 tests pass. Private-key generation tests use an OS temp directory outside the repo; ignored build directories are still inside the repo and are correctly refused for private-key output.
- Updater: 110 passed, 2 skipped in the earlier phase; updater source remained unchanged.
- Worker: 6 tests pass, including simultaneous device-cap enforcement, nonce replay, revoked-license races, wrong device secret, changed hardware, wrong tenant, expired/not-yet-valid licences and deactivation.
- Focused checks overlap the full backend suite and must not be added to invent a unique total.
- Two obsolete interrupted-run failures were expected-date mismatches after the laptop resumed on the next day, not evidence of invoice number corruption. The corrected test clock passes in the final run.
- One earlier pre-fix LAN attempt recorded 29/30 successful requests without failure-response capture; stock still matched 29 successful bills. Later captured diagnostic/repeat/current runs pass. The original cause remains **unclassified**, not declared fixed. Capture of failing statuses/bodies is now retained for recurrence.
- This is a Windows development host. Native smoke does not prove a clean Windows PC without developer tools. Available VM inventory did not include a clean Windows guest. The old release report uses a legacy `linux-real` label for cross-platform Python steps; it is not evidence these runs occurred on Linux.
- Live cloud checks were read-only. Actual candidate activation, hardware copying, physical printing/three terminals, power interruption and a live operating day remain manual tests.
- Offline licensing cannot guarantee an administrator-controlled PC can never copy/reverse engineer software. The tests establish the documented signature/device/grace checks, not absolute piracy prevention.

## Reproduce the performed gates

Run from the backend folder. Every scratch runner requires a **new empty** work directory, stops its own PostgreSQL cluster in `finally`, and does not target installed shop data.

```powershell
Set-Location 'C:\Billing Software Mediverese\Medical_billing_migration\backend'
..\.venv\Scripts\python.exe -u -m scripts.run_regression_shards --work build/qa-regression --workers 4 --backlog 1000
..\.venv\Scripts\python.exe -u -m scripts.validate_release_database --work build/qa-migration --pg-bin build/pgsql-pilot-runtime/bin
..\.venv\Scripts\python.exe -u -m scripts.validate_release_lan --work build/qa-lan --pg-bin build/pgsql-pilot-runtime/bin
..\.venv\Scripts\python.exe -u -m scripts.validate_pharmacy_workflow --work build/qa-day --pg-bin build/pgsql-pilot-runtime/bin
..\.venv\Scripts\python.exe -u -m scripts.validate_due_refund_reconciliation --work build/qa-return --pg-bin build/pgsql-pilot-runtime/bin
```

On Windows, PostgreSQL may need an unrestricted process token to run pg_ctl. Its scratch port must never be an installed database's port. Source tests use in-memory SQLite; real PostgreSQL fixtures are separate. Never lower production password hashing to speed up tests.

## Build the next local candidate

Use `npm.cmd` if PowerShell blocks npm.ps1. Keep private signing keys/passwords outside this repo. Run each phase only after the previous command exits zero.

```powershell
Set-Location 'C:\Billing Software Mediverese\Medical_billing_migration'
Push-Location frontend
npm.cmd run typecheck
npm.cmd test
npm.cmd run build
npm.cmd run build:desktop
Pop-Location
$env:MEDVERSE_PRODUCTION_LICENSE_PUBLIC_KEYS_FILE = 'C:\secrets\medverse-cloud\license-public.json'
Push-Location backend
powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts/build_desktop.ps1 -Target all -Compiler mingw64 -Jobs 2 -Version 1.0.9 -Production -FrontendDist ../frontend/dist-desktop -PgBin build/pgsql-pilot-runtime/bin -DistRoot build/dist-cloud-1.0.9
Pop-Location
# Only after build exit 0 and smoke report "Failed steps: 0":
powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts/package-cloud-pilot.ps1 -Version 1.0.9 -DistRoot backend/build/dist-cloud-1.0.9
```

The helper prints a timestamped output folder. Do not use `-Clean` on the current build folder when preserving evidence or the bundled PostgreSQL runtime. Packaging is not publishing or registering a release. The existing pilot signing certificate must not be relabelled as commercially trusted signing.

## Clean-machine handoff before public promotion

Take a snapshot of an actually clean disposable Windows VM. `installer/test_installer.ps1 -Setup <older setup> -NewSetup <higher candidate>` runs installation, real manual activation/bill confirmation, upgrade, uninstall/data retention and reinstall. It finally permanently deletes its test shop, so it must never be run on a real customer PC. A same-version reinstall is not proof of a version upgrade. The drill currently covers single mode; test LAN-server trust, desktop/Start shortcuts, three real terminals and physical printers separately. Inject a failed upgrade and verify rollback, restored data and the prior version's health before promoting this candidate. Passing updater unit tests alone is insufficient.

## Evidence locations

`backend/build/release-validation-20261214/` contains final evidence; `backend/build/release-validation-20261213/` retains earlier focused results and unsuccessful attempts. Both are ignored build artifacts, not files to commit wholesale.

- `backend-final/{manifest,summary}.json`, `shard-*.xml/log`: all collected routine backend cases and skip details.
- `native-source.json`, `native-service.log`, `native-smoke.txt`: exact source/bundle hashes, final native build and smoke.
- `installer-verification.json`, `package.log`: setup checksum/signature and release-tool verification.
- `pharmacy-day/report.json`, `sample-invoice.pdf`, `due-refund/report.json`, `lan-check/report.json`: actual isolated HTTPS/PostgreSQL business flow and cleanup proof.
- `cloud-readonly.json`, `cloud-mfa-readonly.json`, `worker-tests.log`: current live read-only results and isolated Worker tests, without passwords/MFA secrets.
- `frontend-tests.log`, `release.xml`: final frontend/release unit results; final frontend typecheck/build logs are `frontend-settlement-*.log` in the earlier directory.
- Earlier `pg-migration-verified/report.json`: fresh/populated migration, drift, hash preservation and cleanup.
- Earlier `credit-policy-fixed.xml`, `settlement-complete.xml`, `continued-contract.xml`: focused settlement/ledger/ageing/invoice and migration checks.
- Earlier `source-environment.json`, `build-environment.json`, source snapshots and interrupted-run stack files: diagnostics; obsolete snapshots are not final artifact evidence.

Checksums for selected evidence are preserved in the linked JSON summary. Source hashes were rechecked after packaging. No secret files or disposable database contents belong in Git.

Timestamp reference: [DigiCert RFC3161 troubleshooting](https://knowledge.digicert.com/solution/troubleshooting-timestamping-problems). The installed SignTool rejected the HTTPS timestamp URL; the documented HTTP RFC3161 endpoint signed and verified successfully. Unsigned fallback is prohibited.
