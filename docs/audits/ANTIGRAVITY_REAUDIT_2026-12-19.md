# External audit re-audit and remediation

Latest desktop-specific report review: [Desktop launch re-audit, baseline 5f81380](DESKTOP_LAUNCH_REAUDIT_2026-12-19.md). It contains the original review plus subsequent source fixes and validation evidence. Latest per-test results across the recorded runs: 1,093 passed, 33 explicit optional skips, zero unresolved failures. Frontend builds and Inno compiler validation passed; a rebuilt customer installer and clean-machine release drill are not covered.

Independent production recheck: installed 1.0.8 remains separate from the corrected source. Real-process tests for all three backend desktop modes, 88 sync tests and 16 rendered desktop screens passed; newly found launcher/read-timeout defects were fixed. Commercial sign-off still requires a rebuilt candidate and clean-machine/native acceptance; see the desktop report above.

Date: 19 December 2026. Baseline: `b630f54`. Scope: review of the supplied Antigravity findings against this checkout, followed by targeted fixes. This is **not a full-product certification or release approval**. No production service was deployed and no installer was published. Shop records were not migrated, seeded or deleted.

The supplied report mixes real defects, deliberate legacy compatibility, proposed hardening, duplicate findings and incorrect interpretations. Its severity/count summary must not be treated as independently verified. Source fixes below are local changes; Windows behavior still needs clean-machine validation.

## Important corrections to the supplied audit

* **C-1 is not established as described.** The sync ops `owner` is the software/platform owner, not a tenant shop owner. `sync-server/docs/API_CONTRACT.md` explicitly says the path tenant is legitimate because the caller is not a shop. `docs/local-first/decisions/DECISIONS.md` says no client or employee receives the owner ops key. Existing fleet operations intentionally cross tenants. Do not add a tenant-bound shop role by relabeling this platform role. A separate tenant-admin API would need a distinct authority contract. This does not prove that deployed key custody is correct; deployment access was not inspected.
* **M-10 already has a production build gate.** `backend/scripts/desktop_build/stage.py` requires a production key registry distinct from dev keys and writes `PRODUCTION_LICENSING` for production builds. A source checkout containing dev keys is not proof that a production artifact contains them.
* **M-6 overstates the GST exposure.** The GST export endpoint already applies `_csv_safe` to bill/purchase rows. The separate sales-history export lacked the guard and is fixed; the shared guard now also handles control characters/leading whitespace.
* **M-12's MFA-disable UI assertion is incorrect for the Worker.** Worker `/auth/me` returns `mfa_required: true`; `Account.tsx` hides Turn off when MFA is required. Adding an MFA-disable endpoint would weaken this deployment's current requirement. Other sync/fleet parity points remain open.
* **H-9's sender-name statement needs qualification.** The sender address is platform-controlled, and display names were already stripped of header delimiters and bounded. Per-shop branding is a product feature; authorizing the identity a shop may claim is a separate policy decision. The cross-tenant provider idempotency collision was real and is fixed.
* **L-3 duplicates H-14.** Do not count them as independent defects.
* **M-22's retained restore database is intentional recovery protection.** Automatic deletion is not a safe default fix. A bounded retention policy needs a verified successful restore and explicit operator workflow.
* Local `.env` is Git-ignored/untracked. Plaintext local environment credentials alone do not establish a leak. Its short session secret was genuinely weak and has been rotated locally without displaying it. Existing browser sessions will need a new sign-in after the app restarts. External vendor key revocation/rotation has not been performed.

## Finding disposition

**Fixed** means source changed and covered by the relevant checks; it does not mean deployed. **Partial** means a real part was fixed but the finding is not closed. **Open** means no claim of remediation. **Context** means the report's conclusion is not justified as written.

| ID | Status | Evidence / change / remaining work |
|---|---|---|
| C-1 | Context | Platform ops authority described above; no tenant claim added to that existing role. Verify real key custody separately. |
| C-2 | Fixed source; elevated clean-machine release drill required | Native Windows handles validate owner/DACL/reparse state and pin parent/update paths before config loading, runner copying or executing downloads. Execution locks refuse pre-existing write handles. Setup protects the home before copies and quarantines unsafe execution-only subtrees without traversing them. Policy is reset from trusted build settings, sealed separately and rechecked. Actual Windows handle/ACL/junction tests pass; no claim of a full elevated install drill. |
| H-1 | Fixed | Shared finite/nonnegative billing validation; bounded percent/GST; split amounts validated before writes; underfunded Paid split refused in create/edit. Added aggregate duplicate-product quantity validation to prevent overselling. |
| H-2 | Fixed | Product create/edit and both purchase entry paths check the supplied supplier against the tenant. GST supplier join also scopes both sides by client, protecting legacy invalid references. |
| H-3 | Fixed | Purchase edit authorizes every row and rejects mixed effective branches before stock changes. |
| H-4 | Fixed | `session_applying` reads session state; capture/applier child queries explicitly include voided rows. Snapshot/sweep already set sync-applying state. |
| H-5 | Fixed response boundary | Sync server bounds serialized pull pages to approximately 4 MiB plus a bounded single event/envelope; cursor stops at the last returned event, preserving progress. This fixes the 8 MiB client response stall on the matching server release. Deploy server before relying on it. |
| H-6 | Fixed source through explicit conflict refusal/review | HTTP sale/purchase edits require a read-snapshot token under the shop lock (missing 428, stale 409). Sync v3 corrections carry the original business baseline, resolving master UUID aliases before comparing it. Conflicting or unversioned replacements retain the current document and hold incoming rows/movements; full incoming content remains reviewable. Independent collections are immutable/preserved. Sequential edits converge; truly conflicting independent-device financial edits require reconciliation, never automatic money/stock merging. |
| H-7 | Fixed | Received inbox events are scanned by keyset pages within a captured upper ID, so missing dependencies in the first page do not starve later pages. |
| H-8 | Fixed | Register/heartbeat/push/conflicts authenticate before reading JSON, then revalidate in the mutation transaction. |
| H-9 | Fixed collision; Context branding | Resend provider key is a hash of tenant plus caller key, preventing provider collisions across shops. Display-name policy described above. |
| H-10 | Fixed targeted defects | Login trims/lowercases lookup; active lockout checked before password work; expired lockout resets attempts; MFA decrypt failures return controlled unavailable response. Distributed abuse/load testing remains a deployment check. |
| H-11 | Fixed | Concurrent same-device uniqueness conflict returns a retryable 409 rather than an uncaught 503. Capacity enforcement remains transactional. |
| H-12 | Fixed source | Updater derives default loopback URL from installation mode (including existing configs); LAN server uses HTTPS 8443 with local CA. Unknown database revision now refuses the update instead of skipping the revision comparison. |
| H-13 | Fixed | Snapshot/rollback preserves exact pre-upgrade `config/install.json` bytes. |
| H-14 / L-3 | Fixed source; Windows validation open | Rollback stops only the launcher whose executable path matches the configured installation, then restores program files. Antivirus/Explorer/other handles can still require operator recovery. |
| H-15 | Fixed reported calls | Installer and service setup resolve OS tools under System32; Windows updater uses full paths for PowerShell/sc. No system PATH or security settings were changed. |
| H-16 | Partial | Weak local session secret replaced; ignored status verified without dumping values. Live external API keys still need provider-side rotation if exposed. No keys were logged or committed. |
| M-1 | Fixed | Bearer-only CSRF bypass limited to scanner scan/disconnect; cookie-authenticated scanner management routes still require CSRF. |
| M-2 | Fixed | Wildcard development scanner origins require debug mode. Actual same-host production tunnel origin remains valid. |
| M-3 | Fixed source; PostgreSQL concurrency validation required | Purchases, purchase returns and stock edits now use the same client-row stock lock in cloud and desktop. Existing row-lock order is preserved. SQLite cannot prove contention behavior. |
| M-4 | Fixed source; production concurrency drill required | Cloud and desktop covered writes use durable DB reservations. Another cloud worker's pending request returns busy; stale/uncertain requests never re-execute. Replay rechecks live session, permission and branch access. This is a reservation, not a takeover lease or distributed exactly-once guarantee. |
| M-5 | Fixed | Purchase cost/GST/MRP reject negative/non-finite values; bulk discount/GST bounded to 0..100. Existing valid line calculations retained. |
| M-6 | Fixed missing export; Context GST claim | Sales-history CSV now guards text cells; common report guard strengthened; numeric negatives remain numeric. Existing GST route guard retained. |
| M-7 | Fixed | Recovery issue/expiry derive from the same captured timestamp. |
| M-8 | Fixed source | Worker admin HTML/assets get CSP, frame denial, nosniff and referrer policy. Worker deployment has not been changed. |
| M-9 | Fixed | Strict base64url alphabet and validated decoding in licence/update readers; release verifier copy kept identical. Existing signing algorithms/keys unchanged. |
| M-10 | Context | Production staging enforcement already exists; final artifact inspection still required for a release. |
| M-11 | Fixed for licence-file restore | Existing local SyncState table stores a monotonic revision/deletion marker and trusted-time floor, without licence tokens or secrets. File restore/stale writer is rejected; verified online activation can recover. Whole-machine/database restore is outside this protection. |
| M-12 | Open parity; Context MFA UI | Sync token/fleet/revocation integration and rate-limit dimensions need an explicit supported-deployment matrix. Required MFA already hides disable. Do not equate Workers licensing-only capability with full Python-server parity. |
| M-13 | Fixed source | Migration 0004 adds a rebuildable tenant-scoped integrity projection. Initial use backfills; later calls catch up new events, then paginate indexed SQL. Entity tombstones and first-seen movement semantics remain; summaries still read the full indexed digest set. SQLite and real PostgreSQL tests pass. |
| M-14 | Fixed source | Onboarding step shares the agent RLock; no background agent cycle can overlap a state transition. |
| M-15 | Fixed | Backup URL passed without password; password supplied in subprocess environment instead of argv. Provider error redaction still deserves review. |
| M-16 | Fixed targeted defects | Push acknowledgements matched by event UUID; incomplete response never acknowledges missing entries. Movement watermark advances only to selected rows, not a later separate MAX query. Cross-transaction sequence visibility still needs PostgreSQL stress evidence. |
| M-17 | Fixed targeted defects | Applier tombstones/inbox dedup and capture/snapshot/sweep FK lookups explicitly include client scope, including deleted-master tombstone fallback; gateway counts actual streaming bytes and rejects forged Content-Length. |
| M-18 | Fixed source | Synchronous shared submit lock; quantity changes update bill state immediately; scans use functional item updates. Backend also rejects aggregate overselling. Browser interaction regression remains required. |
| M-19 | Fixed source; coordinated frontend/backend rollout | Session-storage retry metadata survives reload, scoped by tenant/user without bill contents; expired uncertain keys require explicit History review. Sale/purchase edits and transfers added. Mobile scanner authenticates in a first frame with a five-second deadline; query-string bearer login rejected. Old cached scanner pages must reload. |
| M-20 | Fixed | Default updater redirect handler validates every hop and refuses HTTPS-to-HTTP downgrade. Test-injected openers are a trusted testing boundary. |
| M-21 | Fixed source; clean installer drill required | Library-backed CA validation requires critical path_length=0, key usage, exact generated local DNS/private IP constraints, validity and self-issued signature. Installer compares validated SHA256 with its in-memory cert before trusting; LAN-client manual trust uses the same validation. Tests use ValidateOnly/fake trust commands; no machine root changed. |
| M-22 | Fixed source estimates; retention preserved | Capacity helper reports actual managed data/backup paths and physical cluster size, including retained restore DBs. Updater adds simultaneous snapshot, expanded program, temporary extraction, backup and restore headroom per actual volume. Unknown plans fail before stopping service; custom linked/tablespace storage requires manual review. Estimates cannot guarantee arbitrary future installer/compressed-DB expansion, so existing verification/rollback remain mandatory. No recovery DB is deleted. |
| M-23 | Fixed source; clean Windows release drill required | Execution directories are secured before wrapper/XML copies. Native private-tree ACL replacement removes explicit unsafe ACEs and inheritance, checks owners, and refuses links. Logs grant service modify, wrapper directory read/execute; update execution files stay admin/system writable only. Config/service/readiness failures still return nonzero installer codes. |
| L-1 | Fixed client portal source | Cloud client logins register the existing DeviceSession row; logout revokes it and copied cookies fail. Legacy cloud cookies without sid require login again. Platform admin/sales portals are not covered by this client-session change. |
| L-2 | Fixed source | Live-session authentication does not commit the caller's transaction. Advisory presence refresh runs after the response using a separate session; failures do not turn a saved bill into an apparent failure. |
| L-4 | Fixed source | Stop application service before pre-upgrade backup; start only PostgreSQL for backup and stop it afterward. Failed backup/snapshot attempts restart service. |
| L-5 | Fixed missing opener flag; Context other claims | Invoice WhatsApp opener now uses noopener/noreferrer. Storefront already used noopener and server-built https wa.me links with digit-only phone numbers. Invoice image configuration already passes the backend raster base64 data-URL validator. Further legacy/imported-data sink hardening can be additive, not a claim that these normal save paths lacked validation. |
| L-6 | Fixed source; browser acceptance required | Pending contact lookup cancelled/ignored after phone changes/reset. Branch selection storage normalization runs in an effect, and branch-dependent requests wait until normalized selection is published. |
| L-7 | Context / open UX | Rejected device credentials need clear reactivation UX; automatically deleting a locally valid licence on an auth error is not blindly applied. |
| L-8 | Fixed source | Duplicate issuer condition removed; new manual trust requires 20 fingerprint characters and the prompt/tests match. Already stored full CA trust is unaffected. |
| L-9 | Fixed source | Launcher HTTPS health probe validates local CA where available, otherwise system trust; no unverified TLS context. |
| L-10 | Fixed targeted defects | Inbox dedup scoped; empty v2 changed lists cannot overwrite other columns; malformed base-version/change metadata is rejected and isolated by the existing per-event failure handling. |

## Validation and operating boundaries

New regression tests cover invalid/underfunded billing without stock changes, cross-tenant suppliers, duplicate-product overselling, scanner CSRF/origin boundaries, spreadsheet cells, sync pending-page starvation, updater redirect downgrade, unknown database revision, installer changes after download, exact version-marker restore and backup failure recovery. Existing legacy tests that explicitly required unsafe behavior were updated to the new rejection rules; valid accounting assertions remain.

Evidence artifacts are under `backend/build/` (ignored): `audit-final19e.xml`, `audit-gateway-final19.xml`, `audit-updater-final19.xml`, `audit-syncclient19.xml`, plus subsequent follow-up runs. Initial failing runs are not successful evidence; use the latest run for each changed component. The first PostgreSQL attempt exposed an unquoted scratch-harness path; the harness was corrected and the real PostgreSQL server regression subset subsequently passed. PostgreSQL-only cases skipped without a configured scratch cluster are not proof of concurrency safety. Cloud/desktop build success is not a clean Windows install drill.

Recorded checks (overlapping suites; do not sum these as unique test coverage):

| Check | Result | Evidence |
|---|---|---|
| Main billing/products/purchases/history/scanner regression | 267 passed | `audit-final19e.xml` |
| Final billing/history and new audit regressions | 81 passed | `audit-billing-last19.xml` |
| LAN/launcher/installer source follow-up | 156 passed, 2 skipped | `audit-followup-last19.xml` |
| LAN fingerprint/new regressions follow-up | 80 passed; obsolete prompt assertion corrected and separately passed | `audit-final-extra19.xml`, `audit-lan-prompt19.xml` |
| Gateway | 128 passed | `audit-gateway-evidence19.xml` |
| Updater | 115 passed, 2 skipped | `audit-updater-last19.xml` |
| Release tooling | 101 passed | `audit-release-last19.xml` (private-key output test uses a unique external temp directory as intended) |
| Sync client regression | 122 passed, 91 optional PG cases skipped | `audit-syncclient-last19.xml` |
| Sync server subset with actual PostgreSQL enabled | 64 passed across SQLite/PG; 20 explicit PG parameter cases | `audit-sync-pg19c.xml` |
| Selected client void/merge/payment convergence with actual PG enabled | 6 passed (3 SQLite, 3 PG) | `audit-client-pg19.xml` |
| Large sync pull boundary and auth-before-JSON | 2 passed | `sync-server/tests/test_audit_remediation.py` |
| Worker, including real password hashing in Node compatibility harness | 8 passed | `npm test` in `license-worker` |
| Frontend | Cloud and desktop builds passed; 76 unit tests passed | Frontend build/test command results |

Machine-readable records and changed-source fingerprints are in [the evidence file](ANTIGRAVITY_REAUDIT_2026-12-19.evidence.json). The Windows service script also passed PowerShell syntax parsing; Inno compiler and clean-machine installation tests have not been claimed.

Source fixes must be reviewed/committed before release. No automatic GitHub push, Cloudflare deploy, installer rebuild, vendor key rotation or local-machine trust/ACL modification occurred. PostgreSQL tests ran only in isolated scratch clusters, which their harness stops. The local environment secret rotation is intentionally untracked. Open release blockers above remain explicit.

Inno Setup's custom exit-code behavior was checked against [official event documentation](https://jrsoftware.org/inno-setup/documentation/topic_scriptevents.htm): the custom handler supplies a failure code when installation otherwise completes with zero.

## Follow-up after checkpoint 629c7c7

The first remediation changeset was committed and pushed as `629c7c7`. The subsequent source follow-up is a separate reviewed commit. Deployment and installer publication remain separate actions. Original shop data and machine trust stores remain untouched.

Rollout requirements:

- Apply sync-server migration `0004_integrity_projection` before starting the updated sync server. The new tables are derived indexes; event/business records are preserved. No backend migration is needed for the existing DeviceSession/SyncState tables.
- Deploy the client-session backend and frontend together. Existing cloud client cookies without a session ID will require a fresh login; the username/password and shop DB remain unchanged. Auth `/me` adds a cache-scope response header without changing its JSON contract.
- Deploy scanner frontend/backend together and reload old scanner pages. Mobile WebSocket bearer tokens are now sent in the first frame. Pairing QR credentials remain separate short-lived pairing credentials.
- Rebuild the installer to include the CA-validation CLI and updated trust script together. The script fails closed if its installed validation helper is missing. A Python override exists only for `ValidateOnly` tests and is refused for trust operations.
- Licence checkpoint reservation commits before its atomic file replacement. A disk/write failure can therefore require online activation again; it must never silently accept an older file. Restoring both DB and file together is not prevented by this local checkpoint.

Follow-up evidence (overlapping suites; not unique totals):

| Check | Result | Evidence |
|---|---|---|
| Cloud/LAN sessions, replay reservations, CA constraints, licence state | 112 passed, 1 optional skip | `phase2-security19i.xml` |
| Scanner first-frame authentication, scanner service and LAN-client CA trust | 61 passed | `scanner-ca19j.xml` |
| Integrity and migration, SQLite plus actual isolated PostgreSQL | 30 passed, zero skips | `integrity-pg19h.xml` |
| Licence-server verifier interoperability | 27 passed | `server-verifier19k.xml` |
| Client authentication and licence API/client regression | 102 passed | `phase2-auth19l.xml` |
| Frontend unit tests | 77 passed | `npm test` |
| Frontend cloud and desktop production builds | Both passed | `npm run build`, `npm run build:desktop` |

An initial broader licence run found the server verifier's decoding contract had drifted from the desktop copy. The server copy now uses the same strict base64url parsing; both interoperability suites subsequently pass. This did not change algorithms, signing keys or token formats.

The subsequent follow-up below implements C-2/M-23, H-6 safe conflict refusal/review, and M-22. Worker sync/fleet parity (M-12) and rejected-device reactivation UX (L-7) remain separately scoped above. Do not treat source remediation as production release clearance.

## Remaining three fixes: implementation and rollout

- **Update execution safety:** `windows_security.py` is mirrored between backend and standalone updater, with a drift test. Standard accounts receive traverse/read access without making private child files public. Existing untrusted home ownership is refused. Unsafe `updates`, `service`, or `logs` trees are preserved as opaque `quarantine-*` siblings; they are not followed, deleted or executed. Data, licence, config and backups are not quarantined. The full installer replaces legacy update policy using its trusted URL/channel/publisher pins and seals it; approved custom pins/channel must be deliberately reapplied by an administrator afterward.
- **Windows handle evidence:** metadata-only handles did not actually block rename. Tests exposed this and the execution guard now requests real file/list read access and excludes write/delete sharing. Parent handles permit creating child files while blocking parent replacement. Setup's own open `/LOG` file is inspected using metadata-only mode; that exception is not used before updater execution. Native tests change only disposable fixtures, never real ProgramData, shop data, services or trust stores.
- **Concurrent corrections:** deploy the API and frontend together; older cached forms without edit tokens must reload. Update sync server and every participating desktop to schema support `(1,2,3)` before enabling v3 corrections. Older receivers correctly park v3 as waiting for upgrade. Legacy full-document corrections without a baseline are held for review. New conflict Review shows both bill quantities/totals, while a persistent pending-correction warning survives marking a notice Seen. This change deliberately refuses conflicting financial replacements; it does not claim automatic reconciliation or convergence of conflicting offline edits.
- **Capacity:** the new updater requires the installed service's `db space-plan` helper. An older service without that helper causes `capacity_unknown` before service stop; bootstrap this transition with the rebuilt full installer. Supported managed storage is inspected without starting PostgreSQL. Linked/tablespace layouts fail closed for manual review. Available capacity is checked per `st_dev`, adding allocations on a shared volume rather than checking each separately. Recovery databases remain retained.

The final clean Windows release drill must cover elevated fresh install, upgrade, an active installer log, service virtual-account access, browser/launcher trust, low-space refusal and rollback. The source tests/builds below are reproducible evidence, not a substitute for that drill. No installer was rebuilt/published and no cloud deployment was performed by this follow-up.

The handle boundary follows Microsoft's [CreateFileW sharing/reparse semantics](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-createfilew) and [GetSecurityInfo owner/DACL API](https://learn.microsoft.com/en-us/windows/win32/api/aclapi/nf-aclapi-getsecurityinfo).

Final follow-up validation (overlapping suites):

| Check | Result | Evidence |
|---|---|---|
| Updater including rollback, volume budgeting, native Windows handle/ACL/junction checks | 140 passed, 2 optional skips | `updater-release19zg.xml` |
| Installer/database helper and source/static regression | 111 passed, 1 optional skip | `installer19zb.xml` |
| Sale/purchase/branch/ledger and sync regression | 108 passed, 51 optional PG skips | `edits-source19x.xml` |
| Client purchase/edit/capacity and sync owner operations | 45 passed, 16 optional PG skips | `edits-final19zg.xml` |
| Correction, refund/payment and purchase behavior with actual PostgreSQL enabled | 8 passed, zero skips | `documents-pg19zd.xml` |
| Final document baseline/conflict review/purchase-correction suite on SQLite and actual PostgreSQL | 6 passed, zero skips | `document-final-pg19zh.xml` |
| Sync-server schema-v3 compatibility | 38 passed, 18 optional PG skips | `server-protocol19x.xml` |
| Final stale/missing-document and sale/purchase/capacity guards | 29 passed | `final-guards19zi.xml` |
| Frontend | 77 unit tests; cloud and desktop builds passed | npm test/build outputs |

Optional PG skips in broad suites are not counted as concurrency evidence; the focused real-PG runs above provide that evidence. A missing document correction is also retained as waiting for its original rather than recreating a deleted invoice. The final targeted HTTP tests cover missing/stale sale and purchase preconditions without any stock mutation.
