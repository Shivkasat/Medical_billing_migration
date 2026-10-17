# PROJECT_DOCS — Pharmacy / Medical Billing SaaS

> **Generated:** 2026-10-09 · **Commit id:** NOT PROVIDED (placeholder `<YAHAN COMMIT ID PASTE KARO>` was not replaced, and neither zip contains a `.git` folder) · **Mode:** FIRST RUN (no previous `PROJECT_DOCS.md` was attached)
> **Inputs read:** `billing_app_full.zip` (legacy Flask, the source of truth for behaviour), `billing_initial_setup.zip` (new `backend/` FastAPI + `frontend/` React + `MIGRATION_TRACKER.md`).
> **Not read on purpose:** `.env` (a real `.env` is present in the Flask zip; only the variable *names* were listed, never the values).
> **Conventions:** `file:function (Lnn)` = source reference (paths relative to the zip root of the project it belongs to; Flask = `billing_app_full/`, FastAPI = `backend/`). **UNVERIFIED** = could not be confirmed from code alone (needs a running Postgres / browser / production). Where a statement comes from the tracker rather than from code, it says so.

> **Updated 2026-10-17 (#16):** Config section Phase 3 (tests + docs, no feature, no app code changed) — top Changelog row, §3 (table count), §5.7b, §5.18, §7.2b, §8.2, §9.2, §11, A104 decided, A112–A116; the #15 row now points at `0baeb7b` (user-given). **Run by the user on `0baeb7b`:** `npm run typecheck` ok, `npm run build` ok, browser spot-checks ok (details in §7.2b). **Written, NOT run anywhere:** `tests/test_client_manufacturers.py`, `tests/test_client_products_config.py`, `scripts/mutation_d31.py` (the assistant sandbox has no pytest / fastapi / sqlalchemy).
> **Updated 2026-10-17 (#15):** Config section Phase 2 (frontend only) — top Changelog row, §7.2b, A106–A111; the #14 row now points at `b838c9b` (user-given). (Not run in the sandbox: `npm run typecheck`, `npm run build`, browser — the user ran them afterwards, see #16.) `config_plan.md` was not in the inputs.
> **Updated 2026-10-16 (#12):** Step 11a (K39 Option A) — Alembic scaffolding added under `backend/` (`alembic.ini`, `alembic/`, `scripts/generate_baseline.ps1`, `tests/test_migrations.py`); §8.1 + K39 + top Changelog row. Baseline revision not generated, nothing run, no DB touched.
> **Updated 2026-10-16 (#11):** Phase 7 step 10d (docs only) — the repo has no Flask file (`git ls-files`, user-given), so nothing was deleted; K39 (no working schema-migration path in the new repo) + A99 added, K38 marked confirmed on the user's PC (launcher port 8000, CSS fine). Top Changelog row. No app code changed (one `main.py` docstring line).
> **Updated 2026-10-16 (#10):** K38 — unstyled page on Windows (CSS served as `application/x-css`) fixed in `core/spa.py` + `tests/test_spa_mime.py`. Not yet confirmed on the user's PC. Sandbox: spa tests 19 passed.
> **Updated 2026-10-16 (#9):** Phase 7 step 10c (end-to-end journeys) added — top Changelog row, §11, A98. 10b was not pushed on its own: the user pushes 10b + 10c together, so there is still no commit id after `aa3963b`. New: `backend/scripts/e2e_flows.py` (7 flows shared by pytest and the live runner), `backend/tests/test_e2e_portals.py`, `backend/scripts/e2e_live.py`. Sandbox: full suite 1447 passed; live runner 7/7 on real uvicorn + PostgreSQL 16 (twice). **Not run:** browser E2E, Windows launcher, hosting platform, Redis. No application code changed.
> **Updated 2026-10-15 (#8):** Phase 7 step 10b (root `Procfile` -> uvicorn, offline launcher `run_offline.ps1` / `.bat`) added — top Changelog row, §2 (deployment tiers), §10 K36–K37, §11, A95–A97, D30 (tracker). Base = last pushed commit `aa3963b` (Steps 9b + 10a, user-given; `.git` absent). User ran on his machine (`aa3963b`): `npm run typecheck` ok, `npm run build` ok, uvicorn alone on `http://localhost:8000` (client login, `/sales/login`, `/superadmin/login`, login-as round trip) ok, `pytest tests/test_spa.py` ok (counts not given); Postgres NOT run. User decisions: K35 kept, A83 1:1, K29 1:1, A86 accepted, A94 accepted. Assistant sandbox: new `tests/test_deploy_files.py` 8 passed; Procfile command run with `sh`; **`run_offline.ps1` / `.bat` NOT run (no PowerShell)**.
> **Updated 2026-10-15 (#7):** Phase 7 step 10a (FastAPI serves `frontend/dist` + CSP without `unsafe-inline`) added — top Changelog row, §2.3, §2.4, §10.2, §11, A92–A94. The user said "continue, commit id baad mein", so the commit id of 9b (#6) is not known yet and its §8 row stays *pending*. Verified in the assistant sandbox only: full `pytest` 1431 passed (SQLite), build, Playwright vs uvicorn alone; nothing new on the user's machine.
> **Updated 2026-10-15 (#6):** Step 9b (Sales Executive portal UI, frontend only) added — top Changelog row, §7.2, §11, A86–A91; base = last pushed commit `a0c467b` (Step 9a, user-given). The user's "what I ran / counts" and the 9a decisions (K35, A83) were left empty, so nothing NEW is marked verified on the user's machine; K35 stays "store only" and A83 stays 1:1. **In the assistant sandbox npm was online this time:** real `npm install`, `npm run typecheck` (0 errors) and `npm run build` pass for 9a + 9b; a Playwright click-through against the real backend (uvicorn, SQLite) passed for 9b (21 checks) and for the 9a login-as round trip. This replaces the "stub typings only" caveat of the #5 note below for the sandbox; the user's machine is still unverified.
> **Updated 2026-10-15 (#5):** Step 9a (Super Admin portal UI, frontend only) added — top Changelog row, §7.2, §11, A78–A85; base = last pushed commit `410e70a` (Step 6b-2, user-given; the user's "what I ran / counts" and 6b-2 decision placeholders were left empty, so nothing NEW is marked verified on the user's machine; the earlier 6b-2 paste — 295 passed / 1 failed, fix not re-run — stays as recorded; D29 / K35 / A70 / A71 stay at their defaults). **9a was checked only with a TypeScript strict check against hand-written stub typings** (real npm packages not installed, npm offline): no real `typecheck`, `build`, browser run or login-as round trip.
>
> **Updated 2026-10-14 (#4):** Step 6b-2 (Super Admin portal part 2, backend only) added — top Changelog row, §5.17, §9.2, K35, A70–A77; base = last pushed commit `6654447` (Step 6b-1, user-given; the user's "what I ran / counts" and 6b-1 decision placeholders were left empty, so NOTHING is marked verified on the user's machine for 6b-1; K34 stays 409). **6b-2 tests were written but NOT RUN in the assistant sandbox** (no pytest / fastapi / sqlalchemy, pip offline). The user then ran pytest on their machine: **295 passed, 1 failed** (the failure was a wrong expectation in `test_logs_show_the_new_6b2_actions_too` — `client.create` provisioning row; fixed, fix not re-run). In-memory SQLite only, Postgres still NOT run.
>
> **Updated 2026-10-14 (#3):** Step 6b-1 (Super Admin portal part 1, backend only) added — top Changelog row, §5.16, §9.2, K34, A61–A69; base = last pushed commit `51eca63` (Step 6a, user-given; the user's "what I ran / counts" placeholders were left empty, so NOTHING is marked verified on the user's machine for 6a). **6b-1 tests were written but NOT RUN** (assistant sandbox: no pytest / fastapi, pip offline; only `py_compile`).
>
> **Updated 2026-10-14 (#2):** Step 6a (Sales Executive portal, backend only) added — top Changelog row, §5.15, §9.2, K33, A53–A60; base = last pushed commit `e792896` (user-given; user ran pytest + frontend on it, no error, counts not given — Postgres still NOT run).
>
> **Updated 2026-10-14:** Steps 4r + 5a + 5b (backend) and 8m (frontend) added — top Changelog row, §5.14, K31 / K32, A49–A52; base = last pushed commit `e953889` (user-given). Earlier header text follows.
>
> **Updated:** 2026-10-13 (Steps 4i + 4j added — top Changelog row; earlier: UPDATE run — only what changed is edited; see the top Changelog entry) · **Base = last pushed commit `fffbd2f`** (user-given; not independently cross-checked) · **Code of the last two sessions (8c Settings + 8d Suppliers; 8e Products + 8f Purchases + 8g Expiry / Supplier Returns, frontend only): pending commit — the last-pushed-commit id was left as `<ID>` by the user, so no id is recorded for 8c / 8d** · **Inputs this run:** `billing_initial_setup/` (migration repo) and `billing_app_full/` (read-only Flask source). `.env` files were not opened or read.

## Changelog

| Date | Commit | What changed |
|---|---|---|
| 2026-10-17 (#16) | base `0baeb7b` (user-given) · this session: **pending commit** | **Config section, Phase 3 (tests + docs, no new feature, no app code changed).** NEW `backend/tests/test_client_manufacturers.py` (58 functions = 69 items expected: every route, code UPPER + unique per shop, required / length 400s, 404s incl. another shop, permissions `inventory.*` (not `supplier.*`), audit row before commit [D20], the unique-constraint race branch, code edit / delete leave `products` / `purchases` alone, read-only shop, tenant isolation, support-mode audit label, backup export / import do not touch manufacturers [A104]), `backend/tests/test_client_products_config.py` (33 functions = 38 items expected: `pack_size / mfg_code / hsn_code` only when the key is sent, cut to 40 / 40 / 20, `mfg_code` as typed; `Medicine already exists.` on create + rename only, case / space insensitive, old duplicates stay editable; `import-codes`), `backend/scripts/mutation_d31.py` (31 deliberate bugs in `routers/manufacturers.py` + `routers/products.py`, `--check` / `--list` / `--only`, restores the file always). CHANGED: docs only (§3, §5.7b, §5.18, §7.2b, §8.2, §9.2, §11, A104, A112–A116, `backend/README.md` §1t, `.gitignore` `*.mutbak`, tracker D33). **User machine (`0baeb7b`):** `npm run typecheck` ok, `npm run build` ok, browser: Config page shows 3 pills, Medicines edit keeps stock / supplier unchanged, Bill Entry type-ahead pick + Enter, the import button — fine (no counts / details given). **Checked (assistant sandbox):** `py_compile`, AST checks of the two test files (no duplicate names, fixtures resolve, no unused imports), `mutation_d31.py --check` (all 31 mutations apply exactly once and the mutated source compiles; nothing was run). **NOT run:** pytest — neither new test file nor the mutation run has ever been executed (no pytest / fastapi / sqlalchemy in the sandbox); the first run has to be on the user's machine. |
| 2026-10-17 (#15) | base `b838c9b` (user-given) · this session: **`0baeb7b`** (user-given in #16) | **Config section, Phase 2 (frontend only, D32).** NEW `ui/TypeAhead.tsx`, `pages/ConfigPage.tsx`, `pages/ManufacturersPane.tsx`, `pages/MedicinesPane.tsx`, `pages/StockistsPane.tsx` (= the old `pages/SuppliersPage.tsx`, file removed). CHANGED `lib/nav.ts` ("Suppliers" tab → "Config", last tab), `App.tsx` (`/config`, `/suppliers` → `/config?tab=stockists`), `lib/queries.ts` (`Manufacturer`, `useManufacturersAll`), `pages/PurchaseBillForm.tsx` (Item + Mfg type-ahead), `frontend/README.md`. Backend untouched, no new tests. Plan-vs-code mismatches A106–A111. **User machine (after push of #14):** `upgrade_0003.ps1`, `alembic current`, `alembic check`, `pytest tests/test_models.py tests/test_migrations.py tests/test_client_products.py -q` ok (counts not given). **Checked (assistant sandbox):** TypeScript syntax transpile of the changed files (0 errors) + unused-import scan. **NOT run in the sandbox:** `npm run typecheck`, `npm run build`, browser (npm offline) — **the user then ran them on `0baeb7b` (see #16): typecheck ok, build ok, browser spot-checks ok.** |
| 2026-10-17 (#14) | base `7f4474e` (user-given) · this session: **`b838c9b`** (user-given) | **Config section, Phase 1 (backend only).** NEW table `manufacturers` (`models/business.py` `Manufacturer`; migration `0003_manufacturers.py` = one `create_table`, hand-written), NEW `routers/manufacturers.py` (`/api/manufacturers`, §5.18), `scripts/upgrade_0003.ps1` (backup + upgrade), `.gitignore` (`backups/`, `*.dump`). CHANGED `routers/products.py` (§5.7b: `pack_size / mfg_code / hsn_code` on POST / PUT only when sent, unique medicine name on create / rename, `POST /api/products/import-codes`), `tests/test_models.py` (`EXPECTED_TABLES` 24 → 25), `main.py` (register router). Plan-vs-code mismatches A100–A105; K40 (database per client, later). **Checked:** `py_compile` + model-vs-0003 column compare only. **NOT run:** pytest, alembic, the PowerShell script, browser (sandbox has no fastapi / sqlalchemy / pytest / alembic). **User machine (read-only B0 + earlier DB steps):** see tracker #12. |
| 2026-10-17 (#13) | base `805e084` · this session: **`7f4474e`** | **Purchases — Bill Entry screen + `purchases.supplier_invoice_no` (migration `0002`).** NEW `frontend/src/pages/PurchaseBillForm.tsx` (multi-line grid in the column order of the printed wholesaler bill; HSN is stored, never shown; saves via the existing `POST /api/purchases/bulk`), `backend/alembic/versions/0002_purchase_supplier_invoice_no.py` (hand-written, one nullable column). CHANGED `models/business.py`, `routers/purchases.py` (`_purch` key + optional bulk `invoice_no`; rest of bulk unchanged, D23 kept), `pages/PurchasesPage.tsx`, `lib/queries.ts`, `tests/test_client_purchases.py` (`PSHAPE` +1 key only). Money rule from 4 sample bills: Amount = Qty x Rate, %Disc deducted at the bottom, GST on the discounted amount. **NOT run:** pytest, alembic, typecheck / build, browser (sandbox has no sqlalchemy / alembic / node_modules). New tests deliberately not written (user: later). Existing DB needs `alembic stamp 0001` (after a backup) then `alembic upgrade head`. |
| 2026-10-16 (#12) | base `cc880d2` · same commit as #11 · this session: **`805e084`** | **Step 11a — K39 Option A: Alembic scaffolding in `backend/`.** NEW `backend/alembic.ini` (no URL), `alembic/env.py`, `alembic/script.py.mako`, `alembic/versions/.gitkeep`, `scripts/generate_baseline.ps1`, `tests/test_migrations.py` (3 tests; 2 skip until the baseline exists), `backend/README.md` §1s; §8.1 + K39 updated. The baseline revision `0001` is **not generated** (sandbox has no sqlalchemy / alembic / pip) — the user runs `generate_baseline.ps1`. No model, `seed.py`, DB, decision or `10c+` change; nothing stamped. **Checked:** `py_compile` of `env.py` + the test file only. **NOT run:** anything with alembic / sqlalchemy, the PowerShell script, pytest. The user left the A / B / C choice, the real-data question and the `alembic_version` result blank — Option A taken from the pasted target (assumption). |
| 2026-10-16 (#11) | base `cc880d2` (user-given) · this session: **`805e084`** | **Phase 7 / 10d — old Flask code removal (docs only).** User's `git ls-files` shows no Flask file in the repo (only `backend/`, `frontend/`, `Procfile`, `run_offline.*`, `.gitattributes`, `.gitignore`, `msg.txt`, `MIGRATION_README.md`, `MIGRATION_TRACKER.md`, `PROJECT_DOCS.md`); the old app is a separate local `billing_app_full`. Nothing deleted. Grep (assistant sandbox, `billing_app_full.zip` + `repo_cc880d2.zip`): `backend/` imports no `flask` / `flask_*` / `config` / `wsgi` / `seed` / `extensions`; `billing_app_full` appears only in docstrings / comments; `run_offline.ps1` installs only `backend\requirements.txt`. Docs changed: `MIGRATION_README.md` (no more "paste into the Flask repo root"), `backend/README.md` + `frontend/README.md` (`seed.py` → `python -m scripts.seed`), `backend/app/main.py` docstring. **New:** K39 (no working schema-migration path; re-read later the same session: the 3 old revisions were never a baseline, plan for Option A written up, NOT built, awaiting the user's OK), A99. **K38 now confirmed on the user's PC** (`cc880d2`: launcher on port 8000, client portal pages 200, CSS fine); user also ran `e2e_live` 7/7 (DB / `APP_ENV` not given). **NOT run:** any test (`fastapi` not installed in the sandbox; `py_compile` + grep / diff only), launcher build / `.env` / `-Lan` steps and the 3 pytest files (user gave no result). |
| 2026-10-16 (#10) | same unpushed base as #9 · this session: **`cc880d2`** (pushed together with 10b + 10c) | **K38 fix — stylesheet MIME type on Windows.** Bug found on the user's Windows PC (launcher, port 9000): the app showed up **unstyled**. `curl.exe -I` on the CSS file returned `content-type: application/x-css` (Python `mimetypes` reads the Windows registry; every response has `X-Content-Type-Options: nosniff`, so the browser drops the stylesheet). **Fix (10a code):** `backend/app/core/spa.py` pins the Content-Type of the types the build emits (`.css`, `.js`, `.svg`, fonts, images ...) when the frontend is mounted. NEW `backend/tests/test_spa_mime.py` (+6): a simulated broken registry still serves text/css, text/javascript, image/svg+xml; with the pin disabled 3 of them fail. **Checked (assistant sandbox):** `test_spa_mime.py` + `test_spa.py` = 19 passed; mutation (pin removed) fails the 3 asset tests. **NOT run:** on the user's Windows PC after the fix (he must re-run the launcher and look at the page), a real browser here; the full suite was not re-run after this change. |
| 2026-10-16 (#9) | base `aa3963b` (user-given; `.git` absent), 10b pushed together with this as `cc880d2` · this session: **`cc880d2`** | **Phase 7 / 10c — end-to-end journeys across the 3 portals (tests only, no app code changed).** NEW: `backend/scripts/e2e_flows.py` — 7 flows over the public HTTP API with one cookie jar per "browser" and the SPA's CSRF header: (1) Super Admin / executive / owner onboarding, (2) tenant isolation (B can not read / edit / sell / export / see audit rows of A) + no portal cookie works on another portal, (3) expired and suspended shop = read-only, renew / activate lifts it, (4) force-logout, (5) support-mode handoff incl. single-use link, return token, suspended shop, force-logout, (6) executive A vs executive B (IDOR), (7) CSRF enforced on all 3 logins. `backend/tests/test_e2e_portals.py` runs them in-process with CSRF ON (+8 items); `backend/scripts/e2e_live.py` runs the same flows against a running server (`python -m scripts.e2e_live --url ... --admin ...`; writes test shops — dev / staging DB only). CHANGED `backend/README.md` (§1r), `MIGRATION_README.md` (§7). **Checked (assistant sandbox):** `tests/test_e2e_portals.py` 8 passed (7 flows + registry); **full backend suite 1447 passed** (16m31s, SQLite, includes 10b's 8); mutation check: read-only guard off in `core/deps.py` -> 2 E2E flows fail, force-logout check off -> 2 flows fail (file restored, identical to the original); `python -m scripts.e2e_live` against real uvicorn + **PostgreSQL 16** (APP_ENV=development, CSRF on): **7/7 passed, run twice** on the same DB; against APP_ENV=production over plain http:// the live run stops at once with the Secure-cookie hint (K37, Python httpx cookie jar). **NOT run:** browser E2E (no Playwright / real browser this session), Windows / `run_offline.ps1`, a hosting platform, Redis, the 429 wait-and-retry path of the live script, production mode over https. Finding A98. 10d and `10c+` untouched. |
| 2026-10-15 (#8) | base `aa3963b` (user-given; `.git` absent) · this session: **`cc880d2`** (pushed together with 10c + K38) | **Phase 7 / 10b — `Procfile` + offline launcher run FastAPI (uvicorn); Flask code untouched (10d).** NEW at the repo root: `Procfile` (`web: cd backend && uvicorn app.main:app --host 0.0.0.0 --port $PORT --workers 4`, replaces the gunicorn `wsgi:app` line), `run_offline.ps1` + `run_offline.bat` (finds / creates the venv, creates `backend\.env` from `.env.example` and stops, builds `frontend\dist` when missing or sources are newer, then ONE uvicorn on `127.0.0.1:<port>`; `-Lan`, `-Port`, `-SkipBuild`, `-ForceBuild`), `.gitattributes` (Procfile LF, `.bat` / `.ps1` CRLF), `backend/tests/test_deploy_files.py` (+8 items, file-content checks only). CHANGED `backend/README.md` (§1q), `MIGRATION_README.md` (§6). No API / contract change; D30 (tracker) = default. **Checked (assistant sandbox):** new test file 8 passed; the exact Procfile command run with `sh` + `PORT` (production env + `ALLOW_MEMORY_RATELIMIT`): 4 server processes, `/healthz` 200, `/` and `/sales/login` = React shell, `/api/nope` = JSON 404, HSTS + `Secure` csrf cookie present; launcher-equivalent command from `backend/` with a `.env` (development): `/healthz` 200, no `Secure`, `/api/docs` 200; no `PORT` = uvicorn error; production without Redis flag = the existing guard. Old tests not re-run. **NOT run:** `run_offline.ps1` / `.bat` (no PowerShell in the sandbox — never run on Windows), a real hosting platform, Postgres, Redis, browser behaviour of `Secure` cookies on plain HTTP. Findings K36, K37, A95–A97. User decisions recorded: K35 kept, A83 1:1, K29 1:1, A86 / A94 accepted. 10c / 10c+ / 10d still todo. |
| 2026-10-15 (#7) | base: 9b state · this session: pushed as `aa3963b` (together with 9b, user-given) | **Phase 7 / 10a — FastAPI serves the React build + tighter CSP.** NEW `backend/app/core/spa.py` (`mount_frontend`, `SpaFallback`), `backend/tests/test_spa.py` (+14). CHANGED `backend/app/main.py` (`create_app(frontend_dist=None)`, `FRONTEND_DIST` env, default `<repo>/frontend/dist`; SPA fallback inside the 404 handler; CSP constant `_CSP` without `'unsafe-inline'` in `script-src` / `style-src`, `_CSP_DOCS` keeps it for `/api/docs` in dev / testing), READMEs. No API / contract change, no new decision. **Checked (assistant sandbox):** full `pytest` **1431 passed** (SQLite), `npm run typecheck` + `build`, Playwright against uvicorn alone (client portal 10 tabs, Sales click-through, login-as round trip, deep links): no CSP violation; an injected inline script is blocked. **NOT run:** user's machine, Postgres, Redis, `APP_ENV=production` (Secure cookie, HSTS). 10b / 10c / 10c+ / 10d still todo. Mismatches A92–A94. |
| 2026-10-15 (#6) | base `a0c467b` (user-given; `.git` absent) · this session: pushed as `aa3963b` (together with 10a) | **Frontend 9b — Sales Executive portal UI; backend untouched.** Pehle step: prompt ke placeholders khaali → koi naya "verified, user ke machine par" nahi likha; K35 = store only (kept), A83 = 1:1 (kept); Postgres NAHI. NEW `frontend/src/sales/` (10 files): `SalesAuth.tsx` (`useSales()` ← `GET /api/sales-exec/me`, `login` / `logout`), `SalesApp.tsx` (provider + `RequireSales` guard + `SalesLayout` + routes), `SalesLoginPage` ← `sales/login.html`, `SalesDashboardPage` ← `dashboard.html`, `SalesClientFormPage` ← `new_client.html` + `edit_client.html`, `SalesClientDetailPage` ← `client_detail.html` (renew / assign-trial / prepare credentials), `SalesCredentialsPage` ← `send_credentials.html`, `SalesCommissionPage` ← `commission.html`, `salesTypes.ts`, `salesHooks.ts`. Re-uses 9a (`confirmAction`, `statusBadge`, `money2`, `SaPlan`). CHANGED: `App.tsx` (`/sales/*` → lazy `SalesApp`), `frontend/README.md`. Contract = D10 / D27 (no new decision). **Checked (assistant sandbox):** `npm install`, `npm run typecheck` (0 errors), `npm run build`; uvicorn + SQLite + Vite + Playwright: 9b 21 checks pass (guard, login, create, edit, renew, assign-trial, credentials, commission, IDOR, logout), 9a login-as → client portal → logout → `/superadmin/dashboard` pass. **NOT run:** user's machine, Postgres, Redis, pytest, clipboard "Copied!" state, real WhatsApp open, phone width. Mismatches A86–A91. |
| 2026-10-15 (#5) | base `410e70a` (user-given; `.git` absent) · this session: pushed as `a0c467b` | **Frontend 9a — Super Admin portal UI; backend untouched.** Pehle step: prompt ke placeholders khaali → koi naya "verified, user ke machine par" nahi likha; D29 / K35 / A70 / A71 defaults unchanged; Postgres NAHI. NEW `frontend/src/superadmin/` (13 files): `SuperAdminAuth.tsx` (`useSuperAdmin()` ← `GET /api/superadmin/me`, `login` / `logout`), `SuperAdminApp.tsx` (provider + `RequireSuperAdmin` guard + `SaLayout` navbar + routes), `SaLoginPage` ← `superadmin/login.html`, `SaDashboardPage` ← `dashboard.html`, `SaClientsPage` ← `clients.html`, `SaClientFormPage` ← `new_client.html` + `edit_client.html`, `SaClientDetailPage` ← `client_detail.html`, `SaExecutivesPage` ← `sales_executives.html`, `SaExecutiveFormPage` ← `new_sales_exec.html` + `edit_sales_exec.html`, `SaBroadcastsPage` ← `broadcasts.html`, `SaLogsPage` ← `audit_logs.html`, `saTypes.ts`, `saHooks.ts`. CHANGED: `App.tsx` (`/superadmin/*` → lazy `SuperAdminApp`), `auth/AuthContext.tsx:logout` (returns `return_token`), `layout/AppLayout.tsx:onLogout` (support mode → browser goes to `/api/superadmin/support-return/{token}`, D18 / D29), `frontend/README.md`. Contract = D10 / D28 / D29 (no new decision). **Checked:** `tsc --noEmit` (strict) with stub typings only → 0 errors in the new files. **NOT run:** `npm run typecheck` / `build`, browser, Vite + uvicorn, Playwright, login-as → client portal → logout → return trip, Postgres, user machine. Mismatches A78–A85. |
| 2026-10-14 (#4) | base `6654447` (user-given; `.git` absent) · this session: pushed as `410e70a` | **Backend 6b-2 — Super Admin portal part 2 (`/api/superadmin/*`, D29); no frontend change.** Pehle step: prompt ke placeholders khaali → koi "verified, user ke machine par" nahi likha; 6b-1 ke D28 / K34 / A61–A69 defaults unchanged, K34 = 409; Postgres NAHI. NEW: 12 routes in `routers/superadmin.py` ← Flask `superadmin/routes.py` L361-L589 (10 rows): sales-exec list / create / detail / edit / deactivate / activate, `login-as` (`{token, url}`), `GET /support-return/{token}` (no auth, 302), `force-logout`, broadcasts GET / POST, `GET /logs`; `main.py` / `routers/auth.py` comments; `tests/test_superadmin_part2.py` (128 functions). Contract D29 (§5.17); finding **K35** (broadcasts are stored but never shown to clients), A70–A77. **NOT run:** pytest (no `fastapi` / `pytest` / `sqlalchemy`, pip offline), mutation check, uvicorn / curl smoke, old suite, Postgres, Redis, user machine; only `py_compile` + AST checks + `_commission` differential (20,027 inputs, 0 diffs). Phase 6 UI not started. |
| 2026-10-14 (#3) | base `51eca63` (user-given; `.git` absent) · this session: **`6654447`** (user-given) | **Backend 6b-1 — Super Admin portal part 1 (`/api/superadmin/*`, D28); no frontend change.** Pehle step: prompt ke placeholders khaali → koi "verified, user ke machine par" nahi likha; 6a ke D27 / K33 / A53–A59 defaults unchanged; Postgres NAHI. NEW: `routers/superadmin.py` (16 routes ← Flask `superadmin/routes.py` L55-L360, 14 rows), `main.py` wiring, `tests/test_superadmin.py` (118 functions). Contract D28 (§5.16); finding **K34** (client delete = FK error on Postgres, kept + 409), A61–A69. **NOT run:** pytest (no `fastapi` / `pytest` in the sandbox, pip offline), mutation check, uvicorn / curl smoke, old suite, Postgres, Redis, user machine; only `py_compile`. 6b-2 (sales-exec CRUD, login-as, force-logout, broadcasts, logs) and Phase 6 UI not started. |
| 2026-10-14 (#2) | base `e792896` (user-given; `.git` absent) · this session: **`51eca63`** (user-given) | **Backend 6a — Sales Executive portal (`/api/sales-exec/*`, D27); no frontend change.** Pehle step: user ne `e792896` par `pytest` / `typecheck` / `build` / browser chalaya, **koi error nahi** (counts nahi diye) → "verified, user ke machine par" 4r / 5a / 5b (pytest) + 8m (frontend), sirf wahi; Postgres (row locks, monthly `to_char`, `date(sale_date)`, backup-import cascade, employee-delete FK) **abhi bhi NAHI chala**. User ke calls: K31 default 1:1, K32 fix rakha. NEW: `routers/sales_exec.py` (12 routes ← Flask `sales/routes.py`, 10 route rows), `main.py` wiring, `tests/test_sales_exec.py` (95 functions = 235 items). IDOR guard `_get_own_client_or_403` preserved exactly (§5.15). **Sandbox (assistant, SQLite):** new file 235 passed, mutation check 17/17, real uvicorn + curl smoke with CSRF on, Jinja `urlencode` == `quote(safe="/")`; **NOT run:** old suite (expected combined 606 + 235 = 841, UNVERIFIED), Postgres, Redis, user machine, PowerShell commands of `backend/README.md` §1m. New: D27 (tracker §2), K33, A53–A60. |
| 2026-10-14 | base `e953889` (user-given; `.git` absent) · this session: pushed as `e792896` | **Backend 4r + 5a + 5b + frontend 8m (one session).** Pehle step: user ne `e953889` par `pytest` / `typecheck` / `build` / browser chalaya, **koi error nahi** (counts nahi diye) → "verified, user ke machine par" sirf 4k–4q + 8h–8l (+ 8c–8g, usi frontend run mein), sirf pytest + frontend; Postgres (row locks, monthly `to_char`, `date(sale_date)`, backup-import cascade) **abhi bhi NAHI chala**. NEW backend: `routers/audit_logs.py` (`GET /api/audit-logs`), `routers/employees.py` (`/api/employees`, 6 routes), `routers/roles.py` (`/api/roles` + `/permissions`, 6 routes), `main.py` wiring; tests `test_client_audit_logs.py` (9 functions), `test_client_employees.py` (50), `test_client_roles.py` (32) = 147 items. NEW frontend: `pages/EmployeesPage.tsx`, `pages/RolesPane.tsx`, `pages/AuditLogsPage.tsx`, `lib/queries.ts` (+`Role`, `Employee`, `useRoles`), `ui/Modal.tsx` (+`xl`), `styles.css` (`.perm-module`, `.perm-check`), `App.tsx` (stand-in screens + `pages/ComingSoon.tsx` removed — every client route now has a real page). **D26** (new JSON contract, §5.14), **K32** fixed (employee delete vs Postgres FKs), **K31** kept 1:1 (owner's call), A49–A52. **Verified in the assistant's sandbox (not the user's machine):** new tests + mutation check (7 deliberate bugs, all caught); `npm run typecheck` + `npm run build`; real **PostgreSQL 16** + uvicorn + Vite + Playwright smoke; K32 reproduced on Postgres and fixed. **NOT run:** user's machine for this code, Redis, Postgres for the old 4k–4q lock / `to_char` / cascade items. |
| 2026-10-13 | base `5ea8991` (user-given; zip archive comment confirms the full id; `.git` absent) · this session: pushed as `e953889` | **Backend 4k–4q + frontend 8h–8l (one session).** Pehle step: user ne 4i + 4j par apni machine par `pytest` + `uvicorn` chalaya, **koi error nahi** (counts nahi diye) → tracker §8 row `5ea8991`. NEW backend: `routers/refunds.py` (4k, `POST /api/sales/{sid}/refund`, **D13** batch restock + D20 audit + lock order clients→products→batches), `routers/payments.py` (4l), `routers/customers.py` (4m), `routers/drafts.py` (4n), `routers/dashboard.py` (4o), `routers/reports.py` (+4p: daily / monthly / profit / low-stock / stock-valuation; monthly uses `strftime` on SQLite only), `routers/export.py` (4q: sales CSV, backup export / import), `main.py` wiring; tests `test_client_refunds_payments.py` (29 functions), `test_client_customers_drafts.py` (16), `test_client_dashboard_reports_export.py` (18). NEW frontend: `pages/BillingPage.tsx` (8h incl. tile mode, barcode, split / due, Hold / Drafts, Repeat), `ui/InvoiceModal.tsx` (invoice view + print + WhatsApp + refund), `ui/PaymentModal.tsx`, `pages/SalesPage.tsx` (8i), `pages/LedgerPage.tsx` (8j), `pages/DashboardPage.tsx` + `pages/SalesReportPanes.tsx` (8l), `layout/SettingsModal.tsx` (backup export / import enabled), `lib/sales.ts`, `lib/format.ts` (+`r2`, `fmtDT`), `styles.css`, `App.tsx`. New findings **K29** (two refunds on one day with no INV sale between collide on the `REF-` number → 500) and **K30** (backup import wipe vs batches). **NOT run (sandbox has no pip / npm packages):** all 63 new backend test functions, the 344 + 42 baseline, `npm run typecheck`, `npm run build`, browser; only `py_compile` and a TypeScript syntax-transpile (0 diagnostics) were done. Not built yet: 4r, 5a, 5b, 8m (+ voice billing, OCR, batches view). |
| 2026-10-13 | base `fffbd2f` (user-given; also now the commit id of the 8c–8g frontend rows below, which were *pending commit*) · this session: **pending commit** | **Backend — Step 4i (billing core) + Step 4j (sales read).** NEW: `backend/app/routers/sales.py` (`new_invoice_no`, `create_sale`, `list_sales`, `get_sale`), `backend/app/core/billing.py` (`generate_invoice_no`, `round2`, `_sale`, `_sitem`, `_spay`), `core/batches.py:consume_batches_fefo`, `backend/tests/test_client_sales.py` (42 test functions); `main.py` wiring. **K4 fix (D25):** shop's `clients` row locked before invoice number. New finding K28. **Tests NOT run** (sandbox offline); the machine-results line in the request was an unfilled template again → nothing fixed, nothing marked verified. Frontend 8h (Billing / POS) is now unblocked by 4i. |
| 2026-10-11 | base `9c86af9` (the id asked for this session was left as `<ID>`; the earlier 8c / 8d row below stays **pending commit**) · this session: **pending commit** | **Frontend only — Steps 8e (Inventory / Products + Auto barcode), 8f (Purchases, manual form), 8g (Reports → Expiry pill + Supplier Returns); no backend change.** NEW: `frontend/src/pages/ProductsPage.tsx` (legacy tab `index.html` L175-L196, `#productModal` L511-L540, JS L929-L1060: search 280 ms, `Low` filter (client-side `stock_qty < (low_stock_threshold||5)`), table Product / Barcode / Stock / Buy / Sell / GST% / Supplier / Actions, Add `inventory.add`, Edit / Delete `inventory.edit` / `.delete`, modal-lg form incl. IMEI / Warranty, `Auto` = `GET /api/products/generate-barcode`, supplier dropdown, payload = raw input strings like legacy, delete-confirm), `frontend/src/pages/PurchasesPage.tsx` (legacy L394-L439, JS L1900-L1949: form shown for `purchase.create`, history table, near-expiry (≤60 d) red; `Scan Invoice (OCR)` shown **disabled** — deferred; `POST /api/purchases/bulk` untouched), `frontend/src/pages/ReportsPage.tsx` (legacy L141-L148 pills with legacy perms, expiry pane L476-L501, `#returnModal` L580-L609, JS L3211-L3277: days select 30 / 60 / 90 / 180, total value at risk, status colours, `Return` (`purchase.return`) → `POST /api/purchase-returns`, Supplier Returns table (`purchase.view`); Daily / Monthly / Profit / Low Stock / Valuation panes are stand-ins until backend Step 4p), `frontend/src/ui/ProductAutocomplete.tsx` (legacy `setupAutocomplete`, L1070-L1115), `frontend/src/lib/format.ts` (`fc`, `todayStr`, `daysLeft`, `isNearExpiry`), `frontend/src/lib/queries.ts` (shared `useSuppliersAll` / `useProductsAll` + `Supplier` / `Product` types). CHANGED: `App.tsx` (`PAGES` += `/inventory`, `/purchases`, `/reports`), `ui/Modal.tsx` (+`size="lg"`), `pages/SuppliersPage.tsx` (type import only), `styles.css` (+ `.badge-low` / `.badge-ok` / `.ac-*`). **Shared pieces extracted (same session, optimisation):** `ui/ConfirmDeleteModal.tsx` (legacy `#deleteModal`), `ui/Field.tsx` (label + input / textarea row), `lib/hooks.ts` (`useDebounced`, `useToastOnError`); pages are code-split with `React.lazy` + `Suspense` in `App.tsx` (main chunk 250 → 219 kB, each page its own chunk). No new dependency. **Checked:** assistant sandbox `npm run typecheck` + `npm run build` OK; plus a **Playwright smoke against a mocked `/api`** (headless Chromium on `vite preview`, API answered by the script, **not** the real FastAPI): inventory list / Low filter / add (+Auto barcode) / edit / delete, purchase validation + autocomplete + save, Expiry list + Return, Suppliers add / validation / delete, Settings modal — all steps passed (re-run after the refactor), 0 page errors; request bodies seen: `POST /api/products`, `DELETE /api/products/1`, `POST /api/purchases`, `POST /api/purchase-returns`. **NOT done:** run against the real backend, the user's machine (paste was empty placeholders again), any committed frontend test. Mismatches: A40-A43. |
| 2026-10-11 | base `9c86af9` · this session: **pending commit** | **Frontend only — Steps 8c (Shop Settings) + 8d (Suppliers); no backend change.** NEW: `frontend/src/ui/Modal.tsx` (plain-React Bootstrap modal: Escape / backdrop / X close, no Bootstrap JS), `frontend/src/layout/SettingsModal.tsx` (legacy `#settingsModal`, `index.html` L760-L781 / L3279-L3297: `GET /api/settings` fills the 3 fields on open; Save = `POST /api/settings` `{shopName, shopAddress, shopPhone}`, name trimmed, blank → `Mobile Shop Manager`; Save button needs `settings.edit`; the new name is written into the `["shop","settings"]` query so header + footer update; Export / Import Backup shown for `backup.export` / `backup.import` but **disabled** — `/api/backup/*` is Step 4q), `frontend/src/pages/SuppliersPage.tsx` (legacy tab L374-L393, modals L541-L579, JS L1841-L1898 + delete L1047-L1059: search debounced 280 ms → `GET /api/suppliers?q=`, `N supplier(s)` label, table Agency / Contact / Mobile / GST No. / Actions, `Add` needs `supplier.create`, `Edit` / `Delete` need `supplier.edit` / `supplier.delete`; edit re-fetches `GET /api/suppliers/{id}`; `PUT` / `POST`; "Agency name required." toast; delete-confirm modal text as legacy). CHANGED: `layout/AppLayout.tsx` (Settings = button that opens the modal, shown for `settings.view`), `lib/nav.ts` (`/settings` removed from `NAV_BUTTONS`, `SETTINGS_PERMS` added), `App.tsx` (`PAGES` map: `/suppliers` → `SuppliersPage`; `/settings` route and its stand-in removed), `lib/api.ts` (+`errorMessage`), `styles.css` (+ legacy `.table thead th`). No new dependency. **Checked (assistant sandbox, 2026-10-11):** `npm ci` + `npm run typecheck` + `npm run build` all OK (also before the changes, on the 9c86af9 code). **NOT done:** browser run (login → tabs → modals → logout), the user's own machine (the pytest / typecheck / build / browser lines of the task text were left as empty `<…>` placeholders → nothing recorded as verified there), any frontend test (none exist). Mismatches: A37-A39. |
| 2026-10-11 | base `44735df` · this session: **`9c86af9`** (user-given; no `.git` here to confirm) | **Frontend foundation — Steps 7b / 7c / 8b + partial 8a; backend `GET /api/auth/me` (D24).** NEW backend: `backend/app/routers/auth.py:me`, `backend/tests/test_client_auth_me.py` (4 tests). NEW frontend: `frontend/src/auth/AuthContext.tsx` (`AuthProvider`, `useAuth`), `auth/guards.tsx` (`RequireAuth`, `GuestOnly`, `RequirePerm`), `layout/AppLayout.tsx`, `lib/nav.ts`, `ui/Toast.tsx`, `pages/LoginPage.tsx`, `pages/ComingSoon.tsx`, `styles.css`. CHANGED: `lib/api.ts` (`ensureCsrfCookie`), `App.tsx`, `main.tsx`. Not changed: any other backend file; `/status` now hosts the old `StatusPage`. **Verification: NONE beyond a TypeScript syntax-only transpile (0 diagnostics).** `npm install` failed in the sandbox (npm: `Exit handler never called`; `node_modules` incomplete, removed) so `typecheck` / `build` did not run; `pip install` failed (`Name or service not known`) so the 4 new tests and the whole pytest suite did not run (expected 344 + 4 = 348, UNVERIFIED). OCR / voice billing: no dedicated Flask backend route (frontend-only) → deferred; see tracker 8a map. |
| 2026-10-11 | base `c8d2b14` · this session: **`44735df`** (done by GitHub Copilot; tests pass on the user's machine, count not given) | **Steps 4f–4h — batches, expiring stock, purchase returns.** NEW: `backend/app/routers/batches.py:get_product_batches` and `backend/app/core/batches.py:_batch`; `backend/app/routers/reports.py:expiring_stock_report`; `backend/app/routers/purchase_returns.py:list_purchase_returns`, `add_purchase_return`, `update_purchase_return`; 19 tests across `backend/tests/test_client_batches.py`, `test_client_expiring_stock.py`, and `test_client_purchase_returns.py`. D20 moves both purchase-return audit writes before commit (Flask `api_add_purchase_return` / `api_update_purchase_return`, L1196 / L1219). New test files: **19 passed**; clean full-suite run: **344 passed**, one existing httpx deprecation warning (SQLite). The first full-suite attempt was interrupted at 249; the clean rerun completed. PostgreSQL lock behavior remains UNVERIFIED (`purchase_returns.py:add_purchase_return`; SQLite tests only). |
| 2026-10-11 | base `529625d` · this session: **`c8d2b14`** | **Step 4e — client purchases router.** NEW: `backend/app/routers/purchases.py` (`list_purchases`, `add_purchase`, `add_purchase_bulk`, `_purch`, `_num`, `_parse_bulk_expiry`, `round2`; `GET /api/purchases`, `POST /api/purchases`, `POST /api/purchases/bulk`), `backend/app/core/batches.py` (`get_or_create_batch`, `_now`; `consume_batches_fefo` is still Step 4i), `backend/tests/test_client_purchases.py` (69 test functions = **111 collected items** — 4 are parametrized; counted by script, not collected by pytest). CHANGED: `backend/app/main.py:create_app` includes the router, `backend/README.md` (§1b count, new §1h), `MIGRATION_README.md` (pytest count). **Decided difference from Flask:** **D20** — the `purchase.create` audit row of the single purchase is written *before* the commit (Flask L822: after → never saved, K23). **New default D23** (tracker §2): everything else kept 1:1 on purpose — no audit row on bulk purchase or on the product it creates (K17), `supplier_id` not checked against the shop's own suppliers (K24 extended), no row lock on product / batch (**new K26**), single vs bulk validation differ (**new K27**). **Tests were NOT run:** the sandbox has no network, `pip install` failed (`Name or service not known`), and fastapi / sqlalchemy / pytest are not installed, so neither the baseline (214, last run by the user) nor the 111 new items ran — the expected total of 325 is **UNVERIFIED**. What did run: `py_compile`; AST resolution of every `app.*` import in the new files; unused-import / duplicate-name / unknown-fixture scan of the new test file; a **differential run against the Flask source** (functions extracted with `ast`, run on plain Python / small fakes, no DB): `_num` + bulk expiry parser **20,257 comparisons, 0 differences** (return value or exception type), `get_or_create_batch` **15,000 random cases × 5 starting states, 0 differences**; the harness was mutation-checked (3 deliberate bugs → 412 / 559 / 60 differences); a normalized statement diff of `add_purchase` / `add_purchase_bulk` against the Flask handlers shows only structural changes (`jsonify` → `HTTPException`, `request` → dependencies). Flask `client/routes.py` L88-L131, L741-L1045, L1047-L1066 read line by line. Doc sections touched: header, "incomplete" table (2 rows), §2.2, §5 intro, §5.0 (3 purchase rows), §5.1 (Purchases paragraph), **new §5.8**, §6.2, §9.2, §9.3, §10.1 (K17, K23, K24 notes; **new K26, K27**), §10.2, §10.3, §11, Appendix A (**new A27–A30**). Tracker §8: Step 4d is now recorded as `529625d` (user-given). |
| 2026-10-10 | base `952efb2` · this session: **`529625d`** | **Step 4d — client products router.** NEW: `backend/app/routers/products.py` (`list_products`, `api_generate_barcode`, `get_product_by_barcode`, `get_product`, `add_product`, `update_product`, `delete_product`, `_validate_product`, `_prod`, `generate_barcode`; `GET/POST/PUT/DELETE /api/products`, `GET /api/products/barcode/{barcode}`, `GET /api/products/generate-barcode`), `backend/tests/test_client_products.py` (64 test functions; the legacy product tests are ported). CHANGED: `backend/app/core/shop.py` (+`LOW_STOCK_THRESHOLD`), `backend/app/main.py:create_app` includes the router, `backend/README.md` (§1b count, new §1g), `MIGRATION_README.md` (pytest count). **Decided differences from Flask:** **D14** (decided 2026-10-10) — `DELETE` of another shop's **or an unknown** product id → `404 Product not found.` (Flask: silent 200, nothing deleted, K9); **D20** — the `inventory.edit` / `inventory.delete` audit rows are written *before* the commit (Flask: after → never saved, K23). **New default D22** (tracker §2): everything else kept 1:1 on purpose — no audit row on product create (K17), `stock_qty` saved without a `product_batches` row, `supplier_id` not checked against the shop's own suppliers (**new K24**), `low_stock_threshold` 0 → 5, `PUT` is a full replace that leaves the medical columns alone, NaN / Infinity prices accepted (**new K25**). **Tests:** not run in the sandbox (no network, `pip install` failed) — **the user then ran `pytest` on their own machine: 214 passed** (110 + 40 of 4c + 64 of 4d, in-memory SQLite; first run of the 104 new tests). Also run by the user the same day: `python -m scripts.check_models` (`Mappers OK`, 24 model tables vs 25 DB tables, `No differences found.`) and `uvicorn app.main:app` (started, `/healthz` 200). Still not run: the §1d–§1g PowerShell smoke tests, mutation checks, Postgres-specific behaviour (cascades, row locks). What was run: `py_compile`; AST resolution of every `app.*` import in the new files; unused-import / duplicate-name / unknown-fixture scan of the new test file; a **differential run of Flask `_validate_product` against the port on 20,336 inputs → 0 differences** (return value and exception type compared), and the `_prod` key list is identical (19 keys, same order); line-by-line read of Flask `client/routes.py` L581-L738. Tracker §8: Step 4c is now recorded as `952efb2` (user-given, matches the zip comment); the older Changelog rows of 4b / 4c said "pending commit" and were corrected to `bef0280` / `952efb2` (A22). Doc sections touched: header, "incomplete" table (2 rows), §2.2, §5 intro, §5.0 (7 product rows), **new §5.7**, §9.1 (note), §9.2, §10.1 (K8, K9, K17, K23 notes; **new K24, K25**), §10.2, §10.3, §11, Appendix A (**new A22–A26**). |
| 2026-10-10 | base `bef0280` · this session: **`952efb2`** | **Step 4c — client suppliers router.** NEW: `backend/app/routers/suppliers.py` (`list_suppliers`, `get_supplier`, `add_supplier`, `update_supplier`, `delete_supplier`, `_sup`; `GET/POST/PUT/DELETE /api/suppliers`), `backend/tests/test_client_suppliers.py` (40 test functions, includes a port of the legacy `test_supplier_isolation`); `backend/app/main.py:create_app` includes the router. **Decided difference from Flask:** D20 — the `supplier.edit` / `supplier.delete` audit rows are written *before* the commit (Flask: after → never saved, K23). **New default D21** (tracker §2): everything else kept 1:1 on purpose — no audit row on supplier create (K17), `DELETE` of an unknown / foreign id still answers 200, `PUT` checks the name before the id, `{sid:int}` path → non-numeric id is a plain 404, `PUT` is a full replace. **Tests were not run in that session** (no network); **they were run later by the user: part of the 214 passed**. What was checked: `py_compile`, AST import resolution of `app.*` names, unused-import / unknown-fixture scan of the new test file, line-by-line read of Flask `client/routes.py` L473-L571. Tracker §8: Step 4b recorded as `bef0280` (user-given, matches the zip comment); tracker gets the `10c+` load-test line (Phase 7). Doc sections touched: header, "incomplete" table (2 rows), §2.2, §5.0 (5 supplier rows), **new §5.6**, §9.2, §10.1 (K17, K23), §10.2 (tenant-isolation line), §10.3, §11, Appendix A (**new A18–A21**). |
| 2026-10-10 | base `d6c5cc0` · this session: **`bef0280`** | **Step 4b — client settings router.** NEW: `backend/app/routers/settings.py` (`GET` / `POST /api/settings`), `backend/app/core/shop.py` (`get_setting`, `set_setting`, `get_shop_info`, `DEFAULT_SHOP_*`), `backend/app/core/body.py:lenient_json` (Flask's `get_json(force=True, silent=True) or {}`), `backend/tests/test_client_settings.py` (23 tests); `backend/app/main.py:create_app` includes the router. **Tests were run this time:** `pytest` → **110 passed** (87 earlier — so the 27 Step-4a tests are now verified, SQLite only — + 23 new); 4 mutation checks; real `uvicorn` + curl smoke with CSRF on. **Decided difference from Flask (new default D20):** the `settings.edit` audit row is written *before* the commit — Flask wrote it after the commit and it was never saved (K23, 12 sites). DOCS fixes: K17 text was wrong about "settings do log"; §7.1 settings call rows corrected. Doc sections touched: header, "incomplete" table, §2.2, §3 `shop_settings` note, §5 intro + §5.0 (2 rows) + **new §5.5**, §5.4 test line, §7.1 (3 rows), §9.2, §10.1 (K17 fixed, **new K23**), §10.3, §11, Appendix A (A13 resolved, **new A15–A17**). |
| 2026-10-10 | base `730c746` · this session: **`d6c5cc0`** | **Step 4a — client auth router.** NEW: `backend/app/routers/auth.py` (`POST /api/auth/login`, `GET /api/auth/support-handoff/{token}`, `GET /api/auth/logout`) wired in `backend/app/main.py:create_app`; `backend/tests/test_client_auth.py` (27 test items, **not run** — no network in the sandbox, so expected total 87 is UNVERIFIED). CHANGED: `backend/app/models/platform.py` (`_age_seconds`; `SupportHandoff.is_expired` / `ReturnHandoff.is_expired` accept naive datetimes — Postgres behaviour unchanged), `backend/README.md`, `MIGRATION_README.md` (pytest count). DECIDED (user): D13 refund restores `product_batches.qty_remaining` (to be built in 4k as a separate bugfix), D14 foreign-id product delete → 404 (4d). NEW defaults: D16–D19 (tracker §2). Doc sections touched: header, "incomplete" table, §2.2, §4.1, §4.2, §5 intro + 5.1 + **new 5.4**, §9.2, §10.1 (K2, K9, K14 notes; **new K20–K22**), §10.3, §11, Appendix A (**new A11–A14**). |
| 2026-10-09 | not provided | **First version of this document.** Covers the whole legacy Flask app and the new FastAPI/React code as of **Step 3 (core auth) complete**. New in the FastAPI code since the tracker's previous state: `backend/app/core/{session,auth,deps,tenancy,audit,provisioning,csrf,ratelimit}.py`, `main.py` turned into a `create_app()` factory with session/CSRF/rate-limit middleware, `scripts/seed.py`, `scripts/backfill_role_permissions.py`, 53 new tests (60 total). |

## What is incomplete / missing in the inputs (read this first)

| Section | Problem |
|---|---|
| Commit id | **Updated 2026-10-11 (4e session):** last pushed commit = `529625d` (user-given; `repo_step4d.zip` carries no archive comment and no `.git`, so it could not be checked — the tracker §8 row of Step 4d said "pending commit" before and the 4d Changelog row said the same). Earlier base commits: `730c746` (first), `d6c5cc0` (Step 4a), `bef0280` (Step 4b), `952efb2` (Step 4c). **This session's code (Step 4e): pending commit.** |
| §2 deployment tiers | Cloud tier: the root `Procfile` now runs uvicorn (Step 10b, D30). Offline tier: `run_offline.ps1` / `run_offline.bat` exist (10b) but were **NOT run** (no PowerShell in the sandbox; never run on Windows). The old `run_offline.py` is still not in the zip (grep: no match). |
| §5 request/response details | Fully written out for the money-critical endpoints (login, billing, refund, payments, purchase returns, expiring stock, backup). For the remaining ~80 route rows only method / path / permission / source / test-mention are listed; their JSON shapes are **not exhaustively documented yet** — read the cited function. |
| §5 "test?" column | Heuristic: "yes" = the path string appears somewhere in `tests/`. It does not prove the behaviour is asserted. |
| §7 | JS function names are "nearest preceding named function" (heuristic); **line numbers are authoritative**. HTTP method is inferred from a nearby `method:` option. |
| FastAPI endpoints | `GET /healthz`, the 3 auth routes of Step 4a (§5.4), `GET`/`POST /api/settings` of Step 4b (§5.5), the 5 `/api/suppliers` routes of Step 4c (§5.6), the 7 `/api/products` routes of Step 4d (§5.7) and the 3 `/api/purchases` routes of Step 4e (§5.8). Tests of 4a–4d **passed on SQLite only** (`pytest` = 214 passed on the user's machine, 2026-10-10); the **4e tests (111 items) have not been run at all**; nothing ran on Postgres. Every other row in §5 is **Flask only**. |
| Anything needing a running system | Postgres behaviour (`ON CONFLICT`, `to_char`, locks), concurrency, browser UI, OCR, voice billing, Redis rate limiting → **UNVERIFIED**. |

---

## 1. Overview + architecture

**What it is:** a multi-tenant SaaS for pharmacy/medical shops (invoice, stock with batch + expiry, purchases, returns, GST invoice, customers/dues, reports, backup). Legacy leftovers from a mobile-shop product still exist (`imei`, `warranty_months`, `Repair_Module`/`Warranty_Module` permissions) — `MIGRATION_TRACKER.md` W4.

**Three portals** (Flask: `app/__init__.py:create_app` registers three blueprints, L105-107):

| Portal | Who | URL (Flask) | URL (new API, tracker D10) | Session cookie |
|---|---|---|---|---|
| Client portal | Owner / Manager / Cashier / Worker of one shop | `/` (`client_bp`, no prefix: `app/client/routes.py` L45) | `/api/...` | `client_session` |
| Super Admin | platform operator | `/superadmin` (`app/superadmin/routes.py` L36) | `/api/superadmin/...` | `sa_session` |
| Sales Executive | sales reps who onboard clients | `/sales` (`app/sales/routes.py` L19) | `/api/sales-exec/...` (`/api/sales` is the *client's billing* route) | `sales_session` |

Cookie names are chosen from the URL prefix: Flask `app/__init__.py:PortalAwareSessionInterface.get_cookie_name` (L20); FastAPI `backend/app/core/session.py:cookie_name_for_path`.

**Multi-tenancy:** one shared Postgres schema. Every business table has `client_id` (FK → `clients.id`). Queries go through `scoped(Model)` / `create_for_tenant(Model, …)` (Flask `app/core/tenancy.py`; FastAPI `backend/app/core/tenancy.py:scoped/create_for_tenant/TenantScope`), which add `WHERE client_id = <logged-in tenant>` and stamp `client_id` on insert. Usernames are unique **per shop**, not globally (`tenant_users` UNIQUE(client_id, username), see §3).

**Deployment tiers:**
- Cloud / hosted: root `Procfile` (Step 10b) → `web: cd backend && uvicorn app.main:app --host 0.0.0.0 --port $PORT --workers 4`. Old Flask line was `gunicorn wsgi:app --workers 4 --bind 0.0.0.0:$PORT --timeout 120 --access-logfile - --error-logfile -` (see A95–A97 for what is not 1:1; K36 for the proxy / client-IP point). **UNVERIFIED on a real platform.**
- Offline single-counter / LAN: `run_offline.bat` → `run_offline.ps1` (repo root, Step 10b, D30): one uvicorn process, `127.0.0.1` by default (`-Lan` = `0.0.0.0`), builds the frontend first when `frontend\dist` is missing or older than its sources (no Node but a `dist\` = uses it, D7). **NOT run on Windows**; see K37 for `APP_ENV` / cookie on plain HTTP.

**Stack:** Legacy: Flask + Flask-SQLAlchemy + Flask-Migrate (Alembic) + Flask-Bcrypt + Flask-WTF (CSRF) + Flask-Limiter (Redis) + Sentry; frontend = one 3,325-line vanilla-JS single page (`app/templates/client/index.html`) with Bootstrap + Tesseract.js from CDN. New: FastAPI + SQLAlchemy 2.0 (sync, psycopg2) + bcrypt + itsdangerous + slowapi; React 18 + Vite + TypeScript (strict) + React Router + TanStack Query + Bootstrap 5 (npm) (`frontend/package.json`).

---

## 2. Run / deploy

### 2.1 Legacy Flask (`billing_app_full/`)
- Entry: `wsgi.py` (`create_app(env=FLASK_ENV or "production")`); dev: `python wsgi.py` (port 5000, debug only if `FLASK_ENV=development`).
- First-time DB: `python seed.py` (see §8 + §10 W6: the Alembic baseline is broken, schema comes from `db.create_all()`).
- Tests: `pytest` (config: `pytest.ini`).

### 2.2 New backend (`backend/`) — Windows PowerShell
```
cd backend
python -m venv venv ; venv\Scripts\activate
pip install -r requirements.txt -r requirements-dev.txt
copy .env.example .env          # fill SECRET_KEY, DATABASE_URL, APP_ENV
python -m scripts.check_models  # models vs real DB (Postgres only)
python -m scripts.seed          # only on a fresh DB / no Super Admin yet
uvicorn app.main:app --reload --port 8000
pytest                          # 214 passed were verified on the user's machine (2026-10-10: 110 + 40 in 4c + 64 in 4d); Step 4e adds 111 items -> expected 325, NOT run yet; in-memory SQLite, never touches your DB
```
### 2.3 New frontend (`frontend/`)
```
cd frontend ; npm install ; npm run dev     # http://localhost:5173, proxies /api and /healthz to :8000 (vite.config.ts)
npm run typecheck ; npm run build           # -> frontend/dist
```
Production serving (10a, built): with `frontend/dist` present, `uvicorn app.main:app` alone serves the app on http://localhost:8000 — `/api/*` + `/healthz` = API, `/assets/*` = hashed bundles, any other GET = `index.html` (SPA routes). `FRONTEND_DIST` overrides the folder; no build = API only. Try it: `cd frontend; npm run build; cd ../backend; uvicorn app.main:app --port 8000`.

### 2.4 Environment variables (names only — never values)

| Variable | Used by | What it does | Source |
|---|---|---|---|
| `SECRET_KEY` | both (required) | signs session cookies; in FastAPI also signs the CSRF token | `config.py`; `backend/app/config.py` (`_REQUIRED_ENV`) |
| `DATABASE_URL` | both (required) | SQLAlchemy URL; `postgres://` is normalised (`_normalize_db_url`) | `backend/app/config.py:_normalize_db_url` |
| `APP_ENV` (fallback `FLASK_ENV`) | FastAPI / Flask | `development` / `production` / `testing`; testing → SQLite memory, CSRF + rate limit off, docs hidden otherwise | `backend/app/config.py` L71; `wsgi.py` |
| `PORT` | Procfile (hosting platform sets it) | TCP port in `--port $PORT`; not read by the app code; unset locally = uvicorn error | `Procfile` |
| `FORWARDED_ALLOW_IPS` | uvicorn (not the app) | Which peer IPs may set `X-Forwarded-For` / `-Proto`; default `127.0.0.1,::1` (K36). Read by uvicorn itself (checked in the installed uvicorn source) | `Procfile` command, K36 |
| `FRONTEND_DIST` | FastAPI | folder of the React build served by 10a (default `<repo>/frontend/dist`) | `backend/app/main.py:_frontend_dist` |
| `DB_POOL_SIZE`, `DB_MAX_OVERFLOW` | both | SQLAlchemy pool (defaults 5 / 10) | `config.py` L48-49; `backend/app/config.py` L82-83 |
| `REDIS_URL` | both | rate-limit storage (default `memory://`) | `config.py` L70; `backend/app/config.py` L85 |
| `ALLOW_MEMORY_RATELIMIT` | both | production refuses to start on `memory://` unless `true` | `app/__init__.py` L79; `backend/app/main.py:_check_production_guards` |
| `SENTRY_DSN`, `SENTRY_ENVIRONMENT`, `SENTRY_TRACES_SAMPLE_RATE` | both | optional error reporting | `app/__init__.py` L36-49; `backend/app/main.py:_init_sentry` |
| `DISABLE_SECURE_COOKIE` | Flask only | `true` = allow non-HTTPS session cookie in local dev | `config.py` L60 |
| *(FastAPI)* cookie `Secure` flag | FastAPI | `= not debug` (no env var) | `backend/app/config.py` L84 |

Local `.env` names found in the Flask zip: `DATABASE_URL`, `REDIS_URL`, `SECRET_KEY`, `SENTRY_DSN`. **That file is inside the zip and (per tracker W1) was committed to git — rotate the secrets.**

---

## 3. Data model
25 tables since Config B1: the 24 that are identical between Flask `app/models/*.py` and FastAPI `backend/app/models/*.py` (AST-compared by an earlier session, re-checked by diff) + `manufacturers` (new, FastAPI only, migration `0003`). Generated from `Base.metadata` of the FastAPI models (`backend/app/models/{tenant,business,platform}.py`). Column defaults shown as `callable` are Python-side defaults (e.g. timestamps).

**Relations (from FKs):** `clients.plan_id → subscription_plans`; `clients.sales_executive_id → sales_executives`; every tenant table `client_id → clients.id`; `tenant_users.role_id → roles`; `role_permissions(role_id, permission_id)` joins roles↔permissions; `sale_items.sale_id → sales`; `sale_payments.sale_id → sales`; `product_batches.product_id → products` (**ON DELETE CASCADE**); `purchases.batch_id → product_batches` (ON DELETE SET NULL); `purchase_returns.batch_id/product_id/supplier_id` (ON DELETE SET NULL, so history survives); `sale_items.sale_id` and `sale_payments.sale_id` ON DELETE CASCADE; `product_batches` UNIQUE(batch_no, client_id, product_id).

**Derived values (not columns):** `Client.is_expired` = `today > subscription_expiry` (`models/platform.py:Client.is_expired`, L104); `SupportHandoff.is_expired` / `ReturnHandoff.is_expired` = older than **60 s** (L173, L188); `TenantUser.has_permission` (tenant.py L153).


#### `broadcasts`
| column | type | null | default | constraints |
|---|---|---|---|---|
| id | INTEGER | N |  | PK |
| title | VARCHAR(200) | N |  |  |
| message | TEXT | N |  |  |
| audience | VARCHAR(20) | Y | all |  |
| target_client_id | INTEGER | Y |  | FK→clients.id |
| created_by_id | INTEGER | N |  |  |
| created_at | DATETIME | Y | callable |  |
| expires_at | DATETIME | Y |  |  |

#### `clients`
| column | type | null | default | constraints |
|---|---|---|---|---|
| id | INTEGER | N |  | PK |
| client_code | VARCHAR(20) | N | callable | UNIQUE |
| shop_name | VARCHAR(200) | N |  |  |
| owner_name | VARCHAR(120) | N |  |  |
| mobile | VARCHAR(20) | N |  |  |
| email | VARCHAR(255) | Y |  |  |
| address | TEXT | Y |  |  |
| gst_number | VARCHAR(30) | Y |  |  |
| plan_id | INTEGER | N |  | FK→subscription_plans.id |
| subscription_expiry | DATE | N |  |  |
| is_trial | BOOLEAN | Y | False |  |
| status | VARCHAR(20) | N | active |  |
| sales_executive_id | INTEGER | Y |  | FK→sales_executives.id |
| created_at | DATETIME | Y | callable |  |
| created_by_type | VARCHAR(20) | Y | super_admin |  |
| force_logout_after | DATETIME | Y |  |  |

- UNIQUE(client_code)

#### `draft_bills`
| column | type | null | default | constraints |
|---|---|---|---|---|
| id | INTEGER | N |  | PK |
| label | VARCHAR(120) | Y | Draft |  |
| customer_name | VARCHAR(120) | Y |  |  |
| customer_phone | VARCHAR(20) | Y |  |  |
| items_json | TEXT | Y | [] |  |
| notes | TEXT | Y |  |  |
| created_at | DATETIME | Y | callable |  |
| client_id | INTEGER | N |  | FK→clients.id, INDEX |

#### `payments`
| column | type | null | default | constraints |
|---|---|---|---|---|
| id | INTEGER | N |  | PK |
| client_id | INTEGER | N |  | FK→clients.id |
| payment_date | DATE | N | callable |  |
| renewal_date | DATE | N |  |  |
| amount | FLOAT | N |  |  |
| plan_id | INTEGER | N |  | FK→subscription_plans.id |
| status | VARCHAR(20) | Y | paid |  |
| recorded_by_type | VARCHAR(20) | Y |  |  |
| recorded_by_id | INTEGER | Y |  |  |
| created_at | DATETIME | Y | callable |  |

#### `permissions`
| column | type | null | default | constraints |
|---|---|---|---|---|
| id | INTEGER | N |  | PK |
| code | VARCHAR(100) | N |  | UNIQUE |
| module | VARCHAR(50) | N |  |  |
| label | VARCHAR(120) | N |  |  |

- UNIQUE(code)

#### `platform_audit_logs`
| column | type | null | default | constraints |
|---|---|---|---|---|
| id | INTEGER | N |  | PK |
| actor_type | VARCHAR(20) | N |  |  |
| actor_id | INTEGER | N |  |  |
| actor_label | VARCHAR(120) | Y |  |  |
| action | VARCHAR(100) | N |  |  |
| target_client_id | INTEGER | Y |  | FK→clients.id |
| details | TEXT | Y |  |  |
| ip_address | VARCHAR(64) | Y |  |  |
| created_at | DATETIME | Y | callable |  |

#### `product_batches`
| column | type | null | default | constraints |
|---|---|---|---|---|
| id | INTEGER | N |  | PK |
| product_id | INTEGER | N |  | FK→products.id ON DELETE CASCADE, INDEX |
| supplier_id | INTEGER | Y |  | FK→suppliers.id ON DELETE SET NULL |
| batch_no | VARCHAR(60) | N |  |  |
| expiry_date | DATE | Y |  | INDEX |
| mrp | FLOAT | Y |  |  |
| purchase_price | FLOAT | Y | 0 |  |
| gst_percent | FLOAT | Y | 0 |  |
| hsn_code | VARCHAR(20) | Y |  |  |
| qty_received | INTEGER | Y | 0 |  |
| qty_remaining | INTEGER | Y | 0 |  |
| received_date | DATE | Y | callable |  |
| created_at | DATETIME | Y | callable |  |
| client_id | INTEGER | N |  | FK→clients.id, INDEX |

- UNIQUE(batch_no, client_id, product_id)

#### `products`
| column | type | null | default | constraints |
|---|---|---|---|---|
| id | INTEGER | N |  | PK |
| name | VARCHAR(200) | N |  |  |
| brand | VARCHAR(120) | Y |  |  |
| category | VARCHAR(120) | Y |  |  |
| imei | VARCHAR(50) | Y |  |  |
| barcode | VARCHAR(50) | Y |  | INDEX |
| warranty_months | INTEGER | Y | 0 |  |
| purchase_price | FLOAT | Y | 0 |  |
| selling_price | FLOAT | Y | 0 |  |
| stock_qty | INTEGER | Y | 0 |  |
| gst_percent | FLOAT | Y | 0 |  |
| low_stock_threshold | INTEGER | Y | 5 |  |
| supplier_id | INTEGER | Y |  | FK→suppliers.id ON DELETE SET NULL |
| created_at | DATETIME | Y | callable |  |
| hsn_code | VARCHAR(20) | Y |  |  |
| pack_size | VARCHAR(40) | Y |  |  |
| mfg_code | VARCHAR(40) | Y |  |  |
| latest_batch_no | VARCHAR(60) | Y |  |  |
| latest_expiry_date | DATE | Y |  |  |
| client_id | INTEGER | N |  | FK→clients.id, INDEX |

#### `purchase_returns`
| column | type | null | default | constraints |
|---|---|---|---|---|
| id | INTEGER | N |  | PK |
| batch_id | INTEGER | Y |  | FK→product_batches.id ON DELETE SET NULL |
| product_id | INTEGER | Y |  | FK→products.id ON DELETE SET NULL |
| product_name | VARCHAR(200) | Y |  |  |
| batch_no | VARCHAR(60) | Y |  |  |
| expiry_date | DATE | Y |  |  |
| supplier_id | INTEGER | Y |  | FK→suppliers.id ON DELETE SET NULL |
| quantity | INTEGER | Y | 0 |  |
| unit_cost | FLOAT | Y | 0 |  |
| total_value | FLOAT | Y | 0 |  |
| reason | VARCHAR(30) | Y | Near Expiry |  |
| credit_note_no | VARCHAR(60) | Y |  |  |
| status | VARCHAR(20) | Y | pending |  |
| return_date | DATE | Y | callable |  |
| notes | TEXT | Y |  |  |
| created_at | DATETIME | Y | callable |  |
| client_id | INTEGER | N |  | FK→clients.id, INDEX |

#### `purchases`
| column | type | null | default | constraints |
|---|---|---|---|---|
| id | INTEGER | N |  | PK |
| product_id | INTEGER | Y |  | FK→products.id ON DELETE SET NULL |
| product_name | VARCHAR(200) | Y |  |  |
| quantity | INTEGER | Y | 0 |  |
| purchase_cost | FLOAT | Y | 0 |  |
| supplier_id | INTEGER | Y |  | FK→suppliers.id ON DELETE SET NULL |
| date | DATE | Y | callable |  |
| notes | TEXT | Y |  |  |
| created_at | DATETIME | Y | callable |  |
| batch_no | VARCHAR(60) | Y |  |  |
| expiry_date | DATE | Y |  |  |
| hsn_code | VARCHAR(20) | Y |  |  |
| pack_size | VARCHAR(40) | Y |  |  |
| mfg_code | VARCHAR(40) | Y |  |  |
| free_qty | INTEGER | Y | 0 |  |
| discount_percent | FLOAT | Y | 0 |  |
| gst_percent | FLOAT | Y | 0 |  |
| mrp | FLOAT | Y |  |  |
| batch_id | INTEGER | Y |  | FK→product_batches.id ON DELETE SET NULL |
| client_id | INTEGER | N |  | FK→clients.id, INDEX |

#### `return_handoffs`
| column | type | null | default | constraints |
|---|---|---|---|---|
| id | INTEGER | N |  | PK |
| token | VARCHAR(64) | N |  | UNIQUE |
| super_admin_id | INTEGER | N |  | FK→super_admins.id |
| created_at | DATETIME | Y | callable |  |
| used_at | DATETIME | Y |  |  |

#### `role_permissions`
| column | type | null | default | constraints |
|---|---|---|---|---|
| id | INTEGER | N |  | PK |
| role_id | INTEGER | N |  | FK→roles.id |
| permission_id | INTEGER | N |  | FK→permissions.id |

- UNIQUE(permission_id, role_id)

#### `roles`
| column | type | null | default | constraints |
|---|---|---|---|---|
| id | INTEGER | N |  | PK |
| name | VARCHAR(80) | N |  |  |
| is_system | BOOLEAN | Y | False |  |
| created_at | DATETIME | Y | callable |  |
| client_id | INTEGER | N |  | FK→clients.id, INDEX |

- UNIQUE(client_id, name)

#### `sale_items`
| column | type | null | default | constraints |
|---|---|---|---|---|
| id | INTEGER | N |  | PK |
| sale_id | INTEGER | N |  | FK→sales.id ON DELETE CASCADE |
| product_id | INTEGER | Y |  | FK→products.id ON DELETE SET NULL |
| product_name | VARCHAR(200) | N |  |  |
| imei | VARCHAR(50) | Y |  |  |
| barcode | VARCHAR(50) | Y |  |  |
| item_gst_percent | FLOAT | Y | 0 |  |
| quantity | INTEGER | N |  |  |
| unit_price | FLOAT | N |  |  |
| purchase_price | FLOAT | Y | 0 |  |
| total_price | FLOAT | N |  |  |
| batch_no | VARCHAR(60) | Y |  |  |
| expiry_date | DATE | Y |  |  |
| client_id | INTEGER | N |  | FK→clients.id, INDEX |

#### `sale_payments`
| column | type | null | default | constraints |
|---|---|---|---|---|
| id | INTEGER | N |  | PK |
| sale_id | INTEGER | N |  | FK→sales.id ON DELETE CASCADE |
| amount | FLOAT | N |  |  |
| mode | VARCHAR(20) | Y | Cash |  |
| note | TEXT | Y |  |  |
| paid_at | DATETIME | Y | callable |  |
| client_id | INTEGER | N |  | FK→clients.id, INDEX |

#### `sales`
| column | type | null | default | constraints |
|---|---|---|---|---|
| id | INTEGER | N |  | PK |
| invoice_no | VARCHAR(50) | N |  |  |
| sale_date | DATETIME | Y | callable |  |
| customer_name | VARCHAR(120) | Y |  |  |
| customer_phone | VARCHAR(20) | Y |  |  |
| subtotal | FLOAT | Y | 0 |  |
| discount | FLOAT | Y | 0 |  |
| discount_type | VARCHAR(10) | Y | amount |  |
| discount_value | FLOAT | Y | 0 |  |
| gst_percent | FLOAT | Y | 0 |  |
| gst_amount | FLOAT | Y | 0 |  |
| grand_total | FLOAT | Y | 0 |  |
| payment_mode | VARCHAR(20) | Y | Cash |  |
| payment_splits | TEXT | Y | [] |  |
| profit | FLOAT | Y | 0 |  |
| status | VARCHAR(20) | Y | paid |  |
| amount_paid | FLOAT | Y | 0 |  |
| notes | TEXT | Y |  |  |
| created_at | DATETIME | Y | callable |  |
| client_id | INTEGER | N |  | FK→clients.id, INDEX |

- UNIQUE(client_id, invoice_no)

#### `sales_executives`
| column | type | null | default | constraints |
|---|---|---|---|---|
| id | INTEGER | N |  | PK |
| name | VARCHAR(120) | N |  |  |
| username | VARCHAR(80) | N |  | UNIQUE |
| email | VARCHAR(255) | Y |  |  |
| mobile | VARCHAR(20) | Y |  |  |
| password_hash | VARCHAR(255) | N |  |  |
| commission_percent | FLOAT | Y | 0.0 |  |
| is_active | BOOLEAN | N | True |  |
| created_at | DATETIME | Y | callable |  |
| last_login_at | DATETIME | Y |  |  |

#### `shop_settings`
| column | type | null | default | constraints |
|---|---|---|---|---|
| id | INTEGER | N |  | PK |
| key | VARCHAR(100) | N |  |  |
| value | TEXT | Y |  |  |
| client_id | INTEGER | N |  | FK→clients.id, INDEX |

- UNIQUE(client_id, key)

Keys written by the settings router (Step 4b): `shopName`, `shopAddress`, `shopPhone` (`backend/app/core/shop.py:SHOP_SETTING_KEYS`); values are stored as `str(value)`. Backup import/export also reads/writes this table (§8.2).

#### `subscription_plans`
| column | type | null | default | constraints |
|---|---|---|---|---|
| id | INTEGER | N |  | PK |
| name | VARCHAR(50) | N |  | UNIQUE |
| price_monthly | FLOAT | Y | 0.0 |  |
| max_users | INTEGER | Y | 1 |  |
| max_products | INTEGER | Y | 100 |  |
| max_bills_per_month | INTEGER | Y | 100 |  |
| cloud_backup | BOOLEAN | Y | False |  |
| advanced_reports | BOOLEAN | Y | False |  |
| barcode_module | BOOLEAN | Y | True |  |
| multi_user | BOOLEAN | Y | False |  |
| is_active | BOOLEAN | Y | True |  |

- UNIQUE(name)

#### `super_admins`
| column | type | null | default | constraints |
|---|---|---|---|---|
| id | INTEGER | N |  | PK |
| username | VARCHAR(80) | N |  | UNIQUE |
| email | VARCHAR(255) | Y |  | UNIQUE |
| password_hash | VARCHAR(255) | N |  |  |
| is_active | BOOLEAN | N | True |  |
| created_at | DATETIME | Y | callable |  |
| last_login_at | DATETIME | Y |  |  |

- UNIQUE(email)

#### `suppliers`
| column | type | null | default | constraints |
|---|---|---|---|---|
| id | INTEGER | N |  | PK |
| agency_name | VARCHAR(200) | N |  |  |
| contact_person | VARCHAR(120) | Y |  |  |
| mobile | VARCHAR(20) | Y |  |  |
| address | TEXT | Y |  |  |
| gst_number | VARCHAR(30) | Y |  |  |
| notes | TEXT | Y |  |  |
| created_at | DATETIME | Y | callable |  |
| client_id | INTEGER | N |  | FK→clients.id, INDEX |

#### `manufacturers` (NEW, Config B1, migration `0003`)
Tenant table (`client_id` FK `clients.id`, indexed). Columns: `id` PK · `code` String(40) NOT NULL (stored UPPER) · `name` String(200) NOT NULL · `contact_person` String(120) · `mobile` String(20) · `address` Text · `gst_number` String(30) · `notes` Text · `created_at` timestamptz. Constraint `uq_manufacturer_code_per_client` UNIQUE `(client_id, code)`. **No foreign key to or from it:** `products.mfg_code` and `purchases.mfg_code` stay plain strings (`product_batches` has **no** `mfg_code`, A101). Source: `app/models/business.py`, `alembic/versions/0003_manufacturers.py`. Not in backup export / import (A104).

#### `support_handoffs`
| column | type | null | default | constraints |
|---|---|---|---|---|
| id | INTEGER | N |  | PK |
| token | VARCHAR(64) | N |  | UNIQUE |
| tenant_user_id | INTEGER | N |  | FK→tenant_users.id |
| client_id | INTEGER | N |  | FK→clients.id |
| acting_super_admin_id | INTEGER | N |  |  |
| acting_super_admin_username | VARCHAR(80) | N |  |  |
| created_at | DATETIME | Y | callable |  |
| used_at | DATETIME | Y |  |  |

#### `tenant_audit_logs`
| column | type | null | default | constraints |
|---|---|---|---|---|
| id | INTEGER | N |  | PK |
| user_id | INTEGER | Y |  | FK→tenant_users.id |
| user_label | VARCHAR(120) | Y |  |  |
| action | VARCHAR(100) | N |  |  |
| details | TEXT | Y |  |  |
| ip_address | VARCHAR(64) | Y |  |  |
| created_at | DATETIME | Y | callable |  |
| client_id | INTEGER | N |  | FK→clients.id, INDEX |

#### `tenant_users`
| column | type | null | default | constraints |
|---|---|---|---|---|
| id | INTEGER | N |  | PK |
| name | VARCHAR(120) | N |  |  |
| mobile | VARCHAR(20) | Y |  |  |
| username | VARCHAR(80) | N |  |  |
| password_hash | VARCHAR(255) | N |  |  |
| role_id | INTEGER | N |  | FK→roles.id |
| is_owner | BOOLEAN | N | False |  |
| status | VARCHAR(20) | Y | active |  |
| notes | TEXT | Y |  |  |
| created_at | DATETIME | Y | callable |  |
| last_login_at | DATETIME | Y |  |  |
| client_id | INTEGER | N |  | FK→clients.id, INDEX |

- UNIQUE(client_id, username)

---

## 4. Auth, sessions, RBAC

### 4.1 Login flows
| Portal | Flask | Behaviour |
|---|---|---|
| Client | `POST /login` form, `app/client/routes.py:login` (L209), limited **10/min per IP** | Looks up **all active `tenant_users` with that username across all shops** and takes the first whose bcrypt hash matches. Fail → flash "Access Denied", HTTP 403. Success → `start_client_session`, writes `AuditLog(action="user.login")`, sets `last_login_at`. |
| Support mode entry | `GET /support-handoff/<token>`, `consume_support_token` (L236) | Token must exist, unused, `< 60 s` old; marks `used_at`, writes `AuditLog("user.login_support_mode")`, starts a client session and sets `support_mode`, `acting_super_admin_id`, `acting_super_admin_username` in the session. |
| Super Admin / Sales | `app/superadmin/routes.py`, `app/sales/routes.py` (login routes) | Same pattern with their own cookie. Details **not re-documented** (see §5 tables). |
| Client — **FastAPI (Step 4a)** | `backend/app/routers/auth.py:login`, `consume_support_token`, `logout` | Same logic as the three Flask rows above, as a JSON API under `/api/auth/*`. Differences (D16–D18) and contracts: §5.4. Tests exist but were **not run** this session. |

### 4.2 Session rules
| Rule | Flask | FastAPI (new, Step 3) |
|---|---|---|
| Cookie per portal | `PortalAwareSessionInterface` (`app/__init__.py` L20) | `backend/app/core/session.py` — cookie signed with a salt containing its own name, so a cookie copied to another portal's name fails verification (test: `test_client_cookie_copied_under_superadmin_cookie_name_fails_signature`) |
| Flags | HttpOnly, SameSite=Lax, Secure unless `DISABLE_SECURE_COOKIE` (`config.py` L55-60) | HttpOnly, SameSite=lax, `Secure = not debug` (`config.py` L84) |
| Idle timeout | 30 min (`SESSION_TIMEOUT_SECONDS`), `app/core/auth.py` | 30 min, `core/auth.py:is_session_expired` |
| "8-hour absolute" | `PERMANENT_SESSION_LIFETIME = 8h`, **but** the cookie is re-issued on every request, so in practice it slides | truly absolute from `login_at` (`core/auth.py:is_session_expired`) — **intentional behaviour change** (tracker D15) |
| Portal tag | `session["portal"]` checked by decorators | same, `core/auth.py:session_belongs_to` |
| Password hashing | Flask-Bcrypt (`$2b$12$…`) | `bcrypt` package; verifies old hashes as-is (test `test_old_flask_bcrypt_hash_still_verifies`); input truncated to 72 bytes because bcrypt ≥ 5 raises on longer |
| CSRF | Flask-WTF `CSRFProtect` (all POST) | signed double-submit cookie `csrf_token` + header `X-CSRF-Token` on POST/PUT/PATCH/DELETE; failure = 400 `{"success": false, "error": "Your session security token expired…"}` (`core/csrf.py`) |
| Rate limit | Flask-Limiter: default `200 per hour`, login `10 per minute`, `/healthz` exempt | slowapi, same numbers (`core/ratelimit.py`, `config.py: ratelimit_default/login`); login route: `@limiter.limit(settings.ratelimit_login)` on `backend/app/routers/auth.py:login` (Step 4a); the only test for it (`test_login_is_rate_limited_10_per_minute`) toggles `limiter.enabled` and is **not run** |
| Old Flask cookies | — | **not accepted** by the new signer → everyone logs in once after cutover |

### 4.3 Guards (what protects a request)
| Guard | Flask | FastAPI |
|---|---|---|
| Super Admin | `app/core/decorators.py` | `core/deps.py:require_superadmin` — portal tag + active `SuperAdmin` row |
| Sales exec | same | `core/deps.py:require_sales_exec` |
| Client user | `app/client/routes.py:_require_client_login` (L297, a `before_request`) | `core/deps.py:require_client`. Order: portal tag → user exists & `status=="active"` → `user.client_id == session.client_id` → **force-logout** (`login_at < client.force_logout_after`) → **write block** (see §6.9) → touch `last_active` |
| Permission | `@permission_required(code)` | `core/deps.py:require_permission(code)` → 403 `Missing permission: <code>`; Owner always passes |
| Cross-portal access | 403 (never a redirect) | 403 `{"success": false, "error": "Access Denied"}` |

### 4.4 Permission catalog (`backend/app/models/tenant.py:Permission.seed_defaults`, same list in Flask `models/tenant.py`)
Code = `module.lower() + "." + action`. 17 modules / 47 permissions:

| Module | Actions |
|---|---|
| Billing | view, create, edit, delete, print, whatsapp_invoice |
| Inventory | view, add, edit, delete |
| Purchase | view, create, return |
| Supplier | view, create, edit, delete |
| Customer | view, create, edit, delete |
| Reports | daily, monthly, profit, expense, expiry |
| Settings | view, edit |
| Backup | export, import |
| User_Management | view, create, edit, delete |
| Repair_Module, Warranty_Module | view, create, edit *(legacy mobile-shop, tracker W4)* |
| Barcode | use, generate |
| GST | edit |
| Discount | apply |
| Price_Editing | edit |
| Export, Import | use |

### 4.5 Who can do what
- **There is no fixed role→permission matrix in code.** Roles are rows (`roles`), permissions are rows (`role_permissions`). `TenantUser.has_permission` returns True for `is_owner`; otherwise it checks the user's role (tenant.py L153).
- **Defaults at client creation** (`core/provisioning.py:create_client_with_owner`): roles Owner (`is_system=True`), Manager, Cashier, Worker — **all four get every permission**. The Owner then restricts roles in the UI (`app/client/employees.py`).
- Rules in `app/client/employees.py`: the Owner user cannot be edited / deactivated / deleted (L109, L141, L156); the system Owner role cannot be renamed, deleted or have permissions edited (L208, L232, L259); a role that still has employees cannot be deleted (L237).
- **Enforced permissions by endpoint** are in the §5 tables (column "auth / permission"). Endpoints with `—` have **no** permission check beyond being logged in (e.g. all `GET /api/products*`, `/api/suppliers*`, `/api/dashboard`, `/api/settings`, `/api/customers*`, `/api/sales*` reads).
- Note: `discount.apply`, `gst.edit`, `price_editing.edit`, `barcode.*`, `customer.*`, `reports.daily/monthly/profit/expense` are in the catalog but see §10 for which are actually checked.

---

## 5. API reference

**Status of every endpoint below: Flask only, except the routes ported so far — the three auth routes (Step 4a, §5.4), the two settings routes (4b, §5.5), the five suppliers routes (4c, §5.6), the seven products routes (4d, §5.7) and the three purchases routes (4e, §5.8).** FastAPI currently exposes twenty-one: `GET /healthz` (`backend/app/main.py:healthz`, rate-limit exempt, runs `SELECT 1`, 200 `{"status":"ok"}` / 503 on DB failure; test: `tests/test_foundation.py`), `/api/auth/login`, `/api/auth/support-handoff/{token}`, `/api/auth/logout` (§5.4), `GET`/`POST /api/settings` (§5.5), the five `/api/suppliers` routes (§5.6), the seven `/api/products` routes (§5.7) and the three `/api/purchases` routes (§5.8). Auth for the client portal = the `before_request` guard (§4.3) for every route except `/login` and `/support-handoff/<token>`; the column "auth / permission" shows the *extra* `@permission_required` code (`—` = only "logged in"). Frontend sends/expects `{"success": bool, "error": str}`; Flask returns **HTML** for guard failures (`abort(403)`), FastAPI will always return JSON (tracker D5).

### 5.0 Generated route inventory (from the Flask AST)

### Client portal (`client_bp`, no URL prefix) — `app/client/routes.py`

| method | path | auth / permission | source | test? |
|---|---|---|---|---|
| GET/POST | `/login` | — | `app/client/routes.py:login` (L209) | yes |
| GET | `/support-handoff/<token>` | — | `app/client/routes.py:consume_support_token` (L236) | no |
| GET | `/logout` | — | `app/client/routes.py:logout` (L261) | yes |
| GET | `/audit-logs` | — | `app/client/routes.py:audit_logs` (L333) | yes |
| GET | `/` | — | `app/client/routes.py:index` (L351) | no |
| GET | `/api/settings` | — | `app/client/routes.py:api_get_settings` (L364) — **ported in 4b (§5.5)** | no |
| POST | `/api/settings` | `settings.edit` | `app/client/routes.py:api_save_settings` (L374) — **ported in 4b (§5.5)** | no |
| GET | `/api/dashboard` | — | `app/client/routes.py:api_dashboard` (L392) | yes |
| GET | `/api/suppliers` | — | `app/client/routes.py:api_get_suppliers` (L474) — **ported in 4c (§5.6)** | yes |
| GET | `/api/suppliers/<int:sid>` | — | `app/client/routes.py:api_get_supplier` (L493) — **ported in 4c (§5.6)** | no (A19) |
| POST | `/api/suppliers` | `supplier.create` | `app/client/routes.py:api_add_supplier` (L506) — **ported in 4c (§5.6)** | yes |
| PUT | `/api/suppliers/<int:sid>` | `supplier.edit` | `app/client/routes.py:api_update_supplier` (L530) — **ported in 4c (§5.6)** | no (A19) |
| DELETE | `/api/suppliers/<int:sid>` | `supplier.delete` | `app/client/routes.py:api_delete_supplier` (L556) — **ported in 4c (§5.6)** | no (A19) |
| GET | `/api/products` | — | `app/client/routes.py:api_get_products` (L635) — **ported in 4d (§5.7)** | yes |
| GET | `/api/products/<int:pid>` | — | `app/client/routes.py:api_get_product` (L654) — **ported in 4d (§5.7)** | yes |
| GET | `/api/products/barcode/<barcode>` | — | `app/client/routes.py:api_get_product_by_barcode` (L666) — **ported in 4d (§5.7)** | yes |
| GET | `/api/products/generate-barcode` | — | `app/client/routes.py:api_generate_barcode` (L678) — **ported in 4d (§5.7)** | no |
| POST | `/api/products` | `inventory.add` | `app/client/routes.py:api_add_product` (L684) — **ported in 4d (§5.7)** | yes |
| PUT | `/api/products/<int:pid>` | `inventory.edit` | `app/client/routes.py:api_update_product` (L701) — **ported in 4d (§5.7)** | yes |
| DELETE | `/api/products/<int:pid>` | `inventory.delete` | `app/client/routes.py:api_delete_product` (L723) — **ported in 4d (§5.7)** | yes |
| GET | `/api/purchases` | — | `app/client/routes.py:api_get_purchases` (L741) — **ported in 4e (§5.8)** | yes (new suite only, not run) |
| POST | `/api/purchases` | `purchase.create` | `app/client/routes.py:api_add_purchase` (L752) — **ported in 4e (§5.8)** | yes (new suite only, not run) |
| POST | `/api/purchases/bulk` | `purchase.create` | `app/client/routes.py:api_add_purchase_bulk` (L832) — **ported in 4e (§5.8)** | yes (new suite only, not run) |
| GET | `/api/products/<int:pid>/batches` | — | `app/client/routes.py:api_get_product_batches` (L1070) | no |
| GET | `/api/reports/expiring-stock` | `reports.expiry` | `app/client/routes.py:api_expiring_stock_report` (L1093) | no |
| GET | `/api/purchase-returns` | `purchase.view` | `app/client/routes.py:api_get_purchase_returns` (L1141) | no |
| POST | `/api/purchase-returns` | `purchase.return` | `app/client/routes.py:api_add_purchase_return` (L1152) | no |
| PUT | `/api/purchase-returns/<int:rid>` | `purchase.return` | `app/client/routes.py:api_update_purchase_return` (L1206) | no |
| GET | `/api/billing/new-invoice-no` | — | `app/client/routes.py:api_new_invoice_no` (L1230) | no |
| POST | `/api/sales` | `billing.create` | `app/client/routes.py:api_create_sale` (L1240) | no |
| GET | `/api/sales` | — | `app/client/routes.py:api_get_sales` (L1375) | no |
| GET | `/api/sales/<int:sid>` | — | `app/client/routes.py:api_get_sale` (L1394) | no |
| GET | `/api/reports/daily-sales` | `reports.daily` | `app/client/routes.py:api_daily_sales` (L1453) | no |
| GET | `/api/reports/monthly-sales` | `reports.monthly` | `app/client/routes.py:api_monthly_sales` (L1480) | no |
| GET | `/api/reports/profit` | `reports.profit` | `app/client/routes.py:api_profit_report` (L1507) | no |
| GET | `/api/reports/low-stock` | — | `app/client/routes.py:api_low_stock_report` (L1540) | no |
| GET | `/api/reports/stock-valuation` | — | `app/client/routes.py:api_stock_valuation` (L1552) | no |
| GET | `/api/export/sales-csv` | `export.use` | `app/client/routes.py:export_sales_csv` (L1581) | no |
| GET | `/api/backup/export` | `backup.export` | `app/client/routes.py:backup_export` (L1607) | no |
| POST | `/api/backup/import` | `backup.import` | `app/client/routes.py:backup_import` (L1638) | no |
| GET | `/api/drafts` | — | `app/client/routes.py:api_get_drafts` (L1694) | no |
| POST | `/api/drafts` | `billing.create` | `app/client/routes.py:api_save_draft` (L1705) | no |
| DELETE | `/api/drafts/<int:did>` | `billing.delete` | `app/client/routes.py:api_delete_draft` (L1725) | no |
| POST | `/api/sales/<int:sid>/refund` | `billing.delete` | `app/client/routes.py:api_refund_sale` (L1752) | no |
| GET | `/api/sales/<int:sid>/payments` | — | `app/client/routes.py:api_get_sale_payments` (L1835) | no |
| POST | `/api/sales/<int:sid>/payments` | `billing.edit` | `app/client/routes.py:api_add_sale_payment` (L1855) | no |
| GET | `/api/customers` | — | `app/client/routes.py:api_get_customers` (L1892) | no |
| GET | `/api/customers/<path:phone>/ledger` | — | `app/client/routes.py:api_customer_ledger` (L1920) | no |

### Client portal — staff & roles — `app/client/employees.py`

| method | path | auth / permission | source | test? |
|---|---|---|---|---|
| GET | `/employees` | `user_management.view` | `app/client/employees.py:employee_list` (L51) | yes |
| GET/POST | `/employees/new` | `user_management.create` | `app/client/employees.py:employee_new` (L61) | yes |
| GET/POST | `/employees/<int:employee_id>/edit` | `user_management.edit` | `app/client/employees.py:employee_edit` (L105) | no |
| POST | `/employees/<int:employee_id>/toggle-status` | `user_management.edit` | `app/client/employees.py:employee_toggle_status` (L139) | no |
| POST | `/employees/<int:employee_id>/delete` | `user_management.delete` | `app/client/employees.py:employee_delete` (L154) | no |
| GET | `/roles` | `user_management.view` | `app/client/employees.py:role_list` (L173) | yes |
| GET/POST | `/roles/new` | `user_management.create` | `app/client/employees.py:role_new` (L184) | yes |
| POST | `/roles/<int:role_id>/rename` | `user_management.edit` | `app/client/employees.py:role_rename` (L206) | no |
| POST | `/roles/<int:role_id>/delete` | `user_management.delete` | `app/client/employees.py:role_delete` (L230) | no |
| GET/POST | `/roles/<int:role_id>/permissions` | `user_management.edit` | `app/client/employees.py:role_permissions` (L256) | no |

> FastAPI port of the staff & roles pages above (4r / 5a / 5b): see §5.14 — different URLs (`/api/employees`, `/api/roles`, `/api/audit-logs`), JSON instead of HTML forms.

### Sales Executive portal (`/sales`) — `app/sales/routes.py`

| method | path | auth / permission | source | test? |
|---|---|---|---|---|
| GET/POST | `/login` | — | `app/sales/routes.py:login` (L24) | yes |
| GET | `/logout` | sales_required | `app/sales/routes.py:logout` (L42) | yes |
| GET | `/dashboard` | sales_required | `app/sales/routes.py:dashboard` (L79) | yes |
| GET/POST | `/clients/new` | sales_required | `app/sales/routes.py:new_client` (L92) | no |
| GET | `/clients/<int:client_id>` | sales_required | `app/sales/routes.py:client_detail` (L125) | no |
| GET/POST | `/clients/<int:client_id>/edit` | sales_required | `app/sales/routes.py:edit_client` (L138) | no |
| POST | `/clients/<int:client_id>/assign-trial` | sales_required | `app/sales/routes.py:assign_trial` (L166) | no |
| POST | `/clients/<int:client_id>/send-credentials` | sales_required | `app/sales/routes.py:send_credentials` (L193) | no |
| POST | `/clients/<int:client_id>/renew` | sales_required | `app/sales/routes.py:renew_subscription` (L228) | no |
| GET | `/commission` | sales_required | `app/sales/routes.py:commission_detail` (L270) | no |

### Super Admin portal (`/superadmin`) — `app/superadmin/routes.py`

| method | path | auth / permission | source | test? |
|---|---|---|---|---|
| GET/POST | `/login` | — | `app/superadmin/routes.py:login` (L55) | yes |
| GET | `/logout` | superadmin_required | `app/superadmin/routes.py:logout` (L74) | yes |
| GET | `/dashboard` | superadmin_required | `app/superadmin/routes.py:dashboard` (L81) | yes |
| GET | `/clients` | superadmin_required | `app/superadmin/routes.py:client_list` (L123) | no |
| GET/POST | `/clients/new` | superadmin_required | `app/superadmin/routes.py:new_client` (L137) | no |
| GET | `/clients/<int:client_id>` | superadmin_required | `app/superadmin/routes.py:client_detail` (L173) | no |
| GET/POST | `/clients/<int:client_id>/edit` | superadmin_required | `app/superadmin/routes.py:edit_client` (L182) | no |
| POST | `/clients/<int:client_id>/reset-password` | superadmin_required | `app/superadmin/routes.py:reset_client_password` (L201) | no |
| POST | `/clients/<int:client_id>/change-plan` | superadmin_required | `app/superadmin/routes.py:change_client_plan` (L228) | no |
| POST | `/clients/<int:client_id>/extend-subscription` | superadmin_required | `app/superadmin/routes.py:extend_subscription` (L245) | no |
| POST | `/clients/<int:client_id>/convert-trial` | superadmin_required | `app/superadmin/routes.py:convert_trial_to_paid` (L287) | no |
| POST | `/clients/<int:client_id>/delete` | superadmin_required | `app/superadmin/routes.py:delete_client` (L326) | no |
| POST | `/clients/<int:client_id>/suspend` | superadmin_required | `app/superadmin/routes.py:suspend_client` (L338) | no |
| POST | `/clients/<int:client_id>/activate` | superadmin_required | `app/superadmin/routes.py:activate_client` (L349) | no |
| GET | `/sales-executives` | superadmin_required | `app/superadmin/routes.py:sales_exec_list` (L365) | no |
| GET/POST | `/sales-executives/new` | superadmin_required | `app/superadmin/routes.py:new_sales_exec` (L378) | no |
| GET/POST | `/sales-executives/<int:exec_id>/edit` | superadmin_required | `app/superadmin/routes.py:edit_sales_exec` (L411) | no |
| POST | `/sales-executives/<int:exec_id>/deactivate` | superadmin_required | `app/superadmin/routes.py:deactivate_sales_exec` (L434) | no |
| POST | `/sales-executives/<int:exec_id>/activate` | superadmin_required | `app/superadmin/routes.py:activate_sales_exec` (L445) | no |
| POST | `/clients/<int:client_id>/login-as` | superadmin_required | `app/superadmin/routes.py:login_as_client` (L459) | no |
| GET | `/support-return/<token>` | — | `app/superadmin/routes.py:consume_return_token` (L495) | no |
| POST | `/clients/<int:client_id>/force-logout` | superadmin_required | `app/superadmin/routes.py:force_logout_client_users` (L531) | no |
| GET/POST | `/broadcasts` | superadmin_required | `app/superadmin/routes.py:broadcasts` (L552) | no |
| GET | `/logs` | superadmin_required | `app/superadmin/routes.py:audit_logs` (L580) | no |

> "test?" = path string appears in `tests/` (heuristic, see top of document). Superadmin/sales rows with decorator `superadmin_required` / `sales_required` use the guards in §4.3.

### 5.1 Detailed contracts (money-critical endpoints)

**`POST /login`** — `app/client/routes.py:login` (L209) · rate limit 10/min/IP · form fields `username`, `password` · success: 302 → `/`, DB: `audit_logs` row `user.login`, `tenant_users.last_login_at` · errors: 403 HTML "Access Denied" · test: yes (`tests/test_auth.py`). **FastAPI port: §5.4 (JSON; differences listed there).**

**`POST /api/sales`** — `api_create_sale` (L1240) · perm `billing.create`
- Request: `items:[{product_id, quantity}]`, `discount_type` (`"amount"` default | `"percent"`), `discount_value` (or legacy `discount`), `gst_percent`, `customer_name`, `customer_phone`, `payment_mode` (default `"Cash"`), `payment_splits:[{mode, amount}]`, `is_due` (bool).
- Success: `{"success":true,"sale_id":<id>,"invoice_no":"INV-YYYYMMDD-NNNN"}`.
- Errors: 400 `Add at least one product.` · 400 `Discount and GST must be numbers.` · 400 `Quantity must be > 0.` · 404 `Product id=<n> not found.` · 400 `Insufficient stock for '<name>'. Available: <n>` · 500 `Something went wrong…` (also what a missing/non-numeric `product_id`/`quantity` produces — it is **not** a 400).
- DB: `SELECT … FOR UPDATE` on each product; INSERT `sales` (`status` = `due` if `is_due` else `paid`), `sale_payments` (one per split with amount > 0, only when not due), `sale_items` (price/cost copied **from the DB product, not from the request**; `batch_no`/`expiry_date` of the first tracked batch consumed); UPDATE `product_batches.qty_remaining` (FEFO) and `products.stock_qty`; one commit, rollback on any exception. **No audit-log row is written** by this endpoint.
- Test: no.

**`POST /api/sales/<id>/refund`** — `api_refund_sale` (L1752) · perm `billing.delete` · request `{items?:[{sale_item_id, quantity}], reason?}` (default = all lines) · success `{"success":true,"refund_sale_id","invoice_no":"REF-…","refund_amount"}` · errors 404 `Sale not found.`, 400 `No valid items to refund.` · DB: INSERT negative `sales` row (`payment_mode="Refund"`) + negative `sale_items`; `products.stock_qty += qty`; appends to original `sales.notes`; audit `billing.delete`. **Does not touch `product_batches`** (see §10 K2). Test: no.

**`GET /api/sales/<id>/payments`**, **`POST /api/sales/<id>/payments`** — `api_get_sale_payments` (L1835) / `api_add_sale_payment` (L1855) · POST perm `billing.edit` · request `{amount, mode?, note?}` · success `{"success":true,"total_paid","status"}` (`status` = `paid` or `partial`) · errors 400 `Amount must be > 0.`, 404 `Sale not found.` · DB: INSERT `sale_payments`; UPDATE `sales.amount_paid/status`; audit `billing.edit`. Test: no.

**`POST /api/purchase-returns`** — `api_add_purchase_return` (L1152) · perm `purchase.return` · request `{batch_id, quantity, reason?, credit_note_no?, notes?}` · success `{"success":true,"id","message"}` · errors 400 `Select a batch to return.` / `Quantity must be > 0.` / `Only N unit(s) left in batch 'X'.`, 404 `Batch not found.` / `Product not found.` · DB: locks batch + product; INSERT `purchase_returns` (`status="pending"`, `unit_cost` = batch purchase price, `reason` outside `PurchaseReturn.REASONS` → `"Other"`); `product_batches.qty_remaining -= q`, `products.stock_qty -= q`; audit `purchase.return`. `PUT /api/purchase-returns/<id>` only edits `credit_note_no` / sets `status="credited"`. Test: no.

**`GET /api/reports/expiring-stock?days=N`** — `api_expiring_stock_report` (L1093) · perm `reports.expiry` · `days` default 90, clamped 1..730 · success `{"success":true,"report":[batch+product_name,days_left,value,status],"days","expired_count","total_value"}` · only batches with `qty_remaining > 0` and an expiry date ≤ today+days · test: no.

**`GET /api/backup/export`** — `backup_export` (L1607) · perm `backup.export` · JSON file `version:3` with settings, suppliers, products, purchases, sales, sale_items, sale_payments, draft_bills (**no batches, no purchase returns**), file name `mobileshop-backup-<date>.json` (legacy name).
**`POST /api/backup/import`** — `backup_import` (L1638) · perm `backup.import` · **destructive**, see §8.2 and §10 K1.

**Purchases** (`POST /api/purchases` L752, `POST /api/purchases/bulk` L832, both perm `purchase.create`): single purchase does `stock_qty += quantity` (L813) and creates/tops-up a batch via `get_or_create_batch` (L805); bulk adds `quantity + free_qty` (L1000, L1014), `free_qty` outside 0..100000 is reset to 0 (L934); the bulk route can also create a missing product (`create_for_tenant(Product, …)` L958-L959, `low_stock_threshold=LOW_STOCK_THRESHOLD` L967). **Full request/response contract: §5.8** (read from the code in Step 4e; the earlier "UNVERIFIED in detail" note is resolved — A29).

### 5.2 Other Flask endpoints
All remaining rows in §5.0: contract = read the cited function; behaviour summary is in §6/§7. Standard error shape `{"success": false, "error": "..."}` with 400 validation / 404 not-found / 500 generic `Something went wrong. Please try again.`

### 5.3 FastAPI core contracts already implemented (Step 3)
| Piece | Contract | Source | Tests |
|---|---|---|---|
| Error shape | every error is `{"success": false, "error": "<msg>"}` (HTTP, validation, 500, 429, CSRF 400) | `backend/app/main.py` handlers, `core/csrf.py`, `core/ratelimit.py` | `test_foundation.py`, `test_csrf_ratelimit.py` |
| Guards | `require_superadmin`, `require_sales_exec`, `require_client`, `require_permission(code)`, `get_tenant` | `backend/app/core/deps.py` | `test_core_deps.py` (17) |
| Tenancy | `scoped`, `create_for_tenant`, `TenantScope` | `core/tenancy.py` | `test_core_tenancy_audit_provisioning.py` |
| Audit | `log_tenant_action(db, ctx, request, action, details)` — labels support-mode actions with the real Super Admin | `core/audit.py` | same file |
| Provisioning | `create_client_with_owner(...)` — 4 roles × all permissions + Owner + `client.create` platform audit; accepts ISO-string expiry | `core/provisioning.py` | same file |
| Scripts | `python -m scripts.seed`, `python -m scripts.backfill_role_permissions [--dry-run]` | `backend/scripts/` | `test_scripts.py` |

### 5.4 FastAPI client auth (Step 4a) — `backend/app/routers/auth.py`
Cookie: all three paths are outside `/api/superadmin` and `/api/sales-exec`, so `core/session.py:cookie_name_for_path` selects `client_session`. CSRF header is required on the POST in production (`core/csrf.py`); it is off when `APP_ENV=testing`.

| Endpoint | Contract (from code) | Flask source | Differences vs Flask |
|---|---|---|---|
| `POST /api/auth/login` — `routers/auth.py:login` | JSON `{username?, password?}` (missing → empty string); username `.strip()`ped; candidates = every `tenant_users` row with that username and `status="active"`; first whose bcrypt hash matches (`core/auth.py:verify_password`) logs in → `200 {"success": true}` + `client_session` cookie, `AuditLog(action="user.login", ip)`, `last_login_at`. No match → `403 {"success": false, "error": "Access Denied"}` (same for unknown user and wrong password). Rate limit `settings.ratelimit_login` = 10/min/IP. | `client/routes.py:login` (L209) | JSON body instead of a form; no redirect / HTML page; `GET` → 405 (D16). A non-string `username`/`password` value is rejected by request validation (400) — behaviour depends on the pydantic version, **UNVERIFIED**. |
| `GET /api/auth/support-handoff/{token}` — `consume_support_token` | Token row must exist, `used_at is None`, `is_expired` false (60 s, `models/platform.py:SupportHandoff.is_expired`). Then: `used_at = now`, `AuditLog("user.login_support_mode", label "Super Admin '<name>' (Support Mode)", details with admin id)`, commit, new client session + `support_mode`, `acting_super_admin_id`, `acting_super_admin_username` → `302 /`. Else `403 {"success": false, "error": "This support link is invalid or has expired."}`. | `client/routes.py:consume_support_token` (L236) | Failure is JSON 403 (Flask rendered `login.html` with 403) — D17. Not atomic, same as Flask (K20). |
| `GET /api/auth/logout` — `logout` | Needs a valid client session (`core/deps.py:require_client`, so not-logged-in → 403 and logout stays allowed for expired / suspended shops because it is a GET). Writes `AuditLog("user.logout")` or `("user.logout_support_mode", label "Super Admin '<name>' (Support Mode)")`; in support mode with an `acting_super_admin_id` also inserts a `ReturnHandoff` token; commit; session cleared → `{"success": true, "return_token": <string or null>}`. | `client/routes.py:logout` (L261) | No redirect; the token is returned in JSON instead of redirecting to `superadmin.consume_return_token` (D18). The endpoint that consumes `return_token` does not exist yet (Step 6b). |
| `GET /api/auth/me` — `routers/auth.py:me` (**D24, new in Step 7b**) | Behind `core/deps.py:require_client` (not logged in / inactive / force-logged-out → 403 `Access Denied`; GET, so allowed for expired / suspended shops). Returns `{"success": true, "user": {"name", "role_name", "is_owner", "permission_codes": sorted list}}`; owners get `["*"]` (`models/tenant.py:TenantUser.permission_codes`). | none — Flask `client/routes.py:index` (L351) injected `permission_codes`, `is_owner`, `current_user_name`, `current_role_name` into the HTML | New endpoint. `support_mode` is deliberately not returned (Flask did not pass it either). Tests: `tests/test_client_auth_me.py` (4) — **not run**. |

Tests: `backend/tests/test_client_auth.py` — 27 test items (parity port of Flask `tests/test_auth.py` scenarios + same-username-in-two-shops, audit rows, support-handoff happy / reuse / expired / unknown, support-mode logout, expired-tenant login/logout, rate limit, `is_expired` naive/aware). **Run in the Step-4b session: all 27 passed** (SQLite, together with the other 83 → 110). Not covered: Postgres, the real `Secure` cookie flag in production, concurrent token consumption.

### 5.5 FastAPI client settings (Step 4b) — `backend/app/routers/settings.py`
Both routes use `core/deps.py:require_client` (so the §4.3 guard order and the expired / suspended write block apply); path prefix `/api/settings` → cookie `client_session`; CSRF header needed on the POST in production (verified by curl: POST without it → 400 `Your session security token expired…`).

| Endpoint | Contract (from code) | Flask source | Differences vs Flask |
|---|---|---|---|
| `GET /api/settings` — `routers/settings.py:get_settings` | Any logged-in user (no permission code). `200 {"success": true, "settings": {"name", "address", "phone"}}`; each value = the `shop_settings` row for `shopName` / `shopAddress` / `shopPhone` of this tenant, else the default `Mobile Shop Manager` / `Your Shop Address, City` / `+91-XXXXXXXXXX` (`core/shop.py:get_shop_info`, `DEFAULT_SHOP_*`). | `client/routes.py:api_get_settings` (L364) | none in behaviour. Flask wrapped it in try/except → generic 500; here the global handler in `main.py` does the same. |
| `POST /api/settings` — `save_settings` | Permission `settings.edit` (Owner always passes) → else `403 Missing permission: settings.edit`. Body is read leniently (`core/body.py:lenient_json`): any Content-Type, empty / malformed JSON → `{}`. For `shopName`, `shopAddress`, `shopPhone` **that are present** (fixed order) the row is upserted with `str(value)` (so JSON `null` is saved as the text `"None"`, `""` is saved as empty and then wins over the default); unknown keys are ignored; `client_id` in the body is ignored. One `settings.edit` audit row `Updated shop settings: <sent known keys in the order the client sent them>` (written even when nothing was sent), then **one** commit → `200 {"success": true, "message": "Settings saved."}`. | `client/routes.py:api_save_settings` (L374) | (1) **D20:** audit row is added before the commit (Flask: after → lost, K23). (2) A non-object JSON body (list / string / number) is treated as `{}`; Flask would 500 on some of them (e.g. `5`). Quirks kept on purpose: `"None"` text for `null`, no length / type validation, no `.strip()` server-side (the legacy page trims in JS, `index.html` L3291). |

Who calls it in the legacy page: `index.html` L3281 (open settings modal), L3291 (`btnSaveSettings`), and L3315 (`DOMContentLoaded` — **every** user's page load calls `GET /api/settings` to fill the header / footer shop name, which is why the GET must stay permission-free).
Tests: `backend/tests/test_client_settings.py` — 23 tests, **passed** (SQLite): defaults, save + read-back, partial save, upsert (no duplicate row), unknown keys, `str()` storage, empty string, malformed / empty / non-JSON-content-type bodies, login required, employee without / with `settings.edit`, GET needs no permission, expired + suspended tenant (read ok, write 403), two-shop isolation, `client_id` in body ignored, audit row persisted (+ key order, empty save, support-mode label), `core/shop.py` helpers. Mutation check (4 deliberate bugs: audit after commit, permission removed, `str()` removed, unscoped query) → each made ≥1 test fail. Not covered: Postgres, the real `Secure` cookie flag, concurrent saves of the same key (the `UNIQUE(client_id, key)` constraint would make the second insert fail → 500; Flask had the same upsert pattern — UNVERIFIED).

### 5.6 FastAPI client suppliers (Step 4c) — `backend/app/routers/suppliers.py`
GETs use `core/deps.py:require_client`, writes use `require_permission(code)` (which wraps `require_client`), so the §4.3 guard order and the expired / suspended write block apply; path prefix `/api/suppliers` → cookie `client_session`; CSRF header needed on writes in production (`core/csrf.py`, off when `APP_ENV=testing`). The id is declared `{sid:int}` in the route path (`suppliers.py:get_supplier` / `update_supplier` / `delete_supplier`). All queries go through `TenantScope.query(Supplier)` (`core/tenancy.py`), so every lookup is `WHERE client_id = <logged-in shop>`.

| Endpoint | Contract (from code) | Flask source | Differences vs Flask |
|---|---|---|---|
| `GET /api/suppliers?q=` — `list_suppliers` | Any logged-in user (no permission code). `q` is `.strip()`ped; if non-empty: `agency_name ILIKE %q%` OR `contact_person ILIKE %q%` OR `mobile ILIKE %q%` (LIKE wildcards `%` / `_` inside `q` are **not** escaped, as in Flask). `ORDER BY id DESC`. `200 {"success": true, "suppliers": [<s>, …]}` where `<s>` = `suppliers.py:_sup` = `{id, agency_name, contact_person, mobile, address, gst_number, notes, created_at}` (`created_at` ISO-8601 string or `null`). | `client/routes.py:api_get_suppliers` (L474), `_sup` (L571) | none in behaviour. |
| `GET /api/suppliers/{sid}` — `get_supplier` | Any logged-in user. Not found **or another shop's id** → `404 {"success": false, "error": "Supplier not found."}`; else `{"success": true, "supplier": <s>}`. | `api_get_supplier` (L493) | A non-numeric id does not match the route → plain 404 `Not Found` (same as Flask's `<int:sid>`; FastAPI's default would have been a 400). |
| `POST /api/suppliers` — `add_supplier` | Permission `supplier.create` (Owner always passes) → else `403 Missing permission: supplier.create`. Body read leniently (`core/body.py:lenient_json`). `agency_name` `.strip()`ped; empty / missing → `400 {"success": false, "error": "Agency name is required."}`. `contact_person`, `mobile`, `address`, `gst_number`, `notes` = `(value or "").strip()` (missing → `""`, not NULL). Row gets the logged-in shop's `client_id` (a `client_id` / `id` in the body is ignored). One commit → `200 {"success": true, "id": <new id>}`. **No audit row** (Flask never logged supplier creation — K17). | `api_add_supplier` (L506) | none intended (D21). A non-object body (list / string) is treated as `{}` → 400 (Flask would raise → 500). A non-string field value (e.g. `"agency_name": 123`) raises `AttributeError` → generic 500, same as Flask. |
| `PUT /api/suppliers/{sid}` — `update_supplier` | Permission `supplier.edit`. Order of checks: **name first** (blank → 400 `Agency name is required.`), then the tenant-scoped lookup (→ `404 Supplier not found.`). **Full replace** of the six fields (an omitted optional field becomes `""`). Adds one `supplier.edit` audit row `Updated supplier '<name>' (id=<id>)`, then **one** commit → `200 {"success": true, "message": "Supplier updated."}`. | `api_update_supplier` (L530; audit call L546) | **D20:** audit row added before the commit (Flask: after → lost, K23). |
| `DELETE /api/suppliers/{sid}` — `delete_supplier` | Permission `supplier.delete`. Tenant-scoped lookup; if found: `session.delete`, one `supplier.delete` audit row `Deleted supplier '<name>' (id=<id>)`, one commit. **Always** `200 {"success": true, "message": "Supplier deleted."}` — also for an unknown or another shop's id (nothing deleted, no audit row). | `api_delete_supplier` (L556; audit call L563) | **D20** as above. The silent 200 is kept on purpose (D21); D14's 404 applies to products only. |

Related data: `products`, `purchases`, `product_batches` and `purchase_returns` each have `supplier_id` → `suppliers.id` declared `ondelete="SET NULL"` (`models/business.py` L58, L82, L121, L162; the Flask migration `c1a7e9f4d2b6_batch_tracking_and_returns.py` L40 and L83 also create it for `product_batches` and `purchase_returns`). The router has no ORM relationship to those tables, so a supplier delete relies on the **database** to null the references. SQLite (tests) does not enforce foreign keys by default, so this is not exercised → **UNVERIFIED on Postgres**. Trailing slash: Flask answers `/api/suppliers/` with 404; FastAPI's default `redirect_slashes` would answer 307 → **UNVERIFIED** (not run; same for the settings route).

Who calls it in the legacy page (from §7.1): `loadSuppliers` L1843, `openEditSupplier` L1871 / L1891 / L1892, `confirmDelete` L1055, and the dropdown / list loaders at L942, L991, L1903, L1972. Flask also uses `_sup` for the backup export (`client/routes.py` L1617) → Step 4q must reuse it.
Tests: `backend/tests/test_client_suppliers.py` — **40 test functions, passed** (run by the user on 2026-10-10, SQLite; part of the 214). Coverage by design: login required on all 5 routes; list (empty, shape, newest-first, search on name / contact / mobile case-insensitively, trimmed / blank `q`, shop scoping); get (found, unknown id, another shop's id, non-numeric id → 404 on get / put / delete); create (row + id, strip / empty-string defaults, 9 bad bodies → 400, non-JSON Content-Type, `client_id` / `id` in body ignored, **no audit row**, non-string value → 500 via `TestClient(raise_server_exceptions=False)`); permissions (employee with / without `supplier.create` / `edit` / `delete`, GETs need none); update (full replace, omitted fields → `""`, 400 before 404, unknown id, another shop's id untouched, cannot change `client_id` / `id`, audit row **persisted** [D20]); delete (removes + audit persisted [D20], unknown id → 200 / no audit, foreign id → silent 200 and not deleted, twice → 200 / one audit row); expired and suspended tenant (reads ok, writes 403); two-shop isolation end to end + the legacy `test_supplier_isolation` port; support-mode audit label. **No mutation check was run** (not done). Highest risk of a wrong test: `test_create_non_string_value_is_a_500_like_flask_1to1` — it passed in the user's run.

### 5.7 FastAPI client products (Step 4d) — `backend/app/routers/products.py`
GETs use `core/deps.py:require_client` (any logged-in user — Flask's product GETs have no `@permission_required`, K8), writes use `require_permission(code)` (which wraps `require_client`), so the §4.3 guard order and the expired / suspended write block apply; path prefix `/api/products` → cookie `client_session`; CSRF header needed on writes in production (`core/csrf.py`, off when `APP_ENV=testing`). The id is declared `{pid:int}` in the route path (`products.py:get_product` / `update_product` / `delete_product`); the static paths `/generate-barcode` and `/barcode/{barcode}` are declared first. All queries go through `TenantScope.query(Product)` (`core/tenancy.py`), so every lookup is `WHERE client_id = <logged-in shop>`.

| Endpoint | Contract (from code) | Flask source | Differences vs Flask |
|---|---|---|---|
| `GET /api/products?q=` — `list_products` | Any logged-in user. `q` is `.strip()`ped; if non-empty: `name`, `brand`, `category`, `imei` **or** `barcode` `ILIKE %q%` (LIKE wildcards inside `q` are **not** escaped, as in Flask). `ORDER BY id DESC`. `200 {"success": true, "products": [<p>, …]}` where `<p>` = `products.py:_prod` = `{id, name, brand, category, imei, barcode, warranty_months, purchase_price, selling_price, stock_qty, gst_percent, low_stock_threshold, supplier_id, created_at (ISO or null), hsn_code, pack_size, mfg_code, latest_batch_no, latest_expiry_date (ISO date or null)}` (19 keys). | `client/routes.py:api_get_products` (L635), `_prod` (L618) | none in behaviour (`_prod` reads the five medical columns as plain attributes; Flask used `getattr(p, …, None)` — the columns exist on the model). Key list compared by script: identical, same order. |
| `GET /api/products/{pid}` — `get_product` | Any logged-in user. Not found **or another shop's id** → `404 {"success": false, "error": "Product not found."}`; else `{"success": true, "product": <p>}`. | `api_get_product` (L654) | A non-numeric id does not match the route → plain 404 `Not Found` (same as Flask's `<int:pid>`; FastAPI's default would have been a 400). |
| `GET /api/products/barcode/{barcode}` — `get_product_by_barcode` | Any logged-in user. **Exact** match `barcode = <value>` inside this shop (two shops may hold the same barcode — `models/business.py:Product` comment); `.first()` has no `ORDER BY`, so if one shop has the same barcode on two products, which one is returned is not defined (same as Flask). No match → `404 "No product with that barcode."`. | `api_get_product_by_barcode` (L666) | none. |
| `GET /api/products/generate-barcode` — `api_generate_barcode` | Any logged-in user. `200 {"success": true, "barcode": "BC" + 10 random digits}` (`random.choices`, not `secrets`; **not** checked against existing barcodes; nothing is saved). | `api_generate_barcode` (L678), `generate_barcode` (L63) | none. |
| `POST /api/products` — `add_product` | Permission `inventory.add` (Owner always passes) → else `403 Missing permission: inventory.add`. Body read leniently (`core/body.py:lenient_json`). `_validate_product` (below) → `400 {"success": false, "error": <message>}`. Row gets the logged-in shop's `client_id` (a `client_id` / `id` in the body is ignored). One commit → `200 {"success": true, "id": <new id>}`. **No audit row** (Flask never logged product creation — K17). `stock_qty` is saved exactly as sent; **no `product_batches` row is created** (batches come from purchases, Step 4e). | `api_add_product` (L684) | none intended (D22). A non-object body (list / string) is treated as `{}` → 400 (Flask would raise → 500). A non-string `name` / `brand` / `category` / `imei` / `barcode` (e.g. `123`) raises `AttributeError` → generic 500, same as Flask. |
| `PUT /api/products/{pid}` — `update_product` | Permission `inventory.edit`. Order of checks: **validation first** (→ 400), then the tenant-scoped lookup (→ `404 "Product not found."`). **Full replace** of the 12 validated fields (`name, brand, category, imei, barcode, warranty_months, purchase_price, selling_price, stock_qty, gst_percent, low_stock_threshold, supplier_id`; an omitted field becomes `""` / 0 / 5 / NULL). `hsn_code`, `pack_size`, `mfg_code`, `latest_batch_no`, `latest_expiry_date`, `created_at`, `client_id` are **never** touched. Adds one `inventory.edit` audit row `Updated product '<name>' (id=<id>)` (new name), then **one** commit → `200 {"success": true, "message": "Product updated."}`. | `api_update_product` (L701; audit call L713) | **D20:** audit row added before the commit (Flask: after → lost, K23). |
| `DELETE /api/products/{pid}` — `delete_product` | Permission `inventory.delete`. Tenant-scoped lookup. **Not found — another shop's id or an id that does not exist at all — → `404 {"success": false, "error": "Product not found."}`**, nothing deleted, no audit row. Found: `session.delete`, one `inventory.delete` audit row `Deleted product '<name>' (id=<id>)`, one commit → `200 {"success": true, "message": "Product deleted."}`. | `api_delete_product` (L723; audit call L730) | **D14** (decided 2026-10-10): Flask answered `200 "Product deleted."` for both a foreign and an unknown id (`if p:` guard, K9); an unknown id is 404 too because the scoped lookup cannot — and should not — tell the two apart (A25). **D20** as above. |

**Validation** — `products.py:_validate_product` (Flask L581, copied statement by statement), in this order: (1) `name` = `(name or "").strip()`, empty → `400 Product name is required.`; (2) `float()` of `purchase_price`, `selling_price`, `gst_percent` and `int()` of `stock_qty`, `warranty_months`, `low_stock_threshold`, each applied to `value or 0` (the threshold: `value or 5`, so `0` / `""` become 5); `ValueError` / `TypeError` → `400 Numeric fields must be valid numbers.` (so `"7.5"` is rejected for an int field, while the JSON number `7.9` becomes 7); (3) `purchase_price`, `selling_price` or `stock_qty` `< 0` → `400 Price and stock cannot be negative.` (`gst_percent`, `warranty_months`, `low_stock_threshold` **may** be negative); (4) `supplier_id`: truthy → `int()`, a failing conversion → NULL; falsy values (`0`, `""`) are passed through unchanged; `brand`, `category`, `imei`, `barcode` = `(value or "").strip()`. **Verified by running:** the function was extracted from both files and compared on 20,336 inputs (every field × 28 edge values — `None`, `""`, `"abc"`, `"7.5"`, `-1`, `7.9`, `True`, `[]`, `{}`, NaN, ±inf, …, plus 20,000 random combinations) → identical return value or identical exception type each time.

Related data: `product_batches.product_id` is `ON DELETE CASCADE` (`models/business.py` L120); `purchases.product_id`, `purchase_returns.product_id` and `sale_items.product_id` are `ON DELETE SET NULL` (L78, L158, L215); `products.supplier_id` is `ON DELETE SET NULL` (L58). The router has no ORM relationship from `Product` to those tables, so deleting a product relies on the **database** to cascade / null them. SQLite (tests) does not enforce foreign keys by default, so none of this is exercised → **UNVERIFIED on Postgres**. Trailing slash: Flask answers `/api/products/` with 404; FastAPI's default `redirect_slashes` would answer 307 → **UNVERIFIED** (not run; same as suppliers / settings).
Open points kept 1:1 and flagged for the owner (tracker D22): K24 (`supplier_id` is not checked against the shop's own suppliers), K25 (NaN / Infinity prices pass validation). Also `supplier_id` values `""` / `0` reach the database unchanged — SQLite stores them, Postgres would raise (`invalid input syntax for type integer` / foreign-key violation → generic 500) → UNVERIFIED; the legacy page sends `value || null` (`index.html` L1034), so it never sends them.

Who calls it in the legacy page (from §7.1): `loadProducts` L931 / L986 (generate-barcode), `openEditProduct` L1001 / L1038 (PUT) / L1039 (POST), `confirmDelete` L1054, `setupAutocomplete` L1130 (barcode), and list loaders at L1062, L1285, L1577, L1618, L1902, L1971. The product form (`index.html` L1022-L1034) always sends all 12 fields, so the "full replace" of `PUT` is invisible to the legacy UI; it never sends `hsn_code` / `pack_size` / `mfg_code` (those come from purchases).
Tests: `backend/tests/test_client_products.py` — **64 test functions, passed** (run by the user on 2026-10-10, SQLite; part of the 214). Coverage by design: login required on all 7 routes; list (empty, 19-key shape + newest first, medical fields + ISO expiry, search on all five columns case-insensitively, trimmed / blank `q`, shop scoping); get (found, unknown id, another shop's id, non-numeric id → 404 on get / put / delete); barcode (found, exact match + misses, not swallowed by the numeric-id route, never another shop's); generate-barcode (format `BC\d{10}`, nothing saved); create (row + id, strip / defaults, numeric strings + float truncation, 9 bad bodies → 400, 8 non-numeric values → 400, negatives vs zero, negative gst / warranty / threshold accepted, order of the three checks, threshold 0 → 5, `supplier_id` int / numeric string / junk / null, `client_id` / `id` in body ignored, **no audit row**, **no batch row**, non-string value → 500 via `TestClient(raise_server_exceptions=False)`); permissions (employee with / without `inventory.add` / `edit` / `delete`; GETs need none); update (replace + audit row **persisted** [D20], full replace + medical fields untouched, invalid bodies change nothing, validation before lookup, unknown id, another shop's product untouched, cannot change `client_id` / `id`); delete (removes + audit persisted [D20], unknown id → 404 [D14], another shop's id → 404 and not deleted [D14], twice → 200 then 404 with one audit row); expired and suspended tenant (reads ok, writes 403); two-shop isolation end to end; **legacy ports:** all 11 of `test_products_api.py`, the 3 product tests of `test_tenant_isolation.py` (including `test_b_cannot_edit_or_delete_a_product_by_guessing_its_id`, the one that failed against Flask) and 2 of the 3 tests of `test_permissions.py` (the third needs `/api/dashboard`, Step 4o); support-mode audit label. **No mutation check was run** (not done). Highest risk of a wrong test: `test_create_non_string_value_is_a_500_like_flask_1to1` (two bodies on one `raise_server_exceptions=False` client) and the non-numeric-id 404 test — both passed in the user's run.

### 5.8 FastAPI client purchases (Step 4e) — `backend/app/routers/purchases.py`, `backend/app/core/batches.py`
GET uses `core/deps.py:require_client` (any logged-in user — Flask's `api_get_purchases` has no `@permission_required`, K8); both POSTs use `require_permission("purchase.create")`, so the §4.3 guard order and the expired / suspended write block apply; path prefix `/api/purchases` → cookie `client_session`; CSRF header needed on writes in production (off when `APP_ENV=testing`). All lookups go through `TenantScope.query(...)` (`core/tenancy.py`). Bodies are read with `core/body.py:lenient_json`; a non-object body is treated as `{}`.

| Endpoint | Contract (from code) | Flask source | Differences vs Flask |
|---|---|---|---|
| `GET /api/purchases` — `list_purchases` | Any logged-in user. All purchases of this shop, `ORDER BY id DESC`, no filter / paging. `200 {"success": true, "purchases": [<r>, …]}`, `<r>` = `purchases.py:_purch` = `{id, product_id, product_name, quantity, purchase_cost, supplier_id, date (ISO), notes, created_at (ISO), batch_no, expiry_date (ISO or null), hsn_code, pack_size, mfg_code, free_qty (null → 0), discount_percent (null → 0), gst_percent (null → 0), mrp}` (18 keys). | `api_get_purchases` (L741), `_purch` (L1047) | none (`_purch` uses plain attributes where Flask used `getattr(r, …)`; the columns exist on the model). |
| `POST /api/purchases` — `add_purchase` | Permission `purchase.create`. Order: `int(product_id or 0)`, `int(quantity or 0)` → `400 "Select a product."` if product_id is 0 → `400 "Quantity must be > 0."` → tenant-scoped product lookup → `404 "Product not found."` (also for another shop's id) → `float(purchase_cost or 0)`, `supplier_id` (truthy → `int()`, failure → NULL), `date` (default today; **ISO only, a bad date is a generic 500**), `batch_no` / `hsn_code` = stripped and cut to 60 / 20 chars, `gst_percent = float(gst_percent or product.gst_percent or 0)`, `mrp` (`""` / null → NULL, `0` → 0.0), `expiry_date` (**ISO only**; unparsable → NULL, purchase still saved). Then in ONE transaction: INSERT `purchases` row (copies `product_name`; `notes` stripped), `get_or_create_batch` (below) and `purchases.batch_id = batch.id`, `products.stock_qty += quantity`, `latest_batch_no` (if `batch_no` sent), `latest_expiry_date` (if expiry parsed), `hsn_code` (if sent) set on the product, one `purchase.create` audit row `Purchased <q> x '<name>'` + ` (batch <no>)` when a batch no was sent, one commit → `200 {"success": true, "id": <purchase id>, "message": "Purchase saved & stock updated."}`. | `api_add_purchase` (L752; audit call L822) | **D20:** audit row added before the commit (Flask: after → lost, K23). Otherwise 1:1 (D23): any non-numeric `product_id` / `quantity` / `purchase_cost` / `gst_percent` / `mrp`, a non-string text field or a bad `date` is a **generic 500** (Flask's blanket `except Exception`), not a 400; no upper bound on `quantity`; negative `purchase_cost` accepted; float `quantity` truncated (`2.7` → 2). |
| `POST /api/purchases/bulk` — `add_purchase_bulk` | Permission `purchase.create`. `items` must be a non-empty list (`400 "No items to save."`), max 200 (`400 "Too many items in one batch (max 200)."`); `supplier_id` as above; `date` default today, `ValueError` → `400 "Invalid date."` (a non-string truthy date → `TypeError` → 500); `source` stripped. Per item, in order: not a dict → `400 "Item <n>: malformed item."`; empty name → `"Item <n>: product name is required."`; `int(quantity or 0)` / `float(purchase_cost or 0)` fail → `"Item <n> (<name>): quantity/cost must be numbers."`; `quantity <= 0` → `"… quantity must be > 0."`; `> 100000` → `"… quantity looks unrealistic."`; `cost < 0` → `"… cost cannot be negative."`. Optional fields via `_num` (unparsable → default): `free_qty` (int; outside 0..100000 → 0), `discount_percent`, `gst_percent`, `mrp` (default None); `batch_no`, `hsn_code`, `pack_size`, `mfg_code` stripped and cut to 60 / 20 / 40 / 40; expiry = ISO **or `MM/YY`** (→ last day of that month; `MM/YYYY` also works; anything unparsable → NULL, never an error). Product: `product_id` (this shop only) → else exact case-insensitive name match in this shop (`func.lower`, `.first()` with no `ORDER BY`) → else a **new product** (`brand`, `category`, `purchase_price = cost`, `selling_price = round2(cost × 1.2)` or 0, `stock_qty` 0, item `gst_percent`, `low_stock_threshold` 5, `supplier_id`, `hsn_code` / `pack_size` / `mfg_code`). Purchase row (item `gst_percent`, **not** the product's), `notes` = item notes, else `Added via <source>` if a source was sent, else `""`. `products.stock_qty += quantity + free_qty`; `purchase_price = cost` if cost is non-zero; `hsn_code` / `pack_size` / `mfg_code` / `latest_batch_no` / `latest_expiry_date` set when sent; `get_or_create_batch(qty = quantity + free_qty)`. **All-or-nothing:** every 400 / crash after earlier items were staged saves nothing (session closed without commit, `database.py:get_db`). One commit → `200 {"success": true, "saved": [{purchase_id, product_id, product_name, quantity, free_qty, purchase_cost, batch_no, expiry_date, created_new_product}, …], "new_products": <n>, "message": "<n> item(s) saved & stock updated."}`. **No audit row.** | `api_add_purchase_bulk` (L832), inner `_num` (L897-L904), expiry parse (L914-L932) | none intended (D23). Kept: no audit (K17), no own-shop `supplier_id` check, unparsable-expiry silently dropped, `free_qty = Infinity` → `OverflowError` (not caught by `(ValueError, TypeError)`) → generic 500, non-string text field → 500. |

**`get_or_create_batch`** (`core/batches.py`, Flask L88) — key `(client_id, product_id, batch_no)` (unique constraint `uq_batch_per_product`). Blank / missing batch no → placeholder `NB-<product id>-<YYYYMMDD>` from the **UTC** date (`_now()`), while a new batch's `received_date` defaults to the server-**local** `date.today()` (same mix as Flask). Rules for top-ups: §6.2. Verified against the Flask function by the differential run (15,000 random cases, fakes instead of a DB).

Related data: `purchases.product_id` / `supplier_id` / `batch_id`, `product_batches.supplier_id` and `products.supplier_id` are `ON DELETE SET NULL` (`models/business.py` L58, L78, L82, L100, L121); `supplier_id` of another shop (or a non-existent id) is accepted by the router (K24) — on SQLite it is simply stored, on Postgres a non-existent id would raise a foreign-key error → generic 500 (not run → UNVERIFIED). A falsy non-null `supplier_id` (`""` / `0`) reaches the database unchanged (single route and the bulk-created product) — the legacy page sends `value || null` (`index.html` L1931, L3085), so it never sends them. Concurrency: **no row lock** (K26) — UNVERIFIED under load.

Who calls it in the legacy page (from §7.1): `loadPurchases` L1908 (GET) / L1928 (POST single — sends `product_id` as a string, `quantity` as an int, `supplier_id` / `expiry_date` / `mrp` as `null` when empty), `btnOcrSave` handler L3106 (bulk — sends `source: "ocr_invoice_scan"`, no `hsn_code`, `expiry_date: ""` when empty).
Tests: `backend/tests/test_client_purchases.py` — **69 test functions = 111 collected items (4 parametrized: 12 + 13 + 16 + 5 params), NOT RUN** (no network in the 4e sandbox). The legacy Flask suite has no purchase test, so nothing was ported. Coverage by design: login required on all 3 routes; list (empty, 18-key shape + newest first, NULL → 0, shop scoping, no permission needed); single (full happy path incl. batch / stock / product refs, minimum body + placeholder batch with a pinned `_now`, same-day placeholder reuse, UTC day roll-over, new batch no vs top-up, top-up reference-info rules, same batch no on two products, hsn handling, length cuts, `mrp` 0 / "" / null, float quantity, no upper bound + negative cost, ISO-only expiry, `supplier_id` int / junk / foreign, empty / broken body); single validation (missing product, bad quantity, order of the two checks, unknown / foreign product → 404, 12 unparsable-value cases → 500 and nothing saved, quantity parsed before the product check); audit [D20] (row really committed, details text, none on failure, support-mode label); permissions (employee with / without `purchase.create` on both POSTs); expired / suspended tenant (read ok, both POSTs 403); bulk happy path (existing + new product in one request, all columns), defaults, `cost × 1.2` rounding, notes rules, stock arithmetic, items' gst vs product gst, name match case-insensitive, never another shop's product, foreign `product_id` ignored, junk `product_id` falls back to name, explicit id beats name, same new name twice → one product, same batch twice → one batch, 13 expiry formats, `free_qty` rules (9 values), unparsable `mrp` / discount / gst silently defaulted, numeric strings, length cuts, supplier handling, explicit date; bulk validation (no items ×6 + broken JSON, cap 200 / 201, bad date → 400 and non-string date → 500, 16 per-item error messages and their order, item numbering); all-or-nothing after a 400 and after a 500; non-string text → 500 ×5, non-string `source` → 500, `free_qty: Infinity` → 500; **no audit row on bulk** (kept 1:1); two-shop isolation end to end. **No mutation check was run on these tests.** Highest risk of a wrong test (written blind): the `raise_server_exceptions=False` tests (`TestClient` pattern copied from 4d, which passed), `test_bulk_infinite_free_qty_is_a_generic_500_1to1` (raw JSON `Infinity` through `content=`), the 200-item cap test (speed), and the two placeholder-batch tests that monkeypatch `app.core.batches._now`.

---

### 5.9 FastAPI product batches (Step 4f) — `backend/app/routers/batches.py`
`GET /api/products/{pid}/batches` — `get_product_batches` is login-only (no permission code), scopes the product and batch queries to the current tenant, and returns 404 `Product not found.` for an unknown or foreign product (`batches.py:get_product_batches`; Flask `billing_app_full/app/client/routes.py:api_get_product_batches`, L1070). By default only batches with `qty_remaining > 0` are returned; `?all=1` includes empty batches. Ordering is expiry ascending with NULL last and no id tie-break (`batches.py:get_product_batches`; Flask L1070-L1087). The `batches` array uses the `_batch` shape (`backend/app/core/batches.py:_batch`; Flask `billing_app_full/app/client/routes.py:_batch`, L167). Tests: `backend/tests/test_client_batches.py` — 5 passed (SQLite): login, tenant scope/404, serializer/date shape, filtering/order, `all=1`, and permission-free read (`test_batches_require_login`, `test_batches_are_tenant_scoped_and_unknown_product_is_404`, `test_batches_default_filters_empty_and_orders_expiry_null_last`, `test_all_one_includes_empty_batches_without_changing_expiry_order`, `test_batch_read_does_not_require_permission`).

### 5.10 FastAPI expiring-stock report (Step 4g) — `backend/app/routers/reports.py`
`GET /api/reports/expiring-stock` — `expiring_stock_report` requires `reports.expiry`; `days` defaults to 90 and clamps to 1..730, while unparsable input returns the generic 500 error (`reports.py:expiring_stock_report`; Flask `billing_app_full/app/client/routes.py:api_expiring_stock_report`, L1092). The tenant-scoped query includes positive-quantity batches with a non-NULL expiry on or before `today + days`, including already expired stock, ordered by expiry. Each row extends `_batch` with product name, days left, rounded `purchase_price * qty_remaining`, and status (`expired` <0, `critical` ≤30, `warning` ≤60, otherwise `notice`); the response includes `days`, `expired_count`, and rounded `total_value` (`reports.py:expiring_stock_report`; Flask L1092-L1135 and `_batch`, L167). Tests: `backend/tests/test_client_expiring_stock.py` — 6 passed (SQLite), covering login, permission, tenant scope, values/status/filtering, day clamps, and invalid days (`test_expiry_report_requires_login`, `test_expiry_report_requires_reports_expiry_permission`, `test_report_filters_stock_and_preserves_status_value_and_shape`, `test_expiry_report_is_tenant_scoped`, `test_days_defaults_and_clamps_to_one_through_730`, `test_invalid_days_returns_flask_generic_500`).

### 5.11 FastAPI purchase returns (Step 4h) — `backend/app/routers/purchase_returns.py`
`GET /api/purchase-returns` — `list_purchase_returns` requires `purchase.view`, scopes rows to the current tenant, orders newest id first, and serializes `_preturn` (`purchase_returns.py:list_purchase_returns` / `_preturn`; Flask `api_get_purchase_returns` / `_preturn`, `billing_app_full/app/client/routes.py` L1140 / L182). `POST /api/purchase-returns` — `add_purchase_return` requires `purchase.return`; checks selected batch, positive quantity and remaining stock, locks tenant-scoped batch/product queries, snapshots return details, decrements batch and product stock, and commits (`purchase_returns.py:add_purchase_return`; Flask `api_add_purchase_return`, L1150-L1197). `PUT /api/purchase-returns/{rid}` — `update_purchase_return` requires `purchase.return`, updates credit-note/status fields on the tenant-scoped return, then commits (`purchase_returns.py:update_purchase_return`; Flask `api_update_purchase_return`, L1204-L1223). **D20 difference:** both audit rows are inserted before commit in the new routes; Flask calls them after commit at L1196 / L1219 (`purchase_returns.py:add_purchase_return` / `update_purchase_return`). Tests: `backend/tests/test_client_purchase_returns.py` — 8 passed (SQLite), including persisted audit rows for both mutation routes (`test_create_updates_stock_and_persists_d20_audit_before_commit`, `test_update_marks_credited_and_persists_d20_audit_before_commit`). PostgreSQL `FOR UPDATE` behavior is **UNVERIFIED**; the tests use SQLite (`purchase_returns.py:add_purchase_return`; `backend/tests/test_client_purchase_returns.py`).

### 5.12 FastAPI billing core + sales read (Steps 4i / 4j) — `backend/app/routers/sales.py`, `core/billing.py`
`GET /api/billing/new-invoice-no` → `{"success":true,"invoice_no":"INV-YYYYMMDD-NNNN"}` (login only; preview, nothing reserved). `POST /api/sales` (`billing.create`; Flask `api_create_sale` L1238): body `items[{product_id,quantity}]`, `discount_value` (fallback `discount`), `discount_type` (`amount` default / `percent`), `gst_percent`, `customer_name`, `customer_phone`, `payment_mode`, `payment_splits[{amount,mode}]`, `is_due`. Errors (JSON `{success:false,error}`): no items 400 `Add at least one product.`; bad discount/GST 400 `Discount and GST must be numbers.`; qty ≤ 0 400 `Quantity must be > 0.`; unknown / foreign product 404 `Product id=<n> not found.`; short stock 400 `Insufficient stock for '<name>'. Available: <n>`; anything else 500 generic. Math: line = round2(selling_price × qty); subtotal; discount (percent or amount, capped at subtotal); taxable = subtotal − discount; GST on taxable; grand = taxable + GST; profit = subtotal − Σ(purchase_price × qty) − discount; `amount_paid` = 0 if due, else Σ splits if any, else grand. Split rows (`SalePayment`, note `Split payment`) only for amount > 0 and not for due bills. FEFO draw-down per line (`consume_batches_fefo`): expiry ascending, NULL last, id tie-break, remainder with no batch is fine; `SaleItem.batch_no` / `expiry_date` = first tracked batch touched. Returns `{success, sale_id, invoice_no}`. **D25 / K4:** shop `clients` row locked first (lock order clients → products → batches). `GET /api/sales?q=` newest first, `ilike` on invoice / name / phone (login only); `GET /api/sales/{sid:int}` → `{sale, items, shop, payments, total_paid, balance}` or 404 `Invoice not found.`. Tests: `tests/test_client_sales.py` — **not run**.

### 5.13 FastAPI refunds, due payments, customers, drafts, dashboard, reports, export / backup (Steps 4k–4q) — **code only, tests NOT run**

| Step | Route | Permission | Notes (Flask source line numbers = `billing_app_full/app/client/routes.py`) |
|---|---|---|---|
| 4k | `POST /api/sales/{sid}/refund` (L1750) | `billing.delete` | New negative `REF-<date>-<n>` sale; pro-rated discount / GST; `quantity` capped at the original line; **D13:** refunded qty also added to `product_batches.qty_remaining` of the batch named on the sale line (`sale_items.batch_no` = *first* batch FEFO drew from); no batch_no / batch gone → `stock_qty` only (Flask behaviour). **D20** audit before commit. Lock order clients → products (ascending id) → batches. Unknown / foreign sale → 404 `Sale not found.`; nothing valid → 400 `No valid items to refund.`. Not guarded against refunding twice (Flask 1:1). **K29**. |
| 4l | `GET` / `POST /api/sales/{sid}/payments` (L1834, 1853) | login / `billing.edit` | POST: amount parsed before the sale lookup; status `paid` if total ≥ grand else `partial`; over-payment accepted. D20 audit before commit; the sale row is `FOR UPDATE`-locked (Flask: no lock). |
| 4m | `GET /api/customers`, `GET /api/customers/{phone:path}/ledger` (L1891, 1919) | login | Distinct (phone, name) with non-empty name; `total_due` ignores refunds; ledger by exact phone. |
| 4n | `GET` / `POST /api/drafts`, `DELETE /api/drafts/{did}` (L1693–1723) | login / `billing.create` / `billing.delete` | `items` stored unvalidated; DELETE of a missing id = silent 200; D20 audit before commit. |
| 4o | `GET /api/dashboard` (L391) | login | Same 13 keys as Flask; low-stock `prod_dict` has no barcode (Flask same). `date.today()` vs `date(sale_date)` near midnight UNVERIFIED on Postgres. |
| 4p | `GET /api/reports/{daily-sales,monthly-sales,profit,low-stock,stock-valuation}` (L1451–1551) | `reports.daily` / `.monthly` / `.profit` / login / login | Monthly uses `to_char` on Postgres (as Flask) and `strftime` on SQLite (tests only). |
| 4q | `GET /api/export/sales-csv`, `GET /api/backup/export`, `POST /api/backup/import` (L1579, 1605, 1636) | `export.use` / `backup.export` / `backup.import` | Import **wipes** this shop's sale items / payments / sales / purchases / drafts / products / suppliers / settings, restores only settings + suppliers + products (**K30**). D20 audit before commit. `_sup`, `_prod`, `_purch`, `_draft` reused from their routers. |

### 5.14 FastAPI audit logs, employees, roles (Steps 4r / 5a / 5b) — `routers/audit_logs.py`, `routers/employees.py`, `routers/roles.py` — **D26 (new JSON contract; Flask had HTML forms + flash + redirect)**

Flask source: `client/routes.py:audit_logs` (L332-L344), `client/employees.py` sec 6 (L47-L170), sec 7 (L173-L253), sec 8 (L256-L295). Rules, order of checks and message texts are Flask's; shapes / status codes are new. Success = `{"success": true, ...}`; errors = `{"success": false, "error": "<message>"}`.

| Step | Route | Permission | Notes |
|---|---|---|---|
| 4r | `GET /api/audit-logs` | owner only (`is_owner`, not a permission code) | `{logs:[{id, created_at, user_label, action, details, ip_address}]}` newest id first, **last 200**. Non-owner → 403 `Only the shop owner can view audit logs.` Works for an expired shop (GET). |
| 5a | `GET /api/employees` | `user_management.view` | `{employees:[…], limit:{used,max}}`; owner first, then name; `used` = all users incl. owner + inactive. Employee = `{id,name,username,mobile,role_id,role_name,is_owner,status,notes,created_at,last_login_at}` (never the hash). |
| 5a | `GET /api/employees/{id}` | `user_management.view` | the edit form's GET; unknown / other shop's id → 404 `Employee not found.` |
| 5a | `POST /api/employees` | `user_management.create` | body `{name,username,password,role_id,mobile?,notes?}` → `{id,message}`. Order: plan limit (403 `Your '<plan>' plan allows up to <max> users. Upgrade your plan to add more.`) → blank name / username / password (400) → username taken (409 `That username is already taken in your shop.`) → role (400 `Select a valid role.`). Audit `employee.create`. |
| 5a | `PUT /api/employees/{id}` | `user_management.edit` | Owner row → 403 `The Owner account cannot be edited here.` (before anything else); body `{name,role_id,mobile?,notes?,status?,password?}`; blank / missing password keeps the old one; username never changes; `status` omitted = unchanged (D26), else active / inactive. Audit `employee.edit`. |
| 5a | `POST /api/employees/{id}/toggle-status` | `user_management.edit` | → `{status,message:"<name> is now <status>."}`; Owner → 403. Audit `employee.status_change`. |
| 5a | `DELETE /api/employees/{id}` | `user_management.delete` | Owner → 403; **K32** detaches the user's audit rows + deletes their support-handoff tokens first. Audit `employee.delete`. |
| 5b | `GET /api/roles` | `user_management.view` | `{roles:[{id,name,is_system,user_count,created_at}]}`; system first, then name. |
| 5b | `POST /api/roles` | `user_management.create` | `{name}` → `{id,message}`; new role has **no** permissions; 409 `A role named '<n>' already exists.` (case-sensitive); name ≤ 80. Audit `role.create`. |
| 5b | `PUT /api/roles/{id}` | `user_management.edit` | rename; system role → 403 `The Owner role cannot be renamed.`; renaming to its own name is fine. Audit `role.rename`. |
| 5b | `DELETE /api/roles/{id}` | `user_management.delete` | system → 403; employees still hold it → 409 `Cannot delete '<n>' — <k> employee(s) still hold it. Reassign them to another role first.`; cascades `role_permissions`. Audit `role.delete`. |
| 5b | `GET /api/roles/{id}/permissions` | `user_management.edit` | `{role:{id,name}, modules:[{module, permissions:[{code,label,checked}]}]}` ordered by (module, label); system role → 403 `The Owner role always has every permission and cannot be edited.` |
| 5b | `PUT /api/roles/{id}/permissions` | `user_management.edit` | `{permission_codes:[…]}` = true replace; key missing / not a list of strings → 400 (so `{}` cannot wipe a role); unknown codes ignored. Audit `role.permissions_updated`. |

Differences from Flask (all decided as defaults in D26, tracker §2): HTML `required` / `<select>` no longer guard input, so blank / over-long (name 120, mobile 20, username 80, role name 80) / non-string text and bad `status` are 400; username / role-name races = 409; `status` omitted on PUT keeps the current value (Flask's `form.get("status","active")` re-activated silently); employee delete detaches audit rows (K32). **Audit rows were already written before the commit in `employees.py`** (D20 needed no change here). **Kept 1:1 (K31):** any role of the shop, the Owner role included, can be assigned; an employee with `user_management.edit` / `.delete` can edit / delete their own account; create does not strip the password while edit does; plan-limit count is not locked. Frontend: `pages/EmployeesPage.tsx` (+ `RolesPane.tsx`), `pages/AuditLogsPage.tsx` (§7.2).

### 5.15 FastAPI Sales Executive portal (Step 6a) — `backend/app/routers/sales_exec.py` — **D27 (new JSON contract; Flask had HTML forms + flash + redirect)**

Flask source: `app/sales/routes.py` (284 lines) + `templates/sales/*` (7) + `core/decorators.py:sales_required` + `core/auth.py` + `core/provisioning.py`. Prefix `/api/sales-exec` (D10) → cookie `sales_session` (D1). Rules, order of checks, audit rows and message texts are Flask's; shapes / status codes are new. Success = `{"success": true, ...}`; errors = `{"success": false, "error": "<message>"}`.

| Route | Flask source | Notes |
|---|---|---|
| `POST /login` | `login` (L24) | `{username,password}` → `{success:true}`; wrong / unknown / inactive / blank = 403 `Access Denied`; 10/min/IP; no audit row, no `last_login_at` (as Flask) |
| `GET /logout` | `logout` (L42) | GET kept (D18); not logged in = 403 |
| `GET /me` | — (new) | `{user:{id,name,username,commission_percent}}` for the SPA header / guard |
| `GET /dashboard` | `dashboard` (L79) | `{commission_percent, commission_total, clients:[{id,client_code,shop_name,plan_id,plan_name,status,is_trial,subscription_expiry,days_until_expiry,is_expired}]}`; own clients only, by id; total = Σ every Payment of own clients × pct / 100, rounded once |
| `GET /clients/new` | `new_client` GET (L92) | `{plans:[…]}` active plans (the form's `<select>`) |
| `POST /clients` | `new_client` POST | → `{id, client_code, message:"Client '<n>' created. Code: <c>"}`; shared `create_client_with_owner` (4 roles, all permissions, Owner user, `client.create` audit); `sales_executive_id` / `created_by_*` never from the body |
| `GET /clients/{id}` | `client_detail` (L125) | `{client:{…+owner_name,mobile,email,address,gst_number,created_at}, payments:[newest first], commission_earned}` |
| `PUT /clients/{id}` | `edit_client` (L138) | contact fields only (never plan / status / expiry / assignment); audit `client.edit`; full replace (omitted optional = `""` / NULL) |
| `POST /clients/{id}/assign-trial` | `assign_trial` (L166) | `{days?}` (default 14) → plan `Trial` (exact name), `is_trial`, expiry = today + days, `status="active"`; no Payment; audit `client.assign_trial`; no Trial plan = 409 |
| `POST /clients/{id}/send-credentials` | `send_credentials` (L193) | no SMS provider: returns `{credential_message, whatsapp_url, client, owner}`; login URL = this host + `/login` (SPA, D10); 404 `No owner account found for this client.`; audit `client.send_credentials` |
| `POST /clients/{id}/renew` | `renew_subscription` (L228) | `{days?}` (default 30, ≤ 0 = 400) → expiry = max(expiry, today) + days; `expired` → `active`; one `Payment` (`plan.price_monthly`, `paid`, `recorded_by_type=sales_executive`); audit `client.renew` |
| `GET /commission` | `commission_detail` (L270) | `{commission_percent, total, rows:[{payment_id,payment_date,client_id,shop_name,plan_name,amount,earned}]}`; per-row `round(amount × pct/100, 2)`, total = round(Σ rounded), rows date-desc (stable) |

**IDOR guard (kept exactly):** every client-id route calls `_get_own_client_or_403` first — unknown id 404 `Client not found.`; exists but `sales_executive_id != me` (another executive's **or unassigned**) 403 `Access Denied`; nothing is read from the body or written before that. `/clients/abc` = plain 404. Tested on all 5 client-id routes × (other executive, unassigned, unknown, non-numeric), with row snapshot + no Payment + no audit row afterwards; also reassignment mid-session. Differences from Flask and the 1:1 quirks: see tracker D27 (list = module docstring). Open items: K33, A53–A60.

### 5.16 FastAPI Super Admin portal, part 1 (Step 6b-1) — `backend/app/routers/superadmin.py` — **D28 (new JSON contract; Flask had HTML forms + flash + redirect)** — tests written, **NOT run**

Flask source: `app/superadmin/routes.py` L55-L360 (14 route rows) + `templates/superadmin/*` + `core/decorators.py:superadmin_required` + `core/provisioning.py`. Prefix `/api/superadmin` (D10) → cookie `sa_session` (D1). Rules, order of checks, audit rows and message texts are Flask's; shapes / status codes are new. Success = `{"success": true, ...}`; errors = `{"success": false, "error": ...}` (D5); Flask `flash()` text = `message`. **Not in 6b-1:** sales-exec CRUD, `login_as_client` + return token (D18), force-logout, broadcasts, audit-log page (Flask L361+, 6b-2).

| Route | Flask source | Notes |
|---|---|---|
| `POST /login` | `login` (L55) | `{username,password}` → `{success:true}`; wrong / unknown / inactive / blank = 403 `Access Denied`; 10/min/IP; no audit row, no `last_login_at` (as Flask); clears any stale session first |
| `GET /logout` | `logout` | GET kept; not logged in = 403 |
| `GET /me` | — (new) | `{user:{id,username,email}}` |
| `GET /dashboard` | `dashboard` | `{stats:{total_clients, active_clients, suspended_clients, trial_clients, expired_clients (subscription_expiry < today, not status), total_users, total_products, total_bills, today_sales, monthly_revenue}}`; cross-tenant on purpose; money rounded to 2 decimals |
| `GET /clients?q=` | `client_list` | `{q, clients:[{id,client_code,shop_name,owner_name,mobile,plan_id,plan_name,status,is_trial,subscription_expiry,days_until_expiry,is_expired}]}`; `q` (stripped) = case-insensitive substring of shop / owner / mobile / code (`%` / `_` are wildcards, A61); `created_at DESC, id DESC` |
| `GET /clients/new` | `new_client` GET | `{plans[] (active), sales_executives[] (active, by name: id,name,username)}` |
| `POST /clients` | `new_client` POST | required: shop_name, owner_name, mobile, plan_id, subscription_expiry (YYYY-MM-DD), username, password; optional: email, address, gst_number, is_trial, sales_executive_id → `{id, client_code, message, client}`; shared `create_client_with_owner` (4 roles, all permissions, Owner user, `client.create` audit); unknown sales executive = 400 |
| `GET /clients/{id}` | `client_detail` | `{client:{…+email,address,gst_number,sales_executive_id,sales_executive_name,created_by_type,created_at}, payments:[newest first, with recorded_by_*], plans:[active]}` |
| `PUT /clients/{id}` | `edit_client` | shop_name / owner_name / mobile required; email / address / gst optional; **full replace**; audit `client.edit`; never touches plan / status / expiry / executive |
| `POST /clients/{id}/reset-password` | `reset_client_password` | `{new_password}` (stripped, ≥ 4) → owner (`is_owner`) only; 404 `No owner account found for this client.`; audit `client.reset_password` (password never logged) |
| `POST /clients/{id}/change-plan` | `change_client_plan` | `{plan_id}` → any existing plan; no Payment; audit `client.change_plan` (`shop: A -> B`) |
| `POST /clients/{id}/extend-subscription` | `extend_subscription` | `{days}` (≤ 0 / unreadable = 400) → expiry = max(expiry, today) + days; `expired` → `active` only; one `Payment` (`plan.price_monthly`, `paid`, `recorded_by_type=super_admin`); audit `client.extend_subscription` |
| `POST /clients/{id}/convert-trial` | `convert_trial_to_paid` | not trial = 400; `{plan_id, days?}` (default 30) → `is_trial=False`, plan, expiry = max(expiry, today) + days, `status=active`; one `Payment`; audit `client.convert_trial` |
| `POST /clients/{id}/delete` | `delete_client` | `db.delete(client)` as Flask; `IntegrityError` → 409; audit `client.delete` (**K34**) |
| `POST /clients/{id}/suspend` · `/activate` | `suspend_client` · `activate_client` | status only; audit `client.suspend` / `client.activate`; idempotent; activate ignores expiry (A67) |

Order of checks: auth (403) → client id (404) → body validation (400) → business rule (400 / 404). `/clients/abc` = plain 404. **Kept 1:1 on purpose (A61–A68, your call):** see tracker D28. **K34:** see §10.1.

### 5.17 FastAPI Super Admin portal, part 2 (Step 6b-2) — `backend/app/routers/superadmin.py` (bottom half) — **D29 (new JSON contract; Flask had HTML forms + flash + redirect)** — tests written, **NOT run**

Flask source: `app/superadmin/routes.py` L361-L589 (10 route rows) + `templates/superadmin/{sales_executives,new_sales_exec,edit_sales_exec,broadcasts,audit_logs,client_detail}.html` + `models/platform.py` (`SalesExecutive`, `SupportHandoff`, `ReturnHandoff`, `Broadcast`). Same prefix / cookie as 6b-1. Auth (403) always before id (404) and body.

| Route | Flask source | Notes |
|---|---|---|
| `GET /sales-executives?q=` | `sales_exec_list` | `{q, executives:[{id,name,username,email,mobile,commission_percent,is_active,created_at,last_login_at}]}`; `q` = name / username ilike (`%` wildcard); `created_at DESC, id DESC`; never the hash |
| `POST /sales-executives` | `new_sales_exec` | name, username, password required; email / mobile optional (blank → NULL); commission = `float(x or 0)` (unreadable → 0; NaN / inf → 400); duplicate username 409 (also on the unique-index race); audit `sales_exec.create` (before commit) |
| `GET` · `PUT /sales-executives/{id}` | `edit_sales_exec` | GET = the edit form's data; PUT: name required, email / mobile / commission **full replace** (omitted → NULL / NULL / 0), unreadable commission = unchanged, password stripped and only set when non-blank, username + `is_active` never change; audit `sales_exec.edit` |
| `POST /sales-executives/{id}/deactivate` · `/activate` | `deactivate_sales_exec` · `activate_sales_exec` | `is_active` only; idempotent; audit `sales_exec.deactivate` / `.activate` (`Deactivated 'u'` / `Reactivated 'u'`); a live sales session dies on its next request (`require_sales_exec` re-checks) |
| `POST /clients/{id}/login-as` | `login_as_client` | first `is_owner` user (404 `No owner account found for this client.`); `SupportHandoff` row; audit `client.login_as`; → `{token, url:"/api/auth/support-handoff/<token>", expires_in:60, owner}`; the SPA navigates the browser to `url` |
| `GET /support-return/{token}` | `consume_return_token` | **not behind auth**; `ReturnHandoff` unknown / used / > 60 s / admin missing or inactive = 403 `This session link is invalid or has expired. Please log in again.`; else `used_at` set, `sa_session` started, **302 → `/superadmin/dashboard`**; no audit row (as Flask) |
| `POST /clients/{id}/force-logout` | `force_logout_client_users` | `Client.force_logout_after = now (UTC)`; `require_client` rejects sessions with older `login_at`; audit `client.force_logout`; → `{message, force_logout_after, client}` |
| `GET` · `POST /broadcasts` | `broadcasts` | GET `{broadcasts (50, newest first), clients (id, shop_name, client_code, by shop name)}`; POST title + message required, audience in all / trial / active / specific (default all), `specific` needs an existing client id, other audiences ignore `target_client_id`; audit `broadcast.create`; **stored only — nothing reads it (K35)** |
| `GET /logs?page=` | `audit_logs` | 50 per page, `created_at DESC, id DESC`; `{logs:[{id,created_at,actor_type,actor_id,actor_label,action,target_client_id,details,ip_address}], page, per_page, total, has_next, has_prev}`; page < 1 → 1; unreadable = 400; > 10**9 = empty page |

Return trip (D18 + D29): client-portal `GET /api/auth/logout` in support mode returns `return_token` → the SPA navigates the browser to `/api/superadmin/support-return/{return_token}`. **Kept 1:1 / open (K35, A70–A77):** see tracker D29.

### 5.7b Config B3 — products API additions (`backend/app/routers/products.py`)
- `POST` / `PUT /api/products` also accept `pack_size` (40), `mfg_code` (40), `hsn_code` (20): applied **only when the key is in the body** (blank / null clears), cut to the column length like `purchases/bulk`; kept out of `_validate_product`, so the Inventory page's PUT (which never sends them) still leaves them alone and POST without them stores NULL (existing tests `…leaves_medical_fields_alone_1to1`, create-without-medical-fields). `mfg_code` is stored as typed (stripped), not upper-cased.
- Medicine name unique per shop (trimmed, case-insensitive): `POST` → 400 `Medicine already exists.`; `PUT` checks only when the name changes (ignoring case), so a row that is already an old duplicate (dev data: client 1, `test`, ids 2 + 3) can still be edited. API-level only — no DB constraint; `purchases/bulk` untouched (matches by name, first hit).
- `POST /api/products/import-codes` (perm `inventory.add`): distinct non-blank `mfg_code` of this shop's `products` + `purchases` → `manufacturers` rows (code UPPER, name = code); existing codes skipped → `{success, created, skipped, codes}`. Rows made this way leave contact / mobile / address / GST / notes NULL (the manufacturers POST stores `""` — A115).
- **Verification:** on the user's machine after Phase 1, `pytest tests/test_models.py tests/test_migrations.py tests/test_client_products.py -q` passed (counts not given — the old product behaviour incl. the Inventory PUT is therefore confirmed), and in the browser (`0baeb7b`) the Config page's "Existing codes import karo" button worked (what it created was not recorded). **Tests for the new parts** (`tests/test_client_products_config.py`, Phase 3) are written but **NOT run**.

### 5.18 FastAPI client manufacturers (Config B2) — `backend/app/routers/manufacturers.py`
New feature, no Flask original (pattern = §5.6 suppliers). `GET /api/manufacturers?q=` (any logged-in user; ordered by code; `{success, manufacturers[]}`), `GET /{id}`, `POST` (`inventory.add`), `PUT /{id}` (`inventory.edit`), `DELETE /{id}` (`inventory.delete`). `code` + `name` required; code stored UPPER and unique per shop → 400 `Manufacturer code already exists.`; too-long values → 400 (never a DB error); unknown / other shop's id → 404 `Manufacturer not found.` (also on delete, D14 style). Code edit allowed and does **not** rewrite `mfg_code` on old bills / products. Audit rows `manufacturer.edit` / `manufacturer.delete` before the single commit (D20 pattern); create writes none. Decision D31. **Verification:** the table + migration `0003` were checked on the user's machine (`upgrade_0003.ps1`, `alembic current` / `check`, `test_models.py`, `test_migrations.py` — all ok, counts not given). The router itself: `tests/test_client_manufacturers.py` (Phase 3, 58 functions) is written but **NOT run**, and the browser Manufacturers add / edit / delete was not reported — so the router behaviour stays **UNVERIFIED** until the first pytest run. Backup / restore does not include manufacturers (A104, decided: default) — pinned by two tests.

## 6. Business rules (exact, from Flask code)

**6.1 Invoice numbering** — `generate_invoice_no` (L191): prefix `INV-<today YYYYMMDD>-`; find the newest sale of **this tenant** whose `invoice_no LIKE prefix%` (ordered by `Sale.id desc`), `seq = last 4-digit suffix + 1`, else `1`; format `{prefix}{seq:04d}`. Resets daily, per tenant. **No lock** — two simultaneous bills can compute the same number; DB `UNIQUE(client_id, invoice_no)` is the only backstop (UNVERIFIED under load). Refund invoice = `"REF-" + generate_invoice_no().replace("INV-","")` (reuses the next INV sequence number).

**6.2 FEFO batch draw-down** — `consume_batches_fefo` (L133): batches of the product with `qty_remaining > 0`, ordered **expiry ascending, NULL expiry last, then id**, `FOR UPDATE`. Take `min(qty_remaining, still_needed)` from each until satisfied. If batch stock runs short (legacy stock without batches) the remainder is returned with batch `None` and billing **still succeeds**. Expired batches are **not skipped**. `products.stock_qty` is decremented separately by the full line quantity (`api_create_sale`).
**Batch creation** — `get_or_create_batch` (L88): key = (product, batch_no) per tenant; empty batch_no → placeholder `NB-<product_id>-<YYYYMMDD of today>`; always adds `qty` to `qty_received` and `qty_remaining` (L128-L129). On a top-up of an existing batch: expiry is filled only if the batch has none; `mrp` and `gst_percent` are overwritten whenever they are **not None** (so `gst_percent = 0` overwrites); `purchase_price`, `hsn_code`, `supplier_id` only when **truthy** (L113-L126). A new batch uses `purchase_price or 0`, `gst_percent or 0`, `received_date or date.today()`. Setting the product's `latest_batch_no` / `latest_expiry_date` is **not** done here but by the two purchase handlers (A29). Port: `backend/app/core/batches.py:get_or_create_batch`.

**6.3 Discount / GST / profit** — `api_create_sale`:
```
line_total  = round2(selling_price × qty)                 (price from DB)
subtotal    = round2(Σ line_total)
discount    = percent: round2(min(subtotal × value / 100, subtotal))
              amount : round2(min(value, subtotal))
taxable     = round2(max(subtotal − discount, 0))
gst_amount  = round2(taxable × gst_percent / 100)         (ONE sale-level gst_percent from the request)
grand_total = round2(taxable + gst_amount)
profit      = round2(subtotal − Σ(purchase_price × qty) − discount)    (GST excluded)
amount_paid = 0 if is_due; else Σ split amounts if splits given; else grand_total
```
`round2(n) = round(float(n or 0), 2)` (L59). `sale_items.item_gst_percent` is stored per line but **not used** in the math.

**6.4 Refund** — `api_refund_sale`: per requested line `qty = min(requested, original line qty)`; `refund_subtotal = Σ round2(unit_price × qty)`; `ratio = refund_subtotal / original subtotal (or 1)`; `refund_discount = round2(original discount × ratio)`; `taxable = refund_subtotal − refund_discount`; `gst = round2(taxable × original gst_percent / 100)`; `grand = taxable + gst`; `profit = refund_subtotal − Σ(purchase_price × qty) − refund_discount`. Creates a **new** sale with all money fields negated; original sale untouched except `notes`. Restocks `products.stock_qty` only.

**6.5 Due payments** — sale starts `due` (amount_paid 0, no payment rows). Each payment: INSERT `sale_payments`; `total_paid = SUM(payment.amount)`; `sales.amount_paid = total_paid`; `status = "paid"` if `total_paid >= grand_total` else `"partial"` (`api_add_sale_payment`). Balance (GET) = `grand_total − Σ payments`.

**6.6 Purchase return** — see §5.1: reduces batch and product stock, status `pending` → `credited` via PUT.

**6.7 Expiry alerts** — report status by days left: `<0` expired, `≤30` critical, `≤60` warning, else notice (`api_expiring_stock_report`). Dashboard shows `expiring_soon_batch_count` (`api_dashboard` L425-462) and low stock = `stock_qty < coalesce(low_stock_threshold, LOW_STOCK_THRESHOLD)` (L416). `Config.EXPIRY_NOTIFY_DAYS = (7,3,0)` (`config.py` L66) is **not referenced** in `app/` — subscription expiry notification is not implemented there (UNVERIFIED outside `app/`).

**6.8 Subscription expiry & plans** — `Client.is_expired = today > subscription_expiry`; `status` values used: `active`, `suspended` (`"expired"` is checked in `sales/routes.py:renew_subscription` L245 and `superadmin/routes.py:extend_subscription` L265 but never assigned anywhere in `app/`). Extension: `superadmin/routes.py:extend_subscription` (L245; L259 `expiry = base + days`); `superadmin/routes.py:convert_trial_to_paid` (L287; L305 `max(expiry, today) + days`). `sales/routes.py:renew_subscription` (L228): details not re-documented here (UNVERIFIED).

**6.9 Expired / suspended tenant = read-only** — on every POST/PUT/DELETE/PATCH in the client portal: if `client.is_expired or client.status == "suspended"` → 403 `Subscription expired or account suspended. Read-only mode.`; reads still work. Live check (no caching). Flask: `_require_client_login` (L297); FastAPI: `core/deps.py:require_client` (tests `test_expired_tenant_is_read_only`, `test_suspended_tenant_is_read_only`).

**6.10 Support mode** — Super Admin "Login as Client" (`superadmin/routes.py` ~L461-491) creates a `SupportHandoff(token=secrets.token_urlsafe(32))`; the browser is redirected to `/support-handoff/<token>`; token is **single-use and valid 60 s** (`SupportHandoff.is_expired`). The client session then carries `support_mode`, `acting_super_admin_id/username`; every `log_tenant_action` is labelled `"<user> (via Support Mode — Super Admin '<name>')"` (`core/audit.py`; test `test_support_mode_actions_are_labelled_with_the_real_super_admin`). Returning: client `logout` creates a `ReturnHandoff`; `GET /support-return/<token>` (`superadmin/routes.py:consume_return_token` ~L494) is single-use, 60 s, and starts the Super Admin session again. Support-mode details beyond this: UNVERIFIED (not run).

**6.11 Force logout** — `superadmin/routes.py:force_logout_client_users` (~L531) sets `clients.force_logout_after = now`; the guard rejects any client session whose `login_at < force_logout_after` and wipes it (Flask `_require_client_login`; FastAPI `require_client`, test `test_force_logout_kills_older_sessions`).

**6.12 Provisioning** — §5.3. **Product barcode** — `generate_barcode` = `"BC" + 10 random digits` (uniqueness not checked in that helper).

---

## 7. Frontend

### 7.1 Legacy client SPA — `app/templates/client/index.html` (3,325 lines, vanilla JS + Bootstrap/Tesseract from CDN)
- Login page: `app/templates/client/login.html` (form POST `/login`, server-rendered).
- All calls go through the `api()` helper (`index.html` ~L846-870) which adds the CSRF header and JSON handling. Other templates: `client/audit_logs.html`, 11 Super Admin templates, 7 Sales templates (server-rendered, not mapped here).
- Capabilities present in the page (grep): Tesseract OCR, browser speech recognition (voice billing) — **UNVERIFIED** at runtime.

**API calls by JS function** (heuristic: nearest preceding named function; line numbers are exact; method inferred from nearby `method:`):

| JS function (nearest preceding) | method | API path | line |
|---|---|---|---|
| `(top level)` | GET | `/api/export/sales-csv` | L341 |
| `(top level)` | GET | `/api/backup/export` | L770 |
| `loadDashboard` | GET | `/api/dashboard` | L879 |
| `loadProducts` | GET | `/api/products` | L931 |
| `loadProducts` | GET | `/api/suppliers` | L942 |
| `loadProducts` | GET | `/api/products/generate-barcode` | L986 |
| `populateSupplierDropdown` | GET | `/api/suppliers` | L991 |
| `openEditProduct` | GET | `/api/products/{id}` | L1001 |
| `openEditProduct` | PUT | `/api/products/{id}` | L1038 |
| `openEditProduct` | POST | `/api/products` | L1039 |
| `confirmDelete` | DELETE | `/api/products/{id}` | L1054 |
| `confirmDelete` | DELETE | `/api/suppliers/{id}` | L1055 |
| `initBilling` | GET | `/api/products` | L1062 |
| `initBilling` | GET | `/api/billing/new-invoice-no` | L1063 |
| `setupAutocomplete` | GET | `/api/products/barcode/${encodeURIComponent` | L1130 |
| `handleVoiceCommand` | GET | `/api/products` | L1285 |
| `updateSplitRemaining` | POST | `/api/sales` | L1492 |
| `resetBill` | POST | `/api/drafts` | L1525 |
| `refreshDraftBadge` | GET | `/api/drafts` | L1541 |
| `openDraftsModal` | GET | `/api/drafts` | L1552 |
| `loadDraft` | GET | `/api/drafts` | L1574 |
| `loadDraft` | GET | `/api/products` | L1577 |
| `loadDraft` | DELETE | `/api/drafts/{id}` | L1587 |
| `deleteDraft` | DELETE | `/api/drafts/{id}` | L1596 |
| `repeatBill` | GET | `/api/sales/{id}` | L1617 |
| `repeatBill` | GET | `/api/products` | L1618 |
| `viewInvoice` | GET | `/api/sales/{id}` | L1638 |
| `viewInvoice` | POST | `/api/sales/{id}/refund` | L1716 |
| `loadSales` | GET | `/api/sales` | L1727 |
| `openAddPayment` | POST | `/api/sales/{id}/payments` | L1775 |
| `loadCustomers` | GET | `/api/customers` | L1790 |
| `openLedger` | GET | `/api/customers/${encodeURIComponent` | L1820 |
| `loadSuppliers` | GET | `/api/suppliers` | L1843 |
| `openEditSupplier` | GET | `/api/suppliers/{id}` | L1871 |
| `openEditSupplier` | PUT | `/api/suppliers/{id}` | L1891 |
| `openEditSupplier` | POST | `/api/suppliers` | L1892 |
| `loadPurchases` | GET | `/api/products` | L1902 |
| `loadPurchases` | GET | `/api/suppliers` | L1903 |
| `loadPurchases` | GET | `/api/purchases` | L1908 |
| `loadPurchases` | POST | `/api/purchases` | L1928 |
| `ocrResetModal` | GET | `/api/products` | L1971 |
| `ocrResetModal` | GET | `/api/suppliers` | L1972 |
| `ocrUpdateSummary` | POST | `/api/purchases/bulk` | L3106 |
| `loadDailyReport` | GET | `/api/reports/daily-sales` | L3137 |
| `loadMonthlyReport` | GET | `/api/reports/monthly-sales` | L3149 |
| `loadProfitReport` | GET | `/api/reports/profit` | L3164 |
| `loadLowStockReport` | GET | `/api/reports/low-stock` | L3179 |
| `loadValuationReport` | GET | `/api/reports/stock-valuation` | L3195 |
| `loadExpiryReport` | GET | `/api/reports/expiring-stock` | L3214 |
| `loadPurchaseReturns` | GET | `/api/purchase-returns` | L3235 |
| `openReturnModal` | POST | `/api/purchase-returns` | L3265 |
| *anonymous click handler of the settings button* (heuristic name was `openReturnModal`) | GET | `/api/settings` | L3281 |
| *`DOMContentLoaded` init handler* (row was missing) | GET | `/api/settings` | L3315 |
| *anonymous click handler of `btnSaveSettings`* (heuristic name was `openReturnModal`) | POST | `/api/settings` | L3291 |
| `openReturnModal` | POST | `/api/backup/import` | L3305 |

Observations: `GET /api/products/<id>/batches`, `PUT /api/purchase-returns/<id>` and `GET /api/sales/<id>/payments` are **not called** by this page (batches/payments data comes from other responses or the endpoints are unused) — decide in Step 8 whether to keep them.

### 7.2 New React app — `frontend/` (Steps 7a + 7b / 7c / 8b–8m + **9a Super Admin portal + 9b Sales portal (assistant sandbox 2026-10-15: real `typecheck` + `build` OK, Playwright vs SQLite OK; user machine NOT run)**; **8m (Employees / Roles / Audit Logs): typecheck + build + a Playwright run against a real backend + PostgreSQL 16 OK in the assistant's sandbox 2026-10-14**; older text: typecheck + build **OK in the assistant's sandbox** 2026-10-11; **browser run NOT done**; user's machine: no result reported)
| File | What it does |
|---|---|
| `frontend/src/lib/api.ts` | fetch wrapper: `credentials: "include"`, `{success, error}` contract; mutating calls send `X-CSRF-Token` copied from the `csrf_token` cookie (`core/csrf.py`: double-submit). New: `ensureCsrfCookie()` does one `GET /healthz` first when the cookie is missing (the backend sets it on every response) |
| `frontend/src/auth/AuthContext.tsx` | `AuthProvider` / `useAuth()`: loads `GET /api/auth/me` once (403 = anonymous, other errors = `error` with retry); `can(code)` (owner `"*"` wildcard, legacy `index.html` L800), `canAny(codes)` (legacy `data-perm` "any of", empty = always); `login()` = `POST /api/auth/login` then `/me`; `logout()` = `GET /api/auth/logout` (D18) and, since 9a, resolves to the support-mode `return_token` (null otherwise); drops cached non-auth queries on login / logout |
| `frontend/src/auth/guards.tsx` | `RequireAuth` (→ `/login` with `from`), `GuestOnly` (authenticated → back to `from` or `/`), `RequirePerm` (UX only; server enforces). **Client portal only**; the Super Admin guard is `superadmin/SuperAdminApp.tsx:RequireSuperAdmin` (9a); the Sales guard is `sales/SalesApp.tsx:RequireSales` (9b) |
| `frontend/src/layout/AppLayout.tsx`, `lib/nav.ts` | legacy navbar (shop name from `GET /api/settings`, "name · role", Employees & Roles / Audit Logs / Settings / Logout) + 8 tabs (Dashboard, Inventory, Billing, Sales, Ledger, Suppliers, Purchases, Reports) with the legacy `data-perm` rules; footer bar. Tab routes: `/`, `/inventory`, `/billing`, **`/sales-history`** (not `/sales`: that prefix is the Sales Executive portal, tracker D10), `/ledger`, `/suppliers`, `/purchases`, `/reports`; plus `/employees`, `/audit-logs`. **Settings is no longer a route (8c):** the navbar Settings button opens `SettingsModal` (legacy: modal) |
| `frontend/src/pages/LoginPage.tsx` | port of `templates/client/login.html` (same card / title / labels / red alert); JSON login (D16) |
| `frontend/src/layout/SettingsModal.tsx` (8c) | legacy Shop Settings modal: Shop Name / Address / Phone, Close + Save (`settings.edit`), Export / Import Backup (disabled until Step 4q); see the Changelog row for the exact behaviour |
| `frontend/src/pages/SuppliersPage.tsx` (8d) | legacy Suppliers tab: search (280 ms debounce), count label, table, Add / Edit / Delete modals, permission-gated buttons (`supplier.create` / `.edit` / `.delete`); uses `GET`/`POST`/`PUT`/`DELETE /api/suppliers[/{id}]` (§5.6). Query keys `["suppliers","list",q]` (invalidate `["suppliers"]` after a change) |
| `frontend/src/pages/ProductsPage.tsx` (8e) | legacy Inventory tab + product modal; `GET`/`POST`/`PUT`/`DELETE /api/products[/{id}]`, `GET /api/products/generate-barcode` (§5.7). Query key `["products","list",q]` |
| `frontend/src/pages/PurchasesPage.tsx` (8f) | legacy Purchases tab (manual form + history); `GET`/`POST /api/purchases` (§5.8); OCR button disabled |
| `frontend/src/pages/ReportsPage.tsx` (8g) | legacy Reports tab: pills (legacy perms), **Expiry** pane + Supplier Returns + Return modal (`GET /api/reports/expiring-stock`, `GET`/`POST /api/purchase-returns`, §5.10 / §5.11); other report panes = stand-ins (Step 4p) |
| `frontend/src/ui/ConfirmDeleteModal.tsx`, `ui/Field.tsx`, `lib/hooks.ts` | shared building blocks: delete-confirm modal (name, busy, onConfirm, onClose); form row `<Field id label wrap …>` (`as="textarea"` supported); `useDebounced(value, ms=280)`, `useToastOnError(query)`. **Use these in every new screen** instead of copying markup |
| `frontend/src/ui/ProductAutocomplete.tsx`, `lib/format.ts`, `lib/queries.ts` | product search dropdown (legacy `setupAutocomplete`); `fc` / `todayStr` / `daysLeft` / `isNearExpiry`; shared supplier / product list hooks + types |
| `frontend/src/superadmin/SuperAdminAuth.tsx` (9a) | `SuperAdminAuthProvider` / `useSuperAdmin()` for the Super Admin portal only (mounted inside `/superadmin/*`): `GET /api/superadmin/me` (403 = anonymous), `login` = `POST /api/superadmin/login` then `/me`, `logout` = `GET /api/superadmin/logout`; query keys start with `"sa"` (`["sa","me"]` is the auth key) |
| `frontend/src/superadmin/SuperAdminApp.tsx` (9a) | routes `/superadmin/{login, dashboard, clients, clients/new, clients/:id, clients/:id/edit, sales-executives, sales-executives/new, sales-executives/:id/edit, broadcasts, logs}` (legacy paths; index → dashboard); `RequireSuperAdmin` (→ `/superadmin/login` with `from`), `SaLayout` = legacy dark navbar (brand "Super Admin", Dashboard / Clients / Sales Executives / Broadcasts / Audit Logs, Logout) |
| `frontend/src/superadmin/Sa*Page.tsx` (9a) | one file per legacy screen (see the Changelog row); every call is `/api/superadmin/*` (§5.16 / §5.17): dashboard `GET /dashboard`; clients `GET /clients?q=` + `POST /clients/{id}/suspend|activate|delete`; form `GET /clients/new`, `POST /clients`, `GET`/`PUT /clients/{id}`; detail `GET /clients/{id}` + `reset-password` / `change-plan` / `extend-subscription` / `convert-trial` / `login-as` / `force-logout`; executives `GET`/`POST /sales-executives`, `GET`/`PUT /sales-executives/{id}`, `…/deactivate|activate`; broadcasts `GET`/`POST /broadcasts`; logs `GET /logs?page=` |
| `frontend/src/superadmin/saHooks.ts`, `saTypes.ts` (9a) | `useSaAction()` (run a request → toast the server `message` or the error → refetch every `"sa"` query except `me`; `refetch=false` for delete), `confirmAction()` (= `window.confirm`, legacy texts); response types, `statusBadge`, `money2` |
| `frontend/src/sales/SalesAuth.tsx` (9b) | `SalesAuthProvider` / `useSales()` for the Sales Executive portal only (mounted inside `/sales/*`): `GET /api/sales-exec/me` (403 = anonymous), `login` = `POST /api/sales-exec/login` then `/me`, `logout` = `GET /api/sales-exec/logout`; query keys start with `"sales"` (`["sales","me"]` is the auth key) |
| `frontend/src/sales/SalesApp.tsx` (9b) | routes `/sales/{login, dashboard, clients/new, clients/:id, clients/:id/edit, clients/:id/credentials, commission}` (legacy paths; index → dashboard); `RequireSales` (→ `/sales/login` with `from`), `SalesLayout` = "← Dashboard" (name instead, on the dashboard) + Logout |
| `frontend/src/sales/Sales*Page.tsx` (9b) | one file per legacy screen (see the Changelog row); every call is `/api/sales-exec/*` (§5.15): dashboard `GET /dashboard`; form `GET /clients/new` (plans), `POST /clients`, `GET`/`PUT /clients/{id}`; detail `GET /clients/{id}` + `POST …/renew` / `…/assign-trial` / `…/send-credentials`; commission `GET /commission`. Credentials page gets the `send-credentials` answer through router state |
| `frontend/src/sales/salesHooks.ts`, `salesTypes.ts` (9b) | `useSalesAction()` (like `useSaAction`, cache prefix `"sales"`); response types; re-exports `money2` / `statusBadge` / `SaPlan` from `superadmin/saTypes` |
| `frontend/src/ui/Modal.tsx` (8c / 8d / 8e) | reusable Bootstrap-class modal rendered through a portal; closes on Escape, backdrop click, X; no Bootstrap JS |
| `frontend/src/pages/EmployeesPage.tsx`, `pages/RolesPane.tsx` (8m) | legacy Employees + Roles pages as one screen with two pills; add / edit employee and create / rename role are modals; permission grid = modal (`size="xl"`, one card per module, Save sends the full checked list); buttons gated by `user_management.create / edit / delete`; plan seat usage shown (`N of M users`); Owner row has no actions. Query keys `["employees"]`, `["roles"]` (invalidated together); saving a role grid / editing, toggling or deleting an employee also refreshes `["auth","me"]` |
| `frontend/src/pages/AuditLogsPage.tsx` (8m) | legacy audit page: Time / User / Action / Details / IP, last 200; a non-owner sees `Only the shop owner can view audit logs.` without a request. (`pages/ComingSoon.tsx` is **removed** — every client route has a real page now) |
| `frontend/src/ui/Toast.tsx`, `styles.css` | legacy `toast()` behaviour (3.5 s, success / error / info / warning); the legacy CSS subset the shell needs |
| `frontend/src/App.tsx` / `main.tsx` | route map (page screens are `React.lazy` chunks under one `Suspense`; client portal under `RequireAuth` + `AppLayout`; `/login`; `/status` = old StatusPage; `/superadmin/*` = 9a, `/sales/*` = 9b, both lazy); providers: Query → Router → Toast → Auth |
| `frontend/vite.config.ts` | dev server 5173, proxy `/api` + `/healthz` → `http://localhost:8000` (`VITE_BACKEND_URL` overrides) — same-origin, so cookies work; matches uvicorn port 8000 (A32) |
Test tooling: none in the scaffold (no vitest / jest) and none was added → no frontend tests. Dependencies unchanged (no Bootstrap Icons: nav uses text labels — A35). Sandbox run 2026-10-11 (Node / npm in the assistant's container, not the user's machine): `npm ci`, `npm run typecheck`, `npm run build` passed on the 9c86af9 code and again after 8c–8g (JS 250 kB); a throw-away Playwright smoke with a mocked `/api` also passed (script not committed). Not run against the real backend. Runtime in a browser: UNVERIFIED.

---

### 7.2b Config section screens (Phase 2, D32) — `frontend/src/pages/ConfigPage.tsx` + panes

**Verified on the user's machine (`0baeb7b`), only this:** `npm run typecheck` ok, `npm run build` ok, browser: the Config page shows its 3 pills, a Medicines edit keeps stock / supplier as they were, Bill Entry type-ahead (pick + Enter) works, the import button works (user report, no counts / screenshots). **Still UNVERIFIED (not reported):** Manufacturers add / edit / delete in the browser, the Stockists pane after the move, `?tab=` and the `/suppliers` redirect, tab / pill visibility for non-owner users, type-ahead keys other than Enter (arrows, Esc, blur, scroll placement), the Mfg type-ahead cell, Postgres. No frontend test framework (decision). Sources are the files named below; the backend is §5.7b / §5.18.

- **Route / nav:** `lib/nav.ts` `NAV_TABS` — last entry `{ to: "/config", label: "Config", perms: ["inventory.view", "supplier.view"] }` (ANY, `canAny`); the old "Suppliers" entry is gone. `App.tsx`: `PAGES["/config"]`, and `<Route path="suppliers" element={<Navigate to="/config?tab=stockists" replace />}>` inside the authenticated layout.
- **`ConfigPage.tsx`:** pills Manufacturers (`inventory.view`), Stockists (`supplier.view`), Medicines (`inventory.view`); only the pills the user may see are listed; `?tab=manufacturers|stockists|medicines` picks one (ignored if not allowed). Panes are `lazy`.
- **`ManufacturersPane.tsx`:** `GET /api/manufacturers[?q=]` (query key `["manufacturers", "list", q]`), add / import need `inventory.add`, Edit `inventory.edit`, Delete `inventory.delete`; code sent upper-case; warning when the code of an existing row is changed (products / bills keep the old code); button "Existing codes import karo" → `POST /api/products/import-codes` → toast with `created` / `skipped` / `codes`.
- **`StockistsPane.tsx`:** the former `SuppliersPage` (same `/api/suppliers` calls, same `["suppliers", …]` keys, same `supplier.*` permission checks); only the heading / empty text say "Stockists".
- **`MedicinesPane.tsx`:** a medicine = a `products` row (`useProductsAll`, searched in the browser over name / pack / mfg / barcode / brand, first 300 rows shown). Add = `POST /api/products`; Edit = `GET /api/products/{id}` then `PUT /api/products/{id}` with the WHOLE product (`brand, category, imei, barcode, warranty_months, stock_qty, low_stock_threshold, supplier_id` unchanged from the loaded row) + new `name, pack_size, mfg_code (UPPER), gst_percent, purchase_price, selling_price`. `hsn_code` is neither shown nor sent. Selling blank: Add = `r2(rate × 1.2)`, Edit = old value.
- **`ui/TypeAhead.tsx`:** generic; prefix match (case-insensitive) on any key the caller gives (`keysOf`), max 12 rows; the list is `position: fixed` rendered into `document.body` (placed from the input's `getBoundingClientRect`, follows scroll / resize); ArrowUp / ArrowDown / Enter (picks, and is not passed on to the cell's own `onKeyDown` while the list is open) / Escape; closes on blur and outside click; free text allowed. `ui/ProductAutocomplete.tsx` (contains-match; Billing + single-item purchase form) is unchanged.
- **`PurchaseBillForm.tsx`:** the `<datalist>` is replaced by `TypeAhead<Product>` (keys: name, barcode; hint: pack · mfg) in the Item cell and `TypeAhead<Manufacturer>` (keys: code, name) in the Mfg cell. Picking a medicine (`fromProduct`) links `productId` and fills only the EMPTY pack / mfg / GST / rate cells and the hidden hsn; batch is never filled; typing a full exact name still links it. `POST /api/purchases/bulk` now gets `mfg_code` upper-cased (the endpoint itself is untouched).


## 8. Migrations + backup/restore

### 8.1 Alembic (Flask-Migrate, `migrations/versions/`)
| Revision | Date (file header) | Does |
|---|---|---|
| `5b82d5b4ae73_initial` | 2026-06-28 | **Only ALTER/ADD COLUMN** (adds `sales.payment_splits`) — does *not* create tables (`MIGRATION_BASELINE.md`, tracker W6) |
| `8f3c1a9d2b41_medical_invoice_fields` | 2026-06-30 | adds `hsn_code, pack_size, mfg_code, latest_batch_no, latest_expiry_date` to products and `batch_no, expiry_date, hsn_code, pack_size, mfg_code, free_qty, discount_percent, gst_percent, mrp` to purchases |
| `c1a7e9f4d2b6_batch_tracking_and_returns` | 2026-07-03 | creates `product_batches` + `purchase_returns`; adds `purchases.batch_id`, `sale_items.batch_no/expiry_date`; **backfills one batch per product with stock** using PostgreSQL `INSERT … ON CONFLICT (client_id, product_id, batch_no) DO NOTHING`. It does **not** insert the new permissions (`reports.expiry`, `purchase.return`) — they come from `Permission.seed_defaults` |
- **Fresh database:** `python seed.py` (Flask) / `python -m scripts.seed` (FastAPI) → `create_all`; the Alembic history then needs `flask db stamp head` — **UNVERIFIED here** (not run). **Existing database:** do not recreate, just run the new backend against it (D9: zero schema change during the port).
- **New backend (Step 11a, K39):** `backend/alembic.ini` + `backend/alembic/env.py` + `alembic/script.py.mako` + `alembic/versions/` exist. `env.py` targets `app.database.Base.metadata`; the URL is `sqlalchemy.url` if a caller sets it (tests, `scripts/generate_baseline.ps1`), else `settings.database_url` (backend/.env); `alembic.ini` holds no URL. The 3 Flask revisions above are **retired, not copied** (they never created the base tables); the new history starts with ONE baseline `0001` generated from the models (`scripts/generate_baseline.ps1`: empty scratch SQLite in %TEMP%, `alembic revision --autogenerate --rev-id 0001`, then `upgrade head` + `check` on that scratch file; no real DB, no stamp). **`0001_baseline.py` is in the repo (805e084; 24 tables) — `generate_baseline.ps1` ran on the user's machine, the rest of the checks were not reported.** Existing DB: read-only `check_models` / `alembic current` / `alembic check`, backup, then one `alembic stamp 0001` (`--purge` if old Flask ids sit in `alembic_version`); fresh DB: `alembic upgrade head` then `python -m scripts.seed`. `tests/test_migrations.py`: config check always; single head + `upgrade head` (temp SQLite) == models are SKIPPED until `0001` exists. **Nothing in this paragraph was run** (no sqlalchemy / alembic in the assistant sandbox; `py_compile` only); on SQLite `compare_metadata` / `alembic check` could report a spurious difference — UNVERIFIED. Details: `backend/README.md` §1s.
- **Revisions in the new repo:** `0001` baseline (24 tables), `0002` `purchases.supplier_invoice_no`, `0003` `manufacturers` (one `create_table`, no data). Real DB: `.\scripts\upgrade_0003.ps1` from `backend\` (pg_dump backup, then `alembic upgrade head`, then current / check / check_models; `-ShowSql` prints the SQL only, `-BackupOnly` stops after the backup). UNVERIFIED: script and `0003` were not run in the assistant sandbox.
- PostgreSQL-only SQL: `func.to_char(Sale.sale_date, "YYYY-MM")` in the monthly report (`client/routes.py` L1484, L1492, L1493 → `api_monthly_sales`) and `ON CONFLICT` in migration `c1a7e9f4d2b6`. (`ilike` appears 12× but is portable through SQLAlchemy.) SQLite-based tests cannot run the monthly report as written.

### 8.2 Backup / restore (client data, per tenant)
- **Export** (`backup_export`): version 3 JSON with settings, suppliers, products, purchases, sales, sale_items, sale_payments, draft_bills. **Not included:** `product_batches`, `purchase_returns`, product `hsn_code/pack_size/mfg_code`. **`manufacturers` is not exported / imported / wiped** (A104 — decided in Phase 3: stays that way; `tests/test_client_manufacturers.py` pins it, not run yet).
- **Import** (`backup_import`, L1638): requires `sales` or `products` in the file; then, for this tenant, **deletes** `SaleItem, SalePayment, Sale, Purchase, DraftBill, Product, Supplier, ShopSetting` and re-creates **only settings, suppliers and products**. Sales, payments, purchases and drafts from the file are **not restored** (code comment: product IDs shift). Batches vanish with their products (FK cascade) and restored products have `stock_qty` but no batches. Success message: "Backup restored (products & settings)." → **this wipes the shop's sales history** (§10 K1).
- **Database-level backup** (pg_dump etc.): not in the repo — UNVERIFIED / not documented.
- CSV: `GET /api/export/sales-csv` (perm `export.use`).

---

## 9. Tests

### 9.1 Legacy Flask suite (`billing_app_full/tests/`, 30 tests)
| File | Tests | Covers |
|---|---|---|
| `test_auth.py` | 9 | login / logout / cross-portal access |
| `test_permissions.py` | 3 | permission enforcement |
| `test_products_api.py` | 11 | product CRUD API |
| `test_tenant_isolation.py` | 7 | one shop cannot read/modify another's data |
**Known failing (from `.pytest_cache/v/cache/lastfailed` shipped in the zip):** `test_tenant_isolation.py::test_b_cannot_edit_or_delete_a_product_by_guessing_its_id` — expects 404, code returns 200 `{"success": true}` (§10 K9). I did not run the Flask suite (only the cache was read) → whether it still fails today is UNVERIFIED. **Ported to the new suite in Step 4d** (`test_client_products.py:test_b_cannot_edit_or_delete_a_product_by_guessing_its_id_legacy_port`) — and it **passes** there (214 passed, user run) because of D14.

### 9.2 New FastAPI suite (`backend/tests/`) — **214 passed** (user's machine, 2026-10-10, in-memory SQLite): 60 from Step 3 + 27 (4a) + 23 (4b) + 40 (4c) + 64 (4d). The first 110 had also passed in the Step-4b sandbox session. Not run on Postgres. Environment of that run: Python 3.12.6, pytest 9.1.1, fastapi 0.143.0, starlette 1.7.0, SQLAlchemy 2.0.54, 2 min 36 s; 1 warning — Starlette deprecates `httpx` in `starlette.testclient` (suggests `httpx2`; tracker W8). **Step 4e adds 111 items (`test_client_purchases.py`) that have NOT been run** → expected total 325 is UNVERIFIED; the baseline was not re-run in the 4e session either (sandbox without network).

**Phase 3 (2026-10-17 #16) adds 91 test functions — written, NOT RUN:** `tests/test_client_manufacturers.py` (58 functions, 69 items expected) and `tests/test_client_products_config.py` (33 functions, 38 items expected), plus `scripts/mutation_d31.py` (31 deliberate bugs; `--check` mode only verified that each applies once and compiles). The sandbox has no pytest / fastapi / sqlalchemy, so only `py_compile` and AST checks (no duplicate names, fixtures resolve, no unused imports) were done. First run: `pytest tests/test_client_manufacturers.py tests/test_client_products_config.py -v`, then `python -m scripts.mutation_d31`. Riskiest tests if something fails on the first run: the two `…_race` tests (they switch the pre-check off via `monkeypatch` so the unique constraint is the only guard), `test_import_codes_cuts_a_very_long_code_to_40_characters` (inserts a 50-char `mfg_code`, which SQLite accepts), `test_create_with_a_malformed_or_non_object_body_is_the_required_code_400` (empty / non-JSON bodies).

**Step 6b-2 adds 128 test functions (`tests/test_superadmin_part2.py`) — written, NOT RUN** (same reason: no `pytest` / `fastapi` / `sqlalchemy`, pip offline; only `py_compile`, AST checks and a plain-Python differential of the commission parser vs Flask `float(x or 0)`, 20,027 inputs, 0 differences). It imports the helpers (`_admin`, `_login`, `_client_with_owner`, …) from `tests/test_superadmin.py`. Riskiest tests if something fails on the first run: `test_create_username_race_is_a_409_not_a_500` (patches `Session.flush`), `test_return_link_round_trip` / `test_login_as_end_to_end_…` (several cookie jars), `test_logs_first_page_param_wins_…`, the `ip_address == "testclient"` assertions, the id-tie-break ordering tests, `test_force_logout_kills_…` (timing). Run `pytest tests/test_superadmin_part2.py -v` first.

**Step 6b-1 adds 118 test functions (`tests/test_superadmin.py`) — written, NOT RUN** (the assistant sandbox had no `pytest` / `fastapi` and no network; only `py_compile`). Item count unknown until a first run (parametrize). They also include a K34 test that switches SQLite foreign keys ON (`PRAGMA foreign_keys`) to prove the 409 path. Expected combined total after 6a (841, UNVERIFIED) + 6b-1 items: unknown. Run `pytest tests/test_superadmin.py -v` first, then `pytest -q`.
| File | Tests | Covers |
|---|---|---|
| `test_foundation.py` | 4 | `/healthz`, JSON error contract, security headers |
| `test_models.py` | 3 | 25 tables (24 + `manufacturers`), mappers, defaults |
| `test_core_auth.py` | 10 | bcrypt incl. **old Flask hash**, cookie names, idle + absolute timeout, session starters |
| `test_core_deps.py` | 17 | per-portal cookies, tamper/copy rejection, deactivated users, client-id mismatch, force logout, expired/suspended read-only, `require_permission` |
| `test_core_tenancy_audit_provisioning.py` | 10 | tenant scoping, audit + support label, provisioning (roles/perms/owner/audit), same username in two shops |
| `test_csrf_ratelimit.py` | 12 | signed double-submit CSRF, 429 JSON, healthz exempt |
| `test_scripts.py` | 4 | seed idempotent, backfill (dry-run, only empty non-Owner roles) |
| `test_client_auth.py` | 27 *(26 functions, one parametrized ×2; **passed**)* | Step 4a: login / logout / support-handoff (see §5.4) |
| `test_client_settings.py` | 23 (**passed**) | Step 4b: settings router, `core/shop.py` (see §5.5) |
| `test_client_suppliers.py` | 40 (passed) | Step 4c: suppliers router (see §5.6) |
| `test_client_products.py` | 64 (passed) | Step 4d: products router incl. the legacy product tests (see §5.7) |
| `test_client_purchases.py` | 111 items = 69 functions (**not run**) | Step 4e: purchases router + `get_or_create_batch` (see §5.8) |
| `test_client_audit_logs.py` | 9 functions (assistant sandbox) | Step 4r (§5.14) |
| `test_client_employees.py` | 50 functions (assistant sandbox) | Step 5a incl. K31 pins, K32 (`PRAGMA foreign_keys=ON` tests) |
| `test_client_roles.py` | 32 functions (assistant sandbox) | Step 5b |
| `test_sales_exec.py` | 235 items = 95 functions (assistant sandbox, SQLite) | Step 6a (§5.15): login / session isolation / CSRF / rate limit, dashboard, create, detail, IDOR on every client-id route, edit, assign-trial, send-credentials, renew, commission, full flow |
| `test_client_manufacturers.py` | 58 functions = 69 items expected (**not run**) | Phase 3 (§5.18): all routes, code UPPER / unique, 400 / 404, `inventory.*` permissions, audit before commit, race branch, read-only shop, isolation, A104 backup pins |
| `test_client_products_config.py` | 33 functions = 38 items expected (**not run**) | Phase 3 (§5.7b): `pack_size / mfg_code / hsn_code` only when sent, `Medicine already exists.`, `import-codes` |
Sandbox run 2026-10-14 (Python 3.13, assistant's container, SQLite): full `pytest -q` = **606 passed** in 7 min 05 s (459 baseline + 147 new items; 1 existing deprecation warning). Mutation check Step 5: 7 deliberate bugs (owner-delete guard, audit-detach, tenant scope on lookup, `permission_codes` guard, plan-limit off-by-one, audit owner-only, system-role grid guard) — each failed ≥1 test. K32 additionally reproduced on a real PostgreSQL 16 (plain delete → FK `IntegrityError`; API delete OK).
Sandbox run 2026-10-14 #2 (Python 3.12, assistant's container, SQLite): **only** `tests/test_sales_exec.py` = **235 passed** in 2 min 35 s (the old suite was not re-run on request; combined expected 606 + 235 = 841 is UNVERIFIED). Mutation check Step 6a: 17 deliberate bugs (IDOR guard dropped / unassigned allowed, own-clients filter removed, renew amount scales with days / no `max(today)` / zero days allowed / audit dropped, trial flag not set / wrong default, commission sort / rounding, inactive login allowed, executive id from body, edit writes status, `+` kept in wa.me number, `/me` unguarded, overflow uncaught) — each failed ≥1 test. Real `uvicorn` + `curl` smoke (SQLite, CSRF on): login without header 400, wrong password 403, login, `/me`, `/clients/new`, create, renew, dashboard, send-credentials, client-portal 403 with the sales cookie, logout → 403. Not run on Postgres / Redis / the user's machine.
Mutation checks: Step 3 — 4 deliberate bugs (force-logout off, write-block off, portal check off, absolute timeout off); Step 4b — 4 deliberate bugs in the settings code (§5.5); each made ≥1 test fail. Test counts per file = `pytest --collect-only` of the 4b session, **except `test_client_suppliers.py` (40 = number of `def test_` functions, counted with grep — nothing was collected or run in 4c).** No mutation check for Steps 4c and 4d, nor for the 4e tests (in 4e only the differential harness against Flask was mutation-checked, §5.8 / Changelog). `test_client_products.py` = 64 `def test_` functions counted by script (none parametrized); the 64 (and 4c's 40) were then run by the user — 214 passed in total.

### 9.3 NOT covered by any test
Billing (`POST /api/sales`, FEFO, math), refunds, due payments, purchase returns, batches, expiring-stock report, reports/dashboard, backup export/import, drafts, Super Admin and Sales portals (login, create client, support mode, force-logout endpoint, broadcasts), Redis-backed rate limiting, anything on real PostgreSQL, the React UI. Legacy suite never exercised the money paths either (heuristic column in §5.0). Purchases (single + bulk) have tests only in the new suite (Step 4e, written but **not run**; Flask had none).

---

## 10. Security notes + known issues + TODO

Severity: **H** = data loss / wrong money / security hole · **M** = wrong behaviour · **L** = cosmetic/dead code. All "UNVERIFIED" = evident from code but not reproduced by running.

### 10.1 Known issues (legacy Flask behaviour — to be decided before/while porting)
| # | Sev | Issue | Source |
|---|---|---|---|
| K1 | **H** | **Backup import wipes sales history.** It deletes Sale/SaleItem/SalePayment/Purchase/DraftBill/Product/Supplier/Setting of the tenant and restores only products, suppliers, settings. Batches are lost with products. | `client/routes.py:backup_import` (L1638) |
| K2 | **H** | **Refund does not restore batch stock** (`product_batches.qty_remaining`), only `products.stock_qty` → batch totals and product total drift apart. **A sale can be refunded repeatedly:** the cap is "≤ original quantity" per request, with no record of what was already refunded; payments/`amount_paid` are not adjusted. (Tracker 4k assumed "batch restock" — see Appendix A.) **Decision 2026-10-10 (D13): the batch part will be fixed in the port (step 4k, noted as a separate bugfix); the repeat-refund / payments part is still undecided.** | `api_refund_sale` (L1752) |
| K3 | **H** | **Oversell with duplicate cart lines:** stock is checked per line before anything is decremented, so the same product twice in one cart can exceed stock. | `api_create_sale` (L1240) |
| K4 | M | **Invoice number race** — no lock; concurrent bills can collide → `UNIQUE(client_id, invoice_no)` violation → generic 500. UNVERIFIED under load. | `generate_invoice_no` (L191) |
| K5 | M | **Expired batches are sold normally** — FEFO does not skip `expiry_date < today`; only the report flags them. | `consume_batches_fefo` (L133) |
| K6 | M | **GST is one sale-level percent from the request**; per-item `item_gst_percent` is stored but unused; client can send any `gst_percent`. | `api_create_sale` |
| K7 | M | Paid sale with split payments that sum to **less than** `grand_total` is still `status="paid"` (amount_paid = sum of splits). | `api_create_sale` |
| K8 | M | **23 of 47 catalog permissions are never enforced**: `billing.view/print/whatsapp_invoice`, `inventory.view`, `supplier.view`, `customer.*`, `discount.apply`, `gst.edit`, `price_editing.edit`, `barcode.*`, `import.use`, `reports.expense`, `settings.view`, `repair_module.*`, `warranty_module.*`. A role without e.g. `discount.apply` can still give discounts. Every `GET /api/products|suppliers|customers|sales|…` is open to any logged-in user (kept 1:1 in the port for suppliers 4c and products 4d). | `grep permission_required` over `app/` |
| K9 | M | Cross-tenant `DELETE /api/products/<id>` by a guessed id returns **200 success** (nothing is deleted) — the test expects 404. **Decision 2026-10-10 (D14): the port returns 404 — built in Step 4d** (`routers/products.py:delete_product`, tests pass (214 passed, user run); an *unknown* id is 404 too, A25). | `api_delete_product` (L723), `tests/test_tenant_isolation.py` |
| K10 | M | **New permissions are not granted to existing roles.** `Permission.seed_defaults` adds `purchase.*` / `reports.expiry` etc. to the catalog, but `backfill_role_permissions` only fills roles that have **zero** permissions → Managers/Cashiers of already-configured shops can get 403 on the new endpoints. UNVERIFIED (needs a real DB). | `scripts/backfill_role_permissions.py`, `models/tenant.py:Permission.seed_defaults` |
| K11 | M | `Client.status == "expired"` branches in renew/extend are dead (status is never set to `expired`; expiry is computed). | `sales/routes.py:renew_subscription` L245, `superadmin/routes.py:extend_subscription` L265 |
| K12 | M | `superadmin/routes.py:delete_client` relies on cascades that the migrations do not create (`roles`, products, … have FKs to `clients` without ON DELETE) → likely 500 / FK error for any real client. UNVERIFIED. | `delete_client` L326 |
| K13 | M | **Broadcasts are created but never shown** — no consumer in the client portal. | grep: only `superadmin/routes.py:broadcasts` + model |
| K14 | M | Client login matches by username across **all** shops and accepts the first matching password (two shops with the same username + password are indistinguishable). **Ported 1:1 in Step 4a** (`routers/auth.py:login`, test `test_same_username_in_two_shops_password_decides_which_shop`). | `client/routes.py:login` (L209) |
| K15 | M | `func.to_char` (3 uses) makes the monthly report PostgreSQL-only → the port's SQLite tests need a dialect switch for `api_monthly_sales`. | `client/routes.py` L1484-1493 |
| K16 | M | Alembic baseline is broken (initial revision creates no tables). | `MIGRATION_BASELINE.md`, tracker W6 |
| K17 | L | **No audit-log call at all** for: create sale, create supplier, create product, bulk purchase. (The earlier text said update / delete / refund / payment / return / single purchase / settings "do log" — they call `log_tenant_action`, but see K23: those rows are never saved.) | `api_create_sale`, `api_add_supplier`, `api_add_product`, `api_add_purchase_bulk` (AST check). Supplier creation stays unaudited in the port (4c, D21 — kept 1:1); so does product creation (4d, D22) and the bulk purchase together with any product it creates (4e, D23). |
| K18 | L | `Config.EXPIRY_NOTIFY_DAYS` unused; backup file name still `mobileshop-backup-…`; legacy `imei`/`warranty_months` fields. | `config.py` L66, `backup_export`, tracker W4 |
| K19 | L | Guard failures (`abort(403)`) are HTML pages while the SPA expects JSON (fixed by design in FastAPI, tracker D5). | `_require_client_login` |
| K20 | M | **Support-handoff token is not consumed atomically** — read `used_at is None`, then write, no row lock → two simultaneous requests with the same token can both succeed. Ported 1:1 (not changed). Not reproduced → UNVERIFIED. | `client/routes.py:consume_support_token` (L236), `routers/auth.py:consume_support_token` |
| K21 | L | **Logout is a state-changing GET** → a third-party page can log a user out (SameSite=Lax cookies are sent on top-level GET navigations; CSRF protection only covers POST/PUT/PATCH/DELETE). Kept as GET on purpose (D18). | `client/routes.py:logout` (L261), `routers/auth.py:logout`, `core/csrf.py:UNSAFE_METHODS` |
| K22 | L | **Login timing differs for unknown usernames** — with no candidate row no bcrypt check runs, so the response is faster than for a wrong password; the "same response" tests compare status/body only. Evident from code, not measured → UNVERIFIED. | `client/routes.py:login` (L209), `routers/auth.py:login` |

| K23 | M | **Audit rows written after `commit()` are lost.** In `app/client/routes.py` all 12 `log_tenant_action(...)` calls come right after `db.session.commit()` and nothing commits again (L381, 546, 563, 713, 730, 822, 1196, 1219, 1683, 1731, 1821, 1881; checked by script — no later `commit` in the same try block). `log_tenant_action` only `session.add`s, and the session is removed at request teardown → rollback. A 5-line Flask + Flask-SQLAlchemy repro (latest versions, not the pinned 3.1.1; sandbox scratch file) persisted 0 rows. **The real Flask app was not run**, so for the app itself it is evident-from-code, not observed → UNVERIFIED. Only `user.login` / `user.logout` rows and `employees.py` rows (which log *before* commit) exist. **Fixed in the port (D20)** for `settings.edit` (4b), `supplier.edit` / `supplier.delete` (4c) and `inventory.edit` / `inventory.delete` (4d) — written before the commit; tests for 4c and 4d pass (214 passed, user run); `purchase.create` (4e, L822 — test written, not run); 4f–4q must do the same (next: `purchase.return` L1196 / L1219 in 4h). | `client/routes.py` (lines above), `core/audit.py:log_tenant_action`; new code `routers/settings.py:save_settings`, `routers/suppliers.py:update_supplier` / `delete_supplier`, `routers/products.py:update_product` / `delete_product`, `routers/purchases.py:add_purchase` |
| K24 | M | **Product `supplier_id` is not checked against the shop's own suppliers.** `_validate_product` only does `int(supplier_id)`; create / update then store whatever id was sent, so a shop can point its product at **another shop's** supplier id (and a non-existent id would raise a foreign-key error → generic 500 on Postgres, not reproduced). The response only exposes the integer, and the legacy page resolves names from the shop's own supplier list, so no supplier data leaks in the products API itself — but it is a cross-tenant reference: deleting that other shop's supplier nulls this shop's `products.supplier_id` (`ON DELETE SET NULL`). **Same gap in Step 4e:** `add_purchase` / `add_purchase_bulk` store the sent `supplier_id` on `purchases`, `product_batches` and on a product created by the bulk route without any own-shop check (`routers/purchases.py`, Flask L767-L772, L795, L808 / L857-L862, L968, L986, L1017). Ported 1:1 (D22, D23) — evident from code, not run → UNVERIFIED. | `client/routes.py:_validate_product` (L581), `routers/products.py:_validate_product`, `models/business.py:Product.supplier_id` (L58), `routers/purchases.py` |
| K25 | L | **NaN / Infinity prices pass validation.** `float("nan")` / `float("inf")` succeed and `nan < 0` is false, so e.g. `{"selling_price": "nan"}` (or a JSON `NaN` literal, which Python's `json` accepts) is stored (PostgreSQL `double precision` accepts NaN; SQLite stores NaN as NULL). On the way out Flask's `jsonify` writes `NaN` (invalid JSON for browsers) while Starlette's `JSONResponse` uses `allow_nan=False` and would fail → the whole `GET /api/products` list would answer 500 once such a product exists. Ported 1:1 (D22). Library behaviour from knowledge, **not run** → UNVERIFIED. | `client/routes.py:_validate_product` (L581), `routers/products.py:_validate_product` |
| K26 | M | **Purchases do not lock the rows they update.** `add_purchase` does `prod.stock_qty += quantity` (L813), `add_purchase_bulk` `prod.stock_qty += quantity + free_qty` (L1000) and `get_or_create_batch` `qty_received` / `qty_remaining` `+= qty` (L128-L129) as plain read-modify-write in Python, with **no `with_for_update`** — the only locks in `client/routes.py` are L150 (FEFO), L1162 / L1171 (purchase return) and L1271 (sale). Two simultaneous purchases, or a purchase racing a sale / return of the same product, can lose an update (stock too low or too high, batch and product totals drifting apart). Nothing was run → UNVERIFIED. Ported 1:1 (D23); relevant for the load-test line of tracker Phase 7 (not worked on here). | `client/routes.py` L813, L1000, L128-L129; `routers/purchases.py`, `core/batches.py` |
| K27 | L | **Purchase routes are inconsistent / loose.** (a) Single: any unparsable number or non-string text is a generic 500 (blanket `except Exception`), no cap on `quantity`, negative `purchase_cost` accepted, a bad `date` is a 500; bulk answers 400 with a message, caps `quantity` at 100000, rejects negative cost and answers `Invalid date.` for a bad string date. (b) Bulk name matching uses `.first()` **without `ORDER BY`** (if two products of a shop share a name, which one is hit is undefined) and compares Python `name.lower()` with SQL `lower()` (non-ASCII behaviour depends on the database / collation — from library knowledge, not run). (c) `free_qty = Infinity` raises `OverflowError`, which `_num` does not catch → 500. (d) A purchase's `product_name` is copied at purchase time. Ported 1:1 (D23). | `client/routes.py` L752-L828, L832-L1045, `routers/purchases.py` |

### 10.2 Security notes (what exists)
- Passwords: bcrypt cost 12 (`core/auth.py:hash_password`); input capped to 72 bytes.
- Sessions: HttpOnly + SameSite=Lax + Secure (prod); per-portal cookie; idle 30 min; absolute 8 h (FastAPI); force-logout; inactive/deactivated users locked out on the next request (tests).
- CSRF: signed double-submit (FastAPI) / Flask-WTF (Flask). Rate limit: 200/h default, 10/min login (Redis in prod; startup refuses `memory://` unless `ALLOW_MEMORY_RATELIMIT=true` — verified: importing `app.main` with `APP_ENV=production` and no `REDIS_URL` fails).
- Headers (`backend/app/main.py`, Flask `app/__init__.py` L125-137): `X-Content-Type-Options`, `X-Frame-Options: DENY`, `Referrer-Policy`, `Permissions-Policy` (camera/microphone allowed for OCR/voice), HSTS in production, CSP (10a: **no** `unsafe-inline` in `script-src` / `style-src`; still allows `cdn.jsdelivr.net` + `wasm-unsafe-eval` for Tesseract / OCR, deferred; `/api/docs` in dev / testing keeps `unsafe-inline` for Swagger UI).
- Tenant isolation: structural (`scoped`), tested in both suites for products (the new suite's product tests — foreign-id GET / PUT / DELETE → 404, barcode lookup per shop, list per shop — pass in the user's 214-test run); for suppliers the legacy suite has `test_supplier_isolation` (create + list only) and the new suite has a broader isolation test in `test_client_suppliers.py` (passes); purchases / batches have an isolation test in `test_client_purchases.py` (written in 4e, **not run**); **other models' isolation is untested**. Known gap: a product's `supplier_id` is not validated against the shop's own suppliers (K24; same for purchases, 4e).
- Secrets: `.env` shipped inside both zips and, per tracker W1, committed to git → **rotate `SECRET_KEY` + DB password**, remove from history. Never put real values in this doc.
- Docs/OpenAPI exposed only when `APP_ENV=development`.

### 10.3 TODO (from tracker + this review)
1. D13 (refund batch restock) and D14 (404 on foreign-id delete) are **decided** (2026-10-10; D14 built in 4d, D13 comes with 4k). Still open: K1 (make import non-destructive or warn), K3/K5/K7 behaviour before porting billing (Step 4i), the repeat-refund part of K2, the D22 questions (product-create audit, `supplier_id` own-shop check K24, NaN / Infinity K25 — the owner answered "keep the default" on 2026-10-11, so they stay 1:1 and stay *open defaults*), and the new D23 questions (bulk-purchase audit, `supplier_id` own-shop check on purchases, row locks K26).
2. ~~Run `python -m scripts.check_models`~~ **Done 2026-10-10** (user): `Mappers OK`, 24 model tables vs 25 DB tables, `No differences found.` (tracker 2c✔). The 25th table is not named in the output — probably `alembic_version` → UNVERIFIED.
3. `pytest` = **214 passed** (done, user machine, 2026-10-10, before Step 4e). **Run `pytest` again after pulling Step 4e: expected 325 passed (214 + 111), UNVERIFIED.** Still to do on your machine: the login / settings / suppliers / products / purchases smoke tests (`backend/README.md` §1d, §1e, §1f, §1g, §1h) and `check_models`, then Step 4f onwards (client routers), then tests for billing math/FEFO/refunds on PostgreSQL. Confirm or reject D16–D23 (defaults). Tracker Phase 7 has the `10c+` load-test item (Postgres, ~1000 concurrent users, pool / workers, Redis / PgBouncer, K4 fix together with billing 4i).
4. Alembic for the new backend (2d), fix baseline (W6).
5. Rotate secrets (W1), commit the zip contents to git (W5).

---
| K28 | M | **Duplicate product lines can oversell.** `api_create_sale` checks `prod.stock_qty < quantity` per line *before* any decrement, so two lines of the same product (each ≤ stock, sum > stock) both pass and `stock_qty` goes negative (FEFO then falls back to the `None` batch). Ported 1:1 (D25), pinned by `test_duplicate_product_lines_can_oversell_k28_like_flask`. Not reproduced on Postgres → UNVERIFIED. | `client/routes.py` L1262-L1273 |
| K29 | H | **Second refund on the same day collides on the REF number.** `REF-` + the next *INV* number (refunds are not counted by `generate_invoice_no`), so two refunds with no INV sale in between get the same `invoice_no` → `UNIQUE(client_id, invoice_no)` → generic 500 (the 2nd refund fails and rolls back). Ported 1:1 (test `test_k29_…` pins it). Fix = count `REF-` rows too (or use its own sequence) — needs your OK. **Decided (2026-10-15, user): 1:1, no fix.** |
| K30 | M | **Backup import vs batches.** Import deletes products; on Postgres `product_batches` cascade away and are not restored (export has no batches either), so restored stock has no batches (FEFO falls back to the `None` batch) and purchase-return history loses its batch link. Flask 1:1, UNVERIFIED on Postgres. |
| K31 | M | **Employee / role management has no escalation guard (Flask 1:1, kept).** `employee_new` / `employee_edit` accept ANY role of the shop — the system **Owner** role too (it holds every permission row, so the employee is effectively an owner minus the `is_owner` flag, e.g. audit logs stay owner-only). An employee with `user_management.edit` can move their own account to a more powerful role, one with `.delete` can delete themselves, and one with `.edit` can rewrite any role's permission grid (including their own). Also: create keeps the password verbatim, edit strips it; usernames / role names are case-sensitive; the plan-limit count is read without a lock. Pinned by tests (`…_K31`). **Tera call:** hide / reject the Owner role in assign, block self-edit / self-delete, strip both the same way? (all would be new behaviour). |
| K32 | H | **Employee delete fails on Postgres once the user has audit rows or a support-handoff token.** `tenant_audit_logs.user_id` and `support_handoffs.tenant_user_id` are FKs to `tenant_users.id` with no `ON DELETE`; Flask's plain `db.session.delete(employee)` therefore raises an FK `IntegrityError` (500). In Flask it rarely showed because 12 audit writes were lost (K23); with D20 every audited action by the employee leaves a row, so it would now be common. **Reproduced on a real PostgreSQL 16 in the sandbox** (`update or delete on table "tenant_users" violates foreign key constraint "support_handoffs_tenant_user_id_fkey"`; the audit FK behaves the same). **Fixed in 5a (D26):** audit rows get `user_id = NULL` (`user_label` keeps the name), the user's handoff tokens are deleted, then the delete runs. No schema change. |
| K33 | M | **Sales Executive can mint commission and the writes are unlocked.** `renew_subscription` records a `paid` Payment (= commission) on every call with nothing verifying that money arrived, and the amount is always one `plan.price_monthly` whatever `days` is (A55 / A56); it and `assign_trial` also read-modify-write `subscription_expiry` without `with_for_update` (two simultaneous renews = one extension lost, two payments kept, like K26). Kept 1:1 in D27 — **your call:** Payment `pending` until Super Admin confirms? amount scaled by days? a row lock? | `sales/routes.py:renew_subscription` (L228), `routers/sales_exec.py:renew_subscription` |
| K34 | **H** | **Super Admin "Delete client" cannot work on PostgreSQL.** Flask `delete_client` first writes a `client.delete` `PlatformAuditLog` row whose `target_client_id` points at the client, then `db.session.delete(client)`. No foreign key to `clients.id` has `ON DELETE` (roles, tenant_users' roles, payments, platform_audit_logs, support_handoffs, products, sales, …) and only `Client.users` cascades in the ORM, so Postgres raises a FK violation for EVERY client (Flask: 500). SQLite (tests) does not enforce FKs, so the delete "works" there and leaves orphan rows. The comment in Flask ("cleaned up by FK cascade once migrations add it") is not true today (A68). 6b-1 keeps the operation 1:1 and turns the `IntegrityError` into a rolled-back **409**. **Your call:** real cascade delete (which tables, in what order, audit row kept with `target_client_id` NULL?), `ON DELETE CASCADE` via Alembic, or "suspend only" (hide Delete). UNVERIFIED on a real PostgreSQL. | `superadmin/routes.py:delete_client` (L331), `routers/superadmin.py:delete_client`, `models/*.py` |
| K35 | M | **Broadcasts are write-only.** Flask `broadcasts` stores a `Broadcast` row (title, message, audience all / trial / active / specific, `target_client_id`) and lists the last 50 on the Super Admin page — no client-portal route, template or script reads the table, and `audience` / `expires_at` are never enforced, so "Broadcast sent." reaches nobody. 6b-2 keeps exactly that (store + list). **Your call:** a client-portal feed / banner (e.g. `GET /api/broadcasts` filtered by audience, with expiry) is a NEW feature; or hide the Broadcasts screen until then. **Decided (2026-10-15, user): keep — broadcasts stay store-only, screen stays.** | `superadmin/routes.py:broadcasts`, `routers/superadmin.py:create_broadcast`, `models/platform.py:Broadcast` |
| K36 | M | **Cloud: every client may share ONE rate-limit bucket behind a proxy.** `core/ratelimit.py` keys on `get_remote_address` = the TCP peer. uvicorn only trusts `X-Forwarded-For` from `FORWARDED_ALLOW_IPS` (default `127.0.0.1,::1`); behind a hosting router the peer is the router, so login (10/min) and default (200/h) limits would count all users together, and `request.url.scheme` stays `http`. The Flask app had no `ProxyFix` either (grep) — so the Procfile stays 1:1 (no `--forwarded-allow-ips`). **Your call:** set the platform config var `FORWARDED_ALLOW_IPS` (e.g. `*`) ONLY if the app is reachable solely through that proxy (otherwise `X-Forwarded-For` can be spoofed to dodge the limit). **UNVERIFIED on a real platform.** | `backend/app/core/ratelimit.py`, `Procfile` | 
| K37 | M | **Offline over plain HTTP: `APP_ENV` decides cookies, HSTS and `/api/docs`.** `APP_ENV=production` (also the default when unset) = `Secure` cookies + HSTS + docs hidden + refuses to start without `REDIS_URL` or `ALLOW_MEMORY_RATELIMIT=true`; `APP_ENV=development` = plain cookies, no HSTS, **`/api/docs` open**, no Redis needed (curl-checked in the sandbox). A `Secure` cookie is normally accepted on `http://localhost` but not on `http://<LAN-IP>` in common browsers — **UNVERIFIED (no browser test)**; so a LAN counter either needs HTTPS in front or `development`. The launcher does not set `APP_ENV`; it follows `backend\.env`. **Your call** for the customer `.env`. | `backend/app/config.py`, `backend/app/main.py`, `run_offline.ps1` | 
| K38 | M | **Windows: CSS served as `application/x-css` → page unstyled.** Found by the user in the browser (the launcher run); `curl.exe -I` showed the wrong type. Not caught earlier because 10a's checks were login / no-error only (no visual check, browser E2E not run). **FIXED** (types pinned in `core/spa.py`); fix **confirmed on the user's PC** (`cc880d2`: launcher on port 8000, CSS shows). | `backend/app/core/spa.py`, `backend/tests/test_spa_mime.py` |
| K39 | **H** | **No working schema-migration path in the new repo — and the old revision history was never a real baseline.** (1) The old Flask `migrations/env.py` (in `billing_app_full`, not in this repo) imports `flask.current_app` (L4) and `current_app.extensions['migrate']`, so it only runs through `flask db ...`. (2) The 3 old revisions are NOT a history from empty: `5b82d5b4ae73` only does `alter_column` (TIMESTAMP → timezone-aware) + one `add_column` (`payment_splits`) — 0 `create_table` (grep); `8f3c1a9d2b41` adds medical-invoice columns; `c1a7e9f4d2b6` creates only `product_batches` + `purchase_returns`. No revision creates the other 22 of the 24 model tables (the 3 revisions create only `product_batches` + `purchase_returns`); the real schema came from `create_all` in the old `seed.py`. `billing_app_full/MIGRATION_BASELINE.md` describes exactly this problem and a baseline generator (`scripts/generate_baseline_migration.ps1` / `.sh`, `flask db`), but the snapshot has no baseline revision, so `upgrade head` on an empty DB cannot work. (3) This repo has `alembic>=1.13` in `backend/requirements.txt` but no `alembic.ini` / `env.py` / `versions/`; `backend/scripts/seed.py` only runs `Base.metadata.create_all` (docstring: never drops or alters existing tables); tests build the schema with `create_all`. So a model change on an existing database has no tested way to reach it. **Static check only (grep):** the columns added by the 3 revisions (`payment_splits`, `hsn_code`, `pack_size`, `mfg_code`, `latest_batch_no`, `latest_expiry_date`, `batch_no`, `expiry_date`, `free_qty`, `discount_percent`, `gst_percent`, `mrp`, `batch_id`) all appear in `backend/app/models`, and `product_batches` / `purchase_returns` are models; types / constraints / indexes NOT compared (no sqlalchemy / alembic in the assistant sandbox, `check_models` not run — it compares names only). **Built (Step 11a, pushed as `805e084` with 10d): Option A scaffolding + baseline `0001_baseline.py` — see §8.1. User machine (2026-10-16): `generate_baseline.ps1` ran (`revision --autogenerate`, `upgrade head`, `check` = "No new upgrade operations detected", scratch SQLite, 24 tables, no real DB). Assistant (file read only): `0001` has 24 `create_table` + 24 `drop_table`, same names as the 24 models, FK order ok both ways; types / Postgres UNVERIFIED.** Plan: Option A = ONE new baseline revision generated from the current models (the 3 old revisions are retired, not copied), plus `backend/alembic.ini` + `alembic/env.py` (`Base.metadata`, URL from `settings.database_url`, no new dependency). Existing DB: read-only checks first (`python -m scripts.check_models`, `SELECT * FROM alembic_version`, `alembic check`), then a single `alembic stamp` (the only DB write). Fresh DB: `alembic upgrade head`. A drift test (upgrade head on SQLite vs `Base.metadata`) guards future model changes. Still open (not reported by the user): `pytest tests/test_migrations.py` result, `check_models`, `alembic current`, `alembic check` on Postgres, real data in the existing DB?; nothing was stamped. `seed.py` unchanged. | `billing_app_full/migrations/env.py` (L4), `billing_app_full/migrations/versions/*`, `billing_app_full/MIGRATION_BASELINE.md`, `backend/requirements.txt`, `backend/scripts/seed.py`, `backend/scripts/check_models.py` |
| K40 | M | **Database per client is not how the code works (user's decision 2026-10-17: build it last, as a separate step).** Today there is ONE database; every tenant table carries `client_id` (FK `clients.id`) and every query goes through `TenantScope`. A database per client means: a master DB (`clients`, super admins, plans, sales executives, platform logs) + one DB per client (products, suppliers, manufacturers, purchases, sales, roles, users …); `client_id` FKs cannot cross databases; the engine / session has to be chosen per request after login; creating a client has to create + seed a database; every Alembic revision (0003 too) has to run on every client DB; backup / restore per DB; the ~1400-test fixtures change; with many clients, one pool per DB (PgBouncer, see tracker 10c+). New tables written meanwhile (`manufacturers`) copy the `suppliers` pattern, so they move with the rest. **Plan first, then the user's OK, then code.** |

## 11. Migration status (Flask → FastAPI / React) — synced with `MIGRATION_TRACKER.md` (updated 2026-10-11, Steps 4f–4h + 7b / 7c / 8b)

| Phase | Step | Status | Verified how |
|---|---|---|---|
| 1 Foundation | 1a–1e config / database / main / healthz / pytest | ✅ | pytest 7 → part of the 60 passed |
| | 2a–2c models (24 tables) | ✅ | diff vs Flask models; `test_models.py`; `check_models` run by the user 2026-10-10 against their configured DB: `Mappers OK`, 24 model tables vs 25 DB tables, `No differences found.` (25th table unnamed — probably `alembic_version`, UNVERIFIED) |
| | 2d Alembic for new backend | ⬜ | — |
| | **3a–3g core auth** (session, auth, deps, tenancy, audit, provisioning, CSRF, rate limit, seed, backfill) | ✅ | 53 new tests, mutation check, uvicorn smoke run, old Flask bcrypt hash verified, prod guard verified. **Not run on Postgres / Redis** |
| 2 Client API | **4a** auth router (login / support-handoff / logout) | ✅ | 27 tests **passed** (run in the 4b session, SQLite); not run on Postgres |
| | **4b** settings router (`GET`/`POST /api/settings`) | ✅ | 23 tests passed (SQLite) + mutation check + real uvicorn/curl smoke (CSRF on); not run on Postgres / PowerShell |
| | **4c** suppliers router (5 routes) | ✅ | 40 tests **passed** (user run, SQLite); not run on Postgres |
| | **4d** products router (7 routes) | ✅ | 64 tests **passed** (user run, SQLite; total 214) + a differential run of `_validate_product` vs Flask (20,336 inputs, 0 differences); not run on Postgres |
| | **4e** purchases router (3 routes) + `core/batches.py` | ✅ code · ⚠️ tests **not run** | 111 test items written, **NOT run** (no network in the sandbox; expected total 325 UNVERIFIED) + differential runs vs Flask (20,257 + 15,000 cases, 0 differences); not run on Postgres |
| | **4f–4h** batches / expiring stock / purchase returns (5 routes) — **done by GitHub Copilot** | ✅ code · detail **UNVERIFIED** | Routes: `GET /api/products/{pid}/batches` — `routers/batches.py:get_product_batches`; `GET /api/reports/expiring-stock` — `routers/reports.py:expiring_stock_report`; `GET /api/purchase-returns` — `routers/purchase_returns.py:list_purchase_returns`; `POST /api/purchase-returns` — `add_purchase_return`; `PUT /api/purchase-returns/{rid}` — `update_purchase_return`. Tests pass on the user's machine (count not given; tracker §0 has a venv rerun of 344). Claude read-check only: D20 audit-before-commit and `TenantScope` use confirmed in code |
| | **4i–4j** billing core + sales read (4 routes) → `routers/sales.py` | ✅ verified on the user's machine 2026-10-13 (pytest + uvicorn, no error, counts not given) | 42 test functions written (earlier sandbox: only `py_compile`; K4 lock (D25) **UNVERIFIED on Postgres** |
| | **4k–4q** refunds (+D13) / payments / customers / drafts / dashboard / reports / export-backup (14 routes) | ✅ verified on the user's machine (run on `e953889`, pytest + frontend, no error; counts not given) | 63 test functions; Postgres locks / `to_char` / `date(sale_date)` / backup-import cascade **NOT run** |
| | **4r** audit logs · **5a** employees · **5b** roles (13 routes, D26) | ✅ verified on the user's machine (run on `e792896`, pytest, no error; counts not given) | 147 test items also passed in the assistant sandbox, mutation check 7/7, K32 reproduced + fixed on real PostgreSQL 16; **Postgres on the user's machine / Redis NOT run** |
| 3 Admin API | **6a** Sales Executive portal (12 routes ← 10 Flask rows) → `routers/sales_exec.py` | ✅ code + tests (assistant sandbox) · user's machine NOT run | 235 test items pass (SQLite), mutation 17/17, uvicorn + curl smoke (CSRF on); old suite not re-run; Postgres / Redis NOT run |
| | **6b-1** Super Admin auth + dashboard + clients (16 routes ← 14 Flask rows) → `routers/superadmin.py` | ✅ code + tests written · **tests NOT run** | 118 test functions written, `py_compile` only (no pytest / fastapi in the sandbox, pip offline); no mutation check, no smoke; K34 delete = UNVERIFIED on Postgres; user's machine NOT run |
| | **6b-2** sales-exec CRUD + login-as + support-return + force-logout + broadcasts + logs (12 routes ← 10 Flask rows) → `routers/superadmin.py` | ✅ code + tests written · **tests NOT run** | 128 test functions written, `py_compile` + AST checks only (no pytest / fastapi / sqlalchemy in the sandbox, pip offline); no mutation check, no smoke; K35; user's machine NOT run |
| 4 React foundation | 7a scaffold ✅ (typecheck + build verified in the 7a session) · 7b auth context + client guards ✅ code · 7c layout ✅ code | ⚠️ not run | `GET /api/auth/me` + 4 tests and all new frontend files: **no typecheck, build, pytest or browser run** (offline sandbox); TS syntax-transpile only (0 diagnostics) |
| 5 Client UI | 8a partial map ✅ · 8b login ✅ code · **8c settings ✅ code · 8d suppliers ✅ code · 8e products ✅ code · 8f purchases (manual) ✅ code · 8g expiry + supplier returns ✅ code** · 8h–8m ⬜ | ⚠️ typecheck + build OK + mocked-API browser smoke (assistant sandbox); real backend / user machine not run | 8a map lives in tracker §3 (screens with a built backend only); OCR + voice billing deferred |
| | **8h–8l** Billing / Sales / Ledger / Drafts / Dashboard + reports + backup UI (and 8c–8g) | ✅ verified on the user's machine (`typecheck` + `build` + browser on `e953889`, no error) | — |
| | **8m** Employees / Roles + permission grid / Audit Logs | ✅ verified on the user's machine (`typecheck` + `build` + browser on `e792896`, no error; counts not given) · also assistant sandbox: Playwright vs real backend + PostgreSQL 16 | Client portal UI is complete except purchases bulk / OCR (deferred) |
| 6 Admin UI | **9a** Super Admin portal (11 templates → `frontend/src/superadmin/`) | ✅ code · ✅ verified on the user's machine (`aa3963b`): `typecheck` + `build` + `/superadmin/login` + login-as round trip, no error | assistant sandbox (9b session): real `typecheck` + `build` OK, login-as round trip passed vs SQLite; (original 9a session: stub-typings `tsc` only); Postgres NOT run |
| | **9b** Sales Executive portal (7 templates → `frontend/src/sales/`) | ✅ code · ✅ verified on the user's machine (`aa3963b`): `typecheck` + `build` + `/sales/login`, no error | assistant sandbox: real `typecheck` + `build` OK; Playwright (21 checks) vs uvicorn + SQLite OK; Postgres NOT run |
| 7 Cutover | **10a** FastAPI serves `frontend/dist` + CSP | ✅ code · ✅ verified on the user's machine (`aa3963b`): `build`, uvicorn alone (client login, `/sales/login`, `/superadmin/login`, login-as round trip), `pytest tests/test_spa.py` (counts not given), no error | assistant sandbox: full pytest 1431 passed, build + Playwright vs uvicorn OK; Postgres / Redis / production mode NOT run |
| | **10b** `Procfile` + offline launcher (D30) | ✅ code | assistant sandbox: `tests/test_deploy_files.py` 8 passed; Procfile command run with `sh` (4 processes, `/healthz`, SPA shell); **`run_offline.ps1` / `.bat` NOT run (no PowerShell)**; real platform, Postgres, Redis NOT run; K36 / K37 / A95–A97 open |
| | **10c** E2E (3 portals, tenant isolation, expired read-only, force-logout, support handoff) | ✅ code (tests) | assistant sandbox: `test_e2e_portals.py` 8 passed, full suite 1447 passed, live runner 7/7 on uvicorn + PostgreSQL 16 (x2), mutation-checked; **browser E2E, Windows, platform, Redis NOT run** |
| | 10d, **10c+** (load test, tracker line added in 4c) | ⬜ | — |
| 8 Config section (D31 / D32 / D33) | **Phase 1** `manufacturers` table + `0003` + `/api/manufacturers` + products fields / unique name / `import-codes` | ✅ verified on the user's machine (`b838c9b`): `upgrade_0003.ps1`, `alembic current`, `alembic check`, `pytest tests/test_models.py tests/test_migrations.py tests/test_client_products.py -q` ok (counts not given) | the new router itself was not covered by any test until Phase 3 |
| | **Phase 2** Config page (Manufacturers / Stockists / Medicines), `TypeAhead`, Bill Entry type-ahead | ✅ verified on the user's machine (`0baeb7b`): `typecheck`, `build`, browser: 3 pills, Medicines edit keeps stock / supplier, Bill Entry pick + Enter, import button | everything else on those screens not reported (§7.2b) |
| | **Phase 3** tests + docs (no feature) | ✅ written · ⚠️ **NOT run** | `test_client_manufacturers.py` (58 fn), `test_client_products_config.py` (33 fn), `scripts/mutation_d31.py` (31 mutations); sandbox: `py_compile`, AST checks, `--check` only |

Endpoints migrated: **29 of 92 (25 through 4h + the 4 routes of 4i–4j; the older count text below is the 4h-era breakdown)**; earlier: **25 of 92 Flask route rows** (20 through 4e + the 5 routes of 4f–4h, counted from the router files; `GET /api/auth/me` has no Flask row and is not counted) (48 client portal + 10 staff/roles + 10 sales + 24 super admin, counted from the AST in §5.0; the 25 = login, support-handoff, logout (4a), `GET`/`POST /api/settings` (4b) — tests passed on SQLite; the 5 supplier routes (4c) and the 7 product routes (4d) — tests passed on SQLite (214 passed); the 3 purchase routes (4e) — code + tests written, **tests not run**; FastAPI-only: `GET /healthz`.
Update 2026-10-15 #5: Step 9a adds the Super Admin React screens (no backend change, no route count change). Frontend = client portal 8a–8m + Super Admin 9a; Update 2026-10-15 #6: Step 9b adds the Sales Executive React screens (no backend change). Frontend = client portal 8a–8m + Super Admin 9a + Sales 9b; Phase 6 UI complete (user machine not verified).

Update 2026-10-14 #4: Step 6b-2 adds 12 FastAPI routes (same `/api/superadmin/*` router) covering the remaining 10 Flask superadmin route rows (L361-L589) → FastAPI routes = 56 client + 12 sales-exec + 28 super-admin = **96**; the Flask denominator (92) was not re-counted (the FastAPI total exceeds it because `/me`, `/clients/new` and the detail GETs have no Flask row). Decisions: **D29** added (default); K35 / A70–A77 new; K34 stays 409.
Update 2026-10-14 #3: Step 6b-1 adds 16 FastAPI routes (`/api/superadmin/*`) covering 14 Flask superadmin route rows (L55-L360; `GET /me` and `GET /clients/new` / the edit form's GET have no separate Flask row) → FastAPI routes = 56 client + 12 sales-exec + 16 super-admin = **84**; the Flask denominator (92) was not re-counted. Decisions: **D28** added (default); K34 / A61–A69 new.
Update 2026-10-14 #2: Step 6a adds 12 FastAPI routes (`/api/sales-exec/*`) covering all 10 Flask sales route rows → FastAPI routes = 56 client + 12 sales-exec = **68**; the Flask denominator (92) was not re-counted. Decisions: **D27** added (default); K33 / A53–A60 new.
Update 2026-10-14: counted from the router files, FastAPI client routes = 29 (through 4j) + 14 (4k–4q) + 13 (4r: 1, 5a: 6, 5b: 6) = **56**; the Flask route-row denominator (92) was not re-counted. Decisions: **D26** added (default); K31 / K32 new.
Decisions: **D13** (refund restores batch qty) and **D14** (foreign-id delete → 404) decided 2026-10-10 (D14 built in 4d, D13 comes with 4k); D16–D19 (Step 4a), **D20** (audit row before commit, Step 4b; applied again in 4e), **D21** (suppliers kept 1:1, Step 4c), **D22** (products kept 1:1, Step 4d — the owner answered "keep the default" on its 3 questions, 2026-10-11) and **D23** (purchases kept 1:1, Step 4e) are defaults I chose, waiting for your OK (tracker §2); D16–D22 must not be changed without that OK.

---

## 12. Changelog
See the table at the top of this document (newest entry first).

---

## Appendix A — Mismatches (documentation / tracker / tests vs code)

| # | Where the claim is | Claim | What the code says | Source |
|---|---|---|---|---|
| A1 | `MIGRATION_TRACKER.md` §3 step 4k and §4 | refund restocks "batch-aware" | refund only increments `Product.stock_qty`; `ProductBatch` is never touched | `client/routes.py:api_refund_sale` (L1752) |
| A2 | tracker D1 / `config.py` comment | "8-hr absolute" session | cookie is re-issued every request → effectively sliding; **fixed** in FastAPI (D15) | `config.py` L62, `core/auth.py` |
| A3 | `tests/test_tenant_isolation.py::test_b_cannot_edit_or_delete_a_product_by_guessing_its_id` | foreign-id delete → 404 | endpoint returns 200 `{"success": true}` | `api_delete_product` L723; `.pytest_cache` lists the test as failed |
| A4 | tracker step 1c ("CSRF, limiter, cookie-name logic → 3f") | pending | done in Step 3f | `backend/app/main.py`, `core/*` |
| A5 | `backend/README.md` (before this update) | `pip install -r requirements.txt` only | tests need `requirements-dev.txt` | `backend/requirements-dev.txt` — README now fixed |
| A6 | `MIGRATION_README.md` / tracker 2c | "Runtime tests / React build not run in sandbox" | **Now run**: backend `pytest` 60 passed; `npm run typecheck` + `npm run build` OK | this session |
| A7 | tracker W3 | `run_offline.py`, Schedule H/H1/X, prescription, CGST/SGST absent from `billing_app_full` | re-confirmed by grep (no matches) | whole zip |
| A8 | `Config.EXPIRY_NOTIFY_DAYS` | subscription expiry notification thresholds | not used anywhere in `app/` | `config.py` L66 |
| A9 | `client/routes.py:backup_import` success message | "Backup restored (products & settings)" | also **deletes** sales/payments/purchases/drafts (not mentioned to the user) | `backup_import` (L1638) |
| A10 | Permission catalog | 47 permissions | 23 are never enforced (K8) | `grep permission_required` |
| A11 | The task text for this session | `MIGRATION_TRACKER.md` has a "section 7" with the commit-message format and a "section 8" for commit ids | The tracker in `repo_730c746.zip` ended at section 6; sections 7 and 8 did not exist. **Created now** (format is my proposal). | `MIGRATION_TRACKER.md` (`## 7`, `## 8`) |
| A12 | Tracker step 4a ("`POST /api/auth/login`, support-handoff, logout") and D5 ("`/api/*` JSON shapes 1:1") | the login routes can be ported 1:1 | Flask login is a **form** POST that answers with a redirect or an HTML page (`GET /login` renders `login.html`; support-handoff failure also renders it; logout redirects). A JSON contract had to be designed → D16–D18. | `client/routes.py:login` (L209), `consume_support_token` (L236), `logout` (L261) |
| A13 | §9.2 / §11 / `backend/README.md` / `MIGRATION_README.md` before the 4a update | "60 passed" | The Step-4a session could not run anything (no network) and wrote "87 expected, UNVERIFIED". **Resolved 2026-10-10 (4b session):** `pytest` = 87 passed, then 110 after Step 4b. | `pytest` run, 4b session |
| A14 | `backend/app/models/platform.py:SupportHandoff.is_expired` (and the identical Flask code, `billing_app_full/app/models/platform.py` L170) | `(_now() - created_at)` always works | Subtracts an aware datetime from `created_at`; SQLite returns **naive** datetimes for `DateTime(timezone=True)` → `TypeError` in tests; Postgres returns aware ones, so production was fine. Fixed in the new backend (`_age_seconds`, D19). Based on SQLAlchemy/SQLite behaviour — not reproduced here → UNVERIFIED. | `models/platform.py:_age_seconds` |
| A15 | `MIGRATION_TRACKER.md` §8 (before this run) | last pushed commit = `730c746`, Step 4a = "pending commit" | The user states the last pushed commit is `d6c5cc0`; `repo_d6c5cc0.zip`'s archive comment is `d6c5cc090dd9384ef651fac98c21c825d6df8bd4` and the zip contains Step 4a. Tracker §8 updated; that `d6c5cc0` *is* the Step-4a commit is taken from the attached `PROJECT_DOCS.md` + the zip content (no `.git` to confirm). | `MIGRATION_TRACKER.md` §8, `unzip -z` |
| A16 | K17 in this document (before this run) | update / delete / refund / payment / return / purchase / settings "do log" | They call `log_tenant_action` only after `commit()`, so the rows are not saved (K23). | `client/routes.py` L381 … L1881 |
| A17 | The `PROJECT_DOCS.md` **inside** `repo_d6c5cc0.zip` vs the separately attached `PROJECT_DOCS.md` | same file | They differ in 3 places: the zip's copy still says "This session's code: pending commit" / "no commit yet" for Step 4a, the attached copy says `d6c5cc0`. The attached copy is newer and was used as the base. | `diff` of the two files |
| A18 | `MIGRATION_TRACKER.md` §3 step 4c | suppliers = Flask "473–554" | 473 and 554 are the first and last **decorator** lines; the delete handler ends at L568 and the `_sup` helper is at L571 (`def` lines: 474, 493, 506, 530, 556). `_sup` is also used by the backup export (L1617), which the range does not mention. | `client/routes.py` L473-L571, L1617 |
| A19 | §5.0 "test?" column (generated heuristic, first run) | `yes` for `GET /api/suppliers/<id>`, `PUT`, `DELETE` | A grep of the legacy `tests/` finds `/api/suppliers` only in `test_tenant_isolation.py:test_supplier_isolation` (POST create + GET list). Those three rows are now `no (A19)`. | `billing_app_full/tests/test_tenant_isolation.py` L50-L57 |
| A20 | `MIGRATION_TRACKER.md` §8 (before this run) | Step 4b = "pending commit" | The user states the last pushed commit is `bef0280`; the archive comment of `repo_bef0280.zip` is `bef02807cf9c1af48db2030e793a0275add7542a` and the zip contains Step 4b. Tracker §8 updated; that `bef0280` *is* the Step-4b commit comes from the user + zip content (no `.git` to confirm). | `MIGRATION_TRACKER.md` §8, `unzip -z` |
| A21 | The task text ("audit row of **every** mutation before commit", D20) | every supplier mutation gets an audit row | Flask never logs supplier **creation** (K17), so only `supplier.edit` / `supplier.delete` have a row to move before the commit. Adding `supplier.create` would be new behaviour, so it was **not** added (D21 default; your call). | `client/routes.py:api_add_supplier` (L506), `routers/suppliers.py:add_supplier` |
| A22 | Changelog rows of this document (4b: "pending commit", 4c: "pending commit") | the Step-4b / Step-4c code was never committed | The tracker §8 (user-given) records `bef0280` = Step 4b and `952efb2` = Step 4c; the zip comment of `repo_step4c.zip` is `952efb29fea29396e772b46dcc22c54da1cbcc6a` and the zip contains Step 4c. Rows corrected. That `952efb2` *is* the Step-4c commit comes from the user + zip content (no `.git` to confirm). | `MIGRATION_TRACKER.md` §8, `unzip -z` |
| A23 | The task text of this session | an updated `PROJECT_DOCS.md` was attached "in the zip only" | Confirmed: only two files were uploaded (`repo_step4c.zip`, `billing_app_full.zip`); `PROJECT_DOCS.md` exists once, inside `repo_step4c.zip`, so there was no second copy to `diff` (earlier sessions compared two copies, A17). | `/mnt/user-data/uploads` listing |
| A24 | §5 intro of this document (before this run) | "FastAPI currently exposes six" routes | Stale since Step 4c: after 4c it was 11 (`/healthz` + 3 auth + 2 settings + 5 suppliers), after 4d it is **18** (+ 7 products). Intro rewritten. | `backend/app/main.py:create_app` (`include_router` ×4) |
| A25 | Tracker D14 ("dusre shop ki id se product delete par 404") | only a *foreign* id changes | The scoped lookup cannot tell a foreign id from an id that does not exist, so **both** now answer 404 (Flask answered 200 for both). The legacy test only needs the foreign-id case. Recorded in tracker D22 / §5.7. | `routers/products.py:delete_product`, `client/routes.py:api_delete_product` (L723) |
| A26 | Tracker steps 4d / §0 ("Flask def lines 635–723", Phase-2 table "634–721") | the products section is L634–L723 | 634 and 721 are the first / last **decorator** lines, 635 and 723 the first / last route `def` lines; the handler ends at L737. The section also needs `_validate_product` (L581), `_prod` (L618) and the `generate_barcode` helper (L63), which the range does not mention, and `LOW_STOCK_THRESHOLD` (L50, now `core/shop.py`). | `client/routes.py` L50, L63, L581, L618, L634-L737 |
| A27 | `MIGRATION_TRACKER.md` §3 step 4e / §0 ("Flask decorators 740, 750, 830; defs 741, 752, 832") | the purchases section is these lines | The numbers are right (decorator lines 740 / 750 / 830, def lines 741 / 752 / 832), but the handlers end at L1045 and the response helper `_purch` is at **L1047** (after the bulk handler), `get_or_create_batch` at L88 and `round2` at L59 (used by the bulk route); none of them is in the range. | `client/routes.py` L59, L88, L740-L1066 |
| A28 | `MIGRATION_TRACKER.md` §8 (before this run) and the 4d Changelog row of this document | Step 4d = "pending commit" | The user states the last pushed commit is `529625d`. `repo_step4d.zip` has **no archive comment** (`unzip -z` prints nothing) and no `.git`, so unlike A15 / A20 / A22 the id could not be matched against the zip; Step 4d is recorded as `529625d` on the user's word plus the zip content (it contains `routers/products.py`). | `MIGRATION_TRACKER.md` §8, `unzip -z` |
| A29 | `MIGRATION_TRACKER.md` §0 ("Dhyan (1)") and §5.1 of this document (before this run) | `get_or_create_batch` also sets the product's `latest_batch_no` / `latest_expiry_date`; bulk / single request shapes "UNVERIFIED in detail" | The helper only creates / tops up the **batch** (L88-L130). `latest_batch_no` / `latest_expiry_date` / `hsn_code` are set by the two purchase handlers themselves (L814-L819, L1001-L1011). Request / response shapes are now documented in §5.8. Also §5.1 cited `Product(...) ~L967`: the product is created at L958-L959, L967 is its `low_stock_threshold` argument. | `client/routes.py` L88-L130, L813-L819, L958-L1011 |
| A30 | The task text of this session | the baseline `pytest` run (expected 214 passed) and the new tests will be attempted | `pip install` failed in the sandbox (`Name or service not known`; fastapi, sqlalchemy, pytest, httpx, starlette, pydantic, bcrypt, slowapi are not installed — only `itsdangerous` is). **Nothing of the pytest suite ran**, neither the 214 baseline nor the 111 new items. Verification was limited to `py_compile`, AST import checks and differential runs of the pure parts against the Flask source (§5.8). | sandbox, 4e session |
| A31 | §5.11 claim that purchase-return queries use row locks | `with_for_update()` protects concurrent changes in production | The route issues `with_for_update()` on the batch and product queries, but the tests ran on SQLite and did not verify PostgreSQL lock acquisition or concurrent-return behavior → **UNVERIFIED on PostgreSQL**. | `backend/app/routers/purchase_returns.py:add_purchase_return`; Flask `billing_app_full/app/client/routes.py:api_add_purchase_return` (L1150-L1197) |
| A32 | §7.2 of this document (before this run) | dev proxy `/api` + `/healthz` → `127.0.0.1:8000` | `frontend/vite.config.ts` targets `http://localhost:8000` (env `VITE_BACKEND_URL` overrides). Same port as `uvicorn app.main:app --port 8000`; `localhost` may resolve to IPv6 `::1` on some machines — **UNVERIFIED**, not changed | `frontend/vite.config.ts` L7 |
| A33 | The task text of this session (frontend session) | "Mere machine par pytest: `<N>` passed (4f-4h ke baad)" | The placeholder `<N>` was not filled in, so no user-machine count after 4f–4h is recorded. `MIGRATION_TRACKER.md` §0 already had a 344-passed venv rerun (author not stated); nothing else is claimed | task text; tracker §0 |
| A34 | Tracker D10 (SPA routes) | client SPA routes are only `/login`; `/sales/*` = Sales Executive portal | The client tab "Sales" cannot live at `/sales`; chosen `/sales-history` (and `/inventory`, `/billing`, `/ledger`, `/suppliers`, `/purchases`, `/reports`, `/employees`, `/audit-logs`, `/settings`) as **defaults, not a locked D-number** | `frontend/src/lib/nav.ts` |
| A35 | Legacy page vs. `frontend/package.json` | legacy navbar / tabs use Bootstrap Icons (`bi bi-…`) | Icons come from a CDN stylesheet (`index.html` L8); the React app has no icon package (a new dependency was not added without asking) → text labels only, so the look differs slightly | `index.html` L8, L117-L139; `frontend/package.json` |
| A36 | Legacy Reports tab (`index.html` L139, L449) | Expiry report visible to `reports.expiry` | The **tab** is shown only for `reports.daily` / `reports.monthly` / `reports.profit`; a user with only `reports.expiry` never sees the Expiry pill. Kept 1:1 in `lib/nav.ts` (decide in 8g whether to fix) | `index.html` L139, L449; `frontend/src/lib/nav.ts` |
| A37 | `MIGRATION_TRACKER.md` §3 8a map (8c row: "Modal ya page: 8c mein tay") and A34 (`/settings` among the default SPA routes) | Settings is a page / route | Legacy Settings is a modal over any tab; 8c keeps it a **modal** (opened from the navbar button), so there is **no `/settings` route** any more. `/settings` now falls to "Page not found" | `index.html` L760-L781; `frontend/src/App.tsx`, `lib/nav.ts` |
| A38 | Legacy Settings modal (`index.html` L770-L772) | Export / Import Backup work | Both call `/api/backup/*` (Step 4q, not built). The buttons are rendered (same perms) but disabled with a tooltip, so the layout stays 1:1 without a dead link | `frontend/src/layout/SettingsModal.tsx` |
| A39 | Legacy Suppliers actions (`index.html` L1854-L1855) | pencil / trash icon buttons | Bootstrap Icons are not bundled (A35) → text buttons `Edit` / `Delete` (with `title`); the `+ Add` label replaces the plus icon. Legacy also shows the table's "No suppliers yet." for an empty search result — kept | `frontend/src/pages/SuppliersPage.tsx` |
| A40 | Legacy product edit (`index.html` L1003-L1013) | edit form shows the product's values | `p[dbKey] ?? 0` fills **text** fields too, so a product with no brand / category / IMEI / barcode shows a literal `0`, and saving writes `"0"` back. The React form keeps empty text fields empty (numbers still default to 0). | `frontend/src/pages/ProductsPage.tsx:openEdit` |
| A41 | Legacy purchase autocomplete (`index.html` L1088-L1115) | picking a product sets the hidden id | Typing another name afterwards **keeps the old id**, so the purchase would go to the previously picked product. The React version clears the pick on any typing. | `frontend/src/ui/ProductAutocomplete.tsx` |
| A42 | Tracker 8a map row 8g ("Reports tab pill `expiry`") | Expiry is reachable like any pill | Legacy opens the Reports tab on **Daily** (and shows it even without `reports.daily`). Kept: the page opens on Daily, which is a stand-in until Step 4p, so Expiry needs one click. The dashboard shortcut `goToReportTab("expiry")` (L915) comes with 8l. | `frontend/src/pages/ReportsPage.tsx` |
| A43 | Legacy Inventory / Purchases / Returns buttons | icon buttons | Text labels (A35). Legacy `Scan Invoice (OCR)` is shown but disabled (deferred). `GET /api/products/{id}/batches` has **no** UI (legacy never calls it; batches view needs the owner's OK). | `frontend/src/pages/*` |
| A44 | Tracker row 4i ("row locks") / Flask `api_create_sale` | locks products + batches | Flask never locks the shop (`clients`) row, so the invoice number was unprotected (K4). Also Flask rolls back only in its blanket `except`; the port rolls back on 4xx too (same visible behaviour, releases the new K4 lock). | `routers/sales.py:create_sale` |
| A45 | Tracker 4k / D13 ("batch qty_remaining restock") | restore to the batch(es) sold from | `sale_items` stores only ONE `batch_no` (the first FEFO batch). A sale that drew from two batches therefore returns the whole refunded quantity to the first batch (and legacy `None`-batch units are lost from batches). Needs your call: store per-batch draw-down rows (schema change, D9) or accept. |
| A46 | Legacy refund modal | all qty 0 = nothing | Legacy sent `items: []` and the server then refunded the **whole sale** (`data.get("items") or <all lines>`). The React `InvoiceModal` refuses to send an empty list (toast). Backend unchanged (1:1). |
| A47 | Legacy Ledger search | case-insensitive | Legacy lower-cased the stored name but not the typed text, so capitals never matched; `LedgerPage` lower-cases the typed text. |
| A48 | Tracker 4p monthly report | works as Flask | Flask's `to_char` is Postgres-only; SQLite (tests) needs `strftime`. Postgres path is unchanged but the monthly test only exercises SQLite (UNVERIFIED on Postgres). |
| A49 | Tracker 5a / 5b ("list / new / edit / toggle-status / delete", "list / new / rename / delete / permissions") | Flask routes map 1:1 to JSON routes | Flask edit / rename / permissions were `GET`+`POST` form pages; JSON has `GET /api/employees/{id}` (the edit form's GET), `PUT` for edit / rename / permission save, `GET /api/roles/{id}/permissions` for the grid — 13 routes in total (§5.14). | `routers/employees.py`, `routers/roles.py` |
| A50 | Flask `employee_edit` | `status` defaults to `"active"` when not sent | Harmless with the HTML `<select>`, but for a JSON PUT it would silently re-activate an inactive employee; the port keeps the current status (D26) and rejects values other than active / inactive. | `employees.py` L123 vs `routers/employees.py:update_employee` |
| A51 | Legacy navbar (`index.html` L118-L119) vs Flask `audit_logs` | Audit Logs link is for `user_management.view` | The page itself is owner-only (`is_owner`), so a Manager with that permission sees the link and then "Only the shop owner can view audit logs.". Kept 1:1 in `lib/nav.ts`; the React page shows the same sentence without calling the API. | `client/routes.py` L332-L338, `lib/nav.ts` |
| A52 | Tracker §0 / 5a ("employees.py mein Flask ne already pehle log kiya hai (sahi)") | audit before commit is already right there | Confirmed in code (`flush` → `log_tenant_action` → `commit` in create; `log` → commit in edit / toggle / delete), so D20 needed no change in 5a / 5b. But Flask's plain `db.session.delete(employee)` is **not** safe on Postgres (K32). | `client/employees.py` L95-L96, L129-L130, L146-L147, L161-L163 (the delete) |
| A53 | Flask `sales/routes.py:_get_own_client_or_403` docstring ("structurally impossible" to see another executive's client) | Another executive's client cannot be reached | True for data (403, nothing returned), but `get_or_404` runs first, so an executive can tell whether an id exists (404 vs 403) and enumerate ids. Kept 1:1 (user said preserve the guard exactly). | `routers/sales_exec.py:_get_own_client_or_403` |
| A54 | Flask `send_credentials` message | Product text of this app | Says "Mobile Shop Manager" (W4 mobile-shop leftover) and tells the owner to use "Forgot password" — no such feature exists anywhere in Flask or FastAPI. The login URL now points at the SPA `/login` (D10) instead of Flask's `client.login`. | `sales/routes.py` L207-L212, `routers/sales_exec.py:send_credentials` |
| A55 | Flask `renew_subscription` docstring ("extends expiry … and records a Payment") | Payment reflects the renewal | Amount is always one `plan.price_monthly`, whatever `days` is (a 365-day renewal books one month of revenue / commission). Kept 1:1. | `sales/routes.py` L248-L257 |
| A56 | Tracker / Flask: Payment `status="paid"` | A paid payment means money received | Renew creates it on every call with no confirmation, so repeated renew calls stack expiry and commission (K33). Kept 1:1. | `routers/sales_exec.py:renew_subscription` |
| A57 | Flask dashboard vs commission page | Same commission figure | Dashboard = round(Σ raw amount × pct), counting every Payment status; commission page = round(Σ per-row rounded earned). Totals can differ by a paisa (test: three 0.04 payments at 10% → 0.01 vs 0.0). Kept 1:1. | `dashboard` (L79) vs `commission_detail` (L270) |
| A58 | Flask `assign_trial` ("moved to a N-day Trial") | Only trial assignment | Also sets `status="active"` unconditionally (re-activates a shop Super Admin suspended), accepts 0 / negative days (expiry in the past), and creates no Payment. Kept 1:1. | `sales/routes.py` L178-L181 |
| A59 | `SalesExecutive.last_login_at` column; Flask sales login | Login timestamp is maintained | Never written by the sales login (and no audit row); provisioning's `client.create` row has `actor_label` NULL for executives while the other sales rows carry the username. Kept 1:1. | `sales/routes.py:login` (L24), `core/provisioning.py` |
| A60 | Tracker 6a row ("login / logout, dashboard, clients new / detail / edit, assign-trial, send-credentials, renew, commission"); user's prompt ("poora JSON API") | 1 route per Flask page | Flask `new` / `edit` were GET+POST form pages: JSON = `GET /clients/new` (plans for the form), `POST /clients`, `PUT /clients/{id}` (the edit form's GET = `GET /clients/{id}`), plus a new `GET /me` → 12 routes for 10 Flask rows. No `plans` list in the detail answer (Flask passed it to the template but never rendered it). | §5.15, `routers/sales_exec.py` |
| A61 | Flask `client_list` (`q` search) | Plain text search | `ilike(f"%{q}%")` does not escape `%` / `_`, so `q=%` lists every client and `q=a_c` matches `abc`. Harmless for a Super Admin; kept 1:1. | §5.16, `routers/superadmin.py:client_list` |
| A62 | Flask `new_client` POST (the form's `<select>`s, `required` and date picker) | Only active plans / executives and a valid date can be submitted | The server checks none of it: inactive plan, inactive or non-existent sales executive, past expiry are accepted (an unknown executive id is a Postgres FK error → Flask 500 "Could not create client: …"; the port answers 400 `Invalid sales executive.`). Rest kept 1:1. | §5.16, D28 |
| A63 | Flask `edit_client` | Edits the shown fields | Full replace: an omitted email becomes NULL, omitted address / GST become `""` (A58 style). Never touches plan / status / expiry / executive. | §5.16 |
| A64 | Flask `change_client_plan` | "Change plan" | Accepts any plan (inactive, `Trial`, the same plan → logs `A -> A`); records no Payment and does not touch `is_trial`, expiry or status, so a paid plan with `is_trial = true` (or the Trial plan with `is_trial = false`) is possible; plan limits (`max_users`, …) apply immediately. | §5.16 |
| A65 | Flask `extend_subscription` comment ("Renewal reactivates automatically", sec 13) | Renewal reactivates the shop | Only status `expired` → `active`; a `suspended` shop stays suspended (deliberate). Records ONE `plan.price_monthly` Payment whatever `days` is (same as A55) and never clears `is_trial`; no row lock (K26 / K33 style). | §5.16 |
| A66 | Flask `convert_trial_to_paid` (the `<select>` hides the Trial plan) | Converts to a paid plan | Server accepts the Trial plan itself, 0 / negative days (the `or 30` only replaces an empty string), always sets `status = active` (re-activates a suspended shop) and records a `plan.price_monthly` Payment even for 0 days. | §5.16 |
| A67 | Flask `suspend_client` / `activate_client` | Suspend blocks the shop | Only the `status` flag changes: no session is killed (only `force_logout_after` does that, 6b-2) — client-portal writes are blocked by the live check in `require_client`. `activate` ignores the expiry date, so an active-but-expired shop stays read-only. | §5.16 |
| A68 | Flask `delete_client` comment ("cascades to TenantUser…; Role / Permission rows are cleaned up by FK cascade at the DB level once migrations add it") | Delete cleans everything | No foreign key has `ondelete` today and the audit row it writes points at the client → FK error on Postgres (K34). | §10.1 K34 |
| A69 | User's 6b-1 prompt ("login / logout, dashboard KPIs, clients list / new / detail / edit, …"); tracker 6b split ("6b-1 = 14 rows") | 1 route per Flask row | 14 Flask rows → 16 JSON routes: `new_client` / `edit_client` were GET+POST form pages (JSON = `GET /clients/new`, `POST /clients`, `PUT /clients/{id}`; the edit form's GET = `GET /clients/{id}`) and `GET /me` is new. Flask's `detail` also passed `plans`; the port returns it (Flask template used it for the change-plan / convert-trial `<select>`s). | §5.16, D28 |
| A70 | Flask `new_sales_exec` / `edit_sales_exec` HTML (`<input type="number" min="0">`) | Commission is never negative | `min=0` was browser-side only; the server accepts any number, so `-5` is stored (and 6a would then show negative earnings). Kept 1:1; NaN / Infinity are rejected (400, D29). | §5.17, `routers/superadmin.py:create_sales_exec` |
| A71 | Flask `edit_sales_exec` | Edit changes only what you touched | Full replace: the form always posted every field. Via JSON a partial PUT sets omitted `email` / `mobile` to NULL and omitted `commission_percent` to **0**. The SPA must always send all fields. Kept 1:1. | §5.17, `edit_sales_exec` |
| A72 | Flask sales-exec password handling | Same rules as client passwords | No minimum length (client reset-password needs 4); create hashes the raw value, edit strips it (a password with a trailing space cannot be re-typed identically after an edit). Kept 1:1. | `new_sales_exec`, `edit_sales_exec` |
| A73 | Flask flash "`'u'` deactivated — they can no longer log in." | Immediate logout | Only `is_active` changes. An already-issued sales cookie is not touched, but `require_sales_exec` re-checks `is_active` on every request, so it is dead on the next call (tested). Toggles are idempotent and always write an audit row. | `deactivate_sales_exec`, `core/deps.py` |
| A74 | Flask `login_as_client` | Only sensible shops / owners | No check of the owner's `status`, the shop's expiry or suspension; the owner is "the first `is_owner` row" with no `ORDER BY`. An inactive owner gets a client cookie that `require_client` rejects (403); an expired / suspended shop opens read-only. Kept 1:1. | `login_as_client` |
| A75 | Flask `consume_return_token` / `force_logout_client_users` | Strict single use / immediate logout | Return token: check-then-use without a row lock (two simultaneous GETs can both pass; harmless: two sessions for one admin). Force-logout compares `login_at` only, so it takes effect on the user's next request, and it also ends a Super Admin's own support-mode session for that shop. | `consume_return_token`, `force_logout_client_users` |
| A76 | Flask `consume_return_token` (flash + redirect to the login page) / `login_as_client` (redirect) | Same behaviour over JSON | A JSON API cannot redirect a fetch(): invalid return link = 403 JSON; login-as returns `{token, url}` and the SPA navigates (D29). The token consumer's URL was "not decided yet" in D18, now `GET /api/superadmin/support-return/{token}`. | §5.17, D18 / D29 |
| A77 | User's 6b-2 prompt ("sales-executive list / new / edit / toggle … → /api/superadmin/..."); tracker 6b split ("6b-2 = 10 rows") | 1 route per Flask row | 10 Flask rows → 12 JSON routes: `new_sales_exec` / `edit_sales_exec` / `broadcasts` were GET+POST pages (JSON: `POST /sales-executives`, `GET` + `PUT /sales-executives/{id}`, `GET` + `POST /broadcasts`; Flask's blank "new" form GET has no data, so no route); "toggle" = Flask's two routes `deactivate` + `activate`. | §5.17, D29 |
| A78 | Tracker §3 Phase 3 row 6b-2 ("user machine NAHI") vs tracker §0 (user's paste) | One consistent status | The row now carries the user's paste: `.venv` pytest = 295 passed, 1 failed (a wrong expectation in the test, fixed, fix not re-run). The paste had no command / file list: 296 items is far below any "full suite" expectation (841 after 6a plus the 6b-1 / 6b-2 items), so it was probably only the two Super Admin test files (118 + 128 functions) — **UNVERIFIED**. | tracker §0 / §3 |
| A79 | Flask `superadmin/*.html`: every page has its own navbar title ("Super Admin · Clients", "· {shop}") and a different button set | Same bar on every page | One shared shell (`SaLayout`): brand "Super Admin", Dashboard / Clients / Sales Executives / Broadcasts / Audit Logs (active one highlighted) + Logout; the client detail page shows the shop name as a heading; `document.title` is set per page. Legacy list pages also lacked a Dashboard button in places. | `superadmin/SuperAdminApp.tsx:SaLayout` |
| A80 | Flask `flash()` + redirect / re-render | Message on the next page, form values lost on a re-render | Success = toast with the server's `message` (list / detail refetch); errors on the forms (login, new / edit client, new / edit executive) = red alert above the form with the server text and the typed values kept; errors of buttons (suspend, delete, reset ...) = error toast. Lists show a "Loading…" row until the first answer (legacy had none). | `saHooks.ts:useSaAction`, `Sa*FormPage.tsx` |
| A81 | Flask `onsubmit="return confirm(...)"` | Same confirm texts | Kept 1:1 as `window.confirm` with the legacy sentences (delete client, login-as, force logout) — NOT the shared `ConfirmDeleteModal` of the client portal. Suspend / activate / deactivate have no confirm (legacy neither). | `saHooks.ts:confirmAction` |
| A82 | D18 (client logout returns `return_token`) — nothing in the SPA used it | The way back from support mode | `AuthContext.logout()` now resolves to the token and `AppLayout.onLogout` calls `window.location.assign("/api/superadmin/support-return/<token>")` (sets `sa_session`, 302 → `/superadmin/dashboard`). Touches two files of the already-verified client portal; no contract change. **UNVERIFIED end to end** (needs backend + browser: login-as → client portal → Logout → dashboard). | `auth/AuthContext.tsx:logout`, `layout/AppLayout.tsx:onLogout` |
| A83 | Flask `client_detail.html` "Change Plan" `<select>` lists ACTIVE plans only | Shows the client's current plan | If the client's plan is inactive it is not in the list; the HTML select then showed (and posted) the first option. React keeps that: the first plan is pre-selected, so pressing "Change" without touching the select moves the client to that plan. Same footgun as legacy, not fixed. **Decided (2026-10-15, user): 1:1.** | `SaClientDetailPage.tsx` (`planId` effect) |
| A84 | K35 / D29: broadcasts are only stored | "Broadcast sent." reaches clients | The screen works (form + last 50), but no client screen shows a broadcast and `audience` is never enforced. Kept as is (K35 default); the screen carries no warning text. | `SaBroadcastsPage.tsx`, tracker K35 |
| A85 | Root `AuthProvider` (client portal) | Only runs on client pages | It is mounted for the whole app, so every `/superadmin/*` page load also sends one `GET /api/auth/me` (answer 403 = anonymous, ignored). Harmless; the Super Admin portal has its own provider. | `main.tsx`, `SuperAdminApp.tsx` |
| A86 | Flask `send_credentials` = the response page of a POST (`render_template`) | The message page has its own URL | `/sales/clients/:id/credentials` is a route, but the data (the POST answer) travels in router state: opening / refreshing it directly shows "Open the client and press Prepare Message" and a link back. Every "Prepare Message" press is a new POST and writes one `client.send_credentials` audit row (as in Flask / D27). Message text unchanged ("Mobile Shop Manager", "Forgot password" — A53–A59 / K33). **Decided (2026-10-15, user): accept.** | `SalesClientDetailPage.tsx`, `SalesCredentialsPage.tsx` |
| A87 | Flask `sales/*.html`: no shared bar; every inner page has its own "← Dashboard" + Logout header, the dashboard only a Logout link at the bottom | Same | One `SalesLayout`: "← Dashboard" (left) + Logout (right) on inner pages; on the dashboard the left shows the executive's name and Logout is a top-right button (not a bottom link). The legacy bottom links — "« Back to Dashboard" (detail, commission) and "« Back" (edit) — are dropped (the header link replaces them); only the credentials page keeps "« Back" to the client. | `SalesApp.tsx` |
| A88 | Flask `flash()` + redirect; legacy `new_client.html` flashed errors on a re-render | Message on the next page | Success = toast with the server's `message` (renew / assign-trial / edit / create; refetch); errors on the new / edit form and the login = red alert above the form with typed values kept; errors of renew / assign-trial / prepare-message = error toast. | `salesHooks.ts`, `SalesClientFormPage.tsx` |
| A89 | D27 / A53: unknown id = 404 `Client not found.`, someone else's client = 403 `Access Denied` | Same | The detail and edit screens show the server's text in a yellow alert, so the id-existence oracle (A53) is visible in the UI exactly as in the API (kept 1:1, your call). | `SalesClientDetailPage.tsx`, `SalesClientFormPage.tsx` |
| A90 | Flask `<input type=number min=1>` on renew / assign-trial days | Server rule = form rule | `min=1` is only a browser hint (as in Flask). The server still accepts 0 / negative `days` for assign-trial (A53–A59 kept) and rejects `days <= 0` for renew (400 `Enter a valid number of days.`); the UI neither adds nor hides either rule. | `SalesClientDetailPage.tsx` |
| A91 | Flask dashboard / commission with no rows | Empty `<tbody>` on the dashboard, "No commission earned yet." on the commission page | The dashboard now shows "No clients yet." in an empty list (new text); the commission page keeps the legacy sentence. Also: A85 applies to `/sales/*` too (one extra `GET /api/auth/me` per page load, 403 ignored); an executive session that expires mid-use shows an error toast ("Access Denied") until a reload, because `["sales","me"]` is cached forever (same as Super Admin). | `SalesDashboardPage.tsx`, `SalesAuth.tsx` |
| A92 | Tracker 10a: "CSP tighten (`unsafe-inline` hatana)" | No `unsafe-inline` anywhere | Removed from `script-src` and `style-src` for the app. `/api/docs` (Swagger UI, development / testing only, never in production) keeps it, otherwise the docs page breaks. `wasm-unsafe-eval` and `cdn.jsdelivr.net` stay (OCR / Tesseract, deferred). React sets inline styles through the CSSOM, which CSP does not block — verified in Chromium on the client portal tabs, Sales and Super Admin flows; screens that do not exist yet (OCR, voice) are unchecked. | `backend/app/main.py` (`_CSP`, `_CSP_DOCS`) |
| A93 | Tracker 10a: "FastAPI serves React dist (SPA fallback)" | A catch-all route | Done in the 404 handler instead, so API behaviour is unchanged (unknown `/api/...` = JSON 404; POST to an unknown path = 404 / 405, not the shell). Side effects: a GET to `/api/...`, `/healthz/...`, `/assets/...` or to a missing file with an extension (`/favicon.ico`, `*.map`) is a JSON 404, never `index.html`. The build has no favicon, so browsers log one 404 for `/favicon.ico`. | `backend/app/core/spa.py` |
| A94 | Old Flask: `/login`, `/superadmin/...`, `/sales/...` were server-rendered pages | Same URLs | They are now SPA routes served as `index.html` with status 200 (also for a non-existing client route such as `/nope`: the React app then shows its own "Page not found"; the HTTP status is 200, not 404). Not tested on Postgres / production mode; the `support-handoff` and `support-return` redirects (`/`, `/superadmin/dashboard`) land on the shell as expected (Playwright). **Decided (2026-10-15, user): accept.** | `backend/app/core/spa.py`, `frontend/src/App.tsx` |
| A95 | Tracker 10b: "`Procfile` / `wsgi.py` → uvicorn" | Both files replaced | The zip carries no `wsgi.py` (the Flask app lives in your repo root, outside the zip) and no old `Procfile`: the new root `Procfile` simply overwrites yours when unzipped; `wsgi.py` was **not touched** (Flask removal = 10d). The ASGI entry is `app.main:app`; no `wsgi.py` equivalent is needed. | `Procfile`, tracker §3 Phase 7 |
| A96 | Old Procfile line (`gunicorn … --timeout 120 --access-logfile - --error-logfile -`) | Same behaviour | uvicorn has no 120 s worker / request timeout (a hung request is not killed); access log goes to stdout and errors to stderr by default (same destination as `-`). 4 workers kept. DB pool ceiling unchanged: (5+10) x 4 = 60 connections (`10c+` sizing line untouched). | `Procfile`, `backend/app/config.py` |
| A97 | Cloud deploy with the new Procfile | Platform builds and starts the app | **Not handled by 10b:** a Heroku-style platform installs the root `requirements.txt` (the old Flask deps), not `backend/requirements.txt`, and `frontend/dist` is git-ignored, so the Procfile alone cannot serve the UI (without `dist` the app runs API-only, 10a). Nothing in root `requirements.txt` / build settings was changed. **Your call** how the platform builds (backend deps + `npm ci && npm run build`). | `Procfile`, `.gitignore`, `backend/requirements.txt` |
| A98 | Tracker 10c (expired-shop E2E) | Expiry can be set to the past from the API | Super Admin `POST /clients` accepts a `subscription_expiry` in the past (that is how the E2E makes an already-expired shop) and `PUT /clients/{id}` ignores `subscription_expiry` (only `extend-subscription` changes it). Both match Flask (`create_client_with_owner` has no date check; `superadmin.edit_client` never touches expiry — grep). Not changed. | `backend/app/routers/superadmin.py`, `scripts/e2e_flows.py` |
| A99 | A95 + tracker 10b / 10d: "the Flask app lives in your repo root, outside the zip"; "10d = remove old Flask code" | Flask files (`wsgi.py`, `app/`, `config.py`, root `requirements.txt`, `migrations/`) are tracked in the repo | User's `git ls-files` (repo root, 2026-10-16) lists none of them: the repo root has only `.gitattributes`, `.gitignore`, `MIGRATION_README.md`, `MIGRATION_TRACKER.md`, `PROJECT_DOCS.md`, `Procfile`, `msg.txt`, `run_offline.bat`, `run_offline.ps1` plus `backend/` and `frontend/`. The old Flask app is a separate local `billing_app_full`. So 10d had nothing to `git rm` (docs only), and A97's "root `requirements.txt` = old Flask deps" does not apply to this repo (the repo has no root `requirements.txt` at all; a Heroku-style platform would still need to be told to install `backend/requirements.txt` — A97 stays the user's call). Tracker text for 10b / 10d earlier assumed the opposite. | tracker 10d, A95, A97 |
| A100 | Config plan §2 ("permission catalog: not found by grep in non-test code") | the catalog is not in the code | It is: `Permission.seed_defaults` in `app/models/tenant.py` (module / action list, idempotent). `inventory.view / add / edit / delete` and `supplier.*` exist; the user's Postgres `permissions` table has all eight. No catalog change was needed. |
| A101 | Config plan §2 / F2 / F7 (`mfg_code` in `products`, `product_batches`, `purchases`) | three tables carry `mfg_code` | Only `products` and `purchases` do. `product_batches` has `hsn_code` but **no `mfg_code`** (model + the user's Postgres error `column "mfg_code" does not exist`). `import-codes` therefore reads products + purchases. (The assistant also repeated the wrong claim once in chat before checking `ProductBatch`.) |
| A102 | Config plan F3 ("`_validate_product` + `_prod` mein `pack_size / mfg_code / hsn_code` optional jodna") | adding them to the validated dict is enough | `PUT` writes every key of that dict, so the Inventory page's PUT (does not send them) would blank all three, and the tests `…leaves_medical_fields_alone_1to1` / POST-without-them would fail. Built as a separate `_medical_fields` that applies only the keys present in the body. `_prod` already returned all three. |
| A103 | Config plan §5 risk 1 (only products tests break) | `PSHAPE`-type sets are the only exact-key tests | `tests/test_models.py` `EXPECTED_TABLES` is an exact table set (24) and breaks as soon as `manufacturers` exists → updated to 25. `test_migrations.py` derives tables from `Base.metadata` and needs no change (UNVERIFIED, not run). The product key-set test already contained the three fields (no change). |
| A104 | Config plan (silent) | backup / restore covers the shop's data | `/api/backup/export` + import list only settings, suppliers, products (+ the existing exclusions); `manufacturers` is neither exported nor wiped nor restored. **Decided in Phase 3 (D33, default — the prompt's choice field was left as the template text): the note stays, manufacturers are NOT added to backup / restore.** Two tests pin the current behaviour (export has no `manufacturers` key; import neither wipes nor restores them). To include them later: export them in `backup_export`, wipe + restore in `backup_import` (`routers/export.py`) and change those two tests. |
| A105 | Tracker 2026-10-16 #10 and 2026-10-17 #11 (both 'pending commit') | each has its own commit | The user gave one id, `7f4474e` ("Bill Entry + 0002 + docs"); both rows were pointed at it. That #10 (K39 count fix) is inside the same commit is an assumption — check `git log` / `git show --stat 7f4474e`. |
| A106 | Config plan F-b / user prompt ("type-ahead" in Bill Entry) | Bill Entry already suggests names | It used a native `<datalist>` (browser "contains" popup, no pack / mfg hint) and linked / pre-filled only on an EXACT name match; the Mfg cell was plain text and no screen read `/api/manufacturers`. Replaced by `ui/TypeAhead.tsx` (prefix match, fixed-position list). | `pages/PurchaseBillForm.tsx` (before: `datalist#billProducts`, `onField`) |
| A107 | `products.py` docstring ("`mfg_code` is stored as typed, NOT upper-cased") vs `manufacturers.code` (always UPPER) | the same code string identifies both | A product / bill saved earlier as `ale` does not equal the manufacturer `ALE`. Type-ahead matches case-insensitively; Bill Entry and the Medicines pane now SEND the code upper-cased. Old lower-case values already in `products` / `purchases` are not rewritten; `import-codes` upper-cases them when it creates manufacturers. | `routers/products.py` `_medical_fields`, `import_manufacturer_codes`; `routers/manufacturers.py` `_validate` |
| A108 | Config plan (Medicines pane search) | `GET /api/products?q=` can search a medicine by pack / mfg | It only looks at name, brand, category, IMEI, barcode (`list_products`). The Medicines pane filters the cached full list in the browser (name, pack, mfg, barcode, brand). No backend change. | `routers/products.py` `list_products`; `pages/MedicinesPane.tsx` |
| A109 | Config plan (Medicines pane) | there is no other place to edit a medicine | `/inventory` (`ProductsPage`) still edits the same rows (brand, category, IMEI, barcode, stock, supplier …) and was left as is, so a product now has two edit screens. The Medicines `PUT` therefore sends the whole product back (backend `PUT` rewrites every legacy field — A102); HSN stays untouched (never sent). | `pages/ProductsPage.tsx`, `pages/MedicinesPane.tsx` `onSave` |
| A110 | Tracker D31 / Q1 ("`inventory.*` permission") | one permission gates the whole Config section | Config tab shows for ANY of `inventory.view` / `supplier.view`; Stockists keeps the `supplier.*` permissions it always had, Manufacturers + Medicines use `inventory.*`. The user asked for the tab to be the LAST one in the nav (after Reports). | `lib/nav.ts`, `pages/ConfigPage.tsx` |
| A111 | Task text ("plan config_plan.md §6 / F-a / F-b") | the plan file is in the inputs | `config_plan.md` is neither in `repo_b838c9b.zip` nor attached (only mentioned in `routers/products.py` and the tracker). This session was compared against D31, A100–A105 and the user's prompt text; any detail that only lives in the plan may differ. | `MIGRATION_TRACKER.md` D31 / D32 |
| A112 | Phase 3 prompt ("§8 ki 'pending commit' row ko `<ID>` se badal") | `MIGRATION_TRACKER.md` §8 has a pending row for the Phase 2 session | It had none: Phase 2 (#13) existed only in §0 and the Done log (the #13 note said so). Added a new §8 row `0baeb7b`; the PROJECT_DOCS changelog #15 'pending commit' → `0baeb7b`. | tracker §0 / §5 / §8 |
| A113 | Phase 3 prompt ("A107 `<default / ...>`", "A109 `<default / ...>`", "A104 `<default (note rehne do) / backup mein jodo>`") | three decisions were made | The three choice fields still held the template text, so no explicit choice exists → defaults taken: A107 = Bill Entry / Medicines send UPPER (products API keeps 'as typed'), A109 = `/inventory` and Medicines both stay, A104 = backup does not include manufacturers. Recorded as tracker D33 (default); tell me if one should change. | tracker D33 |
| A114 | Phase 3 prompt (file names, "D31 ke mutation checks") | `test_manufacturers.py`, new parts appended to the products tests, mutation checks run | Named `tests/test_client_manufacturers.py` (the repo's `test_client_<router>.py` pattern). The products tests are in a NEW file `tests/test_client_products_config.py`; `tests/test_client_products.py` (passed on the user's machine) was not touched. The mutation checks could not be run (no pytest in the sandbox): delivered as `scripts/mutation_d31.py` for the user's machine; only its `--check` mode ran. | `backend/tests/`, `backend/scripts/mutation_d31.py` |
| A115 | §5.18 vs §5.7b (two ways to create a manufacturer) | the same empty-value rule | `POST /api/manufacturers` stores `""` for an omitted contact / mobile / address / GST / notes (`_text`), `POST /api/products/import-codes` creates rows with those columns NULL (API answers `""` vs `null`). Harmless for the UI (both blank); left as is, the tests pin only `code` / `name` of imported rows. | `routers/manufacturers.py:_text`, `routers/products.py:import_manufacturer_codes` |
| A116 | PROJECT_DOCS §3 intro and §9.2 (`test_models.py` row) | 24 tables | Stale since `manufacturers` (A103): 25 tables. Both corrected. The 24 in K39 / the `0001` baseline text is historical and stays (`0001` really creates 24; `0003` adds the 25th). | `backend/tests/test_models.py` `EXPECTED_TABLES` |
