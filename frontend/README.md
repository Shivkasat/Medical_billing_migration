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
  main.tsx            # React + Router + React Query + Toast + Auth providers, Bootstrap CSS
  App.tsx             # route map: /login, client portal (guarded), /status, placeholders for the other 2 portals
  styles.css          # legacy CSS subset (navbar, tabs, cards, footer)
  lib/api.ts          # fetch wrapper: cookies, CSRF header (+ csrf cookie bootstrap), {success,error} contract
  lib/nav.ts          # legacy navbar buttons + 8 tabs with their permission codes
  auth/AuthContext.tsx  # useAuth(): GET /api/auth/me, can/canAny, login, logout
  auth/guards.tsx     # RequireAuth, GuestOnly, RequirePerm
  layout/AppLayout.tsx  # navbar + tabs + footer of the client portal
  ui/Toast.tsx        # toast messages
  pages/              # LoginPage, ComingSoon (stand-in screens), StatusPage (/status), Placeholder
```
Login: backend (`uvicorn`, port 8000) chalu rakho, `npm run dev`, http://localhost:5173/login kholo. Koi frontend test tooling nahi hai (sirf `npm run typecheck` + `npm run build`).
