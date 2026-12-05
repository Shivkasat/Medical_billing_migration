# Medverse_Setup.exe (local-first step S3c)

One installer for a fresh install AND for updates. Inno Setup 6. **Never built or run in the assistant's sandbox (no Windows): see `docs/local-first/status/PENDING_MANUAL_TESTS.md`, Test 10.**

## Files
| File | What |
|---|---|
| `medverse.iss` | the installer script (wizard, upgrade mode, uninstall) |
| `service_setup.ps1` | service stop / install / start / uninstall + folder permissions (runs inside the installer) |
| `build_installer.ps1` | release check, Inno compile, signing, SHA-256 |
| `test_installer.ps1` | Windows VM test: fresh, upgrade, uninstall, data kept, reinstall, data removal |

## Build (Windows)
Build first (nothing here builds them): the service and the launcher with `backend\scripts\build_desktop.ps1` (service with `-FrontendDist` of `npm run build:desktop`), PostgreSQL 16 binaries (zip), `WinSW-x64.exe`. Then:

    powershell -ExecutionPolicy Bypass -File installer\build_installer.ps1 -Version 0.1.0 `
      -ServiceDist <dist\service> -LauncherDist <dist\launcher> -PgDist <pgsql folder> -WinSwExe <WinSW-x64.exe>

Signing: set `MEDVERSE_SIGN_PFX` (path) and `MEDVERSE_SIGN_PASSWORD` in the environment of that shell. Never put them in the repo or on the command line. Without them the build is UNSIGNED and says so loudly.

## Install types
Single PC, LAN Server, LAN Client (launcher only: no PostgreSQL, no backend, no service), Cloud Sync. The type cannot be changed by installing again; uninstall first (data is kept).

## Silent switches
    Medverse_Setup.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /LOG="C:\temp\setup.log" /MODE=single
    ... /MODE=lan_client /SERVER=https://SHOP-PC:8470
    ... /MODE=sync /DEVICE="Counter 1" /PAIRFILE=C:\temp\code.txt        (the pairing code is in a FILE)

**Upgrade (what the S6b updater calls):**

    Medverse_Setup.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /UPGRADE /LOG="C:\temp\upgrade.log"

It finds `ProgramData\Medverse\config\install.json`, skips every question, keeps mode / licence / data, stops the service, replaces the program files, starts the service. `/UPGRADE` with nothing installed exits with an error. Check the exit code and `http://127.0.0.1:8470/healthz` afterwards.

## Uninstall
`Program Files\Medverse\uninstall\unins000.exe`. Data in `ProgramData\Medverse` is KEPT. The normal uninstaller has an unticked box to delete it (plus a second question); silent: `/REMOVEDATA=1`.

## S6c: the updater in the installer
`build_installer.ps1` now also needs `-UpdaterDist` (Nuitka folder of `medverse_updater`, `build_desktop.ps1 -Target updater`), `-UpdateBaseUrl` (https) and `-TrustedThumbprints` (40-hex SHA-1 of your code signing certificate; **an empty list is refused**, here and in `medverse.iss`). `-UpdateChannel stable|beta` is the channel of a NEW install.
The installer puts the updater and `update_public_keys.json` in `{app}\updater\` for every install type; on a PC with a database it also calls `medverse_updater.exe write-config`, which creates `<home>\config\updater.json` only if there is none (an upgrade never overwrites it), adds the Start-menu entry **Check for updates** (UAC, then check, notes, "install now?") and offers the task "Look for new versions once a day" (off by default; `/TASKS="schedcheck"` for a silent install) that runs `check` only. See RELEASE_HOWTO "Updater on a customer PC" and Test 23.
