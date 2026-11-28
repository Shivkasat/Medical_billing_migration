# PENDING MANUAL TESTS - Medverse Local-First (Tests 1 to 19)

> Moved out of the old `PROGRESS.md` (section "PENDING MANUAL TESTS") without changing the test text or the test numbers (there is no Test 4: Test 5 replaced it). **No test in this file is marked passed.** A test is passed only after the owner has run it on the real machine and reported the result. Lines such as `expect 94 passed` or `SEE: ... PASS` describe the OUTPUT TO EXPECT on the owner's PC; they are not results. Lines that quote sandbox results are context, not owner results. The old section also held the done-detail bullets of S3d, S4a, S4b, S4c and S5a between the tests; they are in `../history/PROGRESS_HISTORY.md`. The test ids (S2b-4, X-5 ...) refer to `../testing/TEST_MATRIX.md`.

## PENDING MANUAL TESTS
Run these LATER, in one go, when I tell you it is time. One test at a time, in this order. Nothing here needs a commit.
**Carried over from S2a (optional, only if you want them on your PC):** `cd backend; python -m pytest tests/test_deploy_modes.py tests/test_runtime_config.py -q` -> expect 94 passed; the S2b mocked tests are in Test 3 below.

### Test 1 - the whole database lifecycle on Windows (TEST_MATRIX S2b-4, 5, 6, 7, 8)
1. Download the PostgreSQL 16 Windows binaries ZIP from EnterpriseDB (the zip, NOT the installer; version 16.x, 64-bit). Unzip it to `C:\pgsql`. Find the folder that contains `initdb.exe` (probably `C:\pgsql\pgsql\bin`): that is `<PGBIN>`. Do not install anything.
2. Open a NORMAL PowerShell (not "Run as administrator"). Type: `cd <your repo folder>\backend`
3. If `backend\.venv` does not exist: `python -m venv .venv` then `.\.venv\Scripts\pip install -r requirements.txt` (the same venv run_offline uses is fine).
4. Copy-paste (replace `<PGBIN>`): `powershell -ExecutionPolicy Bypass -File .\scripts\dev_local_stack.ps1 -PgBin "<PGBIN>" -Fresh`
5. It takes a few minutes and prints a header per step. At the end it prints a table.
   - You should SEE: 11 steps, every line `PASS`, and `Failed steps: 0`. Step 7 may print "first start after the kill failed; waiting 10 s": that is allowed but I want to know (it is a finding).
   - A failure looks like: a red `FAIL`, a red `EXCEPTION`, `STOP:` before step 1 (wrong folder or missing Python packages), or the window closing with a traceback.
   - It never prints a password. It creates everything under `%TEMP%\medverse-dev-stack`, uses port 54329 and 8470, and stops PostgreSQL at the end.
6. Bring back: the whole text of `%TEMP%\medverse-dev-stack-report.txt` (open it in Notepad, select all, paste), and the output of `dir "$env:TEMP\medverse-dev-stack\logs" -Recurse | select FullName,Length`.
   If a step fails: also bring `%TEMP%\medverse-dev-app.err` and the newest file in `%TEMP%\medverse-dev-stack\logs\postgres`.

### Test 2 - folder permissions (TEST_MATRIX X-5, first look)
1. Only after Test 1 passed. Open PowerShell with "Run as administrator", `cd <repo>\backend`.
2. Run the same command as Test 1 but with `-WithAcl` added (and without `-Fresh` is fine too).
3. You should SEE step 12 `PASS` and, above it, lists of who may access `config`, `data`, `backups`, `license`: ONLY `NT AUTHORITY\SYSTEM`, `BUILTIN\Administrators` and your own user. Seeing `BUILTIN\Users`, `Everyone` or `Authenticated Users` = FAIL.
4. Bring back: the report file again (the lists are in it).

### Test 3 - the S2b real-server pytest file on Windows
1. Normal PowerShell, `cd <repo>\backend`, then the Test 1 command with `-RunPytest` added (without `-Fresh` if you like).
2. Before that, in the same window: `python -m pytest tests\test_desktop_pg_manager.py tests\test_desktop_backup_migrate.py -q` should print `118 passed` (these need no PostgreSQL). Then you should SEE step 13 `PASS` and a line like `21 passed, 1 skipped` or `22 passed` (the `kill -9` test is skipped on Windows, so `1 skipped` or `2 skipped` is normal).
3. Bring back: the last 30 lines of step 13 from the report. Any `FAILED` line with its error text.

### Test 5 - the Windows service, all in one go (TEST_MATRIX S2c-1, S2c-6, S2b-9, X-5; replaces the old Test 4)
Needs: an ADMINISTRATOR PowerShell; the project in a folder NOT under C:\Users (for example `C:\MedverseDev`); Python 3.12 or 3.13 installed for ALL users (for example `C:\Program Files\Python312`); the PostgreSQL 16 zip from Test 1 unzipped (the folder with `initdb.exe`, for example `C:\pgsql\pgsql\bin`); WinSW: download `WinSW-x64.exe` from https://github.com/winsw/winsw/releases (latest v2 release) into `C:\tools`.
1. Copy the repo to `C:\MedverseDev`. Open PowerShell "Run as administrator". Type: `cd C:\MedverseDev\backend`
2. Make the python environment: `& "C:\Program Files\Python312\python.exe" -m venv .venv` then `.\.venv\Scripts\python.exe -m pip install -r requirements.txt`
3. Type: `powershell -ExecutionPolicy Bypass -File .\scripts\service\service_check.ps1 -WinSwExe C:\tools\WinSW-x64.exe -PgBin C:\pgsql\pgsql\bin`
   It makes its own test service `MedverseCheck` (ports 8471 and 54339, folder `C:\ProgramData\MedverseCheck`) and does: install, start, restart, kill the service process, kill PostgreSQL, stop, start, look at folder permissions, uninstall. About 10 minutes. Do not touch the PC meanwhile.
4. WHAT YOU SHOULD SEE: ten lines starting with PASS (S2c-W1 to S2c-W10) and at the end `Failed steps: 0` and `Report written to ...\medverse-service-report.txt`.
5. WHAT FAILURE LOOKS like: any `FAIL` line, a red `ERROR:` text, or the script stopping. The most likely ones: W1 (path under C:\Users, Python per user, WinSW exe wrong), W2 (service starts but /healthz never answers: then look at `C:\ProgramData\MedverseCheck\logs\service.log` and `...\logs\winsw`), W3 (postgres not running as the service account), W5 (no automatic restart after the kill: send the `sc qfailure` text in the report), W9 (a folder readable by Users).
6. BRING BACK: the file `%TEMP%\medverse-service-report.txt` (it has no password). If a step failed also send what you saw on the screen. If the script died half way, run `powershell -ExecutionPolicy Bypass -File .\scripts\service\medverse_service.ps1 -Action uninstall -ServiceName MedverseCheck -HomeDir C:\ProgramData\MedverseCheck` to clean up.

### Test 6 - the launcher on Windows (TEST_MATRIX S2c-3)
Do this after Test 5, with the real service: `cd C:\MedverseDev\backend`, `.\scripts\service\medverse_service.ps1 -Action install -WinSwExe C:\tools\WinSW-x64.exe -PgBin C:\pgsql\pgsql\bin` then `-Action start` (administrator PowerShell). Then in a NORMAL PowerShell (not administrator):
1. `cd C:\MedverseDev\backend` ; `.\.venv\Scripts\python.exe -m pip install -r requirements-desktop.txt` ; `.\.venv\Scripts\python.exe -m app.desktop.launcher`
   SEE: a Medverse window (no browser bars) with the login page. Close it.
2. Run the same command twice quickly: SEE only one window; the second command ends quietly.
3. `.\.venv\Scripts\python.exe -m app.desktop.launcher --browser` SEE: the default browser opens the login page.
4. Fallback: `.\.venv\Scripts\python.exe -m pip uninstall -y pywebview` then run the launcher again. SEE: the default browser opens (no error window). `pip install -r requirements-desktop.txt` again afterwards.
5. Stop the service (`-Action stop` in the administrator window) and run the launcher with `--timeout 8`. SEE: after 8 seconds a message box "Medverse is not answering yet". Start the service again.
6. FAILURE = a Python error text, a window that stays white, a login that is lost every time you close the window, or no browser fallback. BRING BACK: `%LOCALAPPDATA%\Medverse\launcher.log` and the screen text. Then uninstall the real service if you do not want it: `-Action uninstall` (data stays).

### Test 7 - Windows build of the service and its smoke test (TEST_MATRIX S2d-1, S2d-2, X-8, I-7)
Needs: NORMAL PowerShell; 64-bit Python 3.12 (python.org); Visual Studio 2022 Build Tools with "Desktop development with C++" (free) OR use `-Compiler mingw64`; PostgreSQL 16 zip from Test 1; 6 GB free disk; internet (Nuitka may download helper tools).
1. `cd <repo>\backend`
1b. (S2e) Install Node.js 20 or 22 LTS, then in a normal PowerShell: `cd <repo>\frontend` ; `npm ci` ; `npm run build:desktop`. SEE: `built in ...s` and a folder `frontend\dist-desktop` (about 40 files, 0.76 MB). Then `cd ..\backend` ; `python -m scripts.desktop_build check --frontend ..\frontend\dist-desktop` SEE: `RELEASE CHECK PASSED: 0 failure(s)`.
2. `powershell -ExecutionPolicy Bypass -File .\scripts\build_desktop.ps1 -Target service -Version 0.0.0-spike -PgBin C:\pgsql\pgsql\bin -FrontendDist ..\frontend\dist-desktop` (first build 20 to 90 minutes; do not close the window). Step 2b prints the frontend check within seconds; if it fails nothing is compiled.
3. SEE: steps 1 to 8 (with `2b`), `Nuitka exit code 0`, a line with the exe size, `RELEASE CHECK PASSED: 0 failure(s)`, then smoke lines `PASS S2d-1a` to `PASS S2d-1h` and `PASS X-8 ...`, and `Failed steps: 0`.
4. FAILURE looks like: `STOP:` in red (precondition, staging or Nuitka error), `RELEASE CHECK FAILED` with file names (a `.py` file, a `.pyd` of a panel, a secret rule), or a `FAIL` smoke line. Real risks: a missing import at run time (healthz never answers: the smoke prints the output tail), Alembic cannot find `alembic\` (S2d-1b), antivirus deleting the exe.
5. BRING BACK: `build\build-report.txt`, `build\release-check-frontend.txt`, `build\release-check-service.txt`, `build\smoke-report.txt`, the last 60 lines of the window if it stopped, the exe size and build minutes, any Defender / SmartScreen warning text.
6. Optional second run: `-Target launcher` (pywebview is the risky part); bring the same files.
Linux alternative (if you have WSL/Linux): not needed.


### Test 8 - the licence server on your PC (TEST_MATRIX L-1, L-2, S3a-1, S3a-5)
Needs: NORMAL (non-administrator) PowerShell; 64-bit Python 3.12; the PostgreSQL 16 zip from Test 1 (only for step 4). Nothing here touches the backend, the service or your shop data.
1. `cd <repo>\license-server` ; `python -m venv .venv` ; `.venv\Scripts\activate` ; `pip install -r requirements-dev.txt`
2. `python -m pytest` SEE: `license-server tests: database = SQLite in-memory ...` then `129 passed, 8 skipped`. FAILURE looks like: any `FAILED` line (bring it back).
3. The secret scan (no private key block, no key file, nothing from `backend/` imported) is part of step 2: `tests\test_security.py` must show all 14 passed.
4. PostgreSQL run (about 10 minutes): `C:\pgsql\pgsql\bin\initdb.exe -D C:\temp\lic_pg -U postgres -A trust` ; `C:\pgsql\pgsql\bin\pg_ctl.exe -D C:\temp\lic_pg -o "-p 55432" -l C:\temp\lic_pg.log start` ; `C:\pgsql\pgsql\bin\createdb.exe -h 127.0.0.1 -p 55432 -U postgres licdb` ; `$env:LICENSE_TEST_DATABASE_URL="postgresql+psycopg2://postgres@127.0.0.1:55432/licdb"` ; `python -m pytest` SEE: `database = PostgreSQL (real Alembic migrations)` and `137 passed`. Stop with `pg_ctl.exe -D C:\temp\lic_pg stop`. (This database is scratch: the test run DROPS schema `public` in it. Never use a real one.)
5. Local server (for S3b later): follow "Run it locally" in `license-server\README.md` (own dev key with `gen-keypair --out-dir C:\secrets\medverse`, then `public-key-add ... --status active --environment dev`, `migrate`, `create-admin`, `python -m license_server`). SEE `{"status":"ok","version":"0.1.0"}` at http://127.0.0.1:8480/healthz. Then in PowerShell, create a customer, tenant and licence through `/admin/v1/...` and activate once through `/v1/licences/activate` (README has the order; `LICENSE_DOCS=1` gives `/docs`). SEE a `token` in the answer; a second computer name on a 1-device licence gives `device_limit_reached`.
6. BRING BACK: the two `pytest` summary lines (and the header lines), any FAILED output, and whether step 5 worked (`gen-keypair` must REFUSE a folder inside the repo: try `--out-dir .\x` once and tell me it said REFUSED).

### Test 9 - the desktop licence client on your PC (TEST_MATRIX L-3, L-4, L-5, S3b-1..S3b-6)
Needs: Test 5 done (service and database work) OR at least `python -m app.desktop up`; Test 8 step 5 done (your own DEV key pair, local licence server on http://127.0.0.1:8480 with its public key file, e.g. `C:\secrets\medverse\lic-dev-2.public.json` from `export-public-keys`); NORMAL PowerShell for the tests and an ADMINISTRATOR PowerShell only where marked. Use a test database, not your real shop data.
1. Tests: `cd <repo>\backend` ; `python -m pytest tests\test_licence_client.py tests\test_licence_units.py tests\test_licence_api.py tests\test_deploy_modes.py -q` (the `license-server` folder must sit next to `backend`; `pip install -r ..\license-server\requirements.txt` once). SEE: all green; the first three files are 99 tests. FAILURE: any `FAILED` line.
2. Fingerprint: `python -m app.licensing fingerprint` twice. SEE: the same 64 hex characters both times. (On a second PC it must differ.) Never paste it anywhere public.
3. Settings in `medverse.env` (config folder): `MEDVERSE_LICENSE_SERVER_URL=http://127.0.0.1:8480`, `MEDVERSE_LICENSE_PUBLIC_KEYS_FILE=<your public key file>`, `MEDVERSE_ALLOW_DEV_LICENCE_KEYS=1`. Restart the service. In the licence server admin API create customer, tenant (note its `store_id`), licence (note the key, shown once) with `device_limit` 2.
4. `python -m app.licensing status` SEE `state=unlicensed`. Then `python -m app.licensing activate --key MVLK-... --shop-name "Test Shop" --owner-name "Me" --mobile 9990001111 --username owner1` (the password is asked). SEE `OK activate`, `state=valid writable=True`, `shop(tenant)=<the store_id>`. FAILURE: `ERROR [code]`: bring the code back.
5. File and ACL: open `%ProgramData%\Medverse\license\licence.json` (ADMINISTRATOR PowerShell): SEE a `record` and a `mac`. Run `python -m app.desktop acl` then `python -m app.desktop acl-show`. From a NORMAL (non-admin) account, `type %ProgramData%\Medverse\license\licence.json` must say access denied. Then `Select-String -Path "$env:ProgramData\Medverse\logs\*" -Pattern "MVLK-","device_secret"` must find NOTHING (also search for your password and the key).
6. App: open the app, log in as `owner1`, make one sale. SEE it works. Stop the licence server. `python -m app.licensing refresh` SEE `refresh: offline network` and still `state=valid`; the sale still works.
7. Revoke: start the server, revoke the licence in the admin API, `python -m app.licensing refresh` SEE `verdict licence_revoked`, `state=revoked`; in the app a new sale is REFUSED with "This licence was withdrawn ... Read-only mode." while reports and the product list still open. Reinstate, `refresh` SEE `refresh: ok`, sale works again.
8. Expiry: renew the same licence so that it expires in 3 minutes (`/licences/<id>/renew`), `refresh`, wait 3 minutes. SEE sale refused with "The licence has expired.". Renew to a year, `refresh`, works.
9. Clock (turn automatic time OFF first, ADMINISTRATOR): set the PC date back one day. SEE `python -m app.licensing status` -> `clock_rollback`, sale refused "clock is earlier". Set the date back to the correct one and turn automatic time ON: `valid` again (if it stays `clock_rollback`, run `refresh`; bring that back).
10. Restart the service: `status` is still `valid` (the licence file survives). Delete `licence.json`: sale refused "not activated"; reads work. `activate --key ...` again (no shop options needed now; it must say `reactivate`).
11. `python -m app.licensing deactivate --yes` SEE the file gone and `state=unlicensed`; the admin API shows the device deactivated and the slot free.
12. BRING BACK: the pytest summary of step 1, the console output of steps 2, 4, 6, 7, 8, 9, 11 (with the licence key and password replaced by XXX), the result of the log search in step 5, and any step that behaved differently from what is written here.

### Test 10 - the installer on a CLEAN Windows VM (TEST_MATRIX S3c-1..S3c-9)
Needs: Windows 10/11 x64 VM with a snapshot, Inno Setup 6, the builds from Test 7 (service AND launcher, service built with `-FrontendDist` of `npm run build:desktop`), the PostgreSQL 16 zip binaries folder, WinSW-x64.exe, the licence server and a real licence key (Test 8 / 9). No certificate needed (unsigned is fine for this test).
1. Build: `powershell -ExecutionPolicy Bypass -File installer\build_installer.ps1 -Version 0.1.0 -ServiceDist <...> -LauncherDist <...> -PgDist <...> -WinSwExe <...>`. SEE the UNSIGNED banner, `Medverse_Setup.exe`, its size and SHA-256. Tell me any Inno compile error word for word (first run, expect to fix the `.iss`).
2. Build a second, higher version (`-Version 0.1.1`) for the upgrade test.
3. VM snapshot -> ADMINISTRATOR PowerShell: `installer\test_installer.ps1 -Setup <0.1.0 exe> -NewSetup <0.1.1 exe>`. When it asks, open Medverse from the desktop shortcut, ACTIVATE on the first screen with a real key (shop details), make one bill, press Enter; after the upgrade check that the bill is still there and billing works, press Enter. SEE PASS on every line; copy the FAIL lines.
4. By hand, snapshot restored each time: run `Medverse_Setup.exe` normally (double-click) and click through (a) Single PC, (b) LAN Server, (c) Cloud Sync (name + code), (d) LAN Client with a server address. For (d) SEE: NO `service\`, `pgsql\`, `winsw\` folder in Program Files, NO Medverse service, shortcut opens the address you typed. For (a) SEE the "Open Medverse now" box and the activation page.
5. Normal (not silent) uninstall: SEE the dialog; the delete box is unticked; Uninstall keeps `ProgramData\Medverse`. Run the setup again: no first-run page, same shop. Uninstall again with the box ticked: SEE the second question, answer Yes: `ProgramData\Medverse` is gone.
6. Licence page: `Licence` button (owner) shows status; "Check now" offline says "No internet connection"; stop the licence server -> yellow strip only after the check is overdue; revoke -> red read-only strip and a bill is refused.
7. BRING BACK: installer size, build output, `fresh.log` / `upgrade.log` (search them for your licence key: must be absent), the PASS / FAIL list, screenshots of the wizard pages and the uninstall dialog, anything that looked wrong.

### Test 11 - the cloud gateway on AWS and a real desktop (TEST_MATRIX S3d-8..S3d-11; needs your answers on hosting H1/H2)
Needs: the AWS account of the licence server (or the host you choose), a PostgreSQL database for the gateway, a Gemini key, a Resend account with a verified sending domain, a Meta WhatsApp Business account with a phone number, the two templates approved (texts in `cloud-gateway/docs/API_CONTRACT.md` section 10), the S3b licence client on a Windows PC with a real licence (Test 9).
1. In `cloud-gateway/`: `python -m pytest` (SEE 126 passed). Put the secrets in the server environment (see `gateway.env.example`; `GATEWAY_ENV=prod`, key file = the PRODUCTION `license_public_keys.json`, not the dev one), run `python -m cloud_gateway check` (SEE OK and the key ids), then `python -m cloud_gateway migrate`, then `python -m cloud_gateway serve` behind HTTPS.
2. `curl https://<gateway>/healthz` SEE `{"status":"ok",...}`. `curl -X POST https://<gateway>/v1/bill-scan` without a token SEE `token_missing`.
3. On the Windows PC add `MEDVERSE_GATEWAY_URL=https://<gateway>` to `medverse.env`, restart the service. Scan a real purchase bill in Bill Entry (SEE the same fields as the cloud product), send one invoice e-mail to an address on `GATEWAY_EMAIL_TEST_RECIPIENTS` (SEE sent), send one WhatsApp bill (SEE the template arrive on the phone).
4. Unplug the network and repeat all three: SEE the plain messages ("No internet ...", "Internet nahi hai ..."), billing still works. Plug in again, queued e-mails go out by themselves.
5. Hit a limit on purpose: set `GATEWAY_LIMITS_JSON={"bill_scan":[6,2,600]}`, scan three bills: SEE the third refused with the limit text.
6. Add the licence id to the denylist file: SEE `licence_revoked` text on the next send, no restart needed. Remove it again.
7. BRING BACK: `/healthz` output, the gateway log lines of steps 3 to 6 (search them for the Gemini / Resend / Meta keys, your licence token and a customer address: all must be ABSENT), Meta template approval status, anything unclear.
### Test 12 - LAN Server on two real PCs (TEST_MATRIX S4a-5, S4a-6, S4a-7, N-3, N-4, N-5, N-6, LAN-7)
Follow `docs/local-first/runbooks/LAN_RUNBOOK.md` sections 2 and 3 on a server PC (installed as LAN Server) and a second PC on the same Wi-Fi or cable network.
1. Server PC: install with `Medverse_Setup.exe`, type LAN Server. After the install: `medverse_service.exe tool firewall status` SEE both rules `true`; `tool lan-check` SEE `"ok": true`; `tool lan-cert show` SEE a `ca_sha256`.
2. Server PC browser: `https://localhost:8443/api/lan/identity` SEE JSON, the PC name, the IPs.
3. Second PC: runbook section 3 steps 1 to 6. SEE the padlock without warning only AFTER the CA is installed; SEE the thumbprint starts with the 8 characters from the server PC; sign in as a normal user.
4. Discovery line (section 3 step 7) SEE one JSON line; if it times out, note whether the PCs are on Wi-Fi.
5. Set the server PC's network to Public: SEE the second PC cannot open the page; back to Private: it opens again. Run `tool firewall status` while Public and paste the `steps` it prints.
6. Sign in on both PCs, then open `https://<server>:8443/api/lan/sessions` as the owner (browser address bar): SEE two rows with device names. End the second PC's session (`POST .../revoke`, e.g. browser console `fetch(url,{method:'POST'})`): SEE the second PC must sign in on its next click.
7. Rename the server PC: `tool lan-cert ensure` SEE `ca_created: true`, and the second PC shows a certificate warning until runbook section 3 is repeated.
8. Idempotency by hand (S4b adds the automatic retry): send the same sale twice with one `Idempotency-Key` header (`curl.exe --cacert medverse-lan-ca.crt`, header module doc in `core/idempotency.py`): SEE one bill only.
9. BRING BACK: outputs of steps 1, 2, 4, 5 and 6, any certificate warning text, whether discovery worked, the Windows version of both PCs.
### Test 13 - LAN client on a second PC: connection window, banners, no duplicate bill (TEST_MATRIX S4b-6, S4b-7; do it together with Test 12)
Server PC: Test 12 done (server running, firewall rule, CA created). Second PC: install `Medverse_Setup.exe`, type LAN client.
1. Start Medverse on the second PC. SEE the "Connect to your Medverse server" window. Type the server PC name, press Test connection. SEE either "Compatible" with the name / version / shop id, or the certificate box.
2. If the certificate box appears: on the server PC read `ca_sha256` at `https://localhost:8443/api/lan/identity`, type its first 12 characters, press Trust and continue. SEE the Windows question: answer Yes. Then Open Medverse. Try typing a WRONG fingerprint first: SEE it refuse.
3. Close and start Medverse again. SEE it opens the server's screen directly (no window). Sign in, make one normal sale.
4. **Cable test (the acceptance):** on the second PC start a new sale, add an item. Unplug the SECOND PC's network cable (or switch its Wi-Fi off). SEE within about 30 seconds the yellow then red strip. Press Save: SEE "Nothing was saved ..." and no bill in the list. Plug the cable back. SEE the strip disappear by itself within about 30 seconds.
5. **Duplicate test:** start a sale, press Save, and WHILE the screen says "saving" unplug the cable (do this a few times; it is a timing game). SEE the message that the bill may or may not have been saved. Plug the cable in, wait for the strip to go, press Save ONCE more. Then open the sales list on the server PC: SEE exactly ONE bill for that sale (check the invoice numbers: no two with the same items and time).
6. Stop the Medverse service on the server PC (services.msc) for a minute: SEE the red strip on the second PC. Start it again: SEE it recover.
7. Update test (if you can): install a newer build on the server only: SEE the red "server was updated" strip on the second PC after at most 30 seconds; F5 clears it; a client launcher that is older than the server says to update THIS PC.
8. BRING BACK: what each strip looked like and its text, how long recovery took, the result of step 5 (how many bills), the launcher log `%LOCALAPPDATA%\Medverse\launcher.log` (it contains no passwords or customer data), the Windows version.
### Test 14 - LAN hardware drills (TEST_MATRIX S4c-6, N-8, N-14, LAN-1..LAN-6; do them together with Test 12 and 13)
Follow `docs/local-first/runbooks/LAN_TEST_RUNBOOK.md` and fill the results table in its section 6: two PCs on Ethernet, two on Wi-Fi, one Ethernet + one Wi-Fi (the bill test of section 2 in each), firewall off / on / removed / wrong (Public) profile (section 3), normal restart, service stop, power cut of the server and of a client (section 4), DHCP address change (section 5).
BRING BACK: the filled table, the Windows versions, the router model, the last 200 lines of `C:\ProgramData\Medverse\logs\service.log` after the power cut drill, and any screen text you did not expect.
### Test 15 - migration 0025 on your cloud database copy and on a Windows desktop (TEST_MATRIX S5a-6, S5a-7)
1. **Cloud copy (AWS, do NOT run on the live database):** restore last night's backup into a scratch PostgreSQL. Check `SELECT version();` is 13 or newer (older: tell me, the migration then needs `CREATE EXTENSION pgcrypto`). Run `alembic upgrade head` from `backend/` and note the time. SEE `alembic current` = 0025. Run: `SELECT count(*) , count(DISTINCT sync_uuid) FROM sales;` SEE equal numbers, no NULL. Run `alembic downgrade 0024` then `alembic upgrade head` again: SEE both work.
2. While step 1's upgrade runs on the copy, from another session run an UPDATE on a sale row: note how long it waits (this is the lock time the live deploy would have).
3. **Windows desktop:** install the S5a build over a copy that has a few days of bills (or create 20 bills, a purchase, a refund, a transfer). Open Medverse, make 5 more bills. Run `"C:\Program Files\Medverse\service\medverse_service.exe" tool ledger-check --home C:\ProgramData\Medverse`. SEE `"ok": true` and mismatches 0.
4. BRING BACK: PostgreSQL version of the cloud, upgrade seconds, the lock wait of step 2, the ledger-check output, anything unclear.

### Test 16 - sync server on a Windows PC and on AWS (TEST_MATRIX S5b-13; later, together with S5c)
1. **Windows PC (optional, needs a PostgreSQL 16 `bin` folder, e.g. the one the desktop product ships):** open PowerShell in `sync-server\`, `python -m venv .venv`, `.venv\Scripts\pip install -r requirements-dev.txt`, `$env:SYNC_TEST_PG_BIN = "C:\path\to\pgsql\bin"`, `.venv\Scripts\python -m pytest`. SEE `145 passed` (or the pg tests skipped with a clear reason; PostgreSQL must not run as administrator). BRING BACK: the last line, and any hang longer than 5 minutes (the harness has a 25-minute deadline that stops the server).
2. **Volume on your own hardware (optional):** `$env:SYNC_TEST_PG_BIN = ...; .venv\Scripts\python -m scripts.volume --events 1000000 --json volume.json` (about 10 minutes). BRING BACK `volume.json`.
3. **AWS (after you answer E and the hosting questions):** follow `sync-server/docs/AWS_DEPLOYMENT.md`; first only `GET /healthz` and `python -m sync_server.cli migrate` on a scratch RDS. Nothing else can be tested until the licence server issues sync tokens.

### Test 17 - PostgreSQL version of the real cloud database and migration 0025 on a COPY (do this BEFORE anything else on AWS; it is Test 15 made concrete)
1. Run the compatibility check from DECISIONS.md ("Compatibility check of the cloud PostgreSQL") with the account that will migrate. BRING BACK the full output (`version()`, `server_version_num`, `gen_random_uuid()` result, size, extensions) and the RDS instance line.
2. Take a manual RDS snapshot, restore it to a scratch instance, run migration 0025 there (`alembic upgrade head` with the SaaS `DATABASE_URL` pointing at the scratch instance), note the time, then `alembic downgrade` to the previous revision and upgrade again. BRING BACK the timings and any error. Nothing is run on the real database until this passes.
3. Sync database: create the separate database on the same instance (or a scratch one) and run `python -m sync_server.cli migrate`; BRING BACK the result. Check `max_connections` against the pools of both services.
### Test 18 - S5d on real machines (do after Test 17; none was run)
1. Windows PC, desktop `sync` mode: pair with a code, run onboarding as joiner_empty, then as joiner_with_data on a copy of a real shop: read the merge report, approve it as owner, check that every printed invoice number is unchanged and stock equals the ledger. Also test the pre-join restore (`rollback`). BRING BACK the report and timings.
2. Restore an old desktop backup on one PC, check that the agent stops and asks the owner for recovery, confirm recovery, and check that the next invoice number does not clash (`GAP_BASE` 9000).
3. Real AWS: send traffic above the per-device limit and check the 429 / Retry-After and the agent back-off; try the recovery endpoint with an owner key and with a support key (must fail). Note the limiter is per process (R20).
4. Real cloud database copy: run migrations 0026, 0027 and sync-server 0002 with timing, downgrade and upgrade again. This is part of Test 17.
Tests 12 to 17 stay PENDING.

### Test 19 - S5e on real machines (do after Test 18; none was run)
1. Windows PC, desktop bundle, `sync` mode, signed in as owner: open **Sync** in the top bar. Check: the headline matches reality; **Sync now** works; unplug the network and check the headline and "Last received" wording; edit the same medicine's price on two PCs at the same time and check **Edits made on two computers at once** (both values shown, **Seen** removes it from the open list and changes no price); the **Computers of this shop** list shows both PCs (one marked "this one") and a PC that is switched off becomes "Not seen lately" after about 10 minutes. BRING BACK screenshots at 1366x768 and anything that is cut off or unclear.
2. **Check against the cloud** on a copy of a real shop with at least two PCs in step: expect "Matches the cloud". Then make a difference on purpose (for example add a customer with SQL outside the app) and check the list names it and that nothing is changed by the check. BRING BACK the timing for the real size.
3. Kill the app (Task Manager, End task) once while it is sending and once while it is receiving, start it again, press **Sync now** on both PCs and run the check on both. Expect "Matches the cloud" and no duplicate invoice or stock movement.
4. Real AWS: set a pairing code with the ops key (`PUT /v1/ops/tenants/{t}/pairing`), then join a third PC with a wrong code (expect the message `pairing_invalid`, no block) and then the right one. Clear the code (`DELETE`) and join a fourth PC without one.
5. Housekeeping: set `MEDVERSE_SYNC_MAINTENANCE_SECONDS=600` on one PC, leave it running 15 minutes, and look for the sweep and ledger-check lines in `sync_log` and "Housekeeping last ran" on the Sync page.
6. The PostgreSQL variants: with a PostgreSQL 16 `bin` folder and a non-root user run `pytest tests/test_sync_s5e_ops.py tests/test_sync_s5e_crash.py` in `backend` with `SYNC_TEST_PG_BIN` set (the real-kill file `tests/test_sync_s5e_kill.py` is SQLite-only by design), and `pytest tests/test_s5e_server.py` in `sync-server` with `SYNC_TEST_PG_BIN` set. Expect no skips in those three files. Also run sync-server migration 0003 on a copy of the real cloud database (`upgrade`, `downgrade 0002`, `upgrade`) and time `GET /v1/integrity/summary` on a store with the most events you have.

### Test 20. S5f on two real PCs (the simulator's scenarios by hand)
Needs two Windows PCs on the same store, both live (Test 19 done), the cloud sync server reachable.
1. **Both bill offline:** switch both PCs off the network, bill the same medicine on both, reconnect. Both numbers must differ (`INV-A...` / `INV-B...`), stock must be the same on both, the Sync page must say everything is in step.
2. **Last unit:** a medicine with exactly 1 unit; sell it on both PCs offline; reconnect. Expect stock -1 on both, both bills present, one `negative_stock` conflict per PC (look for it where conflicts are shown and in `sync_log`); then buy 5 and check the stock is 4.
3. **Same customer:** edit the address on PC A and the notes on PC B offline: both must survive. Then edit the SAME field on both: both PCs must end with the same value.
4. **Refund across PCs:** refund on B a sale made on A (online, then offline). Do NOT refund the same sale on both offline unless you want to see the D18-A behaviour.
5. **Wrong clock:** set one PC's clock 6 hours ahead, bill and edit; then 3 days ahead and edit the same field as the other PC: the other PC's real edit must win on both. Set the clock back and check "Housekeeping last ran" moves within a day.
6. **Kill during sync:** end the app from Task Manager while a large push or pull is running; start it again: the Sync page must reach "in step" and the integrity check must say `match`.
7. **Windows re-run of the S5f fixes:** in `backend`: `pytest tests/test_sync_s5e_kill.py tests/test_sync_s5e_ops.py tests/test_sync_s5e_crash.py tests/test_deploy_modes.py tests/test_sync_s5d_api.py` (expect no failures); in `frontend`: `npm test` (expect 57 passed). Tell me the Node version (`node --version`).

### Test 21. S6a release pipeline on Windows (never run; the sandbox has no Windows, no Inno Setup, no signtool, no certificate, no AWS)
Follow [RELEASE_HOWTO.md](../runbooks/RELEASE_HOWTO.md) from a clean checkout of the S6a commit. Nothing is passed until you report a real result.
1. **Key:** `python -m medverse_release gen-keypair ...`, paste the public JSON into `release\keys\update_public_keys.json`, back up the private file. Check the tool refuses a `--private-out` path inside the repo.
2. **Tests on Windows:** in `release`: `python -m pytest -q` (expect all passed; tell me the Python version). The same tests ran on Linux only.
3. **One command:** `python -m medverse_release build --version 1.0 --channel beta --min-supported 1.0 --notes "test" --out C:\MedverseReleases\v1.0 --pg-dist <pgsql> --winsw <WinSW-x64.exe>`. Check the folder tree, `release_report.json` (every Windows step `RAN`), `manifest.json` (`fake: false`, `authenticode: signed`, `db_schema_revision: 0027`, size and sha256 equal to `Get-FileHash`), and `signtool verify /pa releases\v1.0\Medverse_Setup.exe`.
4. **Without the certificate variables:** unset `MEDVERSE_SIGN_PFX` and build again: the manifest must say `unsigned` and `upload` must refuse it.
5. **Install** the built `Medverse_Setup.exe` on a clean VM (Test 10) and run the silent upgrade `Medverse_Setup.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART /UPGRADE /LOG=...` over it (exit code, `healthz`).
6. **Dry runs:** `upload` and `promote --to stable` without `--execute` must print the plan and send nothing. Put a file `.env` into the release folder: both must refuse.
7. **AWS (after you did the checklist):** a real `upload --execute`, then `promote --to stable --execute`; download `https://<downloads domain>/download/Medverse_Setup.exe` on another PC and compare its SHA-256 with `channels/latest-stable.json`. Try to upload the same version again: it must refuse.

### Test 22. S6b updater on Windows (never run; the sandbox has no Windows, no service, no PostgreSQL, no signed installer)
Needs Test 21 done (a signed v1.0 and a signed v1.1 on the beta channel) and a test PC with v1.0 installed and some real data (a few bills). Steps are in [RELEASE_HOWTO.md](../runbooks/RELEASE_HOWTO.md), section "Updater on a customer PC". Nothing is passed until you report it.
1. `python -m pytest -q` in `updater` on Windows (Python version please). `check` shows the notes and changes nothing.
2. **Happy path:** `apply`. Check: Medverse runs as 1.1, the bills are all there, **Updates** page says "The last update worked", `updates\update.log` has `download_verified`, `rollback_ready`, `installer_exit`, `result`. Run `apply` again: "up to date".
3. **Busy:** keep a slow action running (or hold Save on a bill) and run `apply`: exit 10, nothing changed. Start a sync cycle (sync mode): the same.
4. **Bad installer:** corrupt one byte of `releases\v1.1\Medverse_Setup.exe` on a test bucket (or a local server): `bad_hash`, file deleted, nothing changed. A manifest signed with another key: refused. Installer signed by a certificate whose thumbprint is NOT in `trusted_thumbprints`: refused.
5. **Failed update:** publish a v1.2 whose migration fails (or stop the service from another window during the upgrade). The result must be `rolled_back`: v1.1 runs again, every bill still there, **Updates** shows the warning. Check `C:\Program Files\Medverse.failed-update` is gone. **This is the most important test: the roll back starts PostgreSQL with `medverse_service.exe db start`, restores with `db restore --replace-live --yes`, stops it and starts the service; none of it has ever run on Windows.**
6. **Disk / permissions:** run `apply` without administrator rights: it must fail with nothing changed.
7. Report what the installer's silent upgrade did to the running service (does it stop and start it itself? how long until `healthz` is up?) so S6c can set the right timeouts.
