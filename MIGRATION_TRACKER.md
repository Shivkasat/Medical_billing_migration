# MIGRATION_TRACKER — Flask → FastAPI + React

> **Resume rule:** naye session mein sirf yeh file (aur zaroorat ho toh `billing_app_full.zip`) do aur bolo "continue".
> Claude "Current step" se aage badhega. Har step ke baad yeh file update hoti hai.

Legend: ✅ done · 🔄 in progress · ⬜ todo · ⚠️ needs your attention / decision

---

## 0. Current step

**Session (2026-10-13, pending commit): Backend 4k–4q + Frontend 8h–8l, ek session mein (backend + screen saath).** **Pehle step:** 4i + 4j (`5ea8991`) par user ne pytest + uvicorn chalaya, koi error nahi (counts nahi diye) → "verified, user ke machine par" sirf wahi, §8 row `5ea8991`; 8c–8g user-machine par ab bhi unverified. **Backend (code + tests, NOT run):** 4k refunds + **D13** (`routers/refunds.py`; batch restock = batch named on the sale line; lock order clients→products→batches; D20 audit), 4l payments, 4m customers + ledger, 4n drafts, 4o dashboard, 4p reports (daily / monthly / profit / low-stock / valuation, in `routers/reports.py`), 4q CSV export + backup export / import (`routers/export.py`); tests `test_client_refunds_payments.py` (29 fn), `test_client_customers_drafts.py` (16), `test_client_dashboard_reports_export.py` (18). **Frontend (syntax-transpile only, typecheck / build NAHI chala):** 8h Billing / POS + invoice print (`BillingPage`, `InvoiceModal`; Tile Mode, barcode, split / due, Hold + Drafts, Repeat built; **voice button disabled**), 8i `SalesPage` (+ refund / payments), 8j `LedgerPage`, 8k drafts (inside Billing), 8l `DashboardPage` + `SalesReportPanes` + Settings backup export / import. **NAHI chala:** pytest (sandbox mein pip / npm packages nahi), Postgres, `npm run typecheck`, `npm run build`, browser, uvicorn. **Naye findings:** K29 (2 refunds same day, REF number collide → 500 — 1:1 rakha, tera call), K30 (backup import vs batches), A45–A48. **Baaki (nahi bana):** 4r audit logs, 5a employees, 5b roles, 8m screens, 8c–8l ka asli verify. **Next → 4r + 5a + 5b + 8m**, phir verify (pytest → typecheck → build → browser).
**Backend session (2026-10-13, pushed as `5ea8991`): Step 4i (billing core) + Step 4j (sales read).** NEW: `backend/app/routers/sales.py` (`GET /api/billing/new-invoice-no`, `POST /api/sales`, `GET /api/sales`, `GET /api/sales/{sid}`), `backend/app/core/billing.py` (`generate_invoice_no`, `round2`, `_sale`, `_sitem`, `_spay`), `core/batches.py:consume_batches_fefo`, `main.py` wiring, `tests/test_client_sales.py` (42 test functions). **K4 (invoice-number race) = D25:** `POST /api/sales` ab shop ki `clients` row `FOR UPDATE` lock karta hai invoice number padhne se pehle (lock order clients → products → batches). **NOT run:** pytest — sandbox mein `pip install` fail (`Name or service not known`), isliye naye 42 tests aur 344 baseline **dono nahi chale** (expected total 344 + 42 = 386 UNVERIFIED, test items parametrize se zyada bhi ho sakte hain). Postgres lock behaviour / concurrent-bill test **nahi** chala (SQLite `FOR UPDATE` ignore karta hai; test sirf lock-order pakadta hai). Sandbox verify: `py_compile` OK, duplicate test names nahi. **Pehle step (verify):** user ka paste phir khaali (`<N>`, `<errors>`, `<ok/errors>`, `<kaam kiya / kya toota>`) → fix karne ko koi error nahi, **"verified, user ke machine par" NAHI likha** (8c–8g ab bhi unverified on user's machine). §8 ki pending row (8c–8g) ko last-pushed id `fffbd2f` se badla. **Next → Step 4k (refund + D13)**; baaki 4l–4r, phir frontend 8h (Billing / POS) jo ab 4i par unblocked hai.
**Verify (2026-10-11):** repo virtual environment se clean `pytest -q` = **344 passed**, one existing `StarletteDeprecationWarning` (SQLite in-memory). 4e expected baseline = 325; Steps 4f–4h add 19 tests, so 344 is the expected combined count. The first full-suite attempt was interrupted at 249; the clean rerun reached 100%. The 19 new tests also passed together. **Not run this session:** Postgres row-lock behavior, PowerShell/uvicorn smoke, Redis, and `check_models`; the last user `check_models` result remains the 2026-10-10 result above. The repo venv was required because system Python lacks `slowapi`.
**Frontend session #3 (2026-10-11, pending commit): 8e Products + 8f Purchases (manual form) + 8g Expiry / Supplier Returns, frontend only.** User ka paste phir khaali (`<ID>`, `<N>`, `<ok/errors>`) aur koi naya zip nahi → **"verified, user ke machine par" NAHI likha**, last-pushed-commit id tracker mein nahi daala (8c/8d wali row "pending commit" hi rahi). Assistant sandbox: `npm run typecheck` + `npm run build` OK, aur mocked-`/api` Playwright smoke (products add / Auto barcode / edit / delete, purchase save, expiry Return, Settings) pass — asli backend / user machine par nahi. **Next frontend → 8h Billing / POS blocked on backend 4i**; frontend ke liye ab sirf backend-ready kuch nahi bacha (batches view optional = tera OK chahiye) → **next = backend 4i**.
**Frontend session #2 (2026-10-11, pending commit): 8c Settings + 8d Suppliers screens, frontend only (backend untouched).** Pehle step: user ne `pytest` / `typecheck` / `build` / browser ke `<…>` placeholders khaali chhode → fix karne ko koi error nahi mila aur **"verified, user ke machine par" NAHI likha** (saboot nahi). Assistant ke sandbox mein `npm ci` + `npm run typecheck` + `npm run build` chale — **OK** (9c86af9 code par, aur 8c / 8d ke baad bhi). Browser smoke nahi hua; pytest nahi chala (backend nahi badla). **Next frontend → 8e Products** (backend 4d ✅); **next backend → 4i** (neeche).
**Frontend (2026-10-11, pushed as `9c86af9`):** 7b auth context + route guards (client portal), `GET /api/auth/me` (**D24**, +4 tests), 7c layout (navbar + 8 tabs, legacy labels), 8b login screen, 8a map (sirf built-backend screens, §3 Phase 5 ke neeche). **NOT run:** `npm install` fail (npm: `Exit handler never called`, node_modules adhoora) → `npm run typecheck` / `npm run build` **nahi chale**; `pip install` fail (`Name or service not known`) → naye 4 backend tests aur poora pytest **nahi chale** (expected 344 + 4 = 348, UNVERIFIED). Sirf TypeScript syntax-transpile check hua (0 diagnostics) — type errors ka koi saboot nahi. Browser / uvicorn smoke nahi. User ki machine par chalane ke commands: `frontend/README.md` + session ka PowerShell block.
**Next → Step 4i: billing core** (`GET /api/billing/new-invoice-no`, `POST /api/sales`; Flask `api_new_invoice_no` / `api_create_sale`, routes.py L1229 / L1238). **Steps 4f–4h complete:** 4f `GET /api/products/<int:pid>/batches` is login-only, tenant-scoped, filters empty batches unless `?all=1`, sorts expiry ascending / NULL last, and has no id tie-break (`api_get_product_batches` L1070-L1087; `_batch` L167); 4g `GET /api/reports/expiring-stock` preserves `reports.expiry`, the 90-day default and 1..730 clamp (`api_expiring_stock_report` L1092); 4h GET/POST/PUT purchase returns preserves the Flask contract except D20 moves both audit inserts before commit (`api_add_purchase_return` L1150-L1197; `api_update_purchase_return` L1204-L1223). PostgreSQL `with_for_update` behavior remains UNVERIFIED. D13 stays scheduled for 4k; D16–D22 remain unchanged. `10c+` load-test row is unchanged.

Last updated: 2026-10-13 (backend 4k–4q + frontend 8h–8l; before that backend: 4i + 4j; before that frontend session #3: 8e + 8f + 8g) · Done: Step 0, Step 1 (+pytest), Step 2a–2c (models), Step 3a–3g (core auth), Step 4a (client auth router), Step 4b (settings router), Step 4c (suppliers router), Step 4d (products router), Step 4e (purchases router; included in 344-pass suite), **Steps 4f–4h**, **Steps 4i–4j (code; tests not run)**, Step 7a (React scaffold), **Step 7b + 7c + 8b (code) + 8a (partial map)**, **8c + 8d + 8e + 8f + 8g (code)**
**Migration source = `billing_app_full.zip`**. Saare decisions locked (section 2) — D16–D22 abhi sirf *defaults* hain (tera OK baaki).
---

## 1. Warnings (pehle yeh dekho)

| # | Issue | Action |
|---|---|---|
| W1 | ⚠️ **Dono zips mein `.env` hai** (purane zip mein toh git mein committed bhi tha: `git ls-files` mein dikha). Matlab SECRET_KEY / DB password repo history mein ho sakta hai. Maine kisi `.env` ko khola/padha nahi. | `SECRET_KEY` + DB password **rotate karo** → `git rm --cached .env` → `.gitignore` (is zip mein hai) lagao → repo kabhi public/shared hua ho toh history clean karo (`git filter-repo` / BFG). |
| W2 | `billing_app_full` mein **hai**: FEFO batch tracking (`ProductBatch`), purchase returns, expiring-stock report, Sentry, `/healthz`, DB pool tuning, rate-limit hard-fail, pytest suite (4 files), baseline-migration scripts. | — |
| W3 | `billing_app_full` mein **nahi hai** (grep se verify kiya): `run_offline.py`, Schedule H/H1/X register, prescription tracking, CGST/SGST. Yeh ya toh kisi aur folder/branch mein hain, ya abhi bane nahi. | Agar kahin aur hain toh woh folder/zip bhi de do, warna yeh migration ke baad naye stack par banenge. |
| W4 | Legacy mobile-shop leftovers abhi bhi hain: `imei`, `warranty_months` (Product/SaleItem), `Repair_Module` / `Warranty_Module` permissions. | Migration ke saath hi hata sakte ho — decide karo (default: **pehle same schema port, cleanup baad mein**, taaki DB diff zero rahe). |
| W5 | Is zip mein `.git` folder nahi hai. | Is version ko GitHub repo mein commit/push kar do, warna repo purane version par hi rahega. |
| W6 | Alembic baseline toota hua hai (`MIGRATION_BASELINE.md`): `5b82d5b4ae73_initial.py` tables create nahi karta, schema `db.create_all()` se aata hai. | Step 2d mein handle hoga. Tab tak: **same existing DB use karo**, fresh DB ke liye `seed.py` port (Step 3g). |
| W7 | Purani app **Bootstrap + Tesseract.js CDN (jsdelivr)** se load karti hai → offline tiers (single-counter / LAN) mein internet na ho toh UI/OCR toot jayega. | Bootstrap ab npm se bundle hota hai (D11). Tesseract.js (worker + wasm + `eng.traineddata`) Step 8f mein self-host hoga. |
| W8 | Tere pytest run (2026-10-10, Python 3.12.6, pytest 9.1.1, fastapi 0.143.0, starlette 1.7.0, SQLAlchemy 2.0.54) mein 1 warning: `StarletteDeprecationWarning: Using httpx with starlette.testclient is deprecated; install httpx2 instead`. Abhi harmless, par Starlette ke aage ke version mein `httpx` support hat sakta hai. Poora suite 2 min 36 s leta hai (214 tests). | Dhyan rakho; `requirements-dev.txt` mein `httpx2` ka option baad mein dekhenge (kuch badla nahi). |

---

## 2. Decisions (default laga diya hai — badalna ho toh bol do)

| # | Topic | Default | Status |
|---|---|---|---|
| D1 | Auth | Per-portal **httpOnly signed cookie** (same as today: `sa_session` / `sales_session` / `client_session`, 30-min idle, 8-hr absolute, force-logout via `login_at`). CSRF: double-submit header on mutating requests. | ✅ locked |
| D2 | DB layer | SQLAlchemy 2.0 **sync** + psycopg2, plain `def` endpoints (`with_for_update` row-locking same rahegi). Same DB, same migration files. | ✅ locked |
| D3 | Repo layout | `backend/` + `frontend/` naye folders. Purana Flask code cutover tak **touch nahi hoga** (side-by-side). | ✅ locked |
| D4 | Frontend | React 18 + Vite + **TypeScript (strict)** + React Router + TanStack Query. TS isliye: 3,300 lines vanilla JS port ho rahi hai, API ke `{success,error}` shapes typed rahenge toh port ki galtiyan build time par pakdi jayengi. | ✅ locked |
| D5 | API contract | Client portal ke `/api/*` JSON shapes **1:1 same**. Error shape hamesha `{"success": false, "error": "..."}`. | ✅ |
| D6 | Admin portals | Pehle JSON API, React pages last phase mein. | ✅ |
| D7 | Offline tier | FastAPI hi React build ko static serve karega (customer ko Node na chahiye). Offline launcher cutover phase mein. | ✅ |
| D8 | psycopg2 | Windows ke liye `psycopg2-binary`. | ✅ |
| D9 | Schema | Port ke dauran **schema change nahi** (zero Alembic diff). Cleanup (W4) alag step. | ✅ |
| D10 | URL layout | **API:** client portal `/api/...` (same as today, login = `/api/auth/login`), super admin `/api/superadmin/...`, sales exec `/api/sales-exec/...` (**`/api/sales` client ke billing ka hai — collision se bachne ke liye `sales-exec`**). Session cookie API-path prefix se chuni jaati hai (`sa_session` / `sales_session` / `client_session`). **SPA routes:** `/login`, `/superadmin/*`, `/sales/*`. | ✅ locked |
| D11 | UI library | **Bootstrap 5 via npm** (bundled, CDN nahi): purana markup/classes 1:1 port hote hain, offline tier chalta hai, CSP tight rehti hai. | ✅ locked |
| D12 | Dev / prod serving | Dev: Vite (5173) `/api` + `/healthz` ko FastAPI (8000) par **proxy** karta hai → same-origin, cookies chalti hain, CORS nahi. Prod/offline: FastAPI `frontend/dist` serve karega. | ✅ locked |

| D13 | **Refund + batch stock** | Flask `api_refund_sale` (client/routes.py:1750) sirf `Product.stock_qty` wapas badhata hai, **`ProductBatch.qty_remaining` nahi** (tracker pehle "batch restock" maanta tha — code mein nahi tha). **Decided (2026-10-10): haan** — refund par `product_batches.qty_remaining` bhi wapas badhe. Step 4k mein **alag bugfix ki tarah** note hoga (baaki refund 1:1). Kaunse batch mein wapas jaayega — 4k mein code padh kar tay hoga. | ✅ locked |
| D14 | **Cross-tenant product DELETE** | Flask `api_delete_product` guess ki gayi dusre tenant ki id par bhi `200 {"success":true}` deta hai (kuch delete nahi hota). Purana test `test_b_cannot_edit_or_delete_a_product_by_guessing_its_id` **404** expect karta hai (`.pytest_cache/lastfailed`). **Decided (2026-10-10): haan** — dusre shop ki id se delete par **404**. **Step 4d mein ban gaya** (`routers/products.py:delete_product`; tests chale nahi) — unknown id par bhi 404 (D22). | ✅ locked |
| D15 | Absolute session timeout | Flask mein "8 hr absolute" asal mein sliding tha (cookie har request par re-issue). Naye code mein `login_at` se **sach mein absolute 8 hr** (D1 ka intent). Side-effect: cutover par sab ek baar re-login karenge (purani Flask cookies naye signer se verify nahi hoti). | ✅ done (3a) |
| D16 | Login = JSON (Step 4a) | Flask `POST /login` form + HTML redirect / 403 page tha, isliye "1:1 JSON" possible nahi. Naya: `POST /api/auth/login` body `{"username","password"}` → `200 {"success":true}`; galat / missing / khaali credentials → `403 {"success":false,"error":"Access Denied"}` (missing field par 400 nahi, Flask jaisa 403); 10/min/IP. Flask ka `GET /login` page ab SPA route `/login` (D10); `GET /api/auth/login` → 405. | ✅ default (badalna ho toh bol) |
| D17 | Support-handoff = browser GET (4a) | `GET /api/auth/support-handoff/{token}`: success → **302 → `/`** + `client_session` cookie (Flask jaisa); invalid / used / expired (>60 s) → **403 JSON** `This support link is invalid or has expired.` (Flask login.html ka 403 page dikhata tha). | ✅ default |
| D18 | Logout (4a) | **GET rakha (1:1)**: POST karte toh expired / suspended shop ka logout write-block se 403 ho jaata. Response `{"success":true,"return_token":<string ya null>}` — support mode mein `return_token` Flask ke `redirect(superadmin.consume_return_token)` ki jagah; use consume karne wala endpoint Step 6b mein banega (URL abhi tay nahi). Not logged in → 403 (Flask guard jaisa). | ✅ default |
| D19 | Test-compat model fix (4a) | `SupportHandoff.is_expired` / `ReturnHandoff.is_expired` ab naive datetime ko UTC maante hain (`models/platform.py:_age_seconds`). Postgres par behaviour **same**; SQLite (tests) naive datetime lautata hai → pehle `TypeError`. Schema change nahi (D9 safe). | ✅ done (4a) |
| D20 | **Audit row commit se pehle** (4b) | Flask `client/routes.py` mein **12 jagah** `log_tenant_action(...)` `db.session.commit()` ke **baad** hai (L381, 546, 563, 713, 730, 822, 1196, 1219, 1683, 1731, 1821, 1881) aur uske baad dobara commit nahi → row session teardown par rollback ho jaati hai, yaani yeh audit entries kabhi DB mein nahi pahunchti. (Flask-SQLAlchemy ke saath chhota repro sandbox mein chalaya: commit ke baad add ki hui row → 0 rows persisted. Asli Flask app nahi chali.) Naya code: audit row **usi transaction mein, commit se pehle** (`routers/settings.py:save_settings`), baaki routers (4c–4q) mein bhi yahi (4c: `supplier.edit` / `supplier.delete`; 4d: `inventory.edit` L713 / `inventory.delete` L730; agla: `purchase.create` L822). `employees.py` mein Flask ne already pehle log kiya hai (sahi). Yeh "1:1" se alag hai — isliye default + alag note; purana (lost-audit) behaviour chahiye toh bol (nahi chahiye hona chahiye). | ✅ default (badalna ho toh bol) |
| D21 | **Suppliers = 1:1 (4c)** | Flask quirks **jaan-boojh ke rakhe** (sirf D20 lagu): (a) `POST /api/suppliers` ka **koi audit row nahi** — Flask supplier create log hi nahi karta (PROJECT_DOCS K17); (b) `DELETE` par unknown / dusre shop ki id → phir bhi **200 `Supplier deleted.`**, kuch delete nahi, audit nahi (D14 ka 404 sirf **products** ke liye hai); (c) `PUT` pehle name check karta hai, phir id: blank name + unknown id → **400**, 404 nahi; (d) path `{sid:int}` — `/api/suppliers/abc` plain **404** (Flask `<int:sid>` jaisa; FastAPI ka default 400 nahi); (e) PUT **full replace** (omitted optional fields `""` ban jaate hain); non-string field value → 500 (Flask jaisa). **Tera call:** `supplier.create` audit chahiye? supplier delete par foreign-id → 404 chahiye? (dono naya behaviour hoga). | ✅ default (badalna ho toh bol) |
| D22 | **Products = 1:1 (4d)** | D14 + D20 ke alawa Flask quirks **jaan-boojh ke rakhe**: (a) `POST /api/products` ka **koi audit row nahi** (K17); (b) `stock_qty` seedha product par save hota hai, **`product_batches` row nahi banti** (batch sirf purchases se, 4e); (c) `supplier_id` ka **koi own-shop check nahi** — dusre shop ka (ya jo hai hi nahi, tab Postgres par FK error → 500, UNVERIFIED) id bhi accept (K24); falsy `""`/`0` unchanged DB tak jaata hai (Postgres par 500, UNVERIFIED); (d) `low_stock_threshold` 0 / blank → **5** (`int(x or 5)`); (e) PUT = **full replace** (omitted fields `""` / 0 / 5 / NULL) aur `hsn_code`, `pack_size`, `mfg_code`, `latest_batch_no`, `latest_expiry_date` ko **chhuta nahi**; (f) NaN / Infinity price validation pass karte hain (K25); (g) path `{pid:int}` — `/api/products/abc` plain 404; (h) `generate-barcode` = `"BC"` + 10 random digits, uniqueness check nahi. **D14 ka nateeja:** DELETE par dusre shop ki id aur *bilkul unknown* id dono **404 `Product not found.`** (dono ko alag pehchaana nahi ja sakta / nahi chahiye; Flask: dono par silent 200). **Tera call:** (a) product create audit, (c) supplier own-shop check, (f) NaN reject — teeno naya behaviour hoga. **User ka jawab (2026-10-11): teeno ke liye "default rakho"** → 1:1 hi rahega; D22 phir bhi sirf *default* hai (locked nahi — user ne D16–D22 ko bina OK ke badalne se mana kiya). | ✅ default (badalna ho toh bol) |
| D23 | **Purchases = 1:1 (4e)** | D20 ke alawa Flask quirks **jaan-boojh ke rakhe**: (a) **bulk** purchase ka koi audit row nahi, aur bulk se bani product ka bhi nahi (K17); single `purchase.create` audit ab **commit se pehle** (D20); (b) `supplier_id` ka **own-shop check nahi** — purchase, batch aur bulk-bani product teeno par (K24 jaisa); falsy `""` / `0` unchanged DB tak (Postgres par 500, UNVERIFIED); (c) product / batch par **row lock nahi** → `stock_qty` aur batch qty plain read-modify-write (K26); (d) single route: koi bhi unparsable number / non-string text / bad `date` = generic **500** (Flask ka blanket `except`), quantity par upper bound nahi, negative `purchase_cost` accept; bulk: 400 + message, quantity ≤ 100000, cost ≥ 0, bad string date = `Invalid date.`; (e) single expiry sirf ISO; bulk ISO ya `MM/YY` (`MM/YYYY` bhi), unparsable expiry chup-chaap NULL; (f) bulk: `free_qty = Infinity` → `OverflowError` → 500; naam-match `func.lower` + `.first()` bina `ORDER BY` (K27); (g) top-up: expiry sirf khaali batch mein bharta hai, `mrp` / `gst_percent` `is not None` par overwrite (gst `0` bhi), `purchase_price` / `hsn` / `supplier` sirf truthy par; (h) placeholder batch `NB-<product id>-<UTC YYYYMMDD>`, naye batch ka `received_date` server-local `date.today()`; (i) non-object JSON body = `{}` (Flask 500 deta). **Tera call:** bulk purchase audit chahiye? `supplier_id` own-shop check? row lock (K26)? — teeno naya behaviour hoga. | ✅ default (badalna ho toh bol) |
| D24 | **`GET /api/auth/me` (7b)** | Flask mein "who am I" endpoint nahi tha — `index()` (routes.py L351) `permission_codes` / `is_owner` / `current_user_name` / `current_role_name` HTML mein inject karta tha. Pehle check kiya: login response sirf `{"success":true}` (D16) aur `GET /api/settings` sirf shop `{name,address,phone}` deta hai — koi maujooda endpoint yeh 4 values nahi deta. Naya (sabse chhota): `GET /api/auth/me` → `200 {"success":true,"user":{"name","role_name","is_owner","permission_codes":[sorted]}}` (owner = `["*"]`, legacy `can()` L800 jaisa); login nahi / inactive / force-logout → `403 Access Denied` (`require_client`); GET hai isliye expired / suspended shop ke liye bhi chalta hai. `routers/auth.py:me`, tests `tests/test_client_auth_me.py` (4, **chale nahi**). `support_mode` flag jaan-boojh ke nahi joda (Flask `index()` mein bhi nahi tha). | ✅ default (badalna ho toh bol) |
| D25 | **Billing = 1:1 + K4 lock (4i / 4j)** | Flask quirks **jaan-boojh ke rakhe:** (a) sale par **koi audit row nahi** (K17); (b) duplicate product lines har ek **unreduced stock** se check hoti hain → total stock se zyada bik sakta hai, `stock_qty` negative (**K28**, PROJECT_DOCS §10.1); (c) koi bhi unparsable number / non-object item / bad split amount = generic **500** (rollback ke saath); (d) `GET /api/billing/new-invoice-no`, `GET /api/sales[/id]` login-only (permission nahi), POST `billing.create`; (e) `/api/sales/abc` plain 404; (f) FEFO: expiry asc, NULL last, id tie-break, kam batch stock par remainder `None` batch (billing fail nahi). **Naya (K4 fix, 1:1 se alag):** `POST /api/sales` shop ki `clients` row `with_for_update()` karta hai products / invoice number se pehle → ek shop ke bills queue mein, `UNIQUE(client_id, invoice_no)` collision nahi (Postgres par; SQLite par no-op, **UNVERIFIED under load** — `10c+` load test line jaisi hai waisi). Side-effect: ek shop ke bills serial. 4k (refund) mein bhi yahi lock order. 4xx par bhi `rollback()` (lock chhodne ke liye). **Tera call:** audit row for sales? duplicate-line oversell (K28) band karna? — dono naya behaviour hoga. | ✅ default (badalna ho toh bol) |

---

## 3. Phase plan

### Phase 1 — Backend foundation
| Step | Flask source | New file | Status |
|---|---|---|---|
| 1a | `config.py` (128) — Dev/Prod/Testing, pool env vars, ratelimit guard | `backend/app/config.py` | ✅ |
| 1b | `extensions.py` — `db` | `backend/app/database.py` (SQLAlchemy 2.0, sqlite StaticPool for tests) | ✅ |
| 1c | `app/__init__.py` (172) — Sentry, security headers + CSP (`wasm-unsafe-eval`), error handlers, ratelimit guard | `backend/app/main.py` | ✅ (ab `create_app()` factory; CSRF / limiter / cookie-name 3f mein ho gaye) |
| 1d | `/healthz` | `main.py` | ✅ |
| 1e | pytest setup — in-memory SQLite (**asli DB ko kabhi touch nahi karta**); healthz / error contract / headers / models smoke tests (7 tests) | `backend/tests/` | ✅ (tu chalao: `pytest`) |
| 2a | `models/tenant.py` (179) — Role, Permission, RolePermission, TenantUser, AuditLog. `Permission.seed_defaults(db)` ab Session leta hai | `backend/app/models/tenant.py` | ✅ |
| 2b | `models/business.py` (253) — ShopSetting, Supplier, Product, Purchase, **ProductBatch, PurchaseReturn**, Sale, SaleItem, SalePayment, DraftBill | `backend/app/models/business.py` | ✅ |
| 2c | `models/platform.py` (186) — SuperAdmin, SalesExecutive, SubscriptionPlan, Client, Payment, PlatformAuditLog, Broadcast, SupportHandoff, ReturnHandoff | `backend/app/models/platform.py` | ✅ |
| 2c✔ | Runtime verify: `python -m scripts.check_models` (mappers + real DB columns) | `backend/scripts/check_models.py` | ✅ chala (user, 2026-10-10): `Mappers OK`, 24 model tables vs 25 DB tables, `No differences found.` (25vi table ka naam output mein nahi — shayad `alembic_version`, UNVERIFIED) |
| 2d | Alembic: `migrations/env.py` (Flask-Migrate) → plain Alembic on `Base.metadata`; autogenerate = **no diff**; baseline fix (W6) | `backend/migrations/` | ⬜ |
| 3a | `core/auth.py` (101) — hashing, session read/write, idle + absolute timeout | `backend/app/core/auth.py` + `core/session.py` (per-portal signed cookies) | ✅ |
| 3b | `core/decorators.py` (125) → `Depends()`: `require_superadmin` / `require_sales_exec` / `require_client`, `require_permission(code)`; expired/suspended write-block + force-logout live inside `require_client` (same as Flask `before_request`) | `backend/app/core/deps.py` | ✅ |
| 3c | `core/tenancy.py` (54) — `scoped()` / `create_for_tenant()` + `TenantScope` (no `flask.g`) | `backend/app/core/tenancy.py` | ✅ |
| 3d | `core/audit.py` (42) | `backend/app/core/audit.py` | ✅ |
| 3e | `core/provisioning.py` (106) | `backend/app/core/provisioning.py` | ✅ |
| 3f | Rate limiting (`slowapi`, `/healthz` exempt), CSRF (signed double-submit), per-portal cookie name | `core/ratelimit.py`, `core/csrf.py`, `core/session.py`, `main.py` | ✅ |
| 3g | `seed.py` (91), `scripts/backfill_role_permissions.py` (80) | `backend/scripts/seed.py`, `backend/scripts/backfill_role_permissions.py` | ✅ |

### Phase 2 — Client portal JSON API (`app/client/routes.py`, **1,936 lines**, line numbers = billing_app_full)

| Step | Router | Endpoints (line no.) | Status |
|---|---|---|---|
| 4a | auth | `POST /login` (207), `GET /support-handoff/<token>` (235), `GET /logout` (260) → `backend/app/routers/auth.py` (`/api/auth/*`, D16–D18) | ✅ (tests `test_client_auth.py`, 27 — **chale: pass**, 4b session mein, SQLite) |
| 4b | settings | `GET/POST /api/settings` (363, 372) → `backend/app/routers/settings.py` (+ `core/shop.py` helpers, `core/body.py:lenient_json`); **D20** (audit commit se pehle) | ✅ (tests `test_client_settings.py`, 23 — **chale: pass**, SQLite; real uvicorn + CSRF smoke bhi OK) |
| 4c | suppliers | list/get/create/update/delete (Flask decorators 473–554, defs 474–556, `_sup` 571) → `backend/app/routers/suppliers.py` (`/api/suppliers`); audit D20; kept 1:1 = **D21** | ✅ (`test_client_suppliers.py`, 40 — **pass**, user ki machine, SQLite) |
| 4d | products | list/get/create/update/delete, `/barcode/<code>`, `/generate-barcode` (decorators 634–721; defs: `_validate_product` 581, `_prod` 618, handlers 635–723; `generate_barcode` helper 63) → `backend/app/routers/products.py` (`/api/products`); **delete: dusre shop ki id → 404 (D14, alag bugfix note)**; audit D20; kept 1:1 = **D22** | ✅ (`test_client_products.py`, 64 — **pass**, user ki machine, SQLite; total 214) |
| 4e | purchases | `GET,POST /api/purchases` (decorators 740, 750; defs 741, 752), `POST /api/purchases/bulk` (830 / 832, OCR-assisted, **creates/tops up batches**); helpers `_purch` (L1047), `get_or_create_batch` (L88), `round2` (L59) → `backend/app/routers/purchases.py` (`/api/purchases`) + `backend/app/core/batches.py`; audit **D20** (`purchase.create`); kept 1:1 = **D23** | ✅ code + tests; `test_client_purchases.py` (111 items) passed in the 344-item full-suite run |
| 4f | batches | `GET /api/products/<id>/batches` (1069) | ✅ (`test_client_batches.py`, 5 passed, repo venv / SQLite) |
| 4g | expiring stock | `GET /api/reports/expiring-stock` (1091) | ✅ (`test_client_expiring_stock.py`, 6 passed, repo venv / SQLite) |
| 4h | purchase returns | `GET,POST /api/purchase-returns` (1139, 1150), `PUT /api/purchase-returns/<id>` (1204) | ✅ (`test_client_purchase_returns.py`, 8 passed, repo venv / SQLite; D20 audit persistence verified) |
| 4i | billing core | `GET /api/billing/new-invoice-no` (1229), `POST /api/sales` (1238 — row locks, **FEFO batch draw-down**, discount/GST/profit math, split payments) → `backend/app/routers/sales.py` + `core/billing.py` + `core/batches.py:consume_batches_fefo`; **K4 fix = D25** | ✅ verified, user ke machine par (pytest + uvicorn, koi error nahi; counts nahi diye) · Postgres lock / load / typecheck / build / browser nahi |
| 4j | sales read | `GET /api/sales` (1374), `GET /api/sales/<id>` (1393) → `routers/sales.py` (login-only, 1:1) | ✅ verified, user ke machine par (pytest + uvicorn, koi error nahi; counts nahi diye) |
| 4k | refunds | `POST /api/sales/<id>/refund` (1750 — negative `REF-` invoice, pro-rated, restock) — **batch `qty_remaining` restock = D13 (naya bugfix, alag note; Flask mein nahi hai)** | ✅ code (`routers/refunds.py`, D13 built) · tests written, **NOT run** |
| 4l | due payments | `GET,POST /api/sales/<id>/payments` (1834, 1853) | ✅ code (`routers/payments.py`) · tests **NOT run** |
| 4m | customers | `GET /api/customers` (1891), `/<phone>/ledger` (1919) | ✅ code (`routers/customers.py`) · tests **NOT run** |
| 4n | drafts | `GET,POST /api/drafts`, `DELETE /api/drafts/<id>` (1693–1723) | ✅ code (`routers/drafts.py`) · tests **NOT run** |
| 4o | dashboard | `GET /api/dashboard` (391) | ✅ code (`routers/dashboard.py`) · tests **NOT run** |
| 4p | reports | daily / monthly / profit / low-stock / stock-valuation (1451–1551) | ✅ code (`routers/reports.py`) · tests **NOT run** |
| 4q | export / backup | `/api/export/sales-csv` (1579), `/api/backup/export` (1605), `POST /api/backup/import` (1636) — **note:** backup export Flask L1617 `_sup(r)` use karta hai → 4q mein `routers/suppliers.py:_sup` reuse karo (ya `core/` mein le jao) | ✅ code (`routers/export.py`) · tests **NOT run** |
| 4r | audit logs | `GET /audit-logs` (332) → JSON | ⬜ |
| 5a | employees (`client/employees.py`, 295) | list/new/edit/toggle-status/delete → JSON | ⬜ |
| 5b | roles | list/new/rename/delete/permissions → JSON | ⬜ |

**Parity tests:** existing pytest suite (`tests/conftest.py`, `test_auth.py`, `test_permissions.py`, `test_products_api.py`, `test_tenant_isolation.py`) FastAPI `TestClient` par port hogi — router ke saath-saath, taaki "old behaviour == new behaviour" prove ho. Billing (4i, 4k, 4l) ke liye concurrency/oversell + batch-quantity test alag se.

### Phase 3 — Admin APIs
| Step | Source | Status |
|---|---|---|
| 6a | `sales/routes.py` (284): login/logout, dashboard, clients new/detail/edit, assign-trial, send-credentials, renew, commission — **IDOR guard `_get_own_client_or_403` preserve** | ⬜ |
| 6b | `superadmin/routes.py` (589, 24 routes): auth, KPIs, client CRUD / suspend / activate / plan / extend / trial→paid / delete, sales-exec CRUD, `login_as_client` + return token, force-logout, broadcasts, audit logs | ⬜ |

### Phase 4 — React foundation
| Step | Item | Status |
|---|---|---|
| 7a | Vite + React + TS scaffold, router (3 portals), `lib/api.ts` (cookies + CSRF header + `{success,error}`), status page | `frontend/` | ✅ (login / guards → 7b) |
| 7b | Auth context (`auth/AuthContext.tsx`: `useAuth`, `can` / `canAny`, `login`, `logout`) + client route guards (`auth/guards.tsx`: `RequireAuth`, `GuestOnly`, `RequirePerm`) + backend `GET /api/auth/me` (D24). CSRF: `lib/api.ts` ab pehli mutating call se pehle `GET /healthz` se `csrf_token` cookie le leta hai. **Super Admin / Sales guards → 9a / 9b** (unke backends nahi bane). | ✅ code (typecheck / build / tests **nahi chale**) |
| 7c | Layout shell (`layout/AppLayout.tsx` + `lib/nav.ts`: legacy navbar + 8 tabs, `data-perm` visibility, shop name header / footer from `GET /api/settings`), toast (`ui/Toast.tsx`), `pages/ComingSoon.tsx` stand-ins; legacy CSS subset `styles.css`. Bootstrap Icons nahi joda (naya dependency) → text labels. | ✅ code (nahi chala) |

### Phase 5 — Client portal UI (`app/templates/client/index.html`, **3,325 lines**, vanilla-JS SPA)
| Step | React module | Status |
|---|---|---|
| 8a | `index.html` ka section/function map banana → yahan table update | ✅ partial — sirf built-backend screens (neeche "8a map"); baaki jab unka backend bane |
| 8b | Login (`login.html`) → `pages/LoginPage.tsx` | ✅ code (nahi chala; browser smoke nahi) |
| 8c | Settings → `layout/SettingsModal.tsx` (modal, legacy jaisa; Backup buttons disabled — 4q) | ✅ code (typecheck + build OK sandbox; browser nahi) |
| 8d | Suppliers → `pages/SuppliersPage.tsx` | ✅ code (typecheck + build OK sandbox; browser nahi) |
| 8e | Products + barcode → `pages/ProductsPage.tsx`; **batches view: NAHI bana** (legacy call nahi karta; tera OK chahiye) | ✅ code (typecheck + build + mocked-API smoke OK sandbox) |
| 8f | Purchases (manual form) → `pages/PurchasesPage.tsx` ✅ code; baad mein bulk entry; **Tesseract.js OCR = deferred** (user decision 2026-10-11; legacy mein OCR ka koi alag backend route nahi, sirf `POST /api/purchases/bulk`; OCR button disabled dikhta hai) | ✅ manual form code · bulk / OCR ⬜ deferred |
| 8g | Purchase returns + expiry alerts → `pages/ReportsPage.tsx` (Expiry pill + Supplier Returns + Return modal; baaki pills stand-in, 4p) | ✅ code (mocked-API smoke OK) |
| 8h | Billing / POS + invoice print | ✅ code (`BillingPage`, `InvoiceModal`; syntax only; voice disabled) |
| 8i | Sales history, refunds, due payments | ✅ code (`SalesPage`; syntax only) |
| 8j | Customers + ledger | ✅ code (`LedgerPage`; syntax only) |
| 8k | Drafts | ✅ code (Hold / Drafts modal inside `BillingPage`; syntax only) |
| 8l | Dashboard + reports + CSV export + backup/restore | ✅ code (`DashboardPage`, `SalesReportPanes`, Settings backup; syntax only) |
| 8m | Employees, roles, role-permissions, audit logs | ⬜ |

#### 8a map — sirf woh screens jinka backend ban chuka hai (legacy `templates/client/index.html`, line numbers verified is session mein)
| React step | Screen | Legacy source | API (backend) | Permission (legacy `data-perm` / `can()`) | Note |
|---|---|---|---|---|---|
| 8b | Login | `login.html` (poora, 38 lines) | `POST /api/auth/login` ✅ 4a, `GET /api/auth/me` ✅ D24 | — | Code ban gaya (is session). |
| 8c | Settings | modal `#settingsModal` L760-781; JS open L3279-3286, save L3288-3297, init (header / footer naam) L3312-3322 | `GET`/`POST /api/settings` ✅ 4b | button `settings.view`; Save `settings.edit` | Isi modal mein Backup Export / Import (L770-772) — `/api/backup/*` = 4q ⬜, abhi nahi. **8c mein tay: modal** (legacy jaisa, navbar Settings button se; `/settings` route hata diya). Backup buttons disabled. |
| 8d | Suppliers | tab L374-393; modals `#supplierModal` L541-565, `#deleteModal` L566-579; JS `loadSuppliers` L1841, `openEditSupplier` L1869 (PUT L1891 / POST L1892), `confirmDelete` L1047 (supplier DELETE L1055) | `GET`/`POST`/`PUT`/`DELETE /api/suppliers[/{id}]` ✅ 4c | tab `supplier.view`; Add `supplier.create` (L380); edit / delete buttons `supplier.edit` / `supplier.delete` (L1854) | — |
| 8e | Products / Inventory | tab L176-~215; modal `#productModal` L511-540; JS `loadProducts` L929, barcode generate L986, `populateSupplierDropdown` L990, `openEditProduct` L999 (PUT L1038 / POST L1039), `confirmDelete` L1047 (product DELETE L1054) | `GET`/`POST`/`PUT`/`DELETE /api/products[/{id}]`, `GET /api/products/barcode/{code}`, `GET /api/products/generate-barcode` ✅ 4d; `GET /api/products/{id}/batches` ✅ 4f | tab `inventory.view`; Add `inventory.add` (L183); edit / delete `inventory.edit` / `inventory.delete` (L955-956) | Legacy page **`/batches` ko kahin call nahi karti** (grep: koi match nahi) → "batches view" legacy mein alag screen nahi; 8e mein optional naya UI (tera call). |
| 8f | Purchases (manual form, bina OCR) | tab L394-439 (form L405-426, history L429-437); JS `loadPurchases` L1900 (POST L1928) | `GET`/`POST /api/purchases` ✅ 4e; dropdowns ke liye `GET /api/products` ✅, `GET /api/suppliers` ✅ | tab `purchase.view`; form `purchase.create` (L397) | **OCR deferred**: Scan Invoice button L401, `#ocrScanModal` L610-685, JS `ocr*` L1956-~3110 (Tesseract L1950-2042); save `POST /api/purchases/bulk` (L3106) — backend pehle se bana, **chheda nahi**. |
| 8g | Purchase returns + Expiry | Reports tab pill `data-rep="expiry"` L449 + `#rep-expiry` L476-~494 (days select `expiryDaysSelect` L480); Supplier Returns card L495-501; `#returnModal` L580-609; JS `loadExpiryReport` L3211, `loadPurchaseReturns` L3233, `openReturnModal` L3248, save L3262-3275 | `GET /api/reports/expiring-stock` ✅ 4g; `GET`/`POST /api/purchase-returns` ✅ 4h (`PUT` legacy mein call nahi hota) | pill `reports.expiry`; returns card `purchase.view`; Return button `purchase.return` (L491, L3225) | Legacy quirk: Reports **tab** sirf `reports.daily/monthly/profit` walon ko dikhta hai → sirf `reports.expiry` wala user Expiry tak nahi pahunchta; `lib/nav.ts` mein 1:1 rakha. Baaki Reports (daily / monthly / profit / low-stock / valuation) = 4p ⬜. |

**Deferred (user decision 2026-10-11): OCR aur voice billing ka backend abhi nahi banega.** Flask `billing_app_full` padh kar confirm: dono ka koi dedicated backend route **nahi** hai (`grep -rniE "ocr|voice|speech|tesseract|whisper"` Python files mein sirf ek CSP comment + `/api/purchases/bulk` ka docstring / `source` field; `route(...)` mein ocr / voice / scan koi nahi). **OCR** = browser mein Tesseract.js (L1950-3110), save sirf `POST /api/purchases/bulk` (L3106, `source` field, routes.py L870). **Voice billing** = browser `SpeechRecognition` (L1167-1177, `handleVoiceCommand` L1283), products `GET /api/products` (L1285) se match, bill `POST /api/sales` (L1492, 4i ⬜). Dono sirf frontend → tracker mein **deferred**; `purchases/bulk` endpoint ko chheda nahi.

### Phase 6 — Admin portal UI
| Step | Templates | Status |
|---|---|---|
| 9a | Super Admin (11 templates) | ⬜ |
| 9b | Sales (7 templates) | ⬜ |

### Phase 7 — Cutover
| Step | Item | Status |
|---|---|---|
| 10a | FastAPI serves React `dist/` (SPA fallback), CSP tighten (`unsafe-inline` hatana) | ⬜ |
| 10b | `Procfile` / `wsgi.py` → uvicorn; offline launcher | ⬜ |
| 10c | E2E: 3 portals, tenant isolation, expired-tenant read-only, force-logout, support-mode handoff | ⬜ |
| 10c+ | load test (Postgres, ~1000 concurrent users, billing/refund/payments), pool + workers sizing, Redis/PgBouncer, K4 invoice-number race fix billing 4i ke saath (K4 = PROJECT_DOCS §10.1) | ⬜ |
| 10d | Remove old Flask code, update README | ⬜ |

---

## 4. Business rules jo exactly preserve karne hain
- [ ] Invoice no. `INV-YYYYMMDD-NNNN`, daily reset, per tenant
- [ ] Sale create: `with_for_update` lock, FEFO batch draw-down, discount → taxable → GST → total → profit
- [ ] Refund = naya negative `REF-` Sale, original untouched, pro-rated GST/discount, restock (batch-aware)
- [ ] Purchase line = ek batch create/top-up; purchase return batch quantity ghatata hai
- [ ] Due → partial → paid via `SalePayment`
- [ ] Expired / suspended tenant = read-only (live check on every write)
- [ ] Provisioning: 4 default roles, all permissions by default, Owner user
- [ ] Support mode: 60-sec one-time handoff tokens, audit label tagging
- [ ] Force logout via `force_logout_after` vs `login_at`
- [ ] Cross-portal access → **403**, never redirect
- [ ] Tenant isolation structural (`scoped()`); cross-tenant delete fix re-verify
- [ ] Har mutation ka tenant audit row **usi commit mein** (D20) — Flask ke 12 post-commit sites ki tarah kho nahi jaana chahiye

---

## 5. Done log
| Date | What |
|---|---|
| 2026-10-08 | Step 0: purana zip inventory + doc verify. Naya `billing_app_full.zip` aaya → woh migration source bana. Diff: +ProductBatch, +PurchaseReturn, +4 routes, +`return`/`expiry` permissions, Sentry, `/healthz`, pool tuning, pytest suite. |
| 2026-10-08 | Step 1: `config.py`, `database.py`, `main.py` (latest behaviour ke saath). |
| 2026-10-08 | Step 2a–2c: 3 model files port (24 models). Verify: source ke saath class / table / column / relationship list **identical** (AST compare) + `py_compile`. **Runtime test nahi hua** — sandbox mein SQLAlchemy/FastAPI nahi hai. |
| 2026-10-09 | **Step 3a–3g (core auth)** done: `core/{session,auth,deps,tenancy,audit,provisioning,csrf,ratelimit}.py`, `main.py` → `create_app()`, `scripts/{seed,backfill_role_permissions}.py`. Sandbox mein verify: `pytest` **60 passed** (SQLite in-memory), mutation check (4 jaan-boojh ke bugs → tests fail), real `uvicorn` + `scripts.seed` smoke run, purane Flask-Bcrypt hash ka verify, `npm run typecheck` + `npm run build` OK. **Postgres par nahi chala** (sandbox mein Postgres nahi). |
| 2026-10-10 | **Step 4a (client auth router)** done: `backend/app/routers/auth.py` (login / support-handoff / logout), `main.py` mein `include_router`, `models/platform.py:_age_seconds` (D19), `tests/test_client_auth.py` (27 test items). Decisions D13 / D14 locked (haan), D16–D19 add. Sandbox verify: `py_compile` OK, saare `app.*` imports source se resolve (AST check), unused-import check clean, `_age_seconds` ka logic plain Python mein check. **Chala NAHI (sandbox mein network / pip nahi — fastapi, sqlalchemy, pytest install nahi ho sake):** `pytest` (naye 27 + purane 60), `uvicorn` smoke, Postgres, rate-limit test (slowapi ke `limiter.enabled` toggle par tika hai — fail ho toh batao). |
| 2026-10-10 | **Step 4b (settings router)** done: `backend/app/routers/settings.py` (GET / POST `/api/settings`), `core/shop.py` (`get_setting` / `set_setting` / `get_shop_info` + DEFAULT_SHOP_*), `core/body.py:lenient_json` (Flask `get_json(force=True, silent=True) or {}`), `main.py` `include_router`, `tests/test_client_settings.py` (23). **Sandbox mein is baar pip chala:** `pytest` **110 passed** (87 purane — 4a ke 27 pehli baar chale, pass — + 23 naye), mutation check (4 bugs: audit-after-commit, permission hata, `str()` hata, unscoped query → har ek ne ≥1 test fail kiya), real `uvicorn` + curl smoke (CSRF on: no-header POST → 400, login → GET → POST → GET, audit rows DB mein). **Chala NAHI:** Postgres, Redis, `check_models`, React. Naya finding: D20. |
| 2026-10-10 | **Step 4c (suppliers router)** done: `backend/app/routers/suppliers.py` (`list_suppliers`, `get_supplier`, `add_supplier`, `update_supplier`, `delete_supplier`, `_sup`), `main.py` `include_router`, `tests/test_client_suppliers.py` (40 test functions, legacy `test_supplier_isolation` bhi port). **D20** supplier.edit / supplier.delete par lagu; **D21** (1:1 quirks) add. Last pushed commit = `bef0280` (4b) tracker §8 mein darj. **Sandbox verify (sirf static):** `py_compile` OK, router + test ke saare `app.*` imports AST se resolve, test file mein unused import / unknown fixture nahi, legacy Flask routes.py se line-by-line padh kar port. **Chala NAHI:** `pip install` fail (`Name or service not known` — network band; fastapi / sqlalchemy / pytest sandbox mein installed hi nahi) → **baseline `pytest` (110) bhi dobara nahi chala**, naye 40 tests nahi chale, `uvicorn` smoke nahi, Postgres / Redis / `check_models` nahi. Sabse risky test: `test_create_non_string_value_is_a_500_like_flask_1to1` (`TestClient(raise_server_exceptions=False)` — suite mein pehli baar). |
| 2026-10-10 | **Step 4d (products router)** done: `backend/app/routers/products.py` (`list_products`, `api_generate_barcode`, `get_product_by_barcode`, `get_product`, `add_product`, `update_product`, `delete_product`, `_validate_product`, `_prod`, `generate_barcode`), `core/shop.py` (+`LOW_STOCK_THRESHOLD`), `main.py` `include_router`, `tests/test_client_products.py` (64 test functions; legacy `test_products_api.py` (11), 3 product isolation tests and 2 of 3 permission tests ported — the 3rd needs `/api/dashboard`, Step 4o). **D14** (foreign / unknown id DELETE → 404) built; **D20** applied to `inventory.edit` / `inventory.delete`; **D22** (1:1 quirks) add. Last pushed commit = `952efb2` (4c) — tracker §8 mein darj. **Sandbox verify (static + ek differential run):** `py_compile` OK, router + test ke saare `app.*` imports AST se resolve, unused import / unknown fixture / duplicate test name nahi, Flask `_validate_product` vs naya — **20,336 inputs (single-field sweep + random combos, NaN / inf / bool / list / dict sahit), 0 differences** (return value + exception type), `_prod` ke 19 keys same order, Flask `routes.py` L581–L738 line-by-line padha. **Chala NAHI:** `pip install` fail (`Name or service not known`) → `pytest` (naye 64 + 4c ke 40 + purane 110), `uvicorn` smoke, Postgres (product delete ka `product_batches` CASCADE / `purchases` + `sale_items` + `purchase_returns` SET NULL DB par nirbhar; SQLite FK enforce nahi karta), Redis, `check_models`. Sabse risky tests: `test_create_non_string_value_is_a_500_like_flask_1to1` (`raise_server_exceptions=False`, dono body), `test_non_numeric_id_is_a_plain_404_like_flasks_int_converter_1to1`. Naye findings: K24, K25. |
| 2026-10-10 | **Verify (user, 4d ke baad):** `pytest` → **214 passed** (110 + 40 + 64, apni machine, SQLite). Matlab 4c ke 40 aur 4d ke 64 tests pehli baar chale — sab pass, including `test_create_non_string_value_is_a_500_like_flask_1to1` (`raise_server_exceptions=False`) aur non-numeric-id 404 test; legacy `test_b_cannot_edit_or_delete_a_product_by_guessing_its_id` ka port bhi pass (D14). **Ab bhi NAHI chala:** Postgres, `check_models`, Redis, uvicorn / PowerShell smoke (§1d–§1g), mutation check. |
| 2026-10-10 | **Verify (user, 4d ke baad) #2:** `python -m scripts.check_models` → `Mappers OK: all relationships resolve.`, `Model tables: 24 | DB tables: 25`, `No differences found.` — **pehla real-DB check, pass** (tracker 2c✔ ✅). `uvicorn app.main:app --reload --port 8000` start hua, `GET /healthz` 200 (5 baar). Warning: W8 (httpx deprecation). **Ab bhi NAHI chala:** §1d–§1g smoke tests, mutation check, Redis, Postgres ke cascade / lock behaviour. |
| 2026-10-11 | **Step 4e (purchases router)** code done: `backend/app/routers/purchases.py` (`list_purchases`, `add_purchase`, `add_purchase_bulk`, `_purch`, `_num`, `_parse_bulk_expiry`, `round2`), `backend/app/core/batches.py` (`get_or_create_batch`, `_now`), `main.py` `include_router`, `tests/test_client_purchases.py` (69 test functions = 111 collected items). **D20** `purchase.create` audit commit se pehle (Flask L822: baad mein → kho jaati thi); **D23** (1:1 quirks) add; D13 / D14 pehle se locked (user ne dobara haan kaha), D22 ke 3 sawaal = "default rakho", D16–D22 unchanged. Last pushed commit = `529625d` (4d) — §8 mein darj. **Sandbox verify (static + differential, DB ke bina):** `py_compile` OK; saare `app.*` imports AST se resolve; test file mein unused import / duplicate name / unknown fixture nahi; Flask `routes.py` L88-L131, L741-L1045, L1047-L1066 line-by-line padha; differential (Flask source se `ast` ke through): `_num` + bulk expiry parser 20,257 comparisons 0 diffs, `get_or_create_batch` 15,000 random cases × 5 states 0 diffs; harness mutation-check (3 bugs pakde); handler statement diff = sirf structural. **Chala NAHI:** `pip install` fail (`Name or service not known`) → baseline `pytest` (214) dobara nahi chala, naye 111 items nahi chale (expected total 325 UNVERIFIED), `uvicorn` smoke, PowerShell §1h, Postgres (FK `SET NULL`, locks), Redis, `check_models`. Naye findings: K26 (purchases par row lock nahi), K27 (single / bulk validation inconsistent, naam-match bina ORDER BY); mismatches A27–A30 (PROJECT_DOCS Appendix A): `get_or_create_batch` product ke `latest_batch_no` / `latest_expiry_date` set **nahi** karta (tracker ka purana "Dhyan (1)" galat tha — woh dono purchase handlers set karte hain). |
| 2026-10-11 | **Step 4f (product batches GET)** done: `backend/app/routers/batches.py:get_product_batches`; `backend/app/core/batches.py:_batch`; `backend/app/main.py:create_app`; `backend/tests/test_client_batches.py` (5 tests). Flask contract: tenant-scoped product lookup, active batches unless `?all=1`, expiry ascending / NULL last, no id tie-break. Focused validation: **5 passed** (repo venv, SQLite; one existing httpx deprecation warning). |
| 2026-10-11 | **Step 4g (expiring stock report)** done: `backend/app/routers/reports.py:expiring_stock_report`; `backend/app/main.py:create_app`; `backend/tests/test_client_expiring_stock.py` (6 tests). Preserves `reports.expiry`, 90-day default, 1..730 clamp, per-row values/status and aggregate contract from Flask `api_expiring_stock_report` (L1092). Focused validation: **6 passed** (repo venv, SQLite; one existing httpx deprecation warning). |
| 2026-10-11 | **Step 4h (purchase returns)** done: `backend/app/routers/purchase_returns.py:list_purchase_returns`, `add_purchase_return`, `update_purchase_return`; `backend/app/main.py:create_app`; `backend/tests/test_client_purchase_returns.py` (8 tests). D20: both purchase-return mutation audit rows are added before their commits (Flask calls after commit at L1196 / L1219, so rows are lost). Focused validation: **8 passed** (repo venv, SQLite; D20 persisted-audit tests passed; one existing httpx deprecation warning). |
| 2026-10-11 | **Copilot ke 4f–4h — read-check (Claude)**: `purchase_returns.py:add_purchase_return` / `update_purchase_return` mein `log_tenant_action` ab `db.commit()` se **pehle** (D20 ✓; Flask L1196 / L1219 baad mein); sab queries `TenantScope` (`t.query` / `t.create`) se (`purchase_returns.py`, `batches.py:get_product_batches`, `reports.py:expiring_stock_report`) ✓; `get_product_batches` ka ordering / `all=1` Flask L1070-1087 se same. **Koi clear bug nahi mila, kuch badla nahi.** Routers dobara verify nahi kiye. Tests ka count: user ne `<N>` khaali chhoda → user-machine count tracker mein darj nahi; 344 = §0 ka venv rerun. |
| 2026-10-11 | **Step 7b + D24** code done: backend `routers/auth.py:me` (`GET /api/auth/me`), `tests/test_client_auth_me.py` (4); frontend `auth/AuthContext.tsx`, `auth/guards.tsx`, `lib/api.ts` (`ensureCsrfCookie`: pehli mutating call se pehle `GET /healthz`). Pehle check kiya: login response / `/api/settings` mein permissions nahi → naya endpoint zaroori. **Chala NAHI:** 4 naye tests / pytest (pip offline), `npm run typecheck` (npm install fail). |
| 2026-10-11 | **Step 7c** code done: `layout/AppLayout.tsx`, `lib/nav.ts`, `ui/Toast.tsx`, `pages/ComingSoon.tsx`, `styles.css`, `App.tsx` / `main.tsx` wiring. Labels / perms legacy L113-139 se. Bootstrap Icons nahi joda. **Chala NAHI** (npm install fail). |
| 2026-10-11 | **Step 8b (login screen) + 8a (partial map)**: `pages/LoginPage.tsx` (legacy `login.html` ka port, JSON login D16, "Access Denied" red alert); 8a map §3 Phase 5 ke neeche; OCR / voice = deferred (Flask mein backend route nahi — grep). **Chala NAHI:** browser smoke, typecheck, build. Sirf TS syntax-transpile (0 diagnostics). |
| 2026-10-11 | **Pehle step (verify):** user ke paste mein `pytest` / `typecheck` / `build` / browser sab `<…>` placeholders khaali → koi error fix nahi kiya, "verified, user ke machine par" **nahi likha**. Assistant sandbox mein (user ki machine nahi): `npm ci`, `npm run typecheck`, `npm run build` **OK** (9c86af9 ka frontend code, 90 modules). pytest nahi chala (backend nahi badla). |
| 2026-10-11 | **Step 8c (Settings screen)** code done: `frontend/src/layout/SettingsModal.tsx`, `ui/Modal.tsx`, `layout/AppLayout.tsx` (Settings button → modal, `settings.view`), `lib/nav.ts` (`SETTINGS_PERMS`; `/settings` NAV_BUTTON hata), `App.tsx` (`/settings` route / stand-in hata), `lib/api.ts` (+`errorMessage`). Legacy `index.html` L760-L781, L3279-L3297 se. Save = `POST /api/settings` `{shopName, shopAddress, shopPhone}`; header / footer naam `["shop","settings"]` query se. Backup Export / Import disabled (4q). Sandbox: `npm run typecheck` + `npm run build` **OK**. Browser nahi. |
| 2026-10-11 | **Step 8d (Suppliers screen)** code done: `frontend/src/pages/SuppliersPage.tsx` (+`App.tsx` `PAGES`, `styles.css` `.table thead th`). Legacy `index.html` L374-L393, L541-L579, L1047-L1059, L1841-L1898 se: search 280 ms debounce, `N supplier(s)`, Add / Edit (re-fetch `GET /api/suppliers/{id}`) / Delete-confirm, perms `supplier.create` / `.edit` / `.delete`. Icons → text labels (A35 / A39). Sandbox: `npm run typecheck` + `npm run build` **OK**. Browser nahi; naya dependency nahi. |
| 2026-10-11 | **Pehle step #3:** paste phir khaali placeholders (`<ID>`, `<N>`, ...) + naya zip nahi → koi error fix nahi, "verified, user ke machine par" **nahi likha**. Commit id nahi mila → 8c/8d row pending rahi. |
| 2026-10-11 | **Step 8e (Products + barcode)** code done: `pages/ProductsPage.tsx`, `lib/queries.ts` (shared hooks / types), `lib/format.ts`, `ui/Modal.tsx` (+size lg), `styles.css` (`.badge-low/.badge-ok`), `App.tsx` `/inventory`. Legacy `index.html` L175-L196, L511-L540, L929-L1060 se. Legacy bug **A40** (edit par text fields mein `0`) nahi dohraya. Batches view nahi banaya (OK chahiye). Sandbox: typecheck + build OK; mocked-API smoke: list / Low / add + Auto / edit / delete pass. |
| 2026-10-11 | **Step 8f (Purchases manual form)** code done: `pages/PurchasesPage.tsx`, `ui/ProductAutocomplete.tsx`, `styles.css` (`.ac-*`), `App.tsx` `/purchases`. Legacy L394-L439, L1070-L1115, L1900-L1949 se. OCR button disabled, `purchases/bulk` nahi chheda. A41 (autocomplete stale id) fix. Mocked-API smoke: validation, autocomplete, save pass (body: `product_id`, `quantity`, `purchase_cost`, `supplier_id`, `date`, `notes`, `batch_no`, `expiry_date`, `mrp`, `hsn_code`). |
| 2026-10-11 | **Step 8g (Expiry + Supplier Returns)** code done: `pages/ReportsPage.tsx` (pills legacy perms, Expiry pane, Supplier Returns, Return modal), `App.tsx` `/reports`. Legacy L141-L148, L476-L501, L580-L609, L3211-L3277 se. Baaki pills = stand-in (4p). Mocked-API smoke: Expiry row + Return (`POST /api/purchase-returns` `{batch_id, quantity, reason, credit_note_no, notes}`) pass. Sandbox typecheck + build OK. |
| 2026-10-11 | **Frontend optimisation (8c–8g ke baad, usi session):** duplicate code nikala → `ui/ConfirmDeleteModal.tsx`, `ui/Field.tsx`, `lib/hooks.ts` (`useDebounced`, `useToastOnError`); Suppliers / Products / Purchases / Reports / Settings inhe use karte hain. Pages `React.lazy` (main JS 250 → 219 kB). **Rule aage ke liye:** nayi screen mein inhi ko use karo, markup copy mat karo. Sandbox: typecheck + build OK; mocked-API smoke dobara chala (ab Suppliers add / validation / delete ke saath) — sab pass. Behaviour badla nahi. |
| 2026-10-13 | **Pehle step #4:** paste phir khaali placeholders → koi error fix nahi, "verified, user ke machine par" **nahi likha**. §8 8c–8g row → `fffbd2f`. |
| 2026-10-13 | **Steps 4i + 4j** code done: `routers/sales.py`, `core/billing.py`, `core/batches.py:consume_batches_fefo`, `main.py` `include_router`, `tests/test_client_sales.py` (42 test functions). Flask `routes.py` L1229-L1413 + L88-L200 (`consume_batches_fefo`, `generate_invoice_no`) line-by-line padha. **K4 / D25:** `clients` row lock before invoice number. Naya finding **K28** (duplicate lines oversell). **Sandbox verify (static only):** `py_compile` OK, no duplicate test names, mental trace of every assertion against Flask math. **Chala NAHI:** `pytest` (pip offline — fastapi / pytest install nahi), Postgres lock / concurrent bills, uvicorn smoke. Sabse risky tests: `test_k4_shop_row_is_locked_...` (patches `Query.with_for_update`), `test_suspended_tenant_cannot_bill_but_can_read`, garbage-items 500 tests. |
| 2026-10-13 | **Pehle step #5 (verify, user):** 4i + 4j (commit `5ea8991`) par user ki machine par `pytest` + `uvicorn` chala — **koi error nahi aaya, sab achhe se chala**. Exact counts user ne nahi diye → koi number nahi likha (344 + 42 = 386 expected abhi bhi sirf expectation). **"verified, user ke machine par": sirf 4i + 4j, sirf pytest + uvicorn.** Postgres lock / concurrent bills, typecheck, build, browser abhi bhi **nahi chale**; frontend 8c–8g user-machine par **ab bhi unverified**. §8 ki 4i+4j row `pending commit` → `5ea8991`. |
| 2026-10-13 | **Backend 4k–4q + Frontend 8h–8l** code done (details: §0, PROJECT_DOCS changelog + §5.13). Flask `routes.py` L391-L466, L1451-L1658, L1693-L1936 + `employees.py` line-by-line padha. **D13** built (batch from `sale_items.batch_no`, A45 limitation). **K29 / K30** + A45–A48 add. **Sandbox verify:** `py_compile` OK (all backend), TypeScript syntax-transpile 0 diagnostics (new TSX). **NAHI chala:** pytest (63 naye test functions + 344 + 42 baseline), Postgres, typecheck, build, browser, uvicorn. Sabse risky tests: `test_k29_…` (IntegrityError → 500), `test_lock_order_…` (spy on `Query.with_for_update`), `test_dashboard_numbers` (`func.date` vs Python date on SQLite), `test_monthly` (strftime), `test_backup_import_…`. |
| 2026-10-08 | Decisions D1–D4 locked (user ne bola "jo best ho") + D10–D12 add. Setup zip: pytest tests, React+Vite+TS scaffold, `MIGRATION_README.md`. `api.ts` TS-typecheck OK (strict); Python `py_compile` OK. **Runtime tests / React build sandbox mein nahi hue** (SQLAlchemy/FastAPI/npm packages unavailable). |

## 6. Run (Windows PowerShell)
Dono servers ek saath: `MIGRATION_README.md`. Details: `backend/README.md`, `frontend/README.md`.

## 7. Commit message format
Ek session = ek commit. Format:
```
migrate(step-<N>): <module ka chhota naam>

- <kya port hua: file -> file>
- Bugfix (decided, 1:1 se alag): <D-number — kya>      # sirf agar koi ho
- Tests: <kitne naye>, run: <chala / NAHI chala + wajah>
Decisions: <locked / nayi D-numbers>
Docs: PROJECT_DOCS.md changelog + MIGRATION_TRACKER.md
```
(Yeh format pehle tracker mein likha hi nahi tha — 2026-10-10 ko yahan add kiya.)

## 8. Commits
| Commit | Date | Kya | Note |
|---|---|---|---|
| `730c746` | (push date maloom nahi) | Pehla pushed commit; Done: Step 0, 1, 2a–2c, 3a–3g, 7a | zip comment: `730c7462e56f4648fa16f7bc1767924aeafa631c` |
| `d6c5cc0` | 2026-10-10 | Step 4a (client auth router) + D13 / D14 locked + D16–D19 + PROJECT_DOCS update | `repo_d6c5cc0.zip` ke archive comment mein full id `d6c5cc090dd9384ef651fac98c21c825d6df8bd4`; commit message / "pushed" user ne bataya, `.git` nahi hai isliye files git se diff nahi kiye |
| `bef0280` | 2026-10-10 | Step 4b (settings router) + D20 + PROJECT_DOCS update (user: "last pushed commit") | `repo_bef0280.zip` ke archive comment mein full id `bef02807cf9c1af48db2030e793a0275add7542a`; zip mein Step 4b maujood (`routers/settings.py`); `.git` nahi hai isliye files git se diff nahi kiye |
| `952efb2` | 2026-10-10 | Step 4c (suppliers router) + D21 + PROJECT_DOCS (Changelog, §5.6, §9.2, §10, §11, A18–A21) + tracker 10c+ line (user: "last pushed commit") | `repo_step4c.zip` ke archive comment mein full id `952efb29fea29396e772b46dcc22c54da1cbcc6a`; zip mein Step 4c maujood (`routers/suppliers.py`, `tests/test_client_suppliers.py`); `.git` nahi hai isliye files git se diff nahi kiye |
| `529625d` | 2026-10-10 | Step 4d (products router) + D14 built + D20 (`inventory.*`) + D22 + `core/shop.py` `LOW_STOCK_THRESHOLD` + PROJECT_DOCS (Changelog, §5.7, §9.2, §10, §11, A22–A27) + READMEs (user: "last pushed commit") | user ne diya; `repo_step4d.zip` mein archive comment **nahi** hai (`unzip -z` khaali) aur `.git` nahi, isliye id zip se match nahi hua; zip mein Step 4d maujood (`routers/products.py`, `tests/test_client_products.py`) |
| `c8d2b14` | 2026-10-11 | Step 4e (purchases router) + D20 (`purchase.create`) + D23 + `core/batches.py` + PROJECT_DOCS (Changelog, §5.8, §6.2, §9, §10 K26–K27, §11, A27–A30) + READMEs; tests now included in this session's full-suite run | last pushed commit, user-given |
| `44735df` | 2026-10-11 | Steps 4f–4h (batches, expiring stock, purchase returns) + D20 (`purchase.return`) + PROJECT_DOCS (§5.9–§5.11, A31) + `backend/README.md` commands + `MIGRATION_TRACKER.md` | last pushed commit, user-given; 4f–4h **GitHub Copilot** ne kiye, user ke machine par tests pass (count user ne nahi diya) |
| `9c86af9` | 2026-10-11 | Step 7b (auth context + guards + `GET /api/auth/me`, D24), 7c (layout), 8b (login screen), 8a (partial map; OCR / voice deferred) + PROJECT_DOCS (Changelog, §5.4, §7.2, §11, A32–A36) + `MIGRATION_TRACKER.md` | last pushed commit, user-given (`.git` nahi hai → zip se match nahi kiya); us waqt typecheck / build / pytest **nahi chale** the (baad mein sandbox typecheck + build OK, §0) |
| `fffbd2f` | 2026-10-11 | Step 8c (Settings modal) + 8d (Suppliers screen) + **8e (Products) + 8f (Purchases manual) + 8g (Expiry / Supplier Returns)**, frontend only + PROJECT_DOCS (Changelog, §7.2, §11, A37–A43) + `frontend/README.md` + `MIGRATION_TRACKER.md` | last pushed commit, user-given (`.git` nahi hai → zip se match nahi kiya); typecheck + build sandbox mein OK, browser / user-machine nahi — user ke paste mein result nahi aaya |
| `5ea8991` | 2026-10-13 | Steps 4i + 4j (billing core, sales read) + K4 lock (D25) + PROJECT_DOCS (Changelog, §5.12, §9.2, §10 K28, §11, A44) + `backend/README.md` §1j + `MIGRATION_TRACKER.md` | last pushed commit, user-given (zip archive comment = full id `5ea8991565e0fe6fdbe8729156b26c154a68b9aa`; `.git` nahi hai). Us waqt tests **NOT run** (pip offline); user ne baad mein apni machine par pytest + uvicorn chalaya, koi error nahi (counts nahi diye); `10c+` unchanged |
| *pending commit* | 2026-10-13 | Steps 4k–4q backend (refunds+D13, payments, customers, drafts, dashboard, reports, export / backup) + 8h–8l frontend (Billing / POS + invoice, Sales, Ledger, Dashboard, report panes, backup UI) + PROJECT_DOCS (Changelog, §5.13, §10 K29–K30, A45–A48, §11) + READMEs + this tracker | commit after this session; **tests / typecheck / build NOT run**; `10c+` unchanged |

Commit message (Step 4b — pushed as `bef0280`):
```
migrate(step-4b): client settings router (GET/POST /api/settings)

- backend/app/routers/settings.py: GET + POST /api/settings (Flask client/routes.py api_get_settings / api_save_settings)
- backend/app/core/shop.py: get_setting / set_setting / get_shop_info + DEFAULT_SHOP_* (Flask helpers, routes.py L47-85)
- backend/app/core/body.py: lenient_json dependency (Flask get_json(force=True, silent=True) or {})
- main.py: include settings router
- Bugfix (decided, 1:1 se alag): D20 - settings.edit audit row ab commit se pehle (Flask mein post-commit, rollback ho jaati thi)
- Tests: +23 (tests/test_client_settings.py), run: chala - 110 passed total (SQLite); Postgres / Redis / check_models NAHI chale
Decisions: D20 added (default)
Docs: PROJECT_DOCS.md changelog + MIGRATION_TRACKER.md + backend/README.md + MIGRATION_README.md
```

Commit message (Step 4c — pushed as `952efb2`):
```
migrate(step-4c): client suppliers router (GET/POST/PUT/DELETE /api/suppliers)

- backend/app/routers/suppliers.py: list (+?q=) / get / create / update / delete (Flask client/routes.py api_get_suppliers L474 ... api_delete_supplier L556, _sup L571)
- main.py: include suppliers router
- Bugfix (decided, 1:1 se alag): D20 - supplier.edit / supplier.delete audit rows ab commit se pehle (Flask mein post-commit, rollback ho jaati thi)
- Kept 1:1 (D21, default): supplier create par audit nahi, unknown-id DELETE silent 200, PUT mein name check id lookup se pehle
- Tests: +40 (tests/test_client_suppliers.py), run: NAHI chala - sandbox mein network nahi (pip install fail); baseline 110 bhi dobara nahi chala
Decisions: D21 added (default); D13/D14 locked, D16-D20 unchanged (defaults)
Docs: PROJECT_DOCS.md changelog + MIGRATION_TRACKER.md (incl. 10c+ load-test line) + backend/README.md + MIGRATION_README.md
```

Commit message (Step 4d — pushed as `529625d`):
```
migrate(step-4d): client products router (GET/POST/PUT/DELETE /api/products + barcode + generate-barcode)

- backend/app/routers/products.py: list (+?q=) / get / barcode lookup / generate-barcode / create / update / delete (Flask client/routes.py _validate_product L581, _prod L618, api_get_products L635 ... api_delete_product L723, generate_barcode L63)
- backend/app/core/shop.py: LOW_STOCK_THRESHOLD (Flask L50)
- main.py: include products router
- Bugfix (decided, 1:1 se alag): D14 - DELETE of another shop's / unknown product id -> 404 "Product not found." (Flask: silent 200, nothing deleted)
- Bugfix (decided, 1:1 se alag): D20 - inventory.edit / inventory.delete audit rows ab commit se pehle (Flask mein post-commit, rollback ho jaati thi)
- Kept 1:1 (D22, default): product create par audit nahi, stock_qty bina batch row ke, supplier_id ka own-shop check nahi, low_stock_threshold 0 -> 5, PUT full replace (medical fields untouched)
- Tests: +64 (tests/test_client_products.py), run: chala (apni machine, SQLite in-memory) - 214 passed total (110 + 40 + 64); check_models + uvicorn start bhi chale (OK); Postgres cascade / Redis / PowerShell smoke NAHI chale. Sandbox mein bhi: py_compile, import resolution, _validate_product differential fuzz vs Flask (20,336 inputs, 0 diffs)
Decisions: D22 added (default); D14 built; D13 (4k) / D16-D21 unchanged
Docs: PROJECT_DOCS.md changelog + MIGRATION_TRACKER.md + backend/README.md + MIGRATION_README.md
```

Commit message (pending, Step 4e):
```
migrate(step-4e): client purchases router (GET/POST /api/purchases + POST /api/purchases/bulk)

- backend/app/routers/purchases.py: list / create / bulk (Flask client/routes.py api_get_purchases L741, api_add_purchase L752, api_add_purchase_bulk L832, _purch L1047, inner _num L897, expiry parse L914, round2 L59)
- backend/app/core/batches.py: get_or_create_batch (Flask L88) + _now; consume_batches_fefo stays for 4i
- main.py: include purchases router
- Bugfix (decided, 1:1 se alag): D20 - purchase.create audit row ab commit se pehle (Flask L822: post-commit, rollback ho jaati thi)
- Kept 1:1 (D23, default): bulk purchase par audit nahi, supplier_id ka own-shop check nahi, product/batch par row lock nahi (K26), single vs bulk validation alag (K27), top-up rules as Flask
- Tests: +111 items = 69 functions (tests/test_client_purchases.py), run: NAHI chala - sandbox mein network nahi (pip install fail), baseline 214 bhi dobara nahi chala; expected total 325 UNVERIFIED. Sandbox mein sirf: py_compile, import resolution, differential vs Flask source (_num + expiry parser 20,257 cases, get_or_create_batch 15,000 cases, 0 diffs)
Decisions: D23 added (default); D22 3 questions = keep default; D13 (4k) / D14 / D16-D22 unchanged
Docs: PROJECT_DOCS.md changelog + MIGRATION_TRACKER.md + backend/README.md + MIGRATION_README.md
```

Commit message (Step 7b / 7c / 8b — pushed as `9c86af9`):
```
migrate(step-7b): React auth context + route guards + layout + login screen (GET /api/auth/me)

- backend/app/routers/auth.py: GET /api/auth/me (new, D24) - name, role_name, is_owner, permission_codes (Flask index() L351 injected the same values into the HTML)
- frontend: auth/AuthContext.tsx (useAuth, can/canAny, login, logout), auth/guards.tsx (RequireAuth, GuestOnly, RequirePerm), layout/AppLayout.tsx + lib/nav.ts (legacy navbar + 8 tabs, data-perm visibility), ui/Toast.tsx, pages/LoginPage.tsx (legacy login.html), pages/ComingSoon.tsx, styles.css (legacy CSS subset), lib/api.ts (CSRF cookie bootstrap via GET /healthz), App.tsx / main.tsx wiring
- Tracker: 8a partial map (suppliers, products, purchases, batches, expiring stock, purchase returns, settings, login); OCR + voice billing = deferred (no backend route in Flask, frontend-only)
- Reviewed GitHub Copilot's 4f-4h (read-check only): purchase.return audit before commit (D20) ok, queries TenantScope ok, no change
- Tests: +4 (tests/test_client_auth_me.py), run: NAHI chala - pip offline; frontend typecheck/build NAHI chala - npm install failed (only a TS syntax-transpile check, 0 diagnostics)
Decisions: D24 added (default); D13 (4k) / D14 / D16-D23 unchanged
Docs: PROJECT_DOCS.md changelog + MIGRATION_TRACKER.md + frontend/README.md
```

Commit message (pending, Step 8c-8g):
```
migrate(step-8c-8g): React Settings, Suppliers, Products, Purchases (manual), Expiry + Supplier Returns screens (frontend only)

- frontend/src/layout/SettingsModal.tsx + ui/Modal.tsx: legacy #settingsModal (index.html L760-L781, L3279-L3297) - GET/POST /api/settings, Save needs settings.edit, header/footer name updated; Export/Import Backup shown but disabled (backend = Step 4q)
- frontend/src/pages/SuppliersPage.tsx: legacy Suppliers tab (index.html L374-L393, L541-L579, L1841-L1898) - search, Add/Edit/Delete with supplier.create/edit/delete perms
- frontend/src/pages/ProductsPage.tsx: legacy Inventory tab + product modal (index.html L175-L196, L511-L540, L929-L1060) - search, Low filter, Add/Edit/Delete, Auto barcode
- frontend/src/pages/PurchasesPage.tsx + ui/ProductAutocomplete.tsx: legacy Purchases tab, manual form + history (L394-L439, L1070-L1115, L1900-L1949); OCR button disabled, purchases/bulk untouched
- frontend/src/pages/ReportsPage.tsx: legacy Reports tab pills + Expiry pane + Supplier Returns + Return modal (L141-L148, L476-L501, L580-L609, L3211-L3277); other report panes are stand-ins (backend 4p)
- ui/ConfirmDeleteModal.tsx, ui/Field.tsx, lib/hooks.ts: shared delete-confirm, form row, debounce + error-toast hooks; pages are React.lazy chunks (main JS 250 -> 219 kB)
- lib/format.ts, lib/queries.ts, ui/Modal.tsx, layout/AppLayout.tsx, lib/nav.ts, App.tsx, lib/api.ts, styles.css: shared helpers; Settings is a modal (no /settings route)
- Bugfix in the port (not a backend change): A40 edit form no longer writes a literal "0" into empty text fields; A41 autocomplete clears the pick when typing
- Tests: +0 (no frontend test tooling; backend untouched). run: npm ci + npm run typecheck + npm run build OK in assistant sandbox, plus a throw-away mocked-API Playwright smoke (not committed); real backend + user machine NOT run
Decisions: none new; D13 (4k) / D14 / D16-D24 unchanged
Docs: PROJECT_DOCS.md changelog + MIGRATION_TRACKER.md + frontend/README.md
```

Commit message (pending, Step 4i + 4j):
```
migrate(step-4i): client billing core + sales read (GET /api/billing/new-invoice-no, POST/GET /api/sales, GET /api/sales/{id})

- backend/app/routers/sales.py: new-invoice-no / create sale / list (+?q=) / get one (Flask client/routes.py api_new_invoice_no L1229, api_create_sale L1238, api_get_sales L1374, api_get_sale L1393)
- backend/app/core/billing.py: generate_invoice_no (L191), round2, _sale / _sitem / _spay (L1416-L1450)
- backend/app/core/batches.py: consume_batches_fefo (L133) - expiry asc, NULL last, id tie-break, FOR UPDATE
- main.py: include sales router
- Bugfix (decided, 1:1 se alag): D25 / K4 - POST /api/sales locks the shop's clients row before reading the invoice number, so concurrent bills of one shop queue instead of colliding on UNIQUE(client_id, invoice_no)
- Kept 1:1 (D25, default): no audit row for sales (K17), duplicate product lines can oversell (K28), garbage numbers = generic 500, reads are login-only
- Tests: +42 functions (tests/test_client_sales.py), run: NAHI chala - sandbox mein network nahi (pip install fail); baseline 344 bhi dobara nahi chala; Postgres locks NAHI chale
Decisions: D25 added (default); D13 (4k) / D14 / D16-D24 unchanged; 10c+ load-test line unchanged
Docs: PROJECT_DOCS.md changelog + MIGRATION_TRACKER.md + backend/README.md
```

Commit message (pending, Steps 4k-4q + 8h-8l):
```
migrate(step-4k): refunds + payments + customers + drafts + dashboard + reports + export/backup, and the Billing / Sales / Ledger / Dashboard screens

- backend/app/routers/refunds.py: POST /api/sales/{sid}/refund (Flask api_refund_sale L1750); payments.py (L1834/L1853); customers.py (L1891/L1919); drafts.py (L1693-L1723); dashboard.py (L391); reports.py + daily/monthly/profit/low-stock/stock-valuation (L1451-L1551); export.py: sales CSV + backup export/import (L1579-L1658); main.py wiring
- frontend: pages/BillingPage.tsx (+ Hold/Drafts, tile mode, barcode, split/due, repeat), ui/InvoiceModal.tsx (view/print/WhatsApp/refund), ui/PaymentModal.tsx, pages/SalesPage.tsx, pages/LedgerPage.tsx, pages/DashboardPage.tsx, pages/SalesReportPanes.tsx, layout/SettingsModal.tsx (backup export/import), lib/sales.ts, lib/format.ts (r2, fmtDT), styles.css, App.tsx
- Bugfix (decided, 1:1 se alag): D13 - refund also restores product_batches.qty_remaining (batch named on the sale line)
- Bugfix (default, 1:1 se alag): D20 - refund / payment / draft delete / backup import audit rows now before commit; payments lock the sale row
- Kept 1:1: K29 (2 refunds same day collide on REF number -> 500), K30 (backup import wipe vs batches)
- Tests: +63 functions (refunds_payments 29, customers_drafts 16, dashboard_reports_export 18), run: NAHI chala - sandbox mein pip/npm packages nahi; frontend typecheck/build NAHI chala (only TS syntax-transpile, 0 diagnostics); Postgres locks NAHI chale
Decisions: D13 built; K29 / K30 open (your call); D16-D25 unchanged; 10c+ load-test line unchanged
Docs: PROJECT_DOCS.md changelog + MIGRATION_TRACKER.md + backend/README.md + frontend/README.md
```
