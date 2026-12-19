# External audit re-audit and remediation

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
| C-2 | Partial / release blocker | Installer hash and publisher are rechecked immediately before execution. ProgramData root/update-runner/download ACL and ownership/reparse-point protection still need a cohesive fix and Windows validation. Rechecking alone does not eliminate the filesystem race. |
| H-1 | Fixed | Shared finite/nonnegative billing validation; bounded percent/GST; split amounts validated before writes; underfunded Paid split refused in create/edit. Added aggregate duplicate-product quantity validation to prevent overselling. |
| H-2 | Fixed | Product create/edit and both purchase entry paths check the supplied supplier against the tenant. GST supplier join also scopes both sides by client, protecting legacy invalid references. |
| H-3 | Fixed | Purchase edit authorizes every row and rejects mixed effective branches before stock changes. |
| H-4 | Fixed | `session_applying` reads session state; capture/applier child queries explicitly include voided rows. Snapshot/sweep already set sync-applying state. |
| H-5 | Fixed response boundary | Sync server bounds serialized pull pages to approximately 4 MiB plus a bounded single event/envelope; cursor stops at the last returned event, preserving progress. This fixes the 8 MiB client response stall on the matching server release. Deploy server before relying on it. |
| H-6 | Partial / open integrity work | Independently collected local sale/purchase payments omitted from a correction are retained and a conflict is recorded. Split-payment replacement semantics are preserved. Full document version/base-state conflict detection and immutable payment-value corrections still need a wire-contract design and concurrent-device tests. |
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
| M-4 | Partial / open cloud work | Oversized committed responses retain unknown outcome instead of releasing the key. Cloud-wide idempotency is not enabled: current pending-request ownership assumes one process; distributed lease behavior must be designed/tested before enabling it. |
| M-5 | Fixed | Purchase cost/GST/MRP reject negative/non-finite values; bulk discount/GST bounded to 0..100. Existing valid line calculations retained. |
| M-6 | Fixed missing export; Context GST claim | Sales-history CSV now guards text cells; common report guard strengthened; numeric negatives remain numeric. Existing GST route guard retained. |
| M-7 | Fixed | Recovery issue/expiry derive from the same captured timestamp. |
| M-8 | Fixed source | Worker admin HTML/assets get CSP, frame denial, nosniff and referrer policy. Worker deployment has not been changed. |
| M-9 | Fixed | Strict base64url alphabet and validated decoding in licence/update readers; release verifier copy kept identical. Existing signing algorithms/keys unchanged. |
| M-10 | Context | Production staging enforcement already exists; final artifact inspection still required for a release. |
| M-11 | Open | Persist trusted licence-time/revocation state across file restore through a reviewed DB migration/transaction design; no ad hoc state file added. |
| M-12 | Open parity; Context MFA UI | Sync token/fleet/revocation integration and rate-limit dimensions need an explicit supported-deployment matrix. Required MFA already hides disable. Do not equate Workers licensing-only capability with full Python-server parity. |
| M-13 | Open performance | Integrity pagination rescans the event log. SQL projection/index or a versioned summary is needed; naive keyset on raw events would change distinct-entity/movement semantics. Existing endpoint rate limiting is present. |
| M-14 | Fixed source | Onboarding step shares the agent RLock; no background agent cycle can overlap a state transition. |
| M-15 | Fixed | Backup URL passed without password; password supplied in subprocess environment instead of argv. Provider error redaction still deserves review. |
| M-16 | Fixed targeted defects | Push acknowledgements matched by event UUID; incomplete response never acknowledges missing entries. Movement watermark advances only to selected rows, not a later separate MAX query. Cross-transaction sequence visibility still needs PostgreSQL stress evidence. |
| M-17 | Fixed targeted defects | Applier tombstones/inbox dedup and capture/snapshot/sweep FK lookups explicitly include client scope, including deleted-master tombstone fallback; gateway counts actual streaming bytes and rejects forged Content-Length. |
| M-18 | Fixed source | Synchronous shared submit lock; quantity changes update bill state immediately; scans use functional item updates. Backend also rejects aggregate overselling. Browser interaction regression remains required. |
| M-19 | Partial | Removed Math.random fallback; getRandomValues used where randomUUID unavailable. Persistent retry key storage, extra route coverage and scanner WS authentication transport still need a coherent rollout. |
| M-20 | Fixed | Default updater redirect handler validates every hop and refuses HTTPS-to-HTTP downgrade. Test-injected openers are a trusted testing boundary. |
| M-21 | Open hardening | Verify exact permitted name constraints/path length before machine-root trust. Preserve LAN address compatibility; do not install/remove any CA during source audit. |
| M-22 | Open resource budget; Context retention | Cross-volume DB/program/snapshot capacity accounting still needed. Previous restore databases are deliberately retained recovery copies, not silently deleted. |
| M-23 | Partial / Windows validation open | Config/service/readiness failures now produce nonzero installer exit codes through GetCustomSetupExitCode. Pre-copy service-directory ACL/ownership and log ACL work remains open with C-2. |
| L-1 | Open architecture | Cloud session revocation on logout needs server-side session state/compatibility rollout; signed-cookie expiry alone is not revocation. |
| L-2 | Open | Auth dependency touches/commits the request session. Separate transaction design must account for SQLite test connection sharing and actual session lifecycle. |
| L-4 | Fixed source | Stop application service before pre-upgrade backup; start only PostgreSQL for backup and stop it afterward. Failed backup/snapshot attempts restart service. |
| L-5 | Fixed missing opener flag; Context other claims | Invoice WhatsApp opener now uses noopener/noreferrer. Storefront already used noopener and server-built https wa.me links with digit-only phone numbers. Invoice image configuration already passes the backend raster base64 data-URL validator. Further legacy/imported-data sink hardening can be additive, not a claim that these normal save paths lacked validation. |
| L-6 | Partial | Pending contact lookup cancelled/ignored after phone changes/reset. Branch storage mutation lifecycle review remains. |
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
