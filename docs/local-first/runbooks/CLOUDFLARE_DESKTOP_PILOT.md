# Mediverese Desktop cloud licensing pilot

> **23 December publication:** Public pilot download and signed beta feed now
> point to **1.0.13**. Release: https://github.com/Shivkasat/Mediverse-Releases/releases/tag/v1.0.13.
> Pages deployment: https://d6de92e1.mediverese.pages.dev; canonical site remains
> https://mediverese.pages.dev. Live desktop/mobile CTA, both signed manifests,
> installation guide and complete public installer SHA-256 were verified.
> This supersedes the historical public-1.0.8 statements below. It remains a
> self-signed publisher pilot, not a stable-channel promotion.
>
> Installer SHA-256: `4a2a60ca84d8a075323adc183777579f279e493249cdd964d9f328e83d7c02f3`.
> Public distribution includes only setup, signed manifest, checksum, customer
> guide, public pilot certificate and reviewed trust script. Source defaults for
> the website download/version are now in `website/src/desktop-release.json`;
> environment overrides in `config.ts` still work. The beta pointer is served
> with `Cache-Control: no-store`. No Worker secrets, cloud customers, local shop
> data or stable-channel policy were changed during publication. Cloud admin
> release-register state was not changed or verified in this publication step;
> that metadata requires the normal MFA session and is separate from the feed.

> **14 December QA continuation:** local 1.0.9 candidate and the approved due-first return settlement are documented in the [release validation record](../testing/RELEASE_VALIDATION_2026-12-13.md). The public pilot remains 1.0.8; this note does not promote the candidate.

Updated 13 December 2026. This runbook covers Windows 1.0.8 and the independent Cloudflare licence service.

## Live services

| Service | Address |
| --- | --- |
| Marketing and downloads | https://mediverese.pages.dev/ |
| Licence admin | https://mediverese-licence.mediverese-licence-worker.workers.dev/admin-ui/ |
| Licence API | https://mediverese-licence.mediverese-licence-worker.workers.dev |
| Installer distribution | https://github.com/Shivkasat/Mediverse-Releases |

Licensing runs on Workers with D1. Customer billing and PostgreSQL run on the customer PC or shop LAN. The licence service continues running when the developer laptop is shut down.

## Administrator access

The username is owner. The initial cloud password is saved outside the repository in C:/secrets/medverse-cloud/owner-login.txt. The owner completed Authenticator enrollment on 13 December 2026.

Sign in with that password and a fresh six-digit Authenticator code. Account allows changing the password. Update the saved password file if you change it. MFA cannot be disabled through this deployment.

A password-only session can access Authenticator setup and its own identity. Customer and licence management require a session verified by MFA.

## Customer installation

1. Add a customer in the cloud admin dashboard.
2. Open the customer and add a shop.
3. In Licences select the customer, shop, plan and term.
4. Create the licence and copy its one-time key.
5. Install the cloud pilot on the test laptop.
6. Enter the key in the activation screen and create local shop owner credentials.
7. Generate a bill and check invoice print preview.
8. With the app open, disconnect internet and open another invoice.
9. Restart offline and check the same bill in History.

The cloud admin and local shop owner are separate accounts.

## Keys and build inputs

Licence signing uses lic-cloud-1. Update signing uses the separate upd-cloud-1 key. Private material is outside the repository under C:/secrets/medverse-cloud. Cloudflare Secrets contains the licence signing JWK, licence key identifier and registry, MFA encryption key and dummy password hash.

The native build uses backend/scripts/build_desktop.ps1 with Target all, Compiler mingw64, Jobs 2, Version 1.0.8, Production, FrontendDist ../frontend/dist-desktop, PgBin build/pgsql-pilot-runtime/bin and DistRoot build/dist-cloud-1.0.8. Set MEDVERSE_PRODUCTION_LICENSE_PUBLIC_KEYS_FILE to C:/secrets/medverse-cloud/license-public.json before the build.

Build the frontend with npm run build:desktop from frontend. Build the admin with VITE_MEDVERSE_DESKTOP_LAUNCH=true and npm run build from admin-dashboard.

In license-worker run npm ci, npm run build:wasm, npx wrangler d1 migrations apply DB --remote, then npx wrangler deploy.

The permanent scripts/package-cloud-pilot.ps1 packages the binaries with the existing pilot Authenticode certificate and separate cloud update key. The original helper used on 13 December remains generated output under backend/build; use the permanent script for subsequent releases. Every published installer requires a new immutable version.

Set MEDVERSE_DESKTOP_LAUNCH_ONLY=1 before packaging this edition. It omits Cloud Sync from new installer choices. Single PC, LAN Server and LAN Client remain available.

The final 1.0.8 installer is backend/build/pilot-1.0.8-20261213-131915/releases/v1.0.8/Medverse_Setup.exe. Its SHA-256 is fe148eb15dc6a474edfc8745f93d99559f68f27c3ddab36fb10abd661dbdca91.

Versions 1.0.6 and 1.0.7 remain immutable older pilots. Use 1.0.8 for new tests. It fixes Cloudflare rejecting the default Python User-Agent, missing bundled PostgreSQL discovery during updater backups and the backup verifier's positional filename argument.

## Password verification

Admin passwords use Argon2id with 64 MiB memory, three iterations and parallelism four. The Worker statically imports WASM modules because runtime WASM compilation is blocked. license-worker/scripts/build-wasm.mjs regenerates that adaptation from the pinned dependency. Its MIT licence is included under vendor.

The live Argon2 benchmark completed successfully. That single request establishes compatibility. Sustained free-tier capacity requires separate measurement.

## Controlled signing test

The pilot uses a self-signed Authenticode certificate. The second test PC must explicitly trust the supplied pilot certificate before updater signature verification accepts it. Keep signature checks enabled. Publicly trusted production signing remains a separate commercial launch requirement.

## Verified checks

- D1 migrations applied remotely.
- Existing desktop verifier accepted the cloud licence token.
- Live owner password accepted, with licence management blocked until MFA.
- Owner MFA enrollment confirmed in D1.
- Live customer, shop and licence creation.
- Live activation and rejection when the device limit is full.
- Live refresh and rejection of reused nonces.
- Live revocation, reinstatement, deactivation and reuse of the freed device slot.
- All admin navigation API endpoints answered successfully.
- Desktop frontend build passed with the offline-query fix.
- Updater tests passed with 110 passed and 2 skipped. The skips concern platform-specific process tests and are not reported as executed.
- Native service, launcher and updater compiled successfully. The compiled PostgreSQL smoke test had zero failed steps.
- The fresh installed Windows service reported version 1.0.6 and database revision 0034.
- The installed application reached Cloudflare and rejected an unknown licence without creating a shop.
- Live administrator navigation passed in Chrome with no browser errors or failed API requests.
- A real source-driven Windows upgrade from 1.0.6 to 1.0.7 completed with verified database backup, signed installer, successful exit and healthy service.
- The final compiled updater completed a real 1.0.7 to 1.0.8 upgrade with exit code zero. It downloaded and verified the public installer, created and verified the database backup, installed the release and confirmed healthy version 1.0.8.
- Installed /api/app-version and /healthz both report 1.0.8. The database revision is 0034.
- The installed activation screen stayed responsive after a browser offline event. No shop was created by that check.
- The public download, version caption and installation guide passed Chrome checks at 1440px and 390px.
- Cloud Worker regression tests passed for device capacity, installed-version tracking, nonce replay and revocation occurring between read and write.

The owner authenticated with a fresh Authenticator code in the normal browser login to register the signed 1.0.8 manifest. This uses the regular admin API.

The additional installed-updater self-copy entry-point check was not executed because its Windows UAC request was cancelled. The compiled updater's real apply/backup/install/health flow passed. Physical second-laptop, LAN, Gmail and printer tests still need the designated test machines. The 1.0.8 installer remains a controlled pilot signed with the test publisher certificate.

## Publishing the next release

1. Build all three native targets with a new version. Keep the shared backend release version consistent.
2. Package and sign with the cloud pilot helper. Preserve the private keys under C:/secrets/medverse-cloud and the publisher certificate. Keep the desktop-only packaging flag enabled.
3. Verify the signed manifest, installer checksum and Windows publisher before publishing.
4. Upload only approved distribution artifacts to a new GitHub release in Shivkasat/Mediverse-Releases. Include the installer, manifest, checksum and test installation instructions. Publish as a prerelease for controlled pilots.
5. Copy the signed channel manifest to website/public/downloads/channels/beta.json and the versioned manifest to website/public/downloads/releases/vVERSION/manifest.json.
6. Add the new installer route in website/public/_redirects, pointing to its immutable GitHub release asset.
7. Set VITE_MEDVERSE_STANDALONE_SITE=true, VITE_MEDVERSE_WINDOWS_DOWNLOAD_URL to the published installer URL and VITE_MEDVERSE_DESKTOP_VERSION to the same version. In website run npm.cmd run build -- --outDir dist-cloudflare, then npx.cmd wrangler pages deploy dist-cloudflare --project-name mediverese --branch main --commit-dirty=true.
8. Register the signed manifest using Releases in the cloud admin. Normal MFA login is required.
9. Test the real native updater, installed application health and data preservation before calling the pilot ready.

Code changes alone do not advertise an update. The signed beta channel manifest must point to a newer published version. Do not overwrite a published installer or reuse its version number.

The previous installed data and backups were copied and verified file-by-file before reset. The archive is C:/Billing Software Mediverese/Mediverese-Test-Backups/installed-20261213-113514 and has restricted Windows permissions. It is outside generated build output so later build cleanup cannot erase it. The fresh-install check found no shop or activation. Cloud acceptance-test records were removed separately.

## Quotas and recovery

The deployment has not enabled a paid Cloudflare plan or R2. Review the account plan and usage in the dashboard before commercial launch. Free quota exhaustion can make activation and refresh unavailable. Existing valid desktop tokens retain their configured offline allowance. An outage does not issue an activation or extend an expired licence.

Daily cleanup deletes expired admin sessions, nonce records older than three days and denied-request records older than thirty days, with bounded deletion batches. Administrator audit and successful device activity are retained. Review their storage growth before scaling.

Export D1 before changes using Wrangler d1 export with --remote and a secure --output path. Keep exports outside Git and public artifacts. Securely preserve the local secret directory for key and MFA recovery.

A live D1 export was saved under C:/secrets/medverse-cloud/d1-backup-20261213-130923.sql. The secret directory is restricted to the owner, SYSTEM and administrators.

Record second-laptop installation, physical printing, LAN counters, Gmail on another PC, update rollback and backup restoration only after performing those actions.

## Repository source of truth and today's deployment inventory

This is the single operator handover for the 13 December 2026 launch. It documents the desktop licensing deployment, not deployment of the separate full SaaS billing application. Do not publish this internal document as a customer guide.

| Component | Reproducible source in this repository | Generated output / external state |
| --- | --- | --- |
| Marketing website | `website/src`, `website/public`, package manifest and lockfile | `website/dist-cloudflare`; Cloudflare Pages project `mediverese` |
| Active homepage walkthrough / download CTA | `website/src/components/ProductTour.tsx`, `website/src/config.ts` | Build-time Vite variables below; changing the old Hero component alone does not change the active hero |
| Product videos and screenshots | `website/public/product/` | Copied to the published site during build |
| Customer guide, signed update feeds and public certificate | `website/public/downloads/`, `website/public/_redirects` | Public static assets; never place owner credentials or admin instructions here |
| Licence Worker | `license-worker/src`, `scripts/build-wasm.mjs`, `vendor`, package lock and `wrangler.jsonc` | Worker `mediverese-licence`; static hash WASM required on Workers |
| Database schema | `license-worker/migrations/` | D1 database `mediverese-licence`, ID `bacf2031-1b86-436b-9afa-acd6b5a03994`; live data is not in Git |
| Owner admin UI | `admin-dashboard/src` and package lock | `admin-dashboard/dist`, bundled by the Worker ASSETS binding |
| Windows app and installer | `backend`, `frontend`, `installer`, `updater`, `release` | Ignored native binaries, runtime and release artifacts under `backend/build` |
| Packaging procedure | `scripts/package-cloud-pilot.ps1` | Requires external signing material and tools; no private key is embedded in this script |
| Distribution | Public `Shivkasat/Mediverse-Releases` repository | Installer releases are external distribution assets, not source-code backups |

The corrected customer guide removes the owner admin URL and customer/shop/key management instructions. It tells customers to obtain a shop licence from support. The production Pages deployment for this correction is `https://c3c00d49.mediverese.pages.dev`; the stable address remains `https://mediverese.pages.dev`. The stable guide was fetched after deployment and checked for removal of the admin link. Earlier release-attached guide copies were not audited or rewritten by that website-only correction; review them separately before distributing them. An admin URL is not an authentication secret; its removal does not replace password, MFA or authorization.

At the original handover, the source files existed only in the local working tree. The subsequent review stages this source and documentation together for GitHub; verify the actual commit and remote branch rather than treating presence on disk as a completed backup. Generated build folders are intentionally ignored. Preserve the required external state below before wiping or migrating the machine.

## Rebuild and redeploy the current website and licence service

Run commands in PowerShell. Substitute your checkout path. Use the existing Cloudflare account for a normal redeployment; a different account requires a new database binding and secret provisioning first.

```powershell
$repo = 'C:\Billing Software Mediverese\Medical_billing_migration'
Set-Location "$repo\website"
npm.cmd ci
if ($LASTEXITCODE) { throw 'Website dependencies failed' }
$env:VITE_MEDVERSE_STANDALONE_SITE = 'true'
$env:VITE_MEDVERSE_WINDOWS_DOWNLOAD_URL = 'https://github.com/Shivkasat/Mediverse-Releases/releases/download/v1.0.8/Medverse_Setup.exe'
$env:VITE_MEDVERSE_DESKTOP_VERSION = '1.0.8'
npm.cmd run build -- --outDir dist-cloudflare
if ($LASTEXITCODE) { throw 'Website build failed' }
npx.cmd wrangler pages deploy dist-cloudflare --project-name mediverese --branch main --commit-dirty=true
if ($LASTEXITCODE) { throw 'Pages deployment failed' }
```

Pages currently has no Git connection: pushing source to GitHub does not publish the website automatically. Vite variables must be supplied again on a new build machine. The production website can be moved independently of the licence service.

```powershell
Set-Location "$repo\admin-dashboard"
npm.cmd ci
if ($LASTEXITCODE) { throw 'Admin dependencies failed' }
$env:VITE_MEDVERSE_DESKTOP_LAUNCH = 'true'
npm.cmd run build
if ($LASTEXITCODE) { throw 'Admin build failed' }
Set-Location "$repo\license-worker"
npm.cmd ci
if ($LASTEXITCODE) { throw 'Worker dependencies failed' }
npm.cmd run build:wasm
if ($LASTEXITCODE) { throw 'Static WASM generation failed' }
npm.cmd test
if ($LASTEXITCODE) { throw 'Worker regression tests failed' }
npx.cmd wrangler d1 migrations apply DB --remote
if ($LASTEXITCODE) { throw 'D1 migrations failed' }
npx.cmd wrangler deploy
if ($LASTEXITCODE) { throw 'Worker deployment failed' }
```

Authenticate Wrangler with the intended account before deploying. The deployed account ID is `65ff867c83d83327109e22a91bc3950e`. Current rate-limit bindings, ASSETS, DB, cron and hostname configuration are in `license-worker/wrangler.jsonc`. Retain them when migrating; copying only `src/index.mjs` is insufficient. Export D1 before applying any future schema changes. A normal redeploy retains existing Worker secrets; a newly created Worker does not inherit them.

## Rebuild a new Windows installer

Use a Windows build machine with the project's Python dependencies, Node, the configured Nuitka/MinGW build toolchain, Inno Setup, Windows signing tools, WinSW, the PostgreSQL runtime and an available signing certificate with its private key. Follow `backend/scripts/build_desktop.ps1` and `release/README.md` for tool prerequisites. The repository alone does not contain these external binaries or signing credentials.

```powershell
Set-Location "$repo\frontend"
npm.cmd ci
if ($LASTEXITCODE) { throw 'Frontend dependencies failed' }
npm.cmd run build:desktop
if ($LASTEXITCODE) { throw 'Desktop frontend failed' }
Set-Location "$repo\backend"
$releaseVersion = '1.0.9' # example next version; never overwrite published 1.0.8
$env:MEDVERSE_PRODUCTION_LICENSE_PUBLIC_KEYS_FILE = 'C:\secrets\medverse-cloud\license-public.json'
.\scripts\build_desktop.ps1 -Target all -Compiler mingw64 -Jobs 2 -Version $releaseVersion -Production -FrontendDist ../frontend/dist-desktop -PgBin build/pgsql-pilot-runtime/bin -DistRoot "build/dist-cloud-$releaseVersion"
if ($LASTEXITCODE) { throw 'Native build failed' }
Set-Location $repo
.\scripts\package-cloud-pilot.ps1 -Version $releaseVersion -DistRoot "$repo\backend\build\dist-cloud-$releaseVersion" -Notes 'Describe the actual release changes'
```

Keep `backend/app/version.py`, native build version and displayed website version consistent. The helper accepts SecretsDirectory, PublisherThumbprint, WinSw, LicenseServerUrl and UpdateBaseUrl overrides for another build machine or migration. Its default DistRoot is the historical 1.0.8 location, so always pass the new version's DistRoot explicitly. Syntax was checked after moving the helper into source; the relocated helper has not itself packaged a new release. The successful 1.0.8 artifact was made with its original generated predecessor.

After packaging, follow Publishing the next release above: GitHub artifacts, signed beta feed, redirect, website rebuild and normal MFA release registration are separate necessary steps. Building or running `/UPGRADE` on an old setup does not compile changed source or publish a newer update. Beta remains a controlled pilot; the release report's `production_licensing:false` metadata must not be manually changed to claim stable readiness.

## External secrets and state required for recovery

Keep these in an encrypted, access-controlled backup outside Git and outside the public website. Cloudflare secret values cannot be recovered simply by exporting the Worker source.

| Item | Existing location / purpose | Migration consequence |
| --- | --- | --- |
| Worker secret bundle | `C:/secrets/medverse-cloud/worker-secrets.json` | Restore securely to the destination Worker; do not print its contents |
| `LICENCE_SIGNING_JWK` | Worker secret; same secure bundle | Must match the public key already trusted by installed desktops |
| `LICENCE_KEY_ID`, `LICENCE_PUBLIC_KEYS` | Worker secret bindings | Preserve the key identifier and production public registry |
| `ADMIN_MFA_KEY` | Worker secret | Required to decrypt the existing D1 owner MFA secret; changing it silently breaks login |
| `ADMIN_DUMMY_HASH` | Worker secret | Required for password verification behavior; retain configured Argon2 parameters |
| Update private key | `C:/secrets/medverse-cloud/update-signing.key` | Must match installed updaters' trusted public registry |
| Public registries | `license-public.json`, `update-public.json` in the secure directory; update registry also `license-worker/update-public.json` | Public keys are safe in source; private counterparts are not |
| Windows publisher certificate plus private key | Original user's Windows CurrentUser/My certificate store, thumbprint above | Export encrypted PFX securely before replacing machine; `.cer` in the website has no private key and cannot sign builds |
| Owner credentials | `C:/secrets/medverse-cloud/owner-login.txt` and user's Authenticator | Preserve separately; never seed a privileged session to bypass MFA |
| D1 export | `C:/secrets/medverse-cloud/d1-backup-20261213-130923.sql` | Includes sensitive customer, device and admin state; export again at cutover because this is an earlier snapshot |
| Old installed shop archive | `C:/Billing Software Mediverese/Mediverese-Test-Backups/installed-20261213-113514` | Separate from licence D1; preserve only if the historical shop data is needed |

Example export and restore commands, run from `license-worker` after selecting the intended account/configuration:

```powershell
$backupFile = "C:\secrets\medverse-cloud\d1-backup-$(Get-Date -Format yyyyMMdd-HHmmss).sql"
npx.cmd wrangler d1 export DB --remote --output $backupFile
if ($LASTEXITCODE) { throw 'D1 export failed' }
# On the DESTINATION account, use a separate config with its new D1 ID.
# Import into an EMPTY destination database; never run against the current live DB.
# npx.cmd wrangler d1 execute DB --remote --file $backupFile --config wrangler.destination.jsonc
# Restore secrets from the secure bundle, targeting that destination configuration:
# npx.cmd wrangler secret bulk 'C:\secrets\medverse-cloud\worker-secrets.json' --config wrangler.destination.jsonc
```

Check the imported migration ledger before applying migrations: a full D1 export can already contain it. Do not blindly run initial CREATE TABLE scripts twice. In a new environment, keep the old database online and read-only for final comparison until acceptance checks pass.

## Migration to another Cloudflare account or provider

1. Preserve source in Git and separately back up secrets, private signing keys, publisher certificate and a fresh D1 export. Record installed desktop licence URL, update base URL and trusted keys. Keep the old endpoints available through the transition.
2. Pause owner management and desktop activation/refresh writes during the final export/import cutover. Copying the database while both services keep writing can lose activations, revocations or nonce state. Use a maintenance response rather than issuing licences on an old snapshot.
3. For another Cloudflare account, create a destination D1 database and separate Wrangler config; change account/database IDs and Worker name as needed. Import into the empty destination, restore secrets, rebuild the admin assets and deploy. Keep existing signing identities and the MFA encryption key.
4. For another provider, the Worker is NOT a drop-in Node server: port D1 prepared statements/batches, SQLite triggers and atomic device-capacity/revocation guards, rate-limit bindings, ASSETS routing, scheduled cleanup and static WASM imports. Preserve token canonicalization, Ed25519 domains, hashes, nonce uniqueness, Argon2 password verification, AES-GCM MFA encryption and authorization behavior. The older Python `license-server/` is a separate implementation/schema; do not point it at the D1 dump and assume compatibility.
5. Rebuild the website on the new host, preserving public product assets, signed feeds and installer routes. `_redirects` is Cloudflare-specific; configure equivalent redirects on the destination host. Keep owner admin links out of public pages. GitHub release URLs can remain unchanged if keeping that distribution repo.
6. Existing installed desktops keep their original licence and update URLs. Changing a new installer does not change existing installations. A future custom domain helps only once clients use it; an account's `workers.dev`/`pages.dev` hostname cannot simply be reassigned to another provider. Keep the old endpoints serving/proxying during transition or deliver a verified client configuration/update migration before shutting them down. Changing keys needs an explicit signed key-rotation/trust rollout, not just a new random key.
7. On the destination verify normal owner password+MFA login, existing customer/device state, activation, full capacity rejection, refresh/replay denial, revoke/reinstate, deactivation/slot reuse, signed keyset compatibility and update manifest verification. Then test a real old-client-to-new-client upgrade with backup and data preservation plus a fresh second-PC install. Do not declare migration complete from a healthy homepage alone.
8. Switch traffic, monitor failures and retain the old snapshot and configuration for rollback. Rollback must account for writes made after cutover; blindly restoring the pre-cutover DB would discard those changes. Test restoration before removing the previous service.

## Getting this work into GitHub

The 13 December pre-push review passed 269 selected backend tests (shop settings, health/version and sales executive flows), 110 updater tests with two platform skips, three Worker regression tests, and frontend/admin production builds. The website production build passed during the guide correction. The 22 static WASM modules regenerated without source differences. Referenced homepage screenshots, films and posters exist; beta and versioned 1.0.8 manifests match. Staged-file checks found no private-key blocks, matching GitHub tokens, credential artifact filenames, ignored build folders or oversized Git assets. These checks are not a full commercial security audit or physical second-PC acceptance test.

Website source, Worker, migrations, vendor WASM, admin source, public download metadata and this runbook belong in the actual source repository. Build output, `node_modules`, `.wrangler`, `.env`, database exports, passwords, PFX and private keys do not. The review includes the newly added website and Worker files in the same source commit; confirm they are present when cloning a new build machine. Review `git status --short` and the full staged diff before pushing. Do not run a blanket `git clean` or wipe `backend/build` until required signing/build inputs and historical evidence have been secured. A separate release repository is not a backup of these source changes.

## Marketing films: approved continuous camera edition

On 13 December the owner approved the continuous camera billing film and requested the same design for all existing gallery modules. The site presents that Billing film once, followed by Dashboard, Inventory, Purchases, Reports, Bulk print, History, Ledger, Expenses, Reminders and Storefront. The approved Billing film is 22 seconds; the other films are about 15–21 seconds. They use actual sample-shop recordings, 1920x1080 at 30fps, warm cream/deep green typography and original synthesized music. Settings/entry/preview recordings do not demonstrate successful sends, saves or physical printing.

Reproducible film scripts, pinned Python dependencies, source recordings and cut metadata are in `website/tools/`; start with `website/tools/README.md`. Public reviewed MP4s/posters remain under `website/public/product/films/`. Large intermediate renders stay ignored under `backend/build/marketing-capture/locked-gallery`. Original pre-replacement public films were backed up to `C:/Billing Software Mediverese/Mediverese-Test-Backups/marketing-films-20261213-144617`.

The gallery removes the duplicate Billing picker entry while preserving both historical `counter.mp4` and `billing.mp4` URLs. Video/poster requests include edition `classic-20261213` to avoid stale browser media. This marketing update does not change the installer or desktop version. Validate all eleven entries on the preview and production URLs with `website/tools/check-product-gallery.cjs` after redeploying Pages using the website commands above.

Before production publishing, all eleven films passed playback, seeking, poster loading and Full HD dimension checks in Chrome at both 1440px and 390px on `https://gallery-classic-preview.mediverese.pages.dev/`. The build and Python syntax checks passed. Each output fully decoded in FFmpeg without errors, each module's proof sheet was visually reviewed, and the website had no horizontal overflow or browser exceptions. `website/tools/gallery-manifest.json` records the published film hashes for migration and asset verification.

The final approved closing CTA uses an oversized uppercase MEDIVERESE wordmark in responsive Hanken Grotesk, translucent grey-green over a smooth green-to-charcoal background. The footer continues the same charcoal colour. Its CTA-to-wordmark margin is `clamp(2.5rem, 4.5vw, 5rem)`. This replaces the rejected serif/black treatment. Source is `website/src/components/FinalCta.tsx` and `.closing-wordmark` in `website/src/index.css`. It is decorative (`aria-hidden`) and does not intercept pointer events. Chrome checks at 1440px and 390px confirmed it fits without horizontal overflow and the Experience button still opens the demo dialog. The final spacing preview was `https://889cacf5.mediverese.pages.dev/`, also aliased at `https://closing-wordmark-preview.mediverese.pages.dev/`.
