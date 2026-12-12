# RELEASE_HOWTO - publish v1.1 after v1.0 (step S6a)

Written in S6a (28 Nov 2026). **Nothing in this document was run on Windows or against AWS by the assistant** (no Windows, no AWS, no code-signing certificate in the sandbox). What the sandbox did run: the manifest, hash, signature, layout, upload refusal and dry-run parts, with tests (`release/tests`, results in [PROGRESS](../status/PROGRESS.md) and [TEST_MATRIX](../testing/TEST_MATRIX.md)). The real Windows run is [Test 21](../status/PENDING_MANUAL_TESTS.md). Decisions behind this: [D19 (proposed)](../decisions/DECISIONS.md), D7 (two key pairs), plan section 6b in [PLAN](../plan/PLAN.md).

## What a release is
ONE signed `Medverse_Setup.exe` (it contains the Nuitka standalone build, PostgreSQL, WinSW) plus a signed manifest. Nothing else is ever uploaded: not the raw Nuitka folder, not `.env`, `venv`, `node_modules`, not any key. The same file serves new customers (website Download button) and existing customers (the S6b updater). Full installers only (D19).

Two different keys, never mixed:
| Key | Signs | Where the private half lives |
|---|---|---|
| Licence key (D7, S3a) | licence tokens | AWS KMS / Secrets Manager (licence server) |
| **Update key** (this step) | update manifests (`manifest.json`, `channels/*.json`) | a file OUTSIDE the repo on your release PC (`MEDVERSE_UPDATE_SIGNING_KEY_FILE`), backed up offline |
| Code-signing certificate (Authenticode) | `Medverse_Setup.exe` | your `.pfx` (`MEDVERSE_SIGN_PFX` + `MEDVERSE_SIGN_PASSWORD`), outside the repo |

The public update key is in `release/keys/update_public_keys.json` and is shipped inside the updater (S6b). **The file in the repo today holds a DEV key whose private half does not exist anywhere you can use: replace it with your own before v1.0.**

## One-time setup (Windows, normal PowerShell, repo root)
    cd release
    python -m pip install -r requirements.txt                       # cryptography (+ boto3 for a real upload)
    python -m medverse_release gen-keypair --private-out C:\MedverseKeys\update_signing.key --kid upd-1
The command prints the public registry JSON: paste it over `release\keys\update_public_keys.json` (keep `"purpose": "update"`, delete the `note` and `environment` lines, `status` stays `active`) and commit that file. The private key file is created once and never overwritten; the tool refuses a path inside the repo. On Linux the file gets mode 600; **on Windows the tool cannot restrict the file**, so keep it in a folder only your user can open (for example `C:\\Users\\<you>\\MedverseKeys`, check with `icacls`), not in a shared or synced folder. Make an offline backup (USB stick in a safe). If this key is lost you cannot publish updates that existing installs will accept.

Set in EVERY release PowerShell window (never in a file in the repo):
    $env:MEDVERSE_UPDATE_SIGNING_KEY_FILE = 'C:\MedverseKeys\update_signing.key'
    $env:MEDVERSE_SIGN_PFX = 'C:\MedverseKeys\codesign.pfx'
    $env:MEDVERSE_SIGN_PASSWORD = '<password>'

You also need (D7, still open): Python 3.12 64-bit, Node 20+, Visual Studio 2022 Build Tools, Inno Setup 6, Windows SDK (signtool), PostgreSQL 16 zip binaries folder (contains `bin\initdb.exe`), `WinSW-x64.exe`.

## Publish v1.1 (after v1.0 is out)
1. **Decide the numbers.** `version` = `1.1`. `min-supported` = the OLDEST installed version that may update directly to 1.1 (`1.0` if every 1.0 install can). Format: `N.N` or `N.N.N`, optional `-beta.N` / `-rc.N`. Write the release notes (one short paragraph, shown to the customer by the updater).
2. **Migrations.** If 1.1 has an Alembic migration it must be additive and reversible (plan rule 2). The manifest records the Alembic head automatically (today `0027`).
3. **Build everything with ONE command** (repo root `release` folder). First a beta:

        cd release
        python -m medverse_release build --version 1.1 --channel beta --min-supported 1.0 `
          --notes "Faster billing screen, bug fixes." --out C:\MedverseReleases\v1.1 `
          --pg-dist C:\Tools\pgsql --winsw C:\Tools\WinSW-x64.exe `
          --update-base-url https://downloads.<your domain> --license-server-url https://licence.<your domain> `
          --trusted-thumbprints <40 hex thumbprint of your code signing certificate>
   It runs, in order: `npm ci` + `npm run build:desktop` (frontend desktop bundle), `backend\scripts\build_desktop.ps1` for the service (with the bundle), the launcher **and the updater** (`medverse_updater.exe`, S6c; Nuitka, 10 to 60 minutes the first time), `installer\build_installer.ps1` (release check of all three folders, Inno Setup, signtool with your `.pfx`), then SHA-256, manifest, Ed25519 signature, layout. `--skip-frontend` skips npm.

   Builds with a stable release channel or stable installer update channel require `MEDVERSE_PRODUCTION_LICENSE_PUBLIC_KEYS_FILE` and compile with production licensing enabled. Stable publication checks the signed manifest. For an internal beta pilot with `--channel beta --update-channel beta`, prebuilt Nuitka folders can be passed with `--nuitka-done --service-dist <dist\service> --launcher-dist <dist\launcher> --updater-dist <dist\updater>`.
   **`--license-server-url` is required too:** the installer writes it into the customer's new `medverse.env` (`MEDVERSE_LICENSE_SERVER_URL`), so the customer never types an address. `https://` only; `http://127.0.0.1:<port>` is accepted for a test build on the same PC. An existing `medverse.env` is never changed by an install or upgrade. The licence PUBLIC key is inside the app (`backend/app/licensing/embedded_keys.py`): it is still the DEV key, replace it with your production licence key before a real release (OPEN_ISSUES S3b).
   **`--update-base-url` and `--trusted-thumbprints` are required** (S6c): the installer writes them into the customer's `updater.json`. An installer whose updater trusts no certificate would refuse every update, so the release tool and `build_installer.ps1` refuse to build without them (and the Inno compile stops on an empty list). Find the thumbprint with `Get-PfxCertificate C:\MedverseKeys\codesign.pfx | Select Thumbprint`. `--update-channel stable|beta` (default `stable`) is the channel a NEW install follows.
4. **Look at the result** (`C:\MedverseReleases\v1.1`):

        releases\v1.1\Medverse_Setup.exe       the signed installer
        releases\v1.1\manifest.json            signed manifest (channel beta)
        channels\beta.json                     same signed manifest, channel pointer
        Medverse_Setup.sha256.txt, release_report.json     local only (the report lists every step: RAN / NOT RUN)
   The manifest says `"updater": {"included": true, "version": "1.1", ...}`: the updater is INSIDE the installer (`{app}\updater\`), so the installer's size, SHA-256 and signature cover it; nothing extra is uploaded.
   Run `python -m medverse_release verify C:\MedverseReleases\v1.1`. It must print the manifest and say nothing is wrong. It refuses an installer without an Authenticode signature block (`"authenticode": "unsigned"` in the manifest means the PFX variables were missing: build again). Then run `signtool verify /pa releases\v1.1\Medverse_Setup.exe` yourself (the Python check only proves a signature block exists; Windows proves it is valid).
5. **Test the installer** on a clean VM and as an upgrade from v1.0 ([Test 10](../status/PENDING_MANUAL_TESTS.md) and the silent upgrade below).
6. **Upload the beta (dry run first, always):**

        python -m medverse_release upload C:\MedverseReleases\v1.1
   This prints what WOULD be sent (3 objects) and sends nothing. When it looks right, the real run (needs `pip install boto3`, AWS credentials of the publisher user, see the checklist below):

        python -m medverse_release upload C:\MedverseReleases\v1.1 --execute --bucket <your-bucket>
   Order of upload: installer, manifest, then the channel file last (the channel never points at something that is not there yet). A released `releases/vX/...` object is never overwritten: the script stops if it exists.
7. **Test the update on a pilot customer / test PC from the beta channel** (an installed v1.0 with `"channel": "beta"` in its `updater.json`: see "Updater on a customer PC" below and [Test 23](../status/PENDING_MANUAL_TESTS.md)).
8. **Promote beta to stable** (re-signs the same installer description for the stable channel, writes `channels\latest-stable.json`, copies the installer to `download/Medverse_Setup.exe` for the website, invalidates CloudFront):

        python -m medverse_release promote C:\MedverseReleases\v1.1 --to stable                      # dry run
        python -m medverse_release promote C:\MedverseReleases\v1.1 --to stable --execute --bucket <bucket> --distribution-id <ID>
   Promote refuses to point stable at an OLDER version than the current `channels\latest-stable.json` (add `--allow-rollback` only on purpose: it is how you pull a bad release back, but installed v1.1 PCs do NOT downgrade: the updater never installs an older version).
9. **Record it:** tag the commit, append the commit text to `docs/local-first/history/CHANGELOG.md`, note the result in [PROGRESS](../status/PROGRESS.md).

## What the scripts refuse (tested)
`upload` and `promote` stop with `REFUSED: ...` and send nothing when the folder: carries the `FAKE_DO_NOT_UPLOAD.txt` marker, or the installer starts with `FAKE - DO NOT UPLOAD`, or the signed manifest says `fake: true`; has an installer without a PE signature block or a manifest that says it is not signed; has a manifest that does not verify against `release/keys/update_public_keys.json`; has an installer whose SHA-256 or size differs from the manifest; contains anything that is not on the list (raw Nuitka `*.dist` / `*.build`, `.env*`, `venv`, `node_modules`, `.git`, `__pycache__`, `*.pem`, `*.key`, `*.pfx`, source files, any other file); holds two releases; or when a key is not exactly `releases/vX/Medverse_Setup.exe`, `releases/vX/manifest.json`, `channels/latest-stable.json`, `channels/beta.json` or `download/Medverse_Setup.exe`.

## Silent upgrade switch (what S6b will call; already in the installer since S3c)
    Medverse_Setup.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /UPGRADE /LOG="C:\temp\upgrade.log"
Check the exit code (0 = ok) and `http://127.0.0.1:8470/healthz`. It refuses when nothing is installed.

## AWS setup checklist (YOU do this; the assistant ran nothing on AWS)
1. **S3 bucket** (for example `medverse-releases-prod`): Block Public Access ON (all four), versioning ON, default encryption SSE-S3, no static website hosting, region near your customers. Optional lifecycle rule: noncurrent versions expire after 90 days.
2. **CloudFront distribution** with the bucket as origin through **Origin Access Control (OAC)**; add the bucket policy CloudFront offers for OAC. Viewer protocol HTTPS only. Default behaviour caching policy "CachingOptimized" (versioned installers are immutable: `max-age=31536000`); a second behaviour for `channels/*` and `download/*` with a short TTL (the objects are sent with `no-cache, max-age=60`). Alternate domain name `downloads.<your domain>` + an ACM certificate in us-east-1.
3. **DNS:** `downloads.<your domain>` CNAME / alias to the distribution.
4. **Website:** the Download button points at `https://downloads.<your domain>/download/Medverse_Setup.exe` (always the latest STABLE; it is overwritten by `promote`). Put the version and the SHA-256 (from `channels/latest-stable.json`) next to the button.
5. **IAM, publisher user or role** (only your release PC; MFA; keys not in the repo): `s3:PutObject`, `s3:GetObject`, `s3:ListBucket` on the bucket, `cloudfront:CreateInvalidation` on that one distribution. Not `s3:DeleteObject`, not admin. (`copy_object` needs `s3:GetObject` on the source and `s3:PutObject` on the target.)
6. **Customers need nothing:** the files are public through CloudFront only; the updater reads `channels/latest-stable.json` over HTTPS and trusts only the Ed25519 signature, so a bucket or CDN mix-up cannot push a bad update.
7. **Costs/alarms:** a billing alarm and CloudFront request alarms; WAF is optional.
8. **Before the first real upload:** replace the DEV public key (above), build v1.0 with `--channel beta`, do `upload` dry run, then `--execute`, then `promote`, and download the installer from the website link on a clean PC.

## If something fails
| Symptom | Meaning |
|---|---|
| `STOP: This script is for Windows` / `The Windows steps ... cannot run on this machine` | run on Windows; on Linux only `--fake-windows` (dry run) |
| `no update signing key` | `MEDVERSE_UPDATE_SIGNING_KEY_FILE` not set in this window |
| `pointing inside the repository` | move the key file out of the repo folder |
| `authenticode ... unsigned` | `MEDVERSE_SIGN_PFX` / `MEDVERSE_SIGN_PASSWORD` were missing; rebuild |
| `already exists: a released version is never rebuilt in place` | use a new `--out` folder (and never reuse a published version number) |
| `release ... already exists; released versions are immutable` | that version is on S3; publish a new version number |

## Dry run on Linux (what the assistant did; for testing the scripts only)
    cd release
    python -m medverse_release build --version 1.0 --channel beta --min-supported 1.0 --notes "dry run" --out /tmp/rel --fake-windows
The folder gets a FAKE placeholder installer, `FAKE_DO_NOT_UPLOAD.txt`, `fake: true` in the signed manifest and a throw-away key (public half in `FAKE_public_key.json`). `upload` / `promote` refuse it three independent ways.

## Updater on a customer PC (S6c: packaged; NOT run on Windows yet)
### How an update runs on a customer PC (what the customer sees)
1. Every installer (new customer or upgrade) puts the updater and the PUBLIC update key into `C:\Program Files\Medverse\updater\` and, on a PC that has a database (Single / LAN Server / Sync), creates `C:\ProgramData\Medverse\config\updater.json` **only if there is none** (an upgrade never overwrites it; if you changed the channel or the certificate pin there, it stays). A LAN Client gets the files but no `updater.json`, no shortcut and no schedule: it is updated by running the new full installer by hand.
2. **Start menu > Medverse > Check for updates** (asks for administrator rights): looks at the signed manifest, shows the release notes, asks "Install version X now?", then (after "is all work saved?") backs up, upgrades silently, checks health and rolls back by itself if anything fails. The update continues in a second window (see "Why a copy" below); the result is under **Updates** in Medverse and in `C:\ProgramData\Medverse\updates\last_update_result.json`.
3. **Optional daily check:** the installer has a task "Look for new versions once a day" (off by default; a silent install turns it on with `/TASKS="schedcheck"`). It creates the Windows task `Medverse\Check for updates` (13:00 daily, as SYSTEM) that runs `medverse_updater.exe check` ONLY. It never installs: when a new version exists it writes `updates\available.json`, and the owner sees a blue line "A new version of Medverse (X) is available" above the tabs and on the Updates page. Silent install does not exist anywhere (D20 G, D21 D). Remove the task: `schtasks /Delete /F /TN "Medverse\Check for updates"` (uninstall removes it too).
4. `available.json` is kept apart from `last_update_result.json` on purpose: a check must never hide a failed update. The page shows both. The banner disappears by itself when the running version is no longer older than the offered one.

### Why a copy (self-replacement)
The installer replaces `{app}\updater\` and the roll back renames the whole program folder; Windows refuses both while a program of that folder runs or has it as working folder. So `apply` / `update` copy the updater to `C:\ProgramData\Medverse\updates\runner\<time>-<pid>\` and start the copy; the first process exits at once. Consequences: (a) the exit code of the first process is always 0 ("continues in a separate window"); the real result is in `last_update_result.json`, or run the copy yourself with `--from-runner` to get the real exit code; (b) old copies are removed at the next update; (c) if the copy cannot be made the update stops with nothing changed and says `runner_failed`. `check` and `status` run in place (short, they change nothing, and a schedule must not leave a child behind).

### Settings you may change in `updater.json`
`base_url`, `channel` (`stable` | `beta`), `trusted_thumbprints` (a list: add the new certificate BEFORE you ship the first release signed with it; otherwise customers' updaters refuse it), `health_timeout_seconds` (30 to 1800, default 300: how long to wait for the new version to answer after the upgrade) and `health_interval_seconds` (0.5 to 30, default 2). The defaults are guesses: [Test 22](../status/PENDING_MANUAL_TESTS.md) is meant to measure how long the service really needs, and then these numbers are set from it.

### Running the updater from the repo on a test PC (before or without an installed updater)
1. Install Medverse from a v1.0 `Medverse_Setup.exe` (Test 10). Copy `release\keys\update_public_keys.json` somewhere on that PC.
2. Create `C:\ProgramData\Medverse\config\updater.json`:

        {"base_url": "https://downloads.<your domain>", "channel": "beta", "app_dir": "C:\\Program Files\\Medverse",
         "service_name": "Medverse", "public_keys": "C:\\Temp\\update_public_keys.json",
         "trusted_thumbprints": ["<SHA-1 thumbprint of your code-signing certificate, 40 hex>"]}
   `trusted_thumbprints` is required: without a pinned publisher the updater refuses every installer.
3. As administrator: `cd updater; python -m medverse_updater check` (shows the release notes, changes nothing), then `python -m medverse_updater apply`. Exit codes: 0 updated or up to date, 10 postponed because Medverse was busy, 1 failed with nothing changed, 2 rolled back, 3 roll back failed.
4. The owner sees the result under **Updates** in Medverse; the log is `C:\ProgramData\Medverse\updates\update.log`. Everything the updater writes is under `updates\` (plus the program folder and the safety backup the app makes itself in `backups\`); `data`, `config`, `license` are never touched.
5. A failed update puts the old program folder back (`updates\previous_app\<version>` is kept after a success too, until the next update) and restores the safety backup. If the roll back itself fails the result says where the backup is: do not reinstall, call support.
