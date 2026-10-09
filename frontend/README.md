# Frontend (React + Vite + TypeScript)

## Pehli baar
Node.js chahiye (LTS, version 20 ya upar) — https://nodejs.org se install karo, phir naya terminal kholo.
Check: `node -v` aur `npm -v` dono chalne chahiye.

```powershell
cd frontend
npm install
npm run dev
```
Browser mein http://localhost:5173 kholo. **Backend (uvicorn, port 8000) pehle se chalna chahiye** —
page par "backend OK" green badge dikhna chahiye.

## Commands
| Command | Kaam |
|---|---|
| `npm run dev` | dev server (5173), `/api` aur `/healthz` ko FastAPI (8000) par proxy karta hai |
| `npm run typecheck` | TypeScript errors check |
| `npm run build` | production build → `frontend/dist/` (FastAPI baad mein isse serve karega) |

Backend alag URL par ho toh: `set VITE_BACKEND_URL=http://localhost:9000` (PowerShell: `$env:VITE_BACKEND_URL="http://localhost:9000"`) phir `npm run dev`.

## Structure
```
src/
  main.tsx            # React + Router + React Query + Bootstrap CSS
  App.tsx             # route map (3 portals)
  lib/api.ts          # fetch wrapper: cookies, CSRF header, {success,error} contract
  pages/              # StatusPage (temporary), Placeholder
```
