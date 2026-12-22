# Medverse Local-First: overview and reading order

**What it is.** A programme that turns the billing product into a Windows desktop product next to the hosted SaaS. The same backend runs in a `DEPLOY_MODE`:
`cloud` (the SaaS), `single` (one PC), `lan_server` and `lan_client` (shop network, HTTPS with a per-store CA), `sync` (desktop with cloud sync).
Around it: a bundled PostgreSQL 16 managed by a Windows service plus a launcher, an installer, a licence server, a cloud gateway for OCR / email / WhatsApp,
and a cloud sync server with a device sync agent (events, inventory ledger, merge, recovery). Decisions are in [decisions/DECISIONS.md](decisions/DECISIONS.md) (D1 to D22).
Steps are named S0 to S7 (done in the sandbox); the next step is chosen in [plan/PLAN.md](plan/PLAN.md). Current state: [status/PROGRESS.md](status/PROGRESS.md).

## Reading order
For desktop backups and replacement-PC recovery, use [BACKUP_RECOVERY.md](BACKUP_RECOVERY.md).

1. [status/PROGRESS.md](status/PROGRESS.md): where we are (one screen).
2. [plan/ARCHITECTURE.md](plan/ARCHITECTURE.md), then [decisions/DECISIONS.md](decisions/DECISIONS.md) (index at the top).
3. [plan/DATA_CATEGORIES.md](plan/DATA_CATEGORIES.md) (what syncs and what does not), [sync/SYNC_EVENTS.md](sync/SYNC_EVENTS.md), [risks/SYNC_RISKS.md](risks/SYNC_RISKS.md).
4. [testing/TEST_MATRIX.md](testing/TEST_MATRIX.md) and [status/PENDING_MANUAL_TESTS.md](status/PENDING_MANUAL_TESTS.md).
5. [runbooks/WINDOWS_PILOT.md](runbooks/WINDOWS_PILOT.md) for the Windows pilot installer and troubleshooting, [runbooks/RELEASE_HOWTO.md](runbooks/RELEASE_HOWTO.md) for customer releases, [runbooks/RUN_LOCAL.md](runbooks/RUN_LOCAL.md) for running from source, and [runbooks/LAN_RUNBOOK.md](runbooks/LAN_RUNBOOK.md) for a second PC.
6. [plan/PLAN.md](plan/PLAN.md): the master plan and the step prompts (long; read the section you need).

## Folders
| Folder | Files |
|---|---|
| `plan/` | PLAN, ARCHITECTURE, DATA_CATEGORIES, ARCHIVAL_PLAN (the 5-year archival job: plan only) |
| `decisions/` | DECISIONS (D1 to D21 and addenda, one file) |
| `status/` | PROGRESS (short), PENDING_MANUAL_TESTS (Tests 1 to 24), OPEN_ISSUES |
| `history/` | PROGRESS_HISTORY (S0 to S5e detail), CHANGELOG (commit text of every step) |
| `testing/` | TEST_MATRIX, BASELINE (S0 measurements), `evidence/*.json` (volume, rehearsal, breakages, LAN load) |
| `risks/` | SYNC_RISKS |
| `sync/` | SYNC_EVENTS |
| `runbooks/` | WINDOWS_PILOT, RELEASE_HOWTO, RUN_LOCAL, LAN_RUNBOOK, LAN_TEST_RUNBOOK |

## Where updates go (rules for every later step)
- **Current step, NOT RUN of the last step, next step** -> `status/PROGRESS.md`. Keep it to one screen; move older text to history.
- **Test counts and "N passed"** -> only `status/PROGRESS.md` and `testing/TEST_MATRIX.md`. Other documents link to them instead of copying numbers.
- **Detail of a finished step (Done, Verified, older NOT RUN)** -> `history/PROGRESS_HISTORY.md`.
- **A test only the owner can run** -> `status/PENDING_MANUAL_TESTS.md` with the next free test number (numbers are never reused). Nothing is marked passed until the owner reports a real result.
- **Open questions and issues** -> `status/OPEN_ISSUES.md`; technical sync risks -> `risks/SYNC_RISKS.md`.
- **A decision** -> `decisions/DECISIONS.md` (new D-id, or an addendum next to its decision) and add it to the index at the top.
- **Commit text** -> write `msg.txt` (root) for the step being committed; after the commit, append that text to `history/CHANGELOG.md`.
- **Evidence from a run** -> `testing/evidence/`.
- After any move or rename of a document run `python scripts/check_doc_links.py`; it must print `0 broken`.
