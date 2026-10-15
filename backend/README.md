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
Contract = D28 (tracker section 2, PROJECT_DOCS 5.16). The first Super Admin is created by `seed.py` / section 1c (fresh DB) — no sign-up route exists. Server running (section 2), then in a second PowerShell (same pattern as 1d / 1m; the Super Admin cookie is `sa_session`; use YOUR super-admin username / password):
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
