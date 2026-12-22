# Dead-code report verification - 23 December 2026

Reviewed the user-supplied Antigravity report against tracked source, imports,
dynamic media paths, route registration, tests, build generators and runbooks.
The working baseline was `ada5588`. Static lack of a UI caller alone is not
evidence that an API, test fixture, manual tool or data column is disposable.

## Removed after verification

| Finding | Verified action |
| --- | --- |
| Disconnected business-card UI | Removed `MarketingPage.tsx`, `CardTemplates.tsx`, `cardExport.ts` and `marketing.css`; no route/import outside that disconnected group. Retained `marketing/types.ts`, which existing QR/profile tests exercise, and the scanner's live `marketing/qr.ts`. |
| Duplicate supplier screen | Removed `SuppliersPage.tsx`; the current Stockists pane and `/suppliers` compatibility redirect remain. |
| Sales-history route-map entry | Removed its unused lazy declaration/map entry. `SalesPage.tsx` remains live inside `HistoryPage`; no functioning route was removed. |
| Placeholder/admin no-op | Removed the always-empty `step` prop and the Overview role expression that could only render null, updating callers. |
| Old landing-site implementation | Removed eight orphan components and their four unused primitives, including the primitives' private chart helper and imports. Current `ProductTour`, `ScrollStory`, branding/buttons and live sections remain. |
| Old captures and duplicate media | Removed nine old source screenshots, eleven superseded WebM recordings, five unused public screenshots and the `billing` film/poster duplicates. Checked the duplicate bytes against retained `counter` files first. Kept the dynamically referenced current screenshots and all eleven gallery films/posters. |
| Backend helpers/constants | Removed unreferenced `optional_branch_id`, `sees_every_branch`, `OWNER_STATUS_TARGETS`, `DETECTED_TYPES`, onboarding `STATES`, schema `_META`/`parse_payload`, and unused model status tuples. Model columns and runtime state handling remain. |
| Other service helpers | Removed gateway `_float`/`PERIODS`, sync-server `PROJECT_ROOT`/`event_envelope_example`, licence-server `GRACE_RANGE`, and the updater's unused `Verifier` type protocol. Actual Authenticode validation and publisher pinning are unchanged. |
| Unreachable statements | Removed the duplicate `continue` in reminder filtering and the later duplicate admin lockout check. The initial lockout check, attempt accounting and MFA checks remain covered. |
| Static WASM imports | Replaced 22 numbered module files with the two required, byte-identical upstream modules: Argon2 **and BLAKE2b**. The generator exports only the password operations used by this Worker. It retains upstream licensing and refuses an unexpected dependency/export layout. No password parameters or algorithm implementation changed. |
| Obsolete root files | Removed the unreferenced S6b scratch message and scanner guide pointing to a defunct checkout. Current LAN/scanner controls and maintained runbooks remain. |

The exact 42 orphan/duplicate file removals total **16,127,576 bytes**; their
pre-removal paths, sizes and SHA-256 hashes are in the linked evidence JSON.
WASM packaging additionally removes 20 unnecessary module imports; the two
required binaries are renamed for their actual purpose, not rewritten.

## Report suggestions deliberately not applied

| Suggestion | Reason to retain |
| --- | --- |
| Remove 19 backend and 12+ service endpoints without frontend callers | These are registered service contracts, support/ops endpoints or compatibility responses. Absence of a frontend import does not establish absence of external callers. No API endpoint was deleted. |
| Delete retired JSON backup routes | They intentionally return authenticated 410 responses so old clients cannot invoke the destructive legacy import. The replacement Backup & Recovery feature remains intact. |
| Delete `license-server/` because Workers is deployed | Backend integration tests still use its harness. It is also the retained self-hosted implementation; deployment choice does not make the project dead. |
| Delete `contract_map.py` or `is_fingerprint` | These are actively used by contract/security tests. A test-only helper can be useful code. |
| Delete `release_waiting_upgrade` | It has a functional, tested upgrade-recovery purpose. It is currently not called by the live agent; see the separate finding below. Deleting it would discard recovery capability. |
| Drop `Tombstone.deleted_at` / D1 `customers.notes` | Stored schemas and historical audit metadata need explicit migrations and retention decisions. No schema migration or data deletion was authorized by a dead-code classification. |
| Delete `/v1/keys` / keyset verifiers | Public trust-distribution APIs and mirrored verification contracts are not assessed solely through today's desktop caller list. Retained existing verification code and all signing/authentication boundaries. |
| Delete 17 exports / 35 exported types | Several exports are used locally or by tests. An unused export modifier does not make the function dead; TypeScript types add no runtime payload. No blanket public-module-interface churn. |
| Remove MFA-disable UI | The dashboard also supports the self-hosted licence server, where optional MFA is supported. Workers reports MFA required, so the existing condition hides that control. |
| Delete branding PNGs | Retained editable branding source assets; the installer uses their derived icon. No runtime cost justifies discarding source artwork. |
| Delete the three storage/firewall scripts | These are intentional manually invoked audit/recovery tools documented in the storage audit, not functions expected to have runtime callers. |
| Delete historical migration scripts | The two versioned migration helpers are referenced by backend/migration documentation. They are not auto-run, and removing them would break those instructions. |
| Delete the disabled microphone | It is explicitly deferred voice-entry UI, not an accidentally unreferenced function. Kept the existing planned-feature placeholder and isolated voice work. |

## Separate existing findings, not removed as dead code

- `release_waiting_upgrade` has only test callers. `SyncAgent.retry_inbox` does
  not invoke it. This is an upgrade-replay integration question, not permission
  to delete the helper or silently change sync behaviour. Current supported
  schema is still v1; the helper is retained for a reviewed version transition.
- `test_staff_dashboard_is_their_branch_even_without_a_header` fails near this
  machine's local/UTC date boundary: bills are timestamped in UTC while the
  legacy dashboard's today calculation uses server-local date. The **unchanged
  baseline application from `git archive HEAD backend/app` reproduces the same
  `(0, 0.0, 2)` versus `(1, 20.0, 2)` failure**. Baseline evidence:
  `backend/build/dead-code-baseline-failure-23.xml`. This cleanup does not alter
  dashboard accounting/date behaviour or disguise that failure by changing the
  assertion. The remaining focused tests are reported separately.

## Validation and delivery boundary

Results are recorded in [machine-readable evidence](DEAD_CODE_REVIEW_2026-12-23.evidence.json).
Frontend tests and both build modes, website/admin builds, updater tests,
Worker licensing/password interoperability, gateway, sync contract/config and
licence-server checks cover affected areas. The website gallery is exercised
on the local production build at desktop/mobile widths, including all eleven
films, their posters, playback and seeking.

An initial gallery attempt used Python's Windows MIME registry, which served
CSS as `application/x-css`; both original and cleaned builds were unstyled.
That preview-server issue was diagnosed without editing product styles; the
acceptance run uses Vite preview with the correct MIME type.

No local shop records, database columns, published immutable 1.0.13 installer,
live Cloudflare Worker or live website deployment were changed by this cleanup.
These are source changes for the next reviewed build, not a replacement of
already published installer bytes.


### Final results

| Check | Result |
| --- | --- |
| Affected backend suites | 283 passed, 61 environment-dependent skips; the one baseline-confirmed dashboard failure explicitly deselected |
| Frontend tests | 80 passed |
| Frontend cloud and desktop builds | Both passed |
| Website/admin production builds | Both passed |
| Website gallery | All 11 videos play/seek and posters load at 1440 and 390 px; no horizontal overflow or browser errors under Vite preview |
| Worker | 9 passed, including upstream/static Argon2 interoperability at unchanged production parameters |
| Worker packaging | Wrangler dry-run passed, two required WASM modules; no live deploy |
| Updater | 154 passed, 2 POSIX-only skips |
| Gateway | 128 passed |
| Sync contract/config | 16 passed |
| Licence-server admin/CLI | 28 passed; key-generation tests used an isolated directory outside the repo as required by the existing safety policy |
| Source review | No imports target deleted modules; changed Python syntax and Git whitespace checks passed |

Backend skip reasons and all removed file hashes are preserved in the linked
JSON evidence. The dashboard failure remains a genuine pre-existing finding,
not a passing milestone. Historical scratch/setup attempts are not counted as
successful acceptance runs.
