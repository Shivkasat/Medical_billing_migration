# Backend (FastAPI) — abhi tak kya chalega

Abhi **foundation + models + core auth (Step 3) + client auth router (Step 4a: `/api/auth/login`, `/support-handoff/{token}`, `/logout`) + settings router (Step 4b: `GET/POST /api/settings`) + suppliers router (Step 4c: `GET/POST/PUT/DELETE /api/suppliers`) + products router (Step 4d: `GET/POST/PUT/DELETE /api/products`, `/api/products/barcode/{code}`, `/api/products/generate-barcode`) + purchases router (Step 4e: `GET/POST /api/purchases`, `POST /api/purchases/bulk`)** bane hain; baaki business endpoints (batches, billing …) Step 4f se aayenge. Isse tu verify kar sakta hai ki:
1. app start hota hai, 2. DB se connect hota hai (`/healthz`), 3. models tere **asli database** se match karte hain.

## Run (Windows PowerShell)

```powershell
cd backend
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt -r requirements-dev.txt

copy .env.example .env
notepad .env
```

`.env` mein 2 cheez bharo — **wahi jo purani Flask app use karti hai** (naya DB mat banao):
```
SECRET_KEY=...            # purani .env se copy karo
DATABASE_URL=postgresql://user:password@localhost:5432/dbname
APP_ENV=development
```

### 1) Models vs real DB check (sabse zaroori)
```powershell
python -m scripts.check_models
```
Expected: `Mappers OK` + `No differences found.`
Kuch aur aaye (MISSING/EXTRA) toh output mujhe paste kar dena.

### 1b) Tests (asli DB ko touch nahi karte — in-memory SQLite)
```powershell
pytest
```
4e ke baad expected baseline `325 passed` (214 purane + 111 4e items). Steps 4f–4h added 19 tests; is session ka full SQLite suite `344 passed` hua (ek existing httpx deprecation warning). 4e baseline ko alag se nahi chalaya tha; ab poora suite 344 tak verify hua.
Sirf Step 4e ke tests: `pytest tests/test_client_purchases.py -v` (4d: `tests/test_client_products.py`, 4c: `tests/test_client_suppliers.py`, 4b: `tests/test_client_settings.py`, 4a: `tests/test_client_auth.py`)

### 1c) Fresh DB / first Super Admin (sirf nayi DB par, ya jab Super Admin na ho)
```powershell
python -m scripts.seed                         # tables + permissions + 4 plans + first Super Admin (interactive)
python -m scripts.backfill_role_permissions --dry-run   # purani DB: kya badlega
python -m scripts.backfill_role_permissions              # apply (idempotent)
```
> Same Postgres DB par chalao to `seed` kuch tod nahi sakta: sirf missing cheezein banata hai.

### 1d) Login API ko haath se try karo (Step 4a)
Server chalne ke baad, **doosre PowerShell** mein (kisi `backend/` ke andar se kuch bhi chalega — yeh HTTP calls hain). `<...>` apne asli shop-user se badlo:
```powershell
$s = New-Object Microsoft.PowerShell.Commands.WebRequestSession
Invoke-RestMethod http://localhost:8000/healthz -WebSession $s | Out-Null      # csrf_token cookie milti hai
$csrf = ($s.Cookies.GetCookies("http://localhost:8000") | Where-Object Name -eq "csrf_token").Value
$h = @{ "X-CSRF-Token" = $csrf }
Invoke-RestMethod -Method Post http://localhost:8000/api/auth/login -WebSession $s -Headers $h -ContentType "application/json" -Body '{"username":"<username>","password":"<password>"}'
Invoke-RestMethod http://localhost:8000/api/auth/logout -WebSession $s
```
Expected: login → `success : True`, logout → `success : True` aur `return_token` khaali. Galat password → `403` + `Access Denied`. (CSRF header ke bina POST `400` dega — yeh sahi hai.)
> Yeh commands bhi sandbox mein chalaye nahi gaye.

### 1e) Settings API ko haath se try karo (Step 4b)
Server chalne ke baad (§1d ke `$s`, `$h` wahi session mein, login ho chuka ho):
```powershell
Invoke-RestMethod http://localhost:8000/api/settings -WebSession $s
Invoke-RestMethod -Method Post http://localhost:8000/api/settings -WebSession $s -Headers $h -ContentType "application/json" -Body '{"shopName":"Test Pharmacy"}'
Invoke-RestMethod http://localhost:8000/api/settings -WebSession $s
```
Expected: pehla GET → `name / address / phone` (naye shop par defaults: `Mobile Shop Manager`, `Your Shop Address, City`, `+91-XXXXXXXXXX`); POST → `success : True`, `message : Settings saved.`; doosra GET → `name : Test Pharmacy`. POST ke baad `tenant_audit_logs` mein ek `settings.edit` row aani chahiye (D20 — Flask mein yeh row kho jaati thi). Test ke baad purana naam wapas daal dena.
> Yeh commands bhi sandbox mein PowerShell se nahi chalaye; wahi flow `curl` + CSRF ke saath chala (SQLite par), Postgres par nahi.

### 1f) Suppliers API ko haath se try karo (Step 4c)
Server chalne ke baad (§1d ke `$s`, `$h` wahi session mein, login ho chuka ho):
```powershell
$r = Invoke-RestMethod -Method Post http://localhost:8000/api/suppliers -WebSession $s -Headers $h -ContentType "application/json" -Body '{"agency_name":"Test Distributor","mobile":"9999900000"}'
$id = $r.id
Invoke-RestMethod http://localhost:8000/api/suppliers -WebSession $s
Invoke-RestMethod "http://localhost:8000/api/suppliers?q=test" -WebSession $s
Invoke-RestMethod http://localhost:8000/api/suppliers/$id -WebSession $s
Invoke-RestMethod -Method Put http://localhost:8000/api/suppliers/$id -WebSession $s -Headers $h -ContentType "application/json" -Body '{"agency_name":"Test Distributor 2"}'
Invoke-RestMethod -Method Delete http://localhost:8000/api/suppliers/$id -WebSession $s -Headers $h
```
Expected: POST → `success : True` + `id`; list / search / get mein `Test Distributor` dikhe (PUT ke baad `Test Distributor 2`, baaki fields khaali — PUT full replace hai, Flask jaisa); PUT → `message : Supplier updated.`; DELETE → `message : Supplier deleted.` (dobara DELETE bhi `success` dega — Flask jaisa). `tenant_audit_logs` mein `supplier.edit` aur `supplier.delete` rows aani chahiye (D20); **create** par koi audit row nahi (Flask mein bhi nahi tha). Galat id `GET /api/suppliers/99999` → `404 Supplier not found.`
> Yeh commands sandbox mein chalaye nahi gaye (na PowerShell, na curl, na uvicorn).

### 1g) Products API ko haath se try karo (Step 4d)
Server chalne ke baad (§1d ke `$s`, `$h` wahi session mein, login ho chuka ho). **Variable ka naam `$prodId` hi rakhna — `$pid` PowerShell ka read-only built-in hai, usme assign nahi hota.**
```powershell
$r = Invoke-RestMethod -Method Post http://localhost:8000/api/products -WebSession $s -Headers $h -ContentType "application/json" -Body '{"name":"Test Tablet","barcode":"TEST-123","purchase_price":8,"selling_price":10,"stock_qty":20}'
$prodId = $r.id
Invoke-RestMethod http://localhost:8000/api/products -WebSession $s
Invoke-RestMethod "http://localhost:8000/api/products?q=tablet" -WebSession $s
Invoke-RestMethod http://localhost:8000/api/products/$prodId -WebSession $s
Invoke-RestMethod http://localhost:8000/api/products/barcode/TEST-123 -WebSession $s
Invoke-RestMethod http://localhost:8000/api/products/generate-barcode -WebSession $s
Invoke-RestMethod -Method Put http://localhost:8000/api/products/$prodId -WebSession $s -Headers $h -ContentType "application/json" -Body '{"name":"Test Tablet 2","purchase_price":8,"selling_price":12,"stock_qty":20}'
Invoke-RestMethod -Method Delete http://localhost:8000/api/products/$prodId -WebSession $s -Headers $h
Invoke-RestMethod -Method Delete http://localhost:8000/api/products/$prodId -WebSession $s -Headers $h
```
Expected: POST → `success : True` + `id`; list / search / get / barcode mein `Test Tablet` dikhe (PUT ke baad `Test Tablet 2`; PUT full replace hai, Flask jaisa — body mein jo field nahi bheja woh khaali / 0 ho jaata hai, aur `barcode` bhi khaali ho jaayega kyunki upar ke PUT body mein nahi hai); `generate-barcode` → `BC` + 10 digit; PUT → `message : Product updated.`; pehla DELETE → `message : Product deleted.`; **doosra DELETE → error `404` `Product not found.`** (D14 — Flask mein yahan `200` aata tha; PowerShell `Invoke-RestMethod` 404 par exception dikhata hai, woh sahi hai). `tenant_audit_logs` mein `inventory.edit` aur `inventory.delete` rows aani chahiye (D20); **create** par koi audit row nahi (Flask mein bhi nahi tha). Galat id `GET /api/products/99999` → `404 Product not found.`; `GET /api/products/barcode/NOPE` → `404 No product with that barcode.`
> Yeh commands sandbox mein chalaye nahi gaye (na PowerShell, na curl, na uvicorn).

### 1h) Purchases API ko haath se try karo (Step 4e)
Server chalne ke baad (§1d ke `$s`, `$h` wahi session mein, login ho chuka ho). Pehle ek test product banao; variable naam `$prodId` / `$purId` hi rakhna (`$pid` PowerShell ka read-only built-in hai).
```powershell
$r = Invoke-RestMethod -Method Post http://localhost:8000/api/products -WebSession $s -Headers $h -ContentType "application/json" -Body '{"name":"Test Purchase Item","purchase_price":8,"selling_price":10,"stock_qty":0}'
$prodId = $r.id
$body = @{ product_id = $prodId; quantity = 5; purchase_cost = 8.5; batch_no = "TB-1"; expiry_date = "2027-03-31"; mrp = 15 } | ConvertTo-Json
$r = Invoke-RestMethod -Method Post http://localhost:8000/api/purchases -WebSession $s -Headers $h -ContentType "application/json" -Body $body
$purId = $r.id
Invoke-RestMethod http://localhost:8000/api/purchases -WebSession $s
Invoke-RestMethod http://localhost:8000/api/products/$prodId -WebSession $s
$bulk = '{"source":"manual_test","items":[{"name":"Test Purchase Item","quantity":3,"free_qty":1,"purchase_cost":9,"batch_no":"TB-1"},{"name":"Test Bulk New Item","quantity":10,"purchase_cost":20,"batch_no":"TB-9","expiry_date":"03/28"}]}'
Invoke-RestMethod -Method Post http://localhost:8000/api/purchases/bulk -WebSession $s -Headers $h -ContentType "application/json" -Body $bulk
```
Expected: pehla POST → `success : True` + `id`; `GET /api/purchases` mein `Test Purchase Item` (batch `TB-1`, expiry `2027-03-31`); product ka `stock_qty` = 5, `latest_batch_no` = `TB-1`; bulk → `success : True`, `new_products : 1`, `message : 2 item(s) saved & stock updated.`; uske baad `Test Purchase Item` ka `stock_qty` = 9 (5 + 3 + 1 free) aur `Test Bulk New Item` naya product (expiry `2028-03-31`, selling price 24). `tenant_audit_logs` mein ek `purchase.create` row aani chahiye (D20 - Flask mein yeh row kho jaati thi); **bulk par koi audit row nahi** (Flask jaisa). Galat `product_id` (`99999`) → `404 Product not found.` (PowerShell exception dikhata hai, woh sahi hai). Test ke baad `Test Purchase Item` / `Test Bulk New Item` ko UI se (ya `DELETE /api/products/<id>`) hata dena — batches product delete par DB cascade se jaate hain (Postgres par, UNVERIFIED).
> Yeh commands sandbox mein chalaye nahi gaye (na PowerShell, na curl, na uvicorn).

### 1i) Batches, expiry report, purchase returns tests (Steps 4f–4h)
`backend/` folder ke andar se focused tests chalao:
```powershell
pytest tests/test_client_batches.py -v
pytest tests/test_client_expiring_stock.py -v
pytest tests/test_client_purchase_returns.py -v
```
Teen naye test files ek saath chalane ke liye:
```powershell
pytest tests/test_client_batches.py tests/test_client_expiring_stock.py tests/test_client_purchase_returns.py -v
```

### 2) Server chalao
```powershell
uvicorn app.main:app --reload --port 8000
```
- Health: http://localhost:8000/healthz → `{"status":"ok"}`
- API docs (sirf `APP_ENV=development`): http://localhost:8000/api/docs

Purani Flask app port 5000 par chalti hai, yeh 8000 par — dono ek saath chal sakte hain.

## Common problems
- `Missing required environment variables` → `.env` `backend/` folder ke andar honi chahiye, aur SECRET_KEY + DATABASE_URL bhare hone chahiye.
- `/healthz` 503 → Postgres chal nahi raha ya DATABASE_URL galat hai.
- `ModuleNotFoundError: app` → command `backend/` folder ke andar se chalao.
- Postgres abhi set nahi hai? Server check ke liye `DATABASE_URL=sqlite:///./dev.db` se `/healthz` chal jayega, par `check_models` tab sirf "MISSING TABLE" dikhayega (woh normal hai).

### 1j) Billing core + sales read tests (Steps 4i–4j)
```powershell
cd backend
pytest tests/test_client_sales.py -v
pytest -q          # full suite; baseline 344 + the new file (UNVERIFIED total)
```
Postgres-only (not covered by SQLite): the `clients` row lock (K4 / D25) and `FOR UPDATE` on products / batches.

### 1k-b) Dashboard upgrade, module 1 (period selector, comparison, 30-day trend, top 5 products, total udhaar)
```powershell
cd backend
pytest tests/test_client_dashboard_period.py tests/test_client_dashboard_reports_export.py -v
```
`GET /api/dashboard?period=today|week|month&local_date=YYYY-MM-DD&tz_offset=-330` now also returns `period_stats`, `trend`, `top_products`, `udhaar` (definitions: `app/core/dashboard_stats.py`). Old keys unchanged. Written, NOT run in the assistant sandbox. Postgres-only (not covered by SQLite): the `to_char` / `timezone()` day bucket of the trend, the `case` + outer join of the udhaar sum.

### 1k-c) GST report, module 2 (Reports > GST + 3 CSV files)
```powershell
cd backend
pytest tests/test_client_gst_report.py -v
```
`GET /api/reports/gst?date_from=&date_to=&tz_offset=-330` (permission `reports.daily`) = sales GST by rate (credit notes netted, CGST / SGST halves) + purchase GST by rate. `GET /api/reports/gst/export?section=rates|bills|purchases` = CSV. Definitions and what is NOT tracked (HSN-wise, customer GSTIN, IGST, purchase-return GST): `app/core/gst_report.py`. Written, NOT run in the assistant sandbox. Postgres-only (not covered by SQLite): GROUP BY on `coalesce(gst_percent, 0)`.

### 1k-d) Dead / slow stock + top sellers, module 3 (Reports > Stock Movement)
```powershell
cd backend
pytest tests/test_client_stock_movement.py -v
```
`GET /api/reports/stock-movement?view=dead|slow|top&days=90&cover_days=90&sort=qty|revenue&top_n=10&local_date=&tz_offset=-330` (+ `q`, `category`, `page`, `page_size`) and `/stock-movement/export` (same filters, all rows). Permission `inventory.view`; revenue is returned only with `reports.daily` as well. Definitions: `app/core/stock_movement.py`. Written, NOT run in the assistant sandbox. No database-specific SQL (plain sums + Python), so no Postgres-only gap beyond the usual.

### 1k-e) Outstanding ageing, module 4 (Reports > Ageing)
```powershell
cd backend
pytest tests/test_client_ageing.py -v
```
`GET /api/reports/ageing?q=&sort=total|oldest|name&bucket=b0|b31|b61|b90&page=&local_date=&tz_offset=-330` and `/ageing/export?section=customers|bills` (permission `reports.daily`). Buckets 0-30 / 31-60 / 61-90 / 90+ days by BILL date; "owed" is the same rule as the Dashboard Total Due and the Ledger (test asserts the two totals are equal). Definitions: `app/core/outstanding_ageing.py`. Written, NOT run in the assistant sandbox. No database-specific SQL.

### 1k-f) Expenses + Net Profit, module 5 (migration 0023: NEW table `expenses`)
Back up the database first. From `backend\`:
```powershell
python -m alembic upgrade head          # applies 0023 (one new table + 4 permission rows; nothing existing is touched)
python -m alembic current               # expect 0023 (head)
python -m alembic check                 # expect: no new upgrade operations detected
pytest tests/test_client_expenses.py tests/test_permission_catalog.py tests/test_migrations.py -v
```
API: `routers/expenses.py` (`/api/expenses`, `/categories`, `/export`; permissions `expense.view / create / edit / delete`, new, granted to nobody except the owner until ticked in Employees & Roles). `GET /api/reports/profit` now also returns an `expenses` block (total, count, top categories, `net_profit`, `net_margin_pct`) and, with a comparison period, `comparison.expenses` + `net_profit_change_pct`; `kpis` and every old key are unchanged. Definitions: `app/core/expenses.py`. Downgrade (`alembic downgrade 0022`) drops the table and the four permission rows. Written, NOT run in the assistant sandbox (migration included). Not in the JSON backup (the backup does not cover doctors, customers or categories either).

### 1k) Refunds, payments, customers, drafts, dashboard, reports, export tests (Steps 4k–4q)
```powershell
cd backend
pytest tests/test_client_refunds_payments.py tests/test_client_customers_drafts.py tests/test_client_dashboard_reports_export.py -v
pytest -q          # full suite: baseline + 63 new functions (UNVERIFIED total; parametrize adds items)
```
Postgres-only (not covered by SQLite): lock order clients → products → batches in refunds, the monthly report's `to_char`, `date(sale_date)` time-zone behaviour, backup-import cascade (K30).

### 1l) Audit logs, employees, roles tests (Steps 4r / 5a / 5b)
```powershell
cd backend
pytest tests/test_client_audit_logs.py tests/test_client_employees.py tests/test_client_roles.py -v
pytest -q          # full suite
```
Contract = D26 (tracker §2, PROJECT_DOCS §5.14). Quick manual try (server running, login done as in §1d; `$s` / `$h` same session):
```powershell
Invoke-RestMethod http://localhost:8000/api/roles -WebSession $s
Invoke-RestMethod http://localhost:8000/api/employees -WebSession $s
Invoke-RestMethod http://localhost:8000/api/audit-logs -WebSession $s      # owner login only
```
Assistant sandbox only (not your machine): these tests on SQLite, and a manual run on a real PostgreSQL 16 for the employee-delete FK problem (K32). The tests `…_K32` switch SQLite's `PRAGMA foreign_keys=ON` for their own duration; Postgres always enforces FKs.

### 1m) Sales Executive portal tests (Step 6a)
```powershell
cd backend
pytest tests/test_sales_exec.py -v
pytest -q          # full suite (606 from the last session + 235 new = 841 expected, UNVERIFIED as one run)
```
Contract = D27 (tracker section 2, PROJECT_DOCS 5.15). Sales executives are created by the Super Admin portal (Step 6b, not built yet), so for a manual try insert one yourself (from `backend/`, venv active, `.env` pointing at your DB; change the password):
```powershell
python -c "from app.database import SessionLocal; from app.models.platform import SalesExecutive; from app.core.auth import hash_password; db=SessionLocal(); db.add(SalesExecutive(name='Test Seller', username='seller1', password_hash=hash_password('ChangeMe-123'), commission_percent=10)); db.commit(); print('exec inserted')"
```
Server running (section 2), then in a second PowerShell (same pattern as section 1d; the sales cookie is `sales_session`):
```powershell
$s = New-Object Microsoft.PowerShell.Commands.WebRequestSession
Invoke-RestMethod http://localhost:8000/healthz -WebSession $s | Out-Null
$csrf = ($s.Cookies.GetCookies("http://localhost:8000") | Where-Object Name -eq "csrf_token").Value
$h = @{ "X-CSRF-Token" = $csrf }
Invoke-RestMethod -Method Post http://localhost:8000/api/sales-exec/login -WebSession $s -Headers $h -ContentType "application/json" -Body '{"username":"seller1","password":"ChangeMe-123"}'
Invoke-RestMethod http://localhost:8000/api/sales-exec/me -WebSession $s
Invoke-RestMethod http://localhost:8000/api/sales-exec/clients/new -WebSession $s     # plans
Invoke-RestMethod http://localhost:8000/api/sales-exec/dashboard -WebSession $s
Invoke-RestMethod http://localhost:8000/api/sales-exec/logout -WebSession $s
```
Expected: login `success : True`, `/me` shows the name, dashboard `clients` empty until you create one (`POST /api/sales-exec/clients`). Wrong password = `403 Access Denied`; POST without the CSRF header = `400` (correct). A client-portal URL with the sales cookie = `403`.
> The Python tests, a real uvicorn + curl run (curl, not PowerShell, on SQLite) and the insert snippet (on SQLite) ran in the assistant sandbox; the PowerShell commands themselves, Postgres and your machine did NOT.

### 1n) Super Admin portal tests (Step 6b-1) — **tests written, NOT run in the assistant sandbox**
```powershell
cd backend
pytest tests/test_superadmin.py -v
pytest -q          # full suite (841 expected after 6a, UNVERIFIED, + the new 6b-1 items)
```
Contract = D28 (tracker section 2, PROJECT_DOCS 5.16). The first Super Admin is created by `python -m scripts.seed` / section 1c (fresh DB) — no sign-up route exists. Server running (section 2), then in a second PowerShell (same pattern as 1d / 1m; the Super Admin cookie is `sa_session`; use YOUR super-admin username / password):
```powershell
$s = New-Object Microsoft.PowerShell.Commands.WebRequestSession
Invoke-RestMethod http://localhost:8000/healthz -WebSession $s | Out-Null
$csrf = ($s.Cookies.GetCookies("http://localhost:8000") | Where-Object Name -eq "csrf_token").Value
$h = @{ "X-CSRF-Token" = $csrf }
Invoke-RestMethod -Method Post http://localhost:8000/api/superadmin/login -WebSession $s -Headers $h -ContentType "application/json" -Body '{"username":"<your-super-admin>","password":"<your-password>"}'
Invoke-RestMethod http://localhost:8000/api/superadmin/me -WebSession $s
Invoke-RestMethod http://localhost:8000/api/superadmin/dashboard -WebSession $s
(Invoke-RestMethod http://localhost:8000/api/superadmin/clients -WebSession $s).clients | Format-Table id, client_code, shop_name, plan_name, status
Invoke-RestMethod http://localhost:8000/api/superadmin/logout -WebSession $s
```
Expected: login `success : True`, `/me` shows your username, `dashboard.stats` has the 10 counters, `clients` lists your shops. Wrong password = `403 Access Denied`; POST without the CSRF header = `400` (correct). **Do not try `POST .../clients/{id}/delete` on a real shop** — on PostgreSQL it is expected to answer `409` (K34, nothing is deleted); on a throw-away SQLite DB it really deletes.
> Nothing in this section (tests, uvicorn, curl, PowerShell, Postgres) has been run by the assistant: its sandbox had no `pytest` / `fastapi` and no network, only `py_compile` was possible.

### 1o) Super Admin portal part 2 tests (Step 6b-2) — **tests written, NOT run in the assistant sandbox**
```powershell
cd backend
pytest tests/test_superadmin_part2.py -v
pytest tests/test_superadmin.py tests/test_superadmin_part2.py -q    # both Super Admin files
pytest -q          # full suite (combined count UNVERIFIED)
```
Contract = D29 (tracker section 2, PROJECT_DOCS 5.17). Same login / CSRF pattern as 1n (cookie `sa_session`). Server running (section 2), then, after the 1n login lines (`$s`, `$h`):
```powershell
$b = "http://localhost:8000/api/superadmin"
(Invoke-RestMethod "$b/sales-executives" -WebSession $s).executives | Format-Table id, username, name, commission_percent, is_active
Invoke-RestMethod -Method Post "$b/sales-executives" -WebSession $s -Headers $h -ContentType "application/json" -Body '{"name":"Test Seller","username":"seller2","password":"ChangeMe-123","commission_percent":10}'
Invoke-RestMethod "$b/broadcasts" -WebSession $s
(Invoke-RestMethod "$b/logs?page=1" -WebSession $s).logs | Format-Table created_at, actor_label, action, details
```
Login-as / return trip needs a browser (the SPA navigates to `url` and later to `/api/superadmin/support-return/<return_token>`); the JSON half can be seen with `Invoke-RestMethod -Method Post "$b/clients/<id>/login-as" -WebSession $s -Headers $h` (returns `token` + `url`; the token lives 60 s). **Careful:** `force-logout` on a real shop really logs its users out. Sales executives can now be created through this API (replaces the manual insert snippet in 1m).
> Nothing in this section (tests, uvicorn, curl, PowerShell, Postgres) has been run by the assistant: its sandbox had no `pytest` / `fastapi` / `sqlalchemy` and no network; only `py_compile`, AST checks and a plain-Python differential of the commission parser were possible.

### 1p) FastAPI serves the React build (Step 10a)
```powershell
cd frontend ; npm install ; npm run build ; cd ..
cd backend
pytest tests/test_spa.py -v          # 14 tests, uses a temp folder - needs no build
uvicorn app.main:app --port 8000     # http://localhost:8000 = the whole app (no Vite needed)
```
With `frontend/dist/index.html` present the app serves it: `/assets/*` (cached), every other non-API GET = the React shell (`/login`, `/superadmin/...`, `/sales/...`). `FRONTEND_DIST` env var = another folder. No build = API only (what `pytest` and `npm run dev` use). CSP has no `unsafe-inline` (except `/api/docs` in dev).
> Assistant sandbox: full `pytest` 1431 passed (SQLite), Playwright against uvicorn alone passed. Not run on your machine, Postgres or `APP_ENV=production`.

### 1q) Procfile + offline launcher (Step 10b)
```powershell
# repo root (not backend/): double-click run_offline.bat, or
.\run_offline.ps1                   # builds frontend\dist if missing / older than its sources, then uvicorn on http://127.0.0.1:8000
.\run_offline.ps1 -Port 9000        # other port
.\run_offline.ps1 -Lan              # listen on all network cards (other shop PCs: http://<this-PC-IP>:8000)
.\run_offline.ps1 -ForceBuild       # always rebuild;  -SkipBuild = never build
cd backend ; pytest tests/test_deploy_files.py -v      # 8 items, only reads Procfile / launcher files
```
First run: a missing `backend\.env` is created from `.env.example` and the script stops - fill `SECRET_KEY` + `DATABASE_URL`, run again. It does not create / migrate the database. `APP_ENV` follows `.env` (see K37: `production` = Secure cookies + needs `REDIS_URL` or `ALLOW_MEMORY_RATELIMIT=true`; `development` = plain HTTP cookies, `/api/docs` open).
Cloud: the root `Procfile` is `web: cd backend && uvicorn app.main:app --host 0.0.0.0 --port $PORT --workers 4` (the platform sets `PORT`; locally it fails with an "invalid --port" error). Behind a proxy see K36 (`FORWARDED_ALLOW_IPS`); the platform must also install `backend/requirements.txt` and build `frontend/dist` (A97).
> Assistant sandbox: `tests/test_deploy_files.py` 8 passed; the Procfile command was run with `sh` (4 processes, `/healthz` 200, SPA shell). **`run_offline.ps1` / `.bat` were NOT run (no PowerShell there), nor any real platform, Postgres or Redis.**

### 1q-2) Desktop install: one service, one launcher (local-first S2c; replaces `run_offline.ps1` for customers)
`run_offline.ps1` (1q above) stays for DEVELOPMENT only (it needs Node, `.env`, an external database). A shop PC uses the service:
```powershell
# Administrator PowerShell, project NOT under C:\Users, Python installed for all users, PostgreSQL 16 zip unzipped, WinSW exe downloaded
cd C:\MedverseDev\backend
.\scripts\service\medverse_service.ps1 -Action install -WinSwExe C:\tools\WinSW-x64.exe -PgBin C:\pgsql\pgsql\bin   # -Mode single|lan_server|sync
.\scripts\service\medverse_service.ps1 -Action start      # starts PostgreSQL, migrates (backup first), web server, jobs, backups
.\scripts\service\medverse_service.ps1 -Action status | restart | stop | uninstall      # uninstall keeps the shop data
# normal user: open the app
.\.venv\Scripts\python.exe -m pip install -r requirements-desktop.txt
.\.venv\Scripts\python.exe -m app.desktop.launcher       # waits for the service, then the Medverse window (default browser as fallback)
```
Without Windows (development, Linux/macOS or a console): `DEPLOY_MODE=single MEDVERSE_PG_BIN=<pg bin> python -m app.desktop.medverse_service run --console` (Ctrl+C stops it cleanly; `python -m app.desktop.medverse_service status|stop`). Exit codes: 0 clean, 1 error, 2 config, 3 database update failed (the app is NOT started), 4 already running. Logs: `<ProgramData>\Medverse\logs\service.log` (rotating), `service_status.json`, `winsw\`, `postgres\`. `/healthz` in desktop modes also returns `version`, `mode`, `database {status, revision}`.
```
pytest tests/test_desktop_supervisor.py tests/test_desktop_launcher.py tests/test_healthz_modes.py tests/test_desktop_service_files.py -q      # no PostgreSQL needed
MEDVERSE_TEST_PG_BIN=/usr/lib/postgresql/16/bin pytest tests/test_desktop_supervisor_real.py -q    # real PostgreSQL, not as root, not on Windows
```
> Assistant sandbox (12 Nov 2026): the above tests passed (see docs/local-first/history/PROGRESS_HISTORY.md). **The service scripts, WinSW and the launcher window were NOT run on Windows.**

### 1r) End-to-end journeys (Step 10c)
```powershell
cd backend
pytest tests/test_e2e_portals.py -v          # 7 flows + registry check, in-process, CSRF ON (~20 s)

# the same flows against a RUNNING server (real HTTP, your Postgres):
#   terminal 1:  $env:APP_ENV = "development" ; uvicorn app.main:app --port 8000
python -m scripts.e2e_live --url http://localhost:8000 --admin <super-admin-username>      # asks for the password
python -m scripts.e2e_live --url http://localhost:8000 --admin root --only force_logout    # one flow
```
Flows (`scripts/e2e_flows.py`): onboarding (Super Admin / executive / owner), tenant isolation + no cookie works on another portal, expired and suspended shop = read-only (renew / activate lifts it), force-logout, support-mode handoff, executive vs executive (IDOR), CSRF on all 3 logins.
**The live runner WRITES to the server's database** (about 12 shops + 8 executives per run, names end with `-<tag>`, no delete route - K34): dev / staging DB only. Over plain `http://` the server must run with `APP_ENV=development` (production sets `Secure` cookies the client drops - K37); the runner says so. Logins are rate limited: a 429 makes it wait 61 s.
> Assistant sandbox: `test_e2e_portals.py` 8 passed, full suite 1447 passed, live runner 7/7 on uvicorn + PostgreSQL 16 (twice). **Not run:** a real browser, Windows, Redis, a hosting platform.

### 1s) Migrations - Alembic in backend/ (K39, Option A)
Files: `alembic.ini` (no database URL / secret), `alembic/env.py` (`Base.metadata`, URL = `backend/.env` `DATABASE_URL`), `alembic/script.py.mako`, `alembic/versions/` (baseline lives here), `scripts/generate_baseline.ps1`, `tests/test_migrations.py`. The 3 old Flask revisions are retired (they never created the base tables); the history starts with ONE baseline made from the current models. `seed.py` is unchanged.
```powershell
cd backend
# STEP 1 - once: make the baseline. Touches NO real database (empty scratch SQLite file in %TEMP%, removed afterwards).
.\scripts\generate_baseline.ps1
#   -> alembic\versions\0001_baseline.py ; open it and read it. Commit it.

# STEP 2 - your EXISTING database (read-only checks; nothing is written):
python -m scripts.check_models                 # table / column names vs the models
python -m alembic current                      # nothing printed = this DB was never stamped
python -m alembic check                        # types / indexes / constraints vs the models ("No new upgrade operations detected" is the good answer)

# STEP 3 - ONLY after steps 1-2 are clean, and take a backup first (pg_dump). The one and only write: the alembic_version row.
python -m alembic stamp 0001                   # first time
#   if alembic complains it cannot locate an old revision id from the Flask days:  python -m alembic stamp --purge 0001

# A brand-new empty database:
python -m alembic upgrade head ; python -m scripts.seed
# Later, after you change a model:
python -m alembic revision --autogenerate -m "what changed"    # read the file, then:  python -m alembic upgrade head
```

**0003 `manufacturers` (Config B1) on the real Postgres DB** - from `backend\`, venv active:
```powershell
.\scripts\upgrade_0003.ps1 -ShowSql      # only prints the SQL (no connection, nothing written)
.\scripts\upgrade_0003.ps1               # pg_dump backup into backend\backups\ (git-ignored), then alembic upgrade head, current, check, check_models
.\scripts\upgrade_0003.ps1 -BackupOnly   # backup only
```
Expected: `alembic current` = `0003 (head)`, `alembic check` = "No new upgrade operations detected", `check_models` = no differences. UNVERIFIED: the script was written without PowerShell / Postgres in the assistant sandbox.
`pytest tests/test_migrations.py -v`: config check always runs; the other 2 tests are SKIPPED only if `alembic/versions/` has no revision (the baseline `0001` is now in the repo, so they run) and check one head + `upgrade head` on a temp SQLite file == the models (a model change without a migration fails there). SQLite only: on your Postgres use `alembic check`.
> **0002 (2026-10-17, hand-written, NOT run):** adds `purchases.supplier_invoice_no`. An existing database must be stamped at `0001` first (backup, then `python -m alembic stamp 0001`), then `python -m alembic upgrade head`; a brand-new database: `python -m alembic upgrade head` then `python -m scripts.seed`.
> **0012 (2026-10-23, stockist ledger):** two new tables `purchase_bills` + `purchase_payments` and ONE nullable column `purchases.bill_id`; no backfill, nothing dropped. Before the new frontend is used: back up the DB, then from `backend\`: `python -m alembic upgrade head`, `python -m alembic current` (expect `0012 (head)`), `python -m alembic check`. Assistant sandbox: upgrade / downgrade / upgrade + `alembic check` ran on SQLite and PostgreSQL 16; NOT run on your real database. API: `routers/purchase_bills.py` (`/api/purchase-bills`, `/stockists`, `/stockists/{id}/ledger`, `/{id}/payments`); tests `tests/test_client_purchase_bills.py`.
> Assistant sandbox: **nothing here was run** (no sqlalchemy / alembic / pip access) - `py_compile` of `env.py` and the test file only. The baseline revision `0001` is now in the repo (generated on the user's machine, 24 tables); sandbox still did not run it. `alembic stamp --purge` and `alembic check` flags are from Alembic's documented CLI, UNVERIFIED here.

### 1t) Config section tests + mutation check (Phase 3, D31) - **tests written, NOT run in the assistant sandbox**
```powershell
cd backend
pytest tests/test_client_manufacturers.py tests/test_client_products_config.py -v     # 58 + 33 functions (69 + 38 items expected)

# only when those pass - do the new tests notice deliberate bugs?
python -m scripts.mutation_d31 --check          # no pytest: every mutation applies exactly once and still compiles
python -m scripts.mutation_d31                  # baseline, then 31 mutations; prints CAUGHT / SURVIVED per bug (takes a while)
python -m scripts.mutation_d31 --only M3 P4     # just these ids (python -m scripts.mutation_d31 --list shows them all)
```
`tests/test_client_manufacturers.py` = `/api/manufacturers` (+ the two backup / restore pins, A104). `tests/test_client_products_config.py` = only the NEW parts of `/api/products` (`pack_size / mfg_code / hsn_code`, `Medicine already exists.`, `import-codes`); the old `tests/test_client_products.py` is untouched.
`scripts/mutation_d31.py` edits `app/routers/manufacturers.py` / `app/routers/products.py` one bug at a time, runs the two files above and puts the original back (also on Ctrl+C; a leftover `*.mutbak` is restored at the next start). SURVIVED = a rule no test pins - paste it and the test gets added. Commit your work first anyway.
> Assistant sandbox: `py_compile`, AST checks (no duplicate names, fixtures resolve, no unused imports) and `mutation_d31.py --check` only. **pytest and the mutation run were never executed** (no pytest / fastapi / sqlalchemy).

### 1u) Bill Entry "Scan Bill" (Gemini, D36) - **tests pass in the assistant sandbox; the real Gemini call was NOT tried**
```powershell
# 1) one-time: put your Google AI Studio key in backend\.env (never commit .env)
#      GEMINI_API_KEY=your-key
#      GEMINI_MODEL=gemini-3.8-flash        # optional; change it if the screen says the model was not found
# 2) restart uvicorn (the .env is read at start)
cd backend
pytest tests/test_client_purchase_scan.py -v          # 54 items, Gemini is faked - no key / internet needed
```
**Cost + model testing (optional, all in `backend/.env`):** next to the Scan button there are two dropdowns, *model* and *thinking*; after each scan a line shows model, seconds, tokens (in / out / thinking) and an approximate cost, so models can be compared on the same bill. `GEMINI_MODELS` (comma list) limits what the dropdown offers, `GEMINI_THINKING=default|low|minimal` sets the default (thinking tokens are billed as output; `default` = old behaviour), `GEMINI_FALLBACK_MODELS` (default `gemini-3.6-flash`) answers when the default model is busy / overloaded (a model picked in the dropdown never falls back), `GEMINI_MAX_OUTPUT_TOKENS` caps one answer. A busy Gemini (429 / 5xx) is retried twice before that. API: `GET /api/purchases/scan/models`; `POST /api/purchases/scan` also takes `model` and `thinking`. Prices in `core/gemini_ocr.py:MODEL_INFO` are approximate.

Then Purchases -> Bill Entry -> **Scan Bill (Gemini)**, pick a bill photo: the supplier / bill no / date / rows fill in; red rows need a look; nothing is saved until you press **Save Bill & Update Stock**. API: `POST /api/purchases/scan` (see `PROJECT_DOCS.md` §5.8). The key stays on the server.

## Reset client data (Super Admin)

`POST /api/superadmin/clients/{id}/reset-data` with `{"confirm_code": "<client_code>"}` wipes every row of the shop except the client record, owner login(s), `payments`, the default branch and the Owner / Manager / Cashier / Worker roles. Irreversible; all sessions of the shop are logged out. Tests: `pytest tests/test_client_reset.py`.
