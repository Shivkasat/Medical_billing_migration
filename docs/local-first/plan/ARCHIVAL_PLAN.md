# Plan: the 5-year archival job for the sync event log (NOT built)

Status: **plan only** (S5e, 25 Nov 2026). No job exists and no route deletes events. Owner decisions are needed before any code (section 2). Decisions: [D17 G](../decisions/DECISIONS.md), retention rule in [D15 / D16](../decisions/DECISIONS.md); server notes in `sync-server/docs/AWS_DEPLOYMENT.md` (sections 9 and 10).

## 1. What exists today
- The server keeps every event (`events`, per store, ordered by `seq`) and never deletes one: no route deletes, tests prove it.
- A read-only hook lists candidates: `GET /v1/ops/tenants/{tenant}/archive-candidates` (count, first and last `seq`, bytes of the events whose `occurred_at` is older than the cutoff, default 5 years; it only reads and its answer says `action: none`).
- Rule already agreed: events stay online 5 years, then move to cold storage with checksums, **never permanent deletion**.
- What reads the log: pull (a device that is far behind), recovery (`rebind`, `server-restore`, `verify_exact` read a device's own events), the integrity check (S5e: it derives which entities EXIST from the log), the merge dry run of a new device.

## 2. Questions only the owner can answer (not decided)
1. Retention age: exactly 5 years, measured from which date? The hook uses `occurred_at`, which is the DEVICE clock (a wrong clock moves an event in or out of the window, R3); `received_at` is the server's clock and is safer. Or from the end of the financial year? Any legal hold (a dispute, a tax audit) that must stop archiving of one store?
2. Where is cold storage (which bucket, region, encryption key, who can read it) and how long must it be kept?
3. May a device that has been offline longer than the archived window rejoin by a fresh snapshot (the same as a new device), or must it be blocked until the owner recovers it?
4. Who approves a run: the owner each time, or an approved schedule?

## 3. The problem to solve first: the log is also the source of truth for "what exists"
The S5e integrity check says an entity exists unless its last event is a delete, and a document exists if any event names it. If old events are archived, those answers change and the check would report false differences. The job therefore must not archive until it has written a **baseline** per store: a verified snapshot of the entity sets and the stock ledger sums as of `seq = N` (the same digests the integrity summary returns), and the summary must then be computed as baseline + events after `N`. This needs a small server change and a new test set; it is part of the job, not an extra.

## 4. Safety gates (every one must hold, checked by the job and shown in a dry run)
1. Dry run first: lists, per store, the range `seq <= N`, the count, the bytes and the oldest and newest `received_at`; changes nothing.
2. Every active (not revoked) device of the store has a reported pull cursor `>= N` (so none still needs those events), or the owner explicitly accepts the exceptions listed.
3. A baseline for `N` exists and was verified against the live log (digests equal) before anything moves.
4. The cold copy is written, read back and its checksum compared with the checksum of the source rows. Only then may rows leave the online table.
5. Rows are moved, not dropped, in the first run: they go to an `events_archived` table or partition and stay readable for a hold period (for example 30 days) before the online copy of the cold file is the only one; the hold period and who may end it are owner decisions.
6. The run is refused while the store is suspended, while a recovery is open on any device, or while a merge of a new device is publishing.
7. One store per run, one run at a time, every step written to the audit log (who, which store, range, counts, checksums).

## 5. Steps of one run
1. Owner starts a dry run for a store; the report is shown.
2. Owner approves with the range and the hold period.
3. Job writes the baseline, verifies it, writes the cold file, verifies the checksum, moves the rows in one transaction per slice (for example 10,000 rows), recording progress so an interrupted run resumes.
4. Job runs the integrity summary for the store and compares it with the summary taken just before; any difference stops the run and keeps all rows.
5. After the hold period the online archived copy may be removed only by a second explicit approval.

## 6. Tests the job needs before it may run on a real store
- A store with events on both sides of `N` (and masters deleted, documents voided, duplicate movements): the integrity summary before and after the run is identical.
- Crash at every slice boundary and inside a slice (real SIGKILL on SQLite files, as in the S5e matrix): nothing lost, nothing counted twice, the run resumes.
- A device with a cursor below `N` blocks the run; a revoked device does not.
- Restore from the cold file reproduces the events byte for byte (checksum), and a restored store passes the integrity check.
- The same on real PostgreSQL (NOT RUN anywhere yet) and a timing on a log of the real size.

## 7. Out of scope
Per-event deletion, any export for customers, and partitioning of `events` by `received_at` (advised before about 50 million rows; it makes the move cheaper but is a separate migration).
