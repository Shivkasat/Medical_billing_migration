# Backend (FastAPI) — abhi tak kya chalega

Abhi **foundation + models + core auth (Step 3) + client auth router (Step 4a: `/api/auth/login`, `/support-handoff/{token}`, `/logout`) + settings router (Step 4b: `GET/POST /api/settings`) + suppliers router (Step 4c: `GET/POST/PUT/DELETE /api/suppliers`)** bane hain; baaki business endpoints (products, billing …) Step 4d se aayenge. Isse tu verify kar sakta hai ki:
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
Expected: `150 passed` (110 purane + 40 naye `tests/test_client_suppliers.py` ke). **Dhyan:** 110 pichhle (4b) session mein SQLite par chale the, lekin Step 4c ke 40 naye tests (aur 110 ka dobara run) sandbox mein **chale nahi** — us session mein network nahi tha, `pip install` fail hua. Isliye 150 abhi **UNVERIFIED** hai; tera pehla run apni machine par hai — fail aaye toh poora output paste kar.
Sirf Step 4c ke tests: `pytest tests/test_client_suppliers.py -v` (4b: `tests/test_client_settings.py`, 4a: `tests/test_client_auth.py`)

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
