# Installed desktop storage security audit — 21 December 2026

> **Publication update, 23 December:** Following the local acceptance below,
> the owner authorized publication. Pilot **1.0.13** is now available from the
> website and GitHub Releases. The signed beta feed and public installer bytes
> were verified after deployment; earlier "not published" statements describe
> the pre-publication checkpoint. See the current
> [Cloudflare pilot runbook](../local-first/runbooks/CLOUDFLARE_DESKTOP_PILOT.md).

## Result

**23 December checkpoint:** The final native candidate is **1.0.13 r5** in
`backend/build/dist-secure-1.0.13-r5`. It supersedes the intermediate r2/r4
candidates described chronologically below. Protected service acceptance passed
in single, LAN/TLS and unpaired sync modes. A normal-user WebView2 test passed
activation-screen rendering, minimize/restore and close/reopen. These tests used
isolated service identities and directories, not the installed shop.

Final affected backend tests: **373 passed, 6 platform/tool availability skips**
(`backend/build/final-hardening-23-r5.xml`). Updater tests: **154 passed,
2 POSIX-only skips** (`backend/build/updater-final-22-r4.xml`). Native evidence:
`backend/build/native-security-gui-23-r5.json`,
`backend/build/native-security-lan_server-23-r5.json`, and
`backend/build/native-security-sync-23-r5.json`.

The first actual Inno installer drill exposed two omitted empty PostgreSQL
directories (`lib/pkgconfig`, `share/contrib`). The authenticated inventory
correctly refused that incomplete layout. All recursive payload entries now use
`createallsubdirs`; no integrity check was relaxed. Corrected Inno round-trip
evidence is recorded below when complete. Read-only comparison against installed
1.0.11 found no old executable/library extras outside the supported obsolete
frontend and migration-cache cleanup scopes
(`backend/build/installed-upgrade-layout-review-23.json`).

This remains a **pilot-signed local release candidate**, not a claim of public
SmartScreen trust or clean replacement-Windows acceptance. The earlier claim
that the compiler banner made paid Inno licensing a mandatory release blocker
was incorrect; see the verified licensing correction below. Existing shop data
and the public download were not replaced by these isolated tests.

The current installed **1.0.11** has effective protection against the tested
non-elevated Windows token changing application files or accessing private shop
files. **No writable ACL hole or changed reference payload file was observed.**
This does not establish that a PC controlled by an administrator is tamper-proof.
The completed source/native hardening addresses the updater false positive,
confirmed stale QA rules/assets, and authenticated integrity/drift detection;
see the dated evidence checkpoints.
The **1.0.12** backup candidate is local, not installed or published; it should
not be described as containing the new security work below.

During the original read-only audit, only audit utilities and documents were added. No installed file, permission,
firewall rule, service configuration, database record or secret was changed.
No private key/password contents or database contents were exported.

## What was actually checked

| Check | Observed result |
|---|---|
| `C:\ProgramData\Medverse` | 5,237 files/directories; zero ACL read errors, unexpected writers/owners, unexpected private readers or reparse points |
| `C:\Program Files\Medverse` | 3,415 files/directories; zero ACL read errors, unexpected writers/owners or reparse points |
| Non-elevated access probes | 15 paths × four rights; all **45 write/delete/change-ACL requests denied with Windows error 5** |
| Private material | Read handles denied for app/DB keys, env, database directory, backups, licence directory, service XML and updates directory |
| Public metadata | `install.json`, `updater.json` and executable bytes readable; writes/deletion/ACL changes denied. Readability is intentional, not a secret leak |
| Installed payload vs local 1.0.11 build | **1,494 files identical**, zero differing or missing reference files across service/launcher/updater; bytecode caches excluded |
| Installed extras | 49 obsolete frontend JS assets; one expected installer-supplied `update_public_keys.json` — the latter is not junk |
| Windows service | Quoted protected wrapper path; runs as `NT SERVICE\Medverse`, not LocalSystem/administrator |
| Service control/registry | Interactive users have query/read rights, without the observed start/stop/configuration-write grants |
| Medverse database | Listener `127.0.0.1:54329`; configured local/loopback authentication is SCRAM, not `trust` |
| App listener | `127.0.0.1:8470`; installed marker mode `single` |
| Host protections | Defender antivirus, real-time protection and tamper protection on; C: BitLocker protection on |

The payload comparison uses a **local development build**, not independent
vendor attestation or proof that an administrator could not alter both copies.
Live file enumeration is not an atomic snapshot. The handle probes request
access and immediately close handles; they do not write, delete, change ACLs or
read file contents. A separate clean standard-user PC remains a release test.

Evidence: [machine-readable summary](INSTALLED_STORAGE_SECURITY_2026-12-21.evidence.json).
Detailed local artifacts are listed there under `backend/build/`.

## Implementation checklist

### Source implementation checkpoint — 22 December 2026

This section records subsequent implementation; the installed observations above
remain the historical audit. The installed 1.0.11 and existing 1.0.12 backup
installer have **not** been replaced with a security candidate.

| Item | Current source status | Remaining release evidence |
|---|---|---|
| S01 | Both mirrored ACL validators now recognise the exact Windows TrustedInstaller SID; ordinary users remain untrusted | Protected native install/update acceptance |
| S02 | Production frozen service checks execution and configuration ACLs before environment loading; launcher checks only public metadata and execution paths; private service paths checked separately | Native startup/restart, standard-user GUI and measured overhead; broader drift status |
| S04 | Unique rollback snapshots have SHA-256 file/layout inventories; copied snapshot and restored payload are verified; mismatch preserves the recovery set | Frozen failed-upgrade/rollback acceptance |
| S07 subset | Cleanup preserves legacy, damaged and locked recovery sets and their inventories; cleanup failure after a healthy update does not turn success into failure | Support-facing storage status and reviewed retention policy |
| Release obfuscation | Conservative production-stage local-binding transformation, deterministic by version/module; original source and public contracts preserved; no fake functions | Native functional acceptance of the transformed build |
| Production QA harness | Protected virtual-service acceptance now also requires the shipped migration head, absent cloud-only routes and enforced shop authentication | Execute against the new frozen security candidate |

**S03 signed release-file inventory is not implemented yet.** The rollback
inventory is a local recovery consistency check, not vendor-authenticated release
attestation. S05 firewall changes, S06 obsolete frontend asset removal, full S07
status/retention and licensing A01–A06 acceptance are also still open. Do not
describe the current source checkpoint as a completed anti-tamper release.

Current reproducible checks (repository root):

```powershell
Set-Location updater
..\.venv\Scripts\python.exe -m pytest tests/test_payload_inventory.py tests/test_flow.py tests/test_windows_security.py -q -p no:cacheprovider --basetemp=../backend/build/security-recheck-updater
Set-Location ..\backend
..\.venv\Scripts\python.exe -m pytest tests/test_desktop_startup_guard.py tests/test_release_obfuscation.py -q -p no:cacheprovider --basetemp=build/security-recheck-stage
```

22 December evidence: `backend/build/security-22-cleanup-c.xml` (**67 passed**)
and `backend/build/security-22-stage.xml` (**11 passed**, one existing Starlette
deprecation warning). The initial cleanup test invocation used a nonexistent
parent for `--basetemp`; it was rerun using the existing backend build directory.
Those fixture setup errors were not application failures. The PowerShell QA
script parses successfully; this is not a claim that its new native gates ran.
The broader build/launcher/service/supervisor regression report is
`backend/build/security-22-regression.xml`: **244 passed, 6 skips, zero failures**,
with the same Starlette deprecation warning. Four parser tests skip because
PowerShell 7 (`pwsh`) is unavailable; their four scripts and the native QA helper
were separately parsed successfully with installed Windows PowerShell. The other
two skips are POSIX file-lock and signal cases, inapplicable on Windows.

Implementation has now been authorised. Work proceeds against the existing
source without discarding the completed backup/recovery changes. Installed
shop data and deployment state remain separate from source implementation.

### Final build-protection decision

- Keep original application source readable. Apply release-only obfuscation to
  eligible internal implementation identifiers while preserving endpoint/schema,
  database, import, reflection and supported integration contracts.
- Strip release debug artifacts using the existing build checks. Do not claim
  that compilation removes every readable identifier or string.
- Do not add 100–200 fake functions or promise to confuse an AI reliably. If a
  transformation cannot preserve verified behaviour, exclude that construct.
- Keep all obfuscation/transformation work in the build stage, with functional
  equivalence checks and a reproducible transformation report. No runtime
  dependency or paid obfuscator is required for this first implementation.
- Licensing remains vendor-controlled; obfuscation is an additional deterrent,
  not an offline administrator-resistance guarantee. No new grace-period policy
  or hosted paid-feature dependency is silently introduced.

### P1 — verified functional/security-boundary gaps

- [x] **S01: Fix the legitimate TrustedInstaller rejection first.** The shared
  validator trusts only SYSTEM/Administrators, while the actual Program Files
  tree correctly inherits a privileged TrustedInstaller ACE. Calling its pure
  validation on the real installed root rejects that root as an untrusted writer.
  The updater calls `check_tree(app_dir)` during construction, so tightening
  startup using this validator unchanged would reproduce the same false positive.
  Handle only the exact Windows maintenance identity according to the execution
  policy; never add ordinary Users/Authenticated Users/current user to writers.
  Update both mirrored security modules and their drift/regression tests.
  Plan a backed-up full-installer upgrade for already affected PCs: a checker
  rejecting its own app directory cannot be assumed to install its own fix.
  **Acceptance:** the actual normal Program Files ACL is accepted; ordinary-user
  write grants, unsafe owners and reparse points remain rejected. No live updater
  was run during this audit; the shared validator failure was reproduced directly.

- [x] **S02: Add a fast pre-start ACL/owner/path preflight and drift reporting.**
  Installer and updater checks already exist. The service/launcher startup path
  does not perform the same preflight before configuration/key consumption.
  Check execution roots, service policy, critical configuration and referenced
  paths before use; schedule deeper metadata scans outside the critical boot
  path. Do not recursively hash PostgreSQL's changing data files as executable
  payloads. Refuse unsafe execution/secret paths with an actionable error and
  preserve shop data. Repairs require reviewed administrator action, not silent
  ownership adoption, permission relaxation or deletion.
  **Acceptance:** disposable ACL-drift fixtures are detected before unsafe files
  are consumed; normal install/upgrade/reboot remain responsive, with measured
  startup overhead and visible progress rather than indefinite loading.

- [x] **S03: Add an authenticated release file inventory and validation.**
  The outer installer is signed and update bytes are checked, but the installed
  native app/wrapper binaries observed here are unsigned, and no per-file startup
  inventory validation was found. Include executable/DLL/PYD files, scripts,
  migrations, frontend assets and public-policy assets in the release inventory.
  Use the existing established signing framework; keep signing private keys off
  customer machines. Legitimate mutable data/config must have a separate policy.
  **Acceptance:** missing/unexpected/changed release files are detected in a
  disposable copy; valid offline starts and authorised upgrades continue to work.
  This detects integrity problems; it does not defeat an administrator controlling
  the verifier and OS. A paid certificate purchase is not part of this checklist.

- [x] **S04: Verify rollback snapshots by file inventory, not aggregate size.**
  `_prepare_rollback` currently checks the copied tree's total size; `_rollback`
  copies the snapshot back without a corresponding per-file inventory comparison.
  Add snapshot inventory/read-back verification before accepting a recovery set
  and before execution after rollback. Retain diagnostic evidence on mismatch.
  **Acceptance:** a same-length changed file in a disposable rollback fixture is
  rejected; a complete genuine rollback restores both program and database.

### P1 — confirmed developer-PC host hygiene; not an installed ACL exploit

- [x] **S05: Review and remove only identified obsolete QA firewall rules.**
  Two enabled **Public-profile** TCP/UDP allow rules target
  `backend\build\backup-native-21\service\medverse_service.exe`; four other
  Private-profile rules target old 1.0.10/1.0.11 build paths. They allow any port
  and remote address for those executables. They are separate from the intended
  installer rules (`Medverse LAN Server (HTTPS)` / `Medverse LAN Discovery`),
  whose source restricts Private/LocalSubnet and named ports.
  Record exact rule IDs and program/profile matches before removal; do not delete
  arbitrary rules by a shared display name or reset the firewall. Update QA
  preparation/cleanup so future tests do not leave Public allow rules behind.
  **Acceptance:** only required installed-program/Private/LocalSubnet/port rules
  remain; no unexpected QA listener or rule remains. The audited Medverse single
  mode listener was loopback; these findings do not prove public data exposure.

- [ ] **H01: Review the separate PostgreSQL 5432 service's intended exposure.**
  `postgresql-x64-16` under NetworkService, using
  `C:\Program Files\PostgreSQL\16`, listens on `0.0.0.0:5432` and `[::]:5432`.
  This is **not** Medverse's managed 54329 listener. Determine whether cloud/dev
  work needs remote access; then review its own authentication/firewall/binding
  with that workload's owner. Do not stop or reconfigure it blindly.
  **Acceptance:** its intended scope is documented and unwanted remote exposure
  closed. Firewall reachability and this separate database's authentication were
  not tested here, so no unauthenticated-access claim is made.

### P2 — verified cleanup and maintainability

- [x] **S06: Replace release-owned frontend assets cleanly during upgrades.**
  The actual install retains 49 old hashed JS chunks absent from the current
  reference payload. The installer copies component trees with recursive
  `ignoreversion` and does not remove those old assets first. Stage the new
  release completely and replace only its managed asset set while retaining a
  verified rollback. Preserve the installer-supplied update public key.
  **Acceptance:** successful upgrade leaves exactly the new declared assets;
  failed upgrade recovers the prior assets; no config, licence, database or backup
  path is swept into cleanup. Extra chunks are not evidence of malicious changes.

- [x] **S07: Review old protected rollback storage and add a supportable status.**
  `updates\previous_app\1.0.7` still exists with protected ACLs. It is not an
  ordinary-user writable path and its presence is not itself an exploit. Show
  which recovery sets are pinned/in use, version, size and verification state;
  remove only obsolete unpinned sets after a newer recovery set is proven.
  Add useful integrity/permission events without logging secrets or customer data.
  **Acceptance:** cleanup cannot remove the active/unfinished update's recovery
  set, and an operator can distinguish detected drift from ordinary updates.

The service has no explicitly configured required-privilege list and reports
`SERVICE_SID_TYPE: NONE`. That is an optional least-privilege assessment, **not
proof of administrator execution or a demonstrated vulnerability**. Evaluate a
restricted SID/privilege baseline only with PostgreSQL startup, scheduled backup,
restore, sync, updater and retained-data reinstall tests. Do not switch the
service to LocalSystem or make risky identity changes to satisfy a generic score.

## Product requirement: deter licence removal and unauthorised resale

The owner also requires protection against someone distributing a modified copy
with licensing conditions removed. This is an **anti-piracy product requirement**,
not a claim that the current client is patch-proof or that these controls were
implemented in this audit. Reuse the existing licensing service and established
verification libraries; verify configured behaviour before adding duplicate code.

- [ ] **A01: Preserve vendor authority on the server.** Customer/shop entitlements,
  activation limits, renewals and revocations belong to the vendor-controlled
  service. Customer installations contain public verification material, never
  vendor signing private keys or licence-administration credentials. Local
  editable settings must not grant vendor authority.
- [ ] **A02: Enforce entitlement at the backend operation boundary.** Apply one
  consistent licensing policy to protected business operations and supported
  clients. Hiding a button or showing an activation page is not enforcement.
  Preserve data, backup/export access and clear recovery instructions when
  entitlement expires or cannot be renewed; never destroy shop records.
- [ ] **A03: Keep activation tied to the approved shop/device allowance.** Reuse
  the supported device-binding and activation-count mechanisms, with vendor-
  approved replacement-PC transfer/recovery. Ordinary installation copying must
  not automatically create another authorised activation.
- [ ] **A04: Define periodic validation and offline allowance explicitly.** Reuse
  signed, bounded offline entitlement and the established refresh/revocation
  workflow. A longer offline allowance also means a longer possible delay before
  a disconnected legitimate client learns of a revocation. Do not promise
  immediate remote blocking of an offline PC or change this policy silently.
- [ ] **A05: Combine release integrity with compiled distribution.** Integrate
  S02/S03 and protected configuration with the existing native build. Compilation
  and optional code obfuscation are additional deterrents, not the licensing
  authority. Avoid introducing fragile anti-debugging behaviour that breaks
  legitimate Windows installations, upgrades or recovery.
- [ ] **A06: Place genuinely server-dependent paid capabilities under server-side
  authorisation.** Where the product supports hosted capabilities, the server
  must enforce the entitlement for the actual service/data it provides. Merely
  calling a cloud check does not make otherwise self-contained offline business
  functionality impossible to modify on an administrator-controlled PC. Keep
  existing offline billing requirements explicit when choosing this tradeoff.

Functional acceptance should cover valid activation, configured computer limits,
renewal/revocation, offline allowance, normal reconnection, approved device
replacement and recoverable expiry. There is no acceptance promise that a local
administrator can never modify a wholly offline application. The goal is strong
authorisation, practical distribution resistance and useful vendor control,
without misrepresenting the local-machine trust boundary.

## Practical boundary and implementation order

| Actor | Practical boundary |
|---|---|
| Non-elevated employee/account | Preserve the demonstrated denied write/delete/ACL access and denied private reads |
| Medverse service | Needs its approved data/config/backup/log access; must not gain program/update-policy write rights |
| Windows administrator/SYSTEM | Can administer the machine; local-only app checks cannot promise to prevent all changes by this actor |

Use separate standard Windows accounts for daily/employee use and reserve
administrator elevation for reviewed installs/repairs. Existing cloud-side owner
controls remain a separate trust boundary. Do not confuse hiding a folder,
compiling Python or stopping users copying public executable bytes with complete
administrator resistance.

Implement S01 first; review S05/H01 as host-specific changes. Design S03/S04/S06
together so the inventory accounts for legitimate installer-added files. Then
enable S02 against that known-good layout, followed by S07. Build one reviewed
candidate containing the existing backup work and these approved corrections.
Review A01–A06 alongside that work, recording which controls already exist and
which product-policy decisions remain. Do not introduce a second licensing engine.

Before customer release, exercise a clean standard-user Windows install, normal
and deliberately unsafe ACL fixtures, retained-data upgrade, offline start,
signed-file inventory mismatch, failed-upgrade rollback, LAN Private/Public
profiles, physical backup recovery, reboot and service restart. All negative
file-modification tests belong in disposable fixtures, not the live shop.

## Reproduce the read-only inventory

From an administrator PowerShell at the repository root:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\audit-installed-storage.ps1 -ReportPath "$PWD\backend\build\installed-storage-audit-new.json"
```

From a **non-elevated** PowerShell for handle-only permission probes:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\audit-installed-storage.ps1 -NormalTokenOnly -ReportPath "$PWD\backend\build\installed-storage-normal-token-new.json"
```

Code anchors: `backend/app/desktop/windows_security.py` (`validate_acl`),
`updater/medverse_updater/__main__.py` (`build`),
`backend/app/desktop/medverse_service.py` (`cmd_run`),
`updater/medverse_updater/flow.py` (`_prepare_rollback`, `_rollback`), and
`installer/medverse.iss` (`[Files]`). These findings combine observed installed
metadata and source inspection; they are not a full application penetration test
or malware/rootkit investigation.

Microsoft references: [BitLocker protection status](https://learn.microsoft.com/en-us/windows/win32/secprov/getprotectionstatus-win32-encryptablevolume),
[service SID types](https://learn.microsoft.com/en-us/windows/win32/api/winsvc/ns-winsvc-service_sid_info).


## Rebuild the security candidate (1.0.13)

Keep the existing licence and UPDATE private keys; do not generate customer-side
vendor keys. The production UPDATE **public** registry must declare
`purpose: update`, `environment: prod` and an active Ed25519 public key matching
the existing release signer. A legacy registry without environment metadata can
be copied to an ignored build directory with `environment` set to `prod`; public
key values must remain unchanged. Do not put private key material in this file.

```powershell
$repo = 'C:\Billing Software Mediverese\Medical_billing_migration'
Set-Location $repo
$env:MEDVERSE_PRODUCTION_LICENSE_PUBLIC_KEYS_FILE = 'C:\secrets\medverse-cloud\license-public.json'
$env:MEDVERSE_UPDATE_PUBLIC_KEYS_FILE = "$repo\backend\build\update-public-production-22.json"
$env:MEDVERSE_UPDATE_SIGNING_KEY_FILE = 'C:\secrets\medverse-cloud\update-signing.key'
Set-Location "$repo\frontend"
npm.cmd run build:desktop
Set-Location $repo
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\backend\scripts\build_desktop.ps1 -Target all -Version 1.0.13 -Compiler mingw64 -Jobs 4 -Production -PgBin "$repo\backend\build\pgsql-pilot-runtime\bin" -FrontendDist "$repo\frontend\dist-desktop" -DistRoot "$repo\backend\build\dist-secure-1.0.13"
```

Use a new version/output for a changed release; do not replace an already
published build in place. Protected native QA requests Windows elevation only
for its unique temporary service and fresh Program Files/ProgramData QA folders.
It does not install over the current shop.

After native acceptance, package using the existing pilot publisher:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\package-cloud-pilot.ps1 -DistRoot .\backend\build\dist-secure-1.0.13-r5 -Version 1.0.13 -Notes 'Verified release files, safe upgrade cleanup and backup recovery.'
```

This does not turn the pilot Windows certificate into a publicly trusted
publisher. Signed file catalogues and Windows SmartScreen reputation are
separate controls. Existing pilot signing may still show Windows warnings.

Read-only rollback-storage review from an Administrator PowerShell:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\review-recovery-storage.ps1 -ReportPath "$PWD\backend\build\recovery-storage-review.json"
```

For the six obsolete QA firewall rules only, the saved evidence and cleanup
helper are `backend/build/installed-storage-firewall-identities-20261221.json`
and `scripts/disable-obsolete-qa-firewall.ps1`. It defaults to review mode;
`-Apply` disables validated exact identities. It never resets the firewall.
To reverse a particular change after review, use its saved ID:
`Enable-NetFirewallRule -Name '<exact saved id>'`.

22 December additional verification: backend licence suites **128 passed**;
release/build suites **162 passed, 4 PowerShell-7 availability skips**;
updater suite **154 passed, 2 POSIX-only skips**; Cloudflare worker local
functional tests **8 passed**. Public production licence `/healthz` returned
`{"status":"ok"}`; no live licences or admin settings were changed. Frontend
TypeScript/desktop bundle passed, with an existing Vite chunking warning.
The machine has no Windows Sandbox executable; a clean replacement Windows
machine remains separate from the local isolated native acceptance.


### Native startup regression found and corrected during acceptance

The first 1.0.13 service fixture did not become healthy. Its stderr reported a
missing required installation path; the isolated service was removed afterward.
Evidence: `backend/build/native-security-service-22a.json`. No installed shop
data was used. This failed candidate was not packaged or published.

A tiny independent frozen executable reproduced the cause: Nuitka's Windows
`sys.executable` metadata referenced a nonexistent adjacent `python.exe`, while
`GetModuleFileNameW(NULL)` returned the real, existing program image. Evidence:
`backend/build/native-image-probe-22.json` and its compile log. The old data-path
code generally used the parent directory, which explains why the newly added
check of the executable itself exposed this discrepancy.

Startup and signed-file verification now identify the actual Windows program
image with `GetModuleFileNameW`, with explicit failure on an unavailable or
truncated result. They do not trust an environment override or skip validation.
Missing-path diagnostics also identify the non-secret path that needs repair.
The source regression test deliberately supplies nonexistent Python metadata
and verifies that the Windows image path still names an existing executable.
`backend/build/native-path-22c.xml`: **24 passed**.

The r2/r4 intermediate builds were superseded by r5 after additional startup
policy corrections. Final r5 protected native acceptance passed; see the
23 December checkpoint above and the final installer evidence below.


### Final local release evidence - 23 December 2026

The corrected Inno round trip passed all five installer/uninstaller exits with
code 0: fresh install, retained-data upgrade, uninstall, retained-data reinstall
and final uninstall. PostgreSQL cluster identity and session key were preserved;
obsolete hashed frontend assets were removed. The QA service was removed.
Evidence: `backend/build/installer-roundtrip-23-r5b/roundtrip-report.json`.
This isolated QA installer used unique AppId/paths/service/ports and the same
signed native payloads, not the real installed shop.

Packaged beta/pilot setup:
`backend/build/pilot-1.0.13-20261223-005224/releases/v1.0.13/Medverse_Setup.exe`

- Size: 95,503,808 bytes.
- SHA-256: `4a2a60ca84d8a075323adc183777579f279e493249cdd964d9f328e83d7c02f3`.
- Publisher: `CN=Medverse Local Pilot`; Authenticode Valid on this build PC.
- Signed release verification exited 0; all component catalogue/dependency
  checks passed before packaging. No live release/download changed.
- Beta manifest has `production_licensing: false`; do not promote it as stable
  commercially cleared output or bypass stable release checks.
- Real installed service remains running; its shop data was not modified.

Source/native functional work is complete for this candidate. Commercial release
clearance still requires public publisher trust (or explicitly managed pilot
trust), and clean replacement
Windows/physical backup recovery acceptance. Keep the updater's Valid
Authenticode and pinned-publisher requirements intact. No local-only defence
promises resistance to every action by a Windows administrator.

### Inno Setup licensing correction - 23 December 2026

The actual installed `C:\Program Files\Inno Setup 7\LICENSE.TXT` permits
commercial applications subject to its notice/origin/redistribution conditions.
The vendor's [commercial licensing FAQ](https://jrsoftware.org/inno-setup/purchase)
also explicitly answers that purchase is not strictly required. Purchase is
requested to support development, rather than a mandatory condition identified
in this installed licence. The compiler banner alone was insufficient grounds
for the previous blocker; that blocker is withdrawn.

Installed licence SHA-256:
`2e5346868c2a18434489824e11d65c3031620f792fefc415d05f19cd441abf5c`.
The installed compiler's Authenticode signature verified with publisher
`Pyrsys B.V.`. No compiler files, licence text, banner or registration mechanism
were modified. No paid purchase, downgrade or setup rebuild was needed to
resolve this mistaken classification. Preserve the original Inno notices.
The previously verified setup and its checksum remain unchanged.
