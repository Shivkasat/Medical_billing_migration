# Medverse Windows desktop pilot runbook

Updated on 5 December 2026. Start here for the Windows desktop pilot, its licence dashboard, build and upgrade steps, recovery, troubleshooting and cloud handoff. The main runbook records the **1.0.1** pilot. The newer **1.0.2 Gmail test build**, its installer and Google configuration are in the [Gmail integration guide](../../cloud-saas/GMAIL_INTEGRATION.md).

For an AI or developer taking over, point them to this file and state the task. The desktop app uses `backend`, `frontend` and `installer`; the separate licence service uses `license-server` and `admin-dashboard`; packaging uses `release` and `updater`. Verify commands against the current checkout. The hosted billing SaaS is a separate deployment.

## Build produced

| Item | Location or value |
| --- | --- |
| Repository | `C:\Billing Software Mediverese\Medical_billing_migration` |
| Installer | `backend\build\pilot-1.0.1-20261205-210432\releases\v1.0.1\Medverse_Setup.exe` |
| Signed manifest | `backend\build\pilot-1.0.1-20261205-210432\releases\v1.0.1\manifest.json` |
| Release report | `backend\build\pilot-1.0.1-20261205-210432\release_report.json` |
| Native smoke-test report | `backend\build\smoke-report.txt` |
| Packaging log | `backend\build\pilot-1.0.1-packaging.log` |
| Size | 94,165,728 bytes |
| SHA-256 | `07ed10ca38e094b3567599207820612d269e949e5e49f3a54f77118c62a3e2d0` |
| App version and database head | `1.0.1` and `0027` |

The installer includes the desktop launcher, billing service, updater, PostgreSQL 16 runtime and WinSW. It is timestamped and signed with a self-signed Windows pilot certificate trusted in the build user's certificate store. The update manifest has a separate Ed25519 test signature.

## What runs where

| Component | Local pilot | Customer deployment |
| --- | --- | --- |
| Billing app and Windows service `Medverse` | Single PC `http://127.0.0.1:8470`; LAN Server `https://127.0.0.1:8443` on the host PC | Desktop PC |
| Shop database | Private PostgreSQL at `127.0.0.1:54329` under `C:\ProgramData\Medverse` | Desktop PC in Single PC mode |
| Licence API and owner dashboard | `http://127.0.0.1:8480`, with dashboard at `/admin-ui/` | Hosted licence service and dashboard behind HTTPS |
| Licence server database | Separate PostgreSQL cluster bound to `127.0.0.1:58480` | Hosted PostgreSQL for the licence service |
| Update feed | Installer configured for `https://localhost:8843`. No live feed was tested. | Hosted HTTPS download feed with signed manifests and installers |

The licence service handles activation, device seats and periodic checks. Billing records stay in the shop database in Single PC mode. In the **licence dashboard**, **Revoke** applies to the shop licence, **Reinstate** restores it, and **Deactivate** applies to one computer. The desktop checks by default every 24 hours. It blocks new billing writes when a successful check reports revocation and keeps existing records readable. An offline PC follows the signed grace window until it connects or the grace expires. A deactivated PC can activate again with a valid key and an available seat.

The older cloud Super Admin manages the SaaS application. Use the licence dashboard for desktop licence and device controls.

## Run the pilot

1. Check the licence service before trying to start it.

   ```powershell
   curl.exe -fsS --max-time 4 http://127.0.0.1:8480/healthz
   ```

   A response with `"status":"ok"` means the server is ready. Open [Medverse Admin](http://127.0.0.1:8480/admin-ui/) and sign in as `owner` using `%LOCALAPPDATA%\MedversePilot\owner-password.txt`.

2. For a fresh pilot installation, run the current `Medverse_Setup.exe`. Select **Single PC** for one laptop or **LAN Server** if other shop PCs need to connect. Open the desktop shortcut or the Start menu entry. In the licence dashboard create or select the customer and shop, then use **Licences → New licence → Create licence**. Copy the one-time `MVLK-...` value and enter it on the desktop activation screen. Set the shop owner's username and password there. This pilot EXE's loopback licence URL requires the licence API on the same PC.

   Setup treats a PC with an existing install marker as an upgrade and keeps that shop's credentials and records. Check for existing data before using the permanent reset documented below.

3. For an existing shop, close the desktop app and run the new Setup over the existing installation. Use `/UPGRADE` to explicitly require an existing installation. Setup stops the service, replaces program files and starts the service again. Keep `C:\ProgramData\Medverse` to preserve credentials, licence, bills, backups and configuration. After **Finish**, open Medverse via Windows Search or the desktop shortcut. This laptop also has a per-user **Medverse LAN** shortcut for `8443`.

   From the repo root, this runs the 1.0.1 upgrade with an explicit log path:

   ```powershell
   $setup = (Resolve-Path 'backend/build/pilot-1.0.1-20261205-210432/releases/v1.0.1/Medverse_Setup.exe').Path
   $setupLog = Join-Path $env:TEMP 'Medverse-1.0.1-upgrade.log'
   Start-Process -FilePath $setup -ArgumentList '/UPGRADE', "/LOG=`"$setupLog`"" -Wait
   sc.exe query Medverse
   ```

The licence dashboard account is `owner`. Its password was changed and the new login verified directly against the local API. The desktop shop owner chooses a separate login on first activation. A customer/shop entry in the licence dashboard tracks licensing, and an `MVLK-...` key activates the desktop installation. For a dashboard password copy that removes trailing newlines, use:

```powershell
(Get-Content "$env:LOCALAPPDATA\MedversePilot\owner-password.txt" -Raw).Trim() | Set-Clipboard
```

### Restart the licence service after a reboot

Run this only if the health check fails. It reuses the existing pilot database, keys and users.

```powershell
$repo = 'C:\Billing Software Mediverese\Medical_billing_migration'
$pilotDir = Join-Path $env:LOCALAPPDATA 'MedversePilot'
$pgCtl = Join-Path $repo 'backend\build\pgsql-pilot-runtime\bin\pg_ctl.exe'

& $pgCtl -D "$pilotDir\license-pg" status
if ($LASTEXITCODE -ne 0) {
    & $pgCtl -D "$pilotDir\license-pg" -l "$pilotDir\postgres.log" -o '-h 127.0.0.1 -p 58480' -w start
    if ($LASTEXITCODE -ne 0) { throw 'Pilot PostgreSQL failed to start.' }
}

$dbPassword = (Get-Content "$pilotDir\postgres-password.txt" -Raw).Trim()
$env:LICENSE_ENV = 'dev'
$encodedPassword = [Uri]::EscapeDataString($dbPassword)
$env:LICENSE_DATABASE_URL = "postgresql+psycopg2://medverse_pilot:${encodedPassword}@127.0.0.1:58480/postgres"
$env:LICENSE_SIGNER = 'env'
$env:LICENSE_KEY_ID = 'lic-dev-2'
$env:LICENSE_SIGNING_KEY_FILE = 'C:\secrets\medverse\lic-dev-2.private'
$env:LICENSE_ADMIN_UI_DIR = "$repo\admin-dashboard\dist"
Set-Location "$repo\license-server"
& "$repo\.venv\Scripts\python.exe" -m license_server
```

Keep that PowerShell window open. The initial database setup used `license_server.cli migrate` and `license_server.cli create-admin --username owner`. Those steps have already run for the existing pilot database. [Licence server README](../../../license-server/README.md)

After changing licence server Python code, reload the API even if `/healthz` already answers. Find its listener with `Get-NetTCPConnection -LocalPort 8480 -State Listen`, verify the PID belongs to the pilot licence server, stop that process and run the commands above. Keep its database running. After the recovery API update, `POST /admin/v1/devices/{device_id}/owner-recovery` returns `401` without an admin session. A generic `404` means the route is missing from the running API. When dashboard React code changes, rebuild `admin-dashboard/dist` and refresh the dashboard.

## Rebuild the Windows executables

### Build the QR and barcode scanner pilot

The test-signed **1.0.3** installer is `backend/build/pilot-1.0.3-20261206-125727/releases/v1.0.3/Medverse_Setup.exe`. SHA-256 is `bdbb608eee95afade2908efadbb307d057ec6752cfdf281abdccaa4707f8eb12`. SignTool, the signed release manifest, fresh native smoke test and a disposable PostgreSQL upgrade from `0028` to `0029` passed. Physical phone pairing and a live shop upgrade remain manual checks.

Run these commands in PowerShell on the Windows build PC. Set `$version` to an unused version for each later release. The commands assume the existing `backend/build/pgsql-pilot-runtime` and `backend/build/package-local-pilot.ps1`. Those are local build inputs in an ignored directory. For a clean checkout, restore the verified PostgreSQL runtime and the local packaging helper from the build PC or use the release CLI under **Package and sign** below. Keep the pilot signing material outside Git.

```powershell
Set-Location 'C:\Billing Software Mediverese\Medical_billing_migration'
$version = '1.0.3'

npm.cmd --prefix frontend ci
if ($LASTEXITCODE) { throw 'Frontend dependencies failed to install.' }
npm.cmd --prefix frontend run build:desktop
if ($LASTEXITCODE) { throw 'Desktop frontend build failed.' }

$pgBin = (Resolve-Path 'backend/build/pgsql-pilot-runtime/bin').Path
powershell.exe -NoProfile -ExecutionPolicy Bypass -File backend/scripts/build_desktop.ps1 `
  -Target all -Compiler mingw64 -Jobs 2 -Version $version `
  -FrontendDist '../frontend/dist-desktop' -PgBin $pgBin -DistRoot "build/dist-$version"
if ($LASTEXITCODE) { throw 'Native build or smoke test failed.' }

powershell.exe -NoProfile -ExecutionPolicy Bypass -File backend/build/package-local-pilot.ps1 `
  -Version $version -DistRoot "backend/build/dist-$version" `
  -Notes 'Mobile QR and barcode scanner pilot.'
if ($LASTEXITCODE) { throw 'Installer packaging failed.' }

$setup = Get-ChildItem "backend/build/pilot-$version-*/releases/v$version/Medverse_Setup.exe" -File |
  Sort-Object LastWriteTime -Descending | Select-Object -First 1 -ExpandProperty FullName
if (!$setup) { throw 'Installer missing.' }
Get-FileHash -Algorithm SHA256 -LiteralPath $setup
& 'C:\Program Files (x86)\Windows Kits\10\bin\10.0.19041.0\x64\signtool.exe' verify /pa $setup
if ($LASTEXITCODE) { throw 'Installer signature verification failed.' }
```

Keep `$setup` in the same PowerShell session. When ready to upgrade, close the desktop window and run `Start-Process -FilePath $setup -ArgumentList '/UPGRADE' -Wait`. For 1.0.3 the installed desktop service applies the scanner migration `0029`, which follows `0028`. Test mobile pairing and camera scanning with a physical phone after installing. In LAN mode use the LAN HTTPS address and follow the existing LAN certificate workflow on the phone.

The successful toolchain was 64-bit Python 3.12, Node/npm, Nuitka 4.2.2, Nuitka's MinGW GCC 15.2.0, Inno Setup 7.1.1, Windows SDK SignTool, PostgreSQL 16.16 ZIP binaries and `C:\Tools\WinSW-x64.exe`. Use **two compiler jobs** on this laptop. The earlier 12-job run was interrupted when the laptop hung. The successful rebuild reused Nuitka's compiler cache.

The PostgreSQL runtime folder used for packaging was `backend\build\pgsql-pilot-runtime`. It was copied from the checksum-verified EDB ZIP with `bin`, `lib`, `share` and the server and command-line tools licence notices. Confirm `bin\initdb.exe`, `bin\pg_ctl.exe` and `bin\postgres.exe` are executable files. [EDB PostgreSQL binaries](https://www.enterprisedb.com/download-postgresql-binaries)

From the repository root in PowerShell:

```powershell
Push-Location frontend
npm.cmd run build:desktop
Pop-Location

Push-Location admin-dashboard
npm.cmd run build
Pop-Location

Push-Location backend
$pgBin = (Resolve-Path 'build\pgsql-pilot-runtime\bin').Path
powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts/build_desktop.ps1 `
  -Target all -Compiler mingw64 -Jobs 2 -Version 1.0.1 `
  -FrontendDist '../frontend/dist-desktop' -PgBin $pgBin -DistRoot build/dist-1.0.1
Pop-Location
```

Run `npm.cmd ci` in either frontend project first if its dependencies are missing. The build script creates its own `backend\build\venv`, stages a desktop copy of the source, strips cloud admin routes from that copy, compiles the service, launcher and updater, and checks all three outputs under the requested `-DistRoot`. It copies the desktop frontend and Alembic migrations alongside the service. Passing `-PgBin` runs the isolated PostgreSQL smoke test. Keep the runtime, packaging helper and OCI bundle before any cleanup. `-Clean` deletes the entire generated `backend\build` directory.

If only one target failed, rerun that target with `-Target service`, `-Target launcher` or `-Target updater`. Keep `-FrontendDist` and `-PgBin` when rebuilding the service. Keep the completed `dist` folders and compiler cache. The preview must run from its own staging directory, because a process whose working directory is `backend\build\stage` can lock the folder during rebuilds.

### Package and sign

The local pilot used `backend\build\package-local-pilot.ps1`, a machine-specific helper in the generated build folder. It copies packaging inputs into a scratch directory, supplies the pilot update public key there, exports a temporary password-protected PFX, runs the release builder with the three prebuilt binaries, verifies the result, then removes the temporary PFX. The source checkout's release public-key registry was left intact. Run the helper after the native build and smoke checks pass:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File backend/build/package-local-pilot.ps1 `
  -DistRoot backend/build/dist-1.0.1 -Version 1.0.1 `
  -Notes 'Local pilot includes desktop shop-owner login recovery and LAN installer fixes.'
```

If the generated helper is unavailable, use the `python -m medverse_release build` workflow in [RELEASE_HOWTO.md](RELEASE_HOWTO.md) with `--nuitka-done --skip-frontend` and the three explicit dist paths. For the local pilot, use `--license-server-url http://127.0.0.1:8480`, `--update-base-url https://localhost:8843`, the pilot signing certificate thumbprint, and the matching pilot update key pair. The pilot private update key is stored outside the repo at `%LOCALAPPDATA%\MedversePilot\update-signing.key`. The licence signing key and the update signing key serve different purposes.

After packaging a new pilot, locate the newest installer and verify it from the repo root:

```powershell
$setup = Get-ChildItem -Path 'backend/build/pilot-*/releases/*/Medverse_Setup.exe' -File |
    Sort-Object LastWriteTime -Descending | Select-Object -First 1 -ExpandProperty FullName
if (!$setup) { throw 'Pilot installer missing. Run the packaging step first.' }
Get-FileHash -Algorithm SHA256 $setup
$signTool = 'C:\Program Files (x86)\Windows Kits\10\bin\10.0.19041.0\x64\signtool.exe'
& $signTool verify /pa $setup
```

Before sharing changes, review the staged diff for credentials and generated files. Verify the installer signature and record its SHA-256. Test Single PC first-run activation and owner creation, invoicing, revoke and reinstate, and upgrade with existing data on a clean Windows environment. Push the reviewed source and runbooks, then follow the release runbook for the production installer and public download.

## Recover a desktop shop owner login

Owner recovery first ships in the 1.0.1 pilot. Upgrade the desktop app and restart the licence API with the current source before using recovery.

Use a licence server and Windows desktop build that both include owner recovery. Sign in to the dashboard as owner, open **Licences**, select the shop licence, find its active computer and choose **Recover username and password**. Share the resulting recovery code with the verified shop owner.

On that computer open the Medverse desktop shortcut, choose **Forgot shop login?**, and enter the recovery code and the new username and password. A LAN Server reset runs on the server PC itself using its loopback URL. Recovery needs a signed-in licence admin with the Owner role and an active device on an active licence. The final pilot flow generates the code directly from the admin session. The code expires within ten minutes, is bound to that shop and computer and can be redeemed once. Successful recovery signs out prior shop sessions and invalidates earlier recovery codes for that shop. The new password is hashed in the local database and shop records stay in place. The licence dashboard audits code issuance without storing the new credentials.

## Troubleshooting from this build

| Symptom | Cause and recovery |
| --- | --- |
| Windows error `10048` on port `8480` | Another instance already owns the port. If the licence health check returns OK, use the running server. Check `Get-NetTCPConnection -LocalPort 8480 -State Listen` before touching the listening process. |
| Admin UI says `Wrong username, password or code` | For this pilot use `owner` and the trimmed password from `owner-password.txt`. The billing login `pilotowner` and the licence activation key are different credentials. The saved dashboard login was verified against the live API. |
| Desktop login says `Access Denied` or opens an older shop | Confirm the launcher points to `8470` for Single PC or `8443` for LAN Server. `18470`–`18472` were separate test previews. The launcher is single-instance, so close a stale Medverse window before retrying. On an existing shop use its local owner username or follow the recovery workflow above. |
| No activation form on first launch after reinstall | Check the installed API `/api/license/status`. `has_shop: true` means the current data directory already contains a shop and the app opens login. Use an isolated clean VM to retest first activation. |
| Recovery button says `Not found` | Dashboard assets were updated while the licence API was still running the prior source. Restart only the licence API on `8480`, then refresh the dashboard. |
| Review shows a recovery code, but the desktop login form has no recovery link | Verify the installed service `/healthz` reports `1.0.1` or newer. Open the correct shortcut on the hosting PC using loopback. Generate a fresh recovery code after the upgrade because old codes expire. |
| App rejects a key or activation cannot reach server | Check `/healthz`, then check `MEDVERSE_LICENSE_SERVER_URL` in the installed `C:\ProgramData\Medverse\config\medverse.env`. This installer uses local port `8480`. The server was switched to existing signer `lic-dev-2`, and the desktop trusts its matching embedded public key. A licence already bound to a different shop can also fail activation. |
| `WinError 32` removing `build\stage` | A preview was started with that directory as its working directory. Stop that preview cleanly and run it from a separate stage before rebuilding. The source preview was moved to `backend\build\preview-stage`. |
| Build compiles successfully but cannot replace `build\dist\service` | An open process can hold the previous output directory. Run `build_desktop.ps1` with `-DistRoot build\dist-fresh` from `backend` and use the same directory for the service, launcher and updater paths in the release builder. For the local helper that supports `-DistRoot`, pass `-DistRoot backend/build/dist-fresh` from the repo root. |
| `pip` retries with `WinError 10013` on a fresh build environment | The restricted shell blocked the package download. Run the dependency installation from a Windows session with package-index access, then rerun the build. |
| Space check shows 0 GB or Python probe has an invalid-syntax error | The Windows PowerShell build script now reads available space via .NET and passes a correctly quoted Python architecture probe. Use the updated script. |
| Nuitka says MSVC 14.2 is too old | Visual Studio 2019's compiler failed for this Python 3.12 build. The script now checks for Visual Studio 2022 or later when using MSVC. The pilot used `-Compiler mingw64 -Jobs 2`. |
| Nuitka treats every option as one `--mode` value | On Windows PowerShell, the JSON plan must be read into a `[string[]]` before splatting. The fix is in `backend/scripts/build_desktop.ps1`. |
| Missing `alembic/env.py` or revisions in service dist | Nuitka's data-directory option skipped Python scripts. The build script now copies the staged Alembic files explicitly. |
| Compiled service looks for `dist\alembic` one level too high | The compiled path now comes from the executable's actual directory in `backend/app/frozen.py`. Rebuild the EXE with that fix. |
| WebView build conflicts on `webview.platforms.android` | Forcing the whole pywebview package conflicted with Nuitka's platform plugin. The launcher now lets that plugin select the Windows modules. |
| Build scanner flags OpenSSH header or `load_private_key` in binaries | The actual matches were a cryptography header literal and generic OpenSSL/cryptography symbols. The checks now distinguish the header literal from PEM content and still reject project signing code and private-key material. Inspect any new match before changing a rule. |
| Native smoke test sees `400` for removed admin POST routes | The requests were stopped by CSRF middleware before routing. The smoke runner now uses the normal CSRF cookie and header, and expects actual `404` responses. It also avoids generating migration bytecode in the dist. |
| Inno Setup cannot find `ISCC.exe` | The installer builder checks versions 6 and 7, and accepts `-InnoCompiler` for another path. This pilot used `C:\Program Files\Inno Setup 7\ISCC.exe`. |
| Setup says the Medverse service could not be stopped | On this PC, the first setup copied the files and wrote `install.json`, but failed to register the service. The helper's `-Home` parameter collided with PowerShell's read-only `$HOME`. The helper now uses `$ServiceHome` internally while still accepting `-Home`, and Setup extracts its own corrected stop helper before replacing files. Check `sc.exe query Medverse` and the latest `Setup Log*.txt` in `%TEMP%`. |
| Setup reports exit code 2 in LAN Server mode, while the log says Medverse is running on port `8443` | Older setup builds polled the Single PC HTTP endpoint on `8470`. The corrected installer passes the selected mode and verifies the LAN health response at `https://127.0.0.1:8443/healthz`. For an existing installation, use the corrected installer in upgrade mode to keep shop data. For one laptop, select **Single PC** on a fresh install. |
| LAN Server is healthy but Finish or the desktop shortcut opens no window | Older shortcuts launched without an address, so the launcher waited on `8470`. The corrected installer passes `--url https://127.0.0.1:8443` to the LAN Server shortcuts and Finish action. Check `%LOCALAPPDATA%\Medverse\launcher.log` for the address and for a second launch exiting while the first is still waiting. |
| LAN app shows an untrusted certificate or `SEC_E_UNTRUSTED_ROOT` | LAN Server issues a per-shop CA. Verify its fingerprint against the server's public CA and follow the LAN runbook to trust it on each machine that opens the app. Use **Single PC** on new one-computer installs. Treat Windows installer trust warnings separately from the LAN TLS warning. [LAN certificate workflow](LAN_RUNBOOK.md) |
| Service registers but fails to start, with PostgreSQL port `54329` occupied | An older PostgreSQL process on this PC was using the same shop data directory. Confirm which process owns the port and whether it uses the same cluster. Avoid starting a second PostgreSQL process on that data directory. Once the original listener had exited, starting the registered service worked with the original settings. Check `C:\ProgramData\Medverse\logs\service.log`. |
| PostgreSQL check passes but `initdb` cannot launch | `C:\Tools\pgsql\bin\initdb.exe` was a directory. Use the verified runtime folder and check executable paths with `Test-Path -PathType Leaf`. |
| SignTool reports an untrusted root from the restricted shell | The pilot certificate is trusted in the Windows user's certificate store. Verification succeeded in the normal user context that can see that store. A different PC needs its own trusted configuration or an installer signed with the production certificate. |

## What was verified

- **1.0.1 artifact.** Service, launcher and updater release checks passed. The compiled native smoke test started the service, migrated a new PostgreSQL database to `0027`, verified the desktop routes and version, and shut down cleanly. Authenticode and the signed update manifest verified against the final installer.
- **1.0.1 installed state.** This laptop's LAN service answered on `8443` with version `1.0.1` and revision `0027`. The shop exists, the licence is valid and writable, and the running app serves the bundle with **Forgot shop login?**. The licence API answered healthy on `8480`.
- **Recovery flow.** Automated integration covered dashboard authentication, a real signed code, rejection from another LAN computer, successful reset, replay rejection, prior session invalidation and sign-in with the new credentials. Dashboard tests and desktop/frontend builds passed. Redeeming a code on the installed live shop was not part of the documentation check.
- **Earlier 1.0 pilots.** Verified fresh Single PC installation, key activation, owner login and invoicing, revoke/reinstate, individual PC deactivation and reactivation, and repeat `/UPGRADE` with existing credentials and invoices preserved. Live LAN diagnostics confirmed the original readiness and launcher bugs, and the corrected probe and launcher worked on `8443`.
- **Pending release tests.** Fresh installation of 1.0.1 on another clean Windows machine, its live updater upgrade, and production deployment.

## GitHub and workspace cleanup

- `origin/main` contains commit `a7afe71` with the initial Windows pilot and licence administration. The later documentation consolidation, LAN start and shortcut fixes, `-DistRoot`, and desktop recovery were local changes when this guide was updated. Check `git status -sb` and review those changes before the next push.
- Git ignores `backend/build`, `admin-dashboard/dist` and `.vite`. Keep source, tests and runbooks in Git; exclude EXEs, logs, generated frontend bundles, keys, credentials and shop data.
- Old pilot packages and diagnostic logs were cleared. Windows held open old dist and preview folders. Isolate each new build using `-DistRoot`, and scope any cleanup to verified generated folders. The current installer, runtime, signing helper and OCI bundle are under `backend/build`.

## Customer release handoff

### Medivere branding and production public keys

The browser billing app and Windows installer display Medivere. The installer filename, application ID, Windows service name and existing Program Files and ProgramData paths retain their Medverse identifiers for upgrades.

The reusable artwork is in `installer/branding/`. The browser uses `medivere.svg`. The 1024 px logo and transparent 256 px icon are available as PNGs. Windows builds and Inno Setup use `medverse.ico` with 16, 24, 32, 48, 64, 128 and 256 px frames. The desktop build checks the ICO before invoking Nuitka.

Stable releases compile with production licensing enabled. Set `MEDVERSE_PRODUCTION_LICENSE_PUBLIC_KEYS_FILE` to an external JSON file containing only the trusted public keys and run the normal stable build without `--nuitka-done`. The build puts the registry into the temporary stage. The production application ignores runtime development key overrides. Keep private licence keys, private update manifest keys and Authenticode credentials separate. The local beta pilot continues to use test signing and development licence keys.

Production validation still needs the real public registry, production signer and a clean Windows PC. Check the setup icon in Explorer, the Start menu and desktop shortcuts, the taskbar icon, the Installed Apps entry, and an in-place upgrade with an existing database. Offline hardware binding, DPAPI migration, clock-state restore protection and the full write-route licensing review remain separate work.

### Why a GitHub push or new setup does not appear under Updates

The pilot packaging helper configures `https://localhost:8843` and channel `beta`. A GitHub source commit and the local `Medverse_Setup.exe` are independent of the update feed. To make a release discoverable, host the signed `channels/beta.json`, versioned `releases/vX/manifest.json` and `releases/vX/Medverse_Setup.exe` at the HTTPS base URL the installed updater uses. Keep the update signing key and Authenticode publisher identity compatible with the updater's trusted settings. The daily updater check writes the available-version record that the app displays. The production stable channel checks `channels/latest-stable.json`. Configure the installed pilot explicitly when switching its feed, because an in-place setup upgrade preserves the existing updater configuration. [Release publishing workflow](RELEASE_HOWTO.md)

The saved OCI Mumbai Resource Manager stack `medverse-licence` previously failed to provision `VM.Standard.A1.Flex` in `AD-1` because of host capacity. The OCI bundle `backend/build/medverse-oci-licence.tar.gz` predates the recovery changes. Rebuild it from reviewed source, verify the actual stack and VM state, and reuse the networking where appropriate. The deployment SSH public key is `C:\Billing Software Mediverese\medverse_oci_ed25519.pub`. Production hosting has not been verified.

Deploy the licence service, its database and dashboard to the cloud and configure the production licence signer and matching desktop public keys. Build a new installer pointing at the cloud HTTPS licence URL and HTTPS update feed, with the production Authenticode signer and update manifest key. Verify first activation and revoke/reinstate from a clean customer-like machine, then verify an actual updater upgrade before promotion. [Release runbook](RELEASE_HOWTO.md) · [Licence server AWS deployment](../../../license-server/docs/AWS_DEPLOYMENT.md)

After stable promotion, set `VITE_MEDVERSE_WINDOWS_DOWNLOAD_URL` to the published stable `/download/Medverse_Setup.exe` HTTPS URL when building the marketing site. The pilot package uses a loopback licence service and a local test certificate. Keep it off the marketing site. [Website build instructions](../../../website/README.md#windows-installer-download)

Cloudflare Pages was evaluated for the marketing site and R2 for the large customer EXE. The existing FastAPI/PostgreSQL licence service needs a compatible host. The separate hosted billing SaaS stays on its own deployment, URL, login and database.

## Installer retry and clean reset

An upgrade attempt displayed **Preparing to Install** while Windows reported `STOP_PENDING`. The billing process still answered on port `8470`. Running the installed service executable with `stop --timeout 35` and an explicit `MEDVERSE_HOME` shut the application and PostgreSQL down cleanly. The installer helper now starts the Windows stop and also sends the explicit app stop request, with a bounded wait for the Windows service status. Setup reports a post-install health-check failure and points to `C:\ProgramData\Medverse\logs\service.log`.

For the owner-approved clean test on this PC, the updated helper first stopped the installed service, then the Medverse uninstaller used `/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /REMOVEDATA=1`. The app's installed shop data, licence cache and backups were permanently removed. The separate licence server and its test database were kept so the clean install could request a fresh licence. For a regular uninstall, omit `/REMOVEDATA=1` to keep shop data.
