# Medverse Windows desktop pilot runbook

Recorded on 5 December 2026 for the `Medical_billing_migration` checkout. This is the build and troubleshooting record for the signed **v1.0 local pilot**. The production release process is in [RELEASE_HOWTO.md](RELEASE_HOWTO.md).

## Build produced

| Item | Location or value |
| --- | --- |
| Repository | `C:\Billing Software Mediverese\Medical_billing_migration` |
| Installer | `backend\build\pilot-1.0-20261205-153934\releases\v1.0\Medverse_Setup.exe` |
| Signed manifest | `backend\build\pilot-1.0-20261205-153934\releases\v1.0\manifest.json` |
| Release report | `backend\build\pilot-1.0-20261205-153934\release_report.json` |
| Native smoke-test report | `backend\build\smoke-report.txt` |
| Clean install and upgrade logs | `backend\build\fresh-pilot-install.log` and `backend\build\upgrade-pilot-install.log` |
| Size | 93,152,496 bytes |
| SHA-256 | `fed67032bae6bb77b2465f80c58f900c19f6da0f1c0476ee92733e604fe676c0` |
| App version and database head | `1.0` and `0027` |

The installer includes the desktop launcher, billing service, updater, PostgreSQL 16 runtime and WinSW. It is timestamped and signed with a self-signed Windows pilot certificate trusted in the build user's certificate store. The update manifest has a separate Ed25519 test signature.

## What runs where

| Component | Local pilot | Customer deployment |
| --- | --- | --- |
| Billing app, Windows service and shop database | Desktop PC. A normal Single PC install uses app port `8470`. | Desktop PC |
| Licence API and owner dashboard | `http://127.0.0.1:8480`, with dashboard at `/admin-ui/` | Hosted licence service and dashboard behind HTTPS |
| Licence server database | Separate PostgreSQL cluster bound to `127.0.0.1:58480` | Hosted PostgreSQL for the licence service |
| Update feed | Installer configured for `https://localhost:8843`. No live feed was tested. | Hosted HTTPS download feed with signed manifests and installers |

In production, the licence service handles activation, device seats and periodic checks. Billing records stay in the shop database in Single PC mode. In the **licence dashboard**, **Revoke** applies to the shop licence, **Reinstate** restores it, and **Deactivate** applies to one computer. The desktop learns about a revoke on a successful licence check. It then blocks new billing writes while keeping existing records readable. An offline PC follows its licence grace policy until it checks in or the grace expires. A deactivated PC can activate again with a valid key and an available seat.

The older cloud Super Admin manages the SaaS application. Use the licence dashboard for desktop licence and device controls.

## Run the pilot

1. Check the licence service before trying to start it.

   ```powershell
   curl.exe -fsS --max-time 4 http://127.0.0.1:8480/healthz
   ```

   A response with `"status":"ok"` means the server is ready. Open [Medverse Admin](http://127.0.0.1:8480/admin-ui/) and sign in as `owner` using `%LOCALAPPDATA%\MedversePilot\owner-password.txt`.

2. For a fresh pilot installation, run `Medverse_Setup.exe`, select **Single PC**, then open the desktop shortcut. Enter the test licence key from `%LOCALAPPDATA%\MedversePilot\activation-key.txt` and fill in the shop and owner details. The licence server must be reachable from the machine running the app. This EXE's loopback URL means the server and app must run on the same PC.

   Setup treats a PC with an existing install marker as an upgrade and keeps that shop's credentials and records. Check for existing data before using the permanent reset documented below.

3. For the already-tested compiled preview, open [the native pilot](http://127.0.0.1:18471/) while its process is running. Sign in as `pilotowner` using `%LOCALAPPDATA%\MedversePilot\compiled-owner-password.txt`. Its isolated database is under `%LOCALAPPDATA%\MedversePilot\compiled-desktop-home`. The earlier source preview on port `18470` uses a different database and `preview-owner-password.txt`.

The dashboard owner, the billing app owner and the `MVLK-...` activation key serve different purposes. For a dashboard password copy that removes trailing newlines, use:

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
$env:LICENSE_DATABASE_URL = "postgresql+psycopg2://medverse_pilot:${dbPassword}@127.0.0.1:58480/postgres"
$env:LICENSE_SIGNER = 'env'
$env:LICENSE_KEY_ID = 'lic-dev-2'
$env:LICENSE_SIGNING_KEY_FILE = 'C:\secrets\medverse\lic-dev-2.private'
$env:LICENSE_ADMIN_UI_DIR = "$repo\admin-dashboard\dist"
Set-Location "$repo\license-server"
& "$repo\.venv\Scripts\python.exe" -m license_server
```

Keep that PowerShell window open. The initial database setup used `license_server.cli migrate` and `license_server.cli create-admin --username owner`. Those steps have already run for the existing pilot database. [Licence server README](../../../license-server/README.md)

## Rebuild the Windows executables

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
  -Target all -Compiler mingw64 -Jobs 2 -Version 1.0 `
  -FrontendDist '../frontend/dist-desktop' -PgBin $pgBin
Pop-Location
```

Run `npm.cmd ci` in either frontend project first if its dependencies are missing. The build script creates its own `backend\build\venv`, stages a desktop copy of the source, strips cloud admin routes from that copy, compiles the service, launcher and updater, and checks all three outputs under `backend\build\dist`. It copies the desktop frontend and Alembic migrations alongside the service. Passing `-PgBin` runs the isolated PostgreSQL smoke test.

If only one target failed, rerun that target with `-Target service`, `-Target launcher` or `-Target updater`. Keep `-FrontendDist` and `-PgBin` when rebuilding the service. Keep the completed `dist` folders and compiler cache. The preview must run from its own staging directory, because a process whose working directory is `backend\build\stage` can lock the folder during rebuilds.

### Package and sign

The local pilot used `backend\build\package-local-pilot.ps1`, a machine-specific helper in the generated build folder. It copies packaging inputs into a scratch directory, supplies the pilot update public key there, exports a temporary password-protected PFX, runs the release builder with the three prebuilt binaries, verifies the result, then removes the temporary PFX. The source checkout's release public-key registry was left intact. Run the helper after the native build and smoke checks pass:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File backend/build/package-local-pilot.ps1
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

## Troubleshooting from this build

| Symptom | Cause and recovery |
| --- | --- |
| Windows error `10048` on port `8480` | Another instance already owns the port. If the licence health check returns OK, use the running server. Check `Get-NetTCPConnection -LocalPort 8480 -State Listen` before touching the listening process. |
| Admin UI says `Wrong username, password or code` | For this pilot use `owner` and the trimmed password from `owner-password.txt`. The billing login `pilotowner` and the licence activation key are different credentials. The saved dashboard login was verified against the live API. |
| Desktop login says `Access Denied` even though the same account works in the browser | The launcher is single-instance. Close the existing Medverse window before using a launcher pointed at a different port. Port `8470` is the installed shop, `18471` is the separate compiled preview, and `8480` serves the licence dashboard. |
| App rejects a key or activation cannot reach server | Check `/healthz`, then check `MEDVERSE_LICENSE_SERVER_URL` in the installed `C:\ProgramData\Medverse\config\medverse.env`. This installer uses local port `8480`. The server was switched to existing signer `lic-dev-2`, and the desktop trusts its matching embedded public key. A licence already bound to a different shop can also fail activation. |
| `WinError 32` removing `build\stage` | A preview was started with that directory as its working directory. Stop that preview cleanly and run it from a separate stage before rebuilding. The source preview was moved to `backend\build\preview-stage`. |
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
| Service registers but fails to start, with PostgreSQL port `54329` occupied | An older PostgreSQL process on this PC was using the same shop data directory. Confirm which process owns the port and whether it uses the same cluster. Avoid starting a second PostgreSQL process on that data directory. Once the original listener had exited, starting the registered service worked with the original settings. Check `C:\ProgramData\Medverse\logs\service.log`. |
| PostgreSQL check passes but `initdb` cannot launch | `C:\Tools\pgsql\bin\initdb.exe` was a directory. Use the verified runtime folder and check executable paths with `Test-Path -PathType Leaf`. |
| SignTool reports an untrusted root from the restricted shell | The pilot certificate is trusted in the Windows user's certificate store. Verification succeeded in the normal user context that can see that store. A different PC needs its own trusted configuration or an installer signed with the production certificate. |

## What was verified

- All three compiled folders passed release checks. The native smoke test started the service, migrated a fresh PostgreSQL database to `0027`, checked the desktop routes and shut down the service and database cleanly.
- The compiled app and live pilot licence server completed first activation, owner login and test invoicing. Shop revoke blocked a new bill while leaving history readable. Reinstate restored billing. Individual PC deactivation blocked writes, and reactivation restored them.
- Windows Authenticode verification passed for the final EXE in the build user's certificate context. The release tool verified the Ed25519 manifest signature and confirmed the installer hash and size.
- The corrected signed installer completed a fresh Single PC installation on this PC after the approved reset. The installed app on port `8470` started without a shop or licence, migrated PostgreSQL to `0027`, and accepted a newly issued licence and shop owner. Invoicing worked, revoke blocked new bills while leaving history readable, and reinstate restored billing. This installation's test username is `freshowner`. Its password is saved in `%LOCALAPPDATA%\MedversePilot\installed-owner-password.txt`. A clean-VM installation, a live updater run, and cloud deployment remain separate verification tasks.
- A repeat installation using the same signed EXE with `/UPGRADE` stopped the Windows service and PostgreSQL cleanly, then started the service again. The original test owner could log in, the licence remained writable, and both test invoices were present after the upgrade.

## Customer release handoff

Deploy the licence service, its database and dashboard to the cloud and configure the production licence signer and matching desktop public keys. Build a new installer pointing at the cloud HTTPS licence URL and HTTPS update feed, with the production Authenticode signer and update manifest key. Verify first activation and revoke/reinstate from a clean customer-like machine, then verify an actual updater upgrade before promotion. [Release runbook](RELEASE_HOWTO.md) · [Licence server AWS deployment](../../../license-server/docs/AWS_DEPLOYMENT.md)

After stable promotion, set `VITE_MEDVERSE_WINDOWS_DOWNLOAD_URL` to the published stable `/download/Medverse_Setup.exe` HTTPS URL when building the marketing site. The pilot package uses a loopback licence service and a local test certificate. Keep it off the marketing site. [Website build instructions](../../../website/README.md#windows-installer-download)

## Installer retry and clean reset

An upgrade attempt displayed **Preparing to Install** while Windows reported `STOP_PENDING`. The billing process still answered on port `8470`. Running the installed service executable with `stop --timeout 35` and an explicit `MEDVERSE_HOME` shut the application and PostgreSQL down cleanly. The installer helper now starts the Windows stop and also sends the explicit app stop request, with a bounded wait for the Windows service status. Setup reports a post-install health-check failure and points to `C:\ProgramData\Medverse\logs\service.log`.

For the owner-approved clean test on this PC, the updated helper first stopped the installed service, then the Medverse uninstaller used `/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /REMOVEDATA=1`. The app's installed shop data, licence cache and backups were permanently removed. The separate licence server and its test database were kept so the clean install could request a fresh licence. For a regular uninstall, omit `/REMOVEDATA=1` to keep shop data.
