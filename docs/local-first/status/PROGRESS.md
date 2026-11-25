# PROGRESS - Medverse Local-First (status, one screen)

Where things are: pending manual tests (Tests 1 to 18) -> [PENDING_MANUAL_TESTS.md](PENDING_MANUAL_TESTS.md); open issues -> [OPEN_ISSUES.md](OPEN_ISSUES.md); risks -> [../risks/SYNC_RISKS.md](../risks/SYNC_RISKS.md); decisions -> [../decisions/DECISIONS.md](../decisions/DECISIONS.md); full detail of S0 to S5d (Done, Verified, older NOT RUN) -> [../history/PROGRESS_HISTORY.md](../history/PROGRESS_HISTORY.md); commit texts -> [../history/CHANGELOG.md](../history/CHANGELOG.md). Test counts live only here and in [../testing/TEST_MATRIX.md](../testing/TEST_MATRIX.md).

## Current phase / step
**Docs step (24 Nov 2026): documents only.** The documents were reorganised (see [../README.md](../README.md) and [../../INVENTORY.md](../../INVENTORY.md)); no application code, test, script or migration was changed and nothing was committed. The state of the code below is the state after S5d.

**S5d (24 Nov 2026): device onboarding, safe merge, conflicts, collision-free numbering and recovery are done in the sandbox. Backend: 642 passed, 1 skipped on SQLite + real PostgreSQL 16 (non-root); sync-server 165 passed. 18 deliberate breakages (first run 13 caught, 5 fixed, see below). NOT committed. Windows, real AWS, real cloud PostgreSQL, real hardware are NOT RUN. React screens are S5e.**

## Done (one line per step; detail in history)
| Step | What (as written in that step's commit text) | Detail |
|---|---|---|
| S0 | baseline and hygiene | [detail](../history/PROGRESS_HISTORY.md) |
| S0b | tests only, no app code, no migration | [detail](../history/PROGRESS_HISTORY.md) |
| S1 | documentation only, no code, no migration | [detail](../history/PROGRESS_HISTORY.md) |
| S2a | backend configurable for a desktop install; cloud behaviour unchanged, no migration | [detail](../history/PROGRESS_HISTORY.md) |
| S2b | database lifecycle for a desktop install; no migration, cloud behaviour unchanged | [detail](../history/PROGRESS_HISTORY.md) |
| S2c | run the whole stack as one product; no migration, cloud behaviour unchanged | [detail](../history/PROGRESS_HISTORY.md) |
| S2d | Nuitka standalone spike; no migration, cloud behaviour unchanged | [detail](../history/PROGRESS_HISTORY.md) |
| S2e | desktop frontend bundle; no migration, no backend app code, cloud bundle behaviour unchanged | [detail](../history/PROGRESS_HISTORY.md) |
| S3a | licence server: new separate project license-server/, FastAPI + PostgreSQL; no change to backend/ or frontend/, no import from backend/, no migration of the cloud database | [detail](../history/PROGRESS_HISTORY.md) |
| S3b | desktop licence client in backend/app/licensing/, desktop modes only; no migration, cloud behaviour unchanged | [detail](../history/PROGRESS_HISTORY.md#s3b-14-nov-2026-desktop-licence-client-backendapplicensing-desktop-modes-only-the-cloud-code-path-is-unchanged) |
| S3c | Windows installer, first-run wizard, React activation / licence pages; desktop only, no migration, cloud behaviour unchanged | [detail](../history/PROGRESS_HISTORY.md#s3c-14-nov-2026-windows-installer-first-run-wizard-and-the-react-activation--licence-pages-desktop-only-cloud-unchanged) |
| S3d | cloud gateway: new separate project cloud-gateway/; desktop modes only on the desktop side; no migration; cloud behaviour unchanged | [detail](../history/PROGRESS_HISTORY.md#s3d-done-detail-bullet-moved-from-the-old-pending-manual-tests-section) |
| S4a | LAN Server; lan_server mode only; one additive migration 0024; cloud behaviour unchanged | [detail](../history/PROGRESS_HISTORY.md#s4a-done-detail-bullet-moved-from-the-old-pending-manual-tests-section) |
| S4b | LAN client shell and connection experience; launcher + desktop bundle only; no migration; cloud bundle unchanged | [detail](../history/PROGRESS_HISTORY.md#s4b-done-detail-bullet-moved-from-the-old-pending-manual-tests-section) |
| S4c | LAN concurrency and failure drills on real PostgreSQL 16; four real bugs fixed; cloud behaviour unchanged | [detail](../history/PROGRESS_HISTORY.md#s4c-done-detail-bullet-moved-from-the-old-pending-manual-tests-section) |
| S5a | sync preparation: additive schema + inventory ledger; nothing syncs; cloud behaviour unchanged | [detail](../history/PROGRESS_HISTORY.md#s5a-done-detail-bullet-moved-from-the-old-pending-manual-tests-section) |
| S5b | cloud sync server, new project sync-server/, nothing else changed | [detail](../history/PROGRESS_HISTORY.md#s5b-21-nov-2026-cloud-sync-server-sync-server-new-project-nothing-in-backend-frontend-or-license-server-was-changed) |
| S5c | device sync agent, licence-server sync token, owner approvals, risks | [detail](../history/PROGRESS_HISTORY.md#s5c-22-nov-2026-device-sync-agent-backendappsync-licence-server-sync-token-first-snapshot) |
| S5d | device onboarding, safe merge, conflicts, collision-free numbering, recovery, repair, schema v2, server limits | [detail](../history/PROGRESS_HISTORY.md#s5d-24-nov-2026-onboarding-merge-conflicts-numbering-recovery-repair-schema-v2-server-limits) |

## NOT RUN
- S5d: Windows (onboarding, pre-join backup and restore through the real service, pairing file under ProgramData), real AWS (rate limits behind an ALB, recovery endpoint, restart during a sync), the real cloud PostgreSQL (version UNKNOWN, R1; migrations 0026, 0027 and server 0002 never run on a copy of it), real hardware, the scheduler for sweep / ledger check / `deliver-sync-pushes`, the 300,000-row migration rehearsal on PostgreSQL, the 50k + 50k volume on PostgreSQL (SQLite only), the 100,000-event S5c run, the Windows run of the real-PostgreSQL pytest files, the React screens (S5e). **Nothing above is claimed.**

Older steps (S2a to S5c): the per-step NOT RUN lists are in [PROGRESS_HISTORY.md](../history/PROGRESS_HISTORY.md); the real-machine tests are in [PENDING_MANUAL_TESTS.md](PENDING_MANUAL_TESTS.md).

## Next step
**After S5d (24 Nov 2026):** S5d is done in the sandbox, nothing committed, Windows / AWS / cloud PostgreSQL / hardware NOT RUN (Test 18, plus Tests 12 to 17). Next: S5e = React screens (onboarding, merge approval, conflicts list, recovery), scheduled sweep and ledger check, the 5-year archival job plan (hooks exist, no job), and a server check of the pairing code (R18).
