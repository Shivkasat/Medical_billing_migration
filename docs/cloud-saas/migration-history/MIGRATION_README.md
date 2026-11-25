# Flask → FastAPI + React — initial setup

Repo ab sirf naya stack hai (FastAPI `backend/` + React `frontend/`). Purana Flask app repo mein nahi hai (10d: koi Flask file tracked nahi); wo alag folder `billing_app_full` mein hai.

## 1. Paste kaise karna hai
Repo root aisa dikhna chahiye:

```
Medical-Billing/            <- repo root
├─ Procfile run_offline.ps1 run_offline.bat .gitattributes
├─ backend/                 NEW  (FastAPI)
├─ frontend/                NEW  (React + Vite + TypeScript)
├─ MIGRATION_TRACKER.md     NEW  (kya hua / kya baaki — yehi mera "memory" hai)
├─ MIGRATION_README.md      NEW  (yeh file)
└─ .gitignore               NEW  (agar tera pehle se hai toh merge karna, overwrite nahi)
```
**Pehle:** purani `.env` ko git se hatao (`git rm --cached .env`) aur SECRET_KEY / DB password badlo.

## 2. Backend chalao (Terminal 1)
```powershell
cd backend
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt -r requirements-dev.txt
copy .env.example .env
notepad .env
```
`.env` mein purani Flask app wali `SECRET_KEY` aur `DATABASE_URL` daalo (**naya DB mat banao**), `APP_ENV=development`.
```powershell
python -m scripts.check_models      # models vs asli DB
pytest                              # smoke tests (in-memory SQLite, asli DB ko touch nahi karte)
uvicorn app.main:app --reload --port 8000
```

## 3. Frontend chalao (Terminal 2)
```powershell
cd frontend
npm install
npm run dev
```
Browser: http://localhost:5173

## 4. Verify checklist — yeh 4 cheezein mujhe batao
| # | Command / URL | Expected |
|---|---|---|
| 1 | `python -m scripts.check_models` | `Mappers OK` + `No differences found.` |
| 2 | `pytest` | `325 passed` expected (**UNVERIFIED** — 4e ke 111 naye items kisi ne chalaye nahi). **214 verified** (tune 4d ke baad apni machine par chalaya, 2026-10-10; 110 + 40 (4c) + 64 (4d); 4c ke baad 150, 4a ke baad 87, Step 3 ke baad 60, pehle 7); 214 + 111 (4e) = 325 |
| 3 | http://localhost:8000/healthz | `{"status":"ok"}` |
| 4 | http://localhost:5173 | green badge "backend OK" |

Kuch fail ho toh **poora error text** paste kar dena — screenshot se text paste better hai.

## 5. Ports
| Kya | Port |
|---|---|
| Purani Flask app | 5000 |
| FastAPI | 8000 (docs: `/api/docs`) |
| React dev server | 5173 |

## 6. Ek click mein chalao (Step 10b - offline launcher)
Repo root se `run_offline.bat` double-click karo (ya `.\run_offline.ps1`). Yeh `frontend\dist` na ho ya purana ho toh build karta hai (Node chahiye; Node na ho aur `dist` ho toh purana use hota hai), phir ek uvicorn `http://localhost:8000` par chalata hai - Vite / do terminal nahi chahiye. Pehli baar `backend\.env` banega aur script ruk jayega: `SECRET_KEY` + `DATABASE_URL` bharo, dobara chalao. Options: `-Port 9000`, `-Lan` (shop ke dusre PC), `-ForceBuild`, `-SkipBuild`.

**Update (local-first S2c):** `run_offline.*` ab sirf development ke liye hai. Customer PC ke liye naya flow: Windows service (`backend\scripts\service\medverse_service.ps1`) + launcher (`python -m app.desktop.launcher`); steps `backend/README.md` section 1q-2 mein. Windows par abhi NOT RUN.
Cloud: root `Procfile` ab uvicorn chalata hai (`web: cd backend && uvicorn app.main:app ...`). **Launcher Windows par abhi chala nahi hai (UNVERIFIED).** Details: `backend/README.md` 1q.

## 7. End-to-end check (Step 10c)
`cd backend ; pytest tests/test_e2e_portals.py` (in-process). Chalte server par: `python -m scripts.e2e_live --url http://localhost:8000 --admin <super-admin>` - **database mein test shops banata hai, sirf dev / staging DB**; server `APP_ENV=development` par ho (plain http). Browser E2E abhi nahi hai. Details: `backend/README.md` 1r.
