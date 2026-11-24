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
| `npm run build:desktop` | desktop bundle → `frontend/dist-desktop/` (S2e): Super Admin / Sales Exec / storefront pages nahi, sourcemap off, minified. Check: `cd ../backend; python -m scripts.desktop_build check --frontend ../frontend/dist-desktop` |

Backend alag URL par ho toh: `set VITE_BACKEND_URL=http://localhost:9000` (PowerShell: `$env:VITE_BACKEND_URL="http://localhost:9000"`) phir `npm run dev`.

## Structure
```
src/
  main.tsx            # React + Router + React Query + Toast + Auth providers, Bootstrap CSS
  App.tsx             # route map: /login, client portal (guarded), /status, /superadmin/* (9a), /sales/* (9b)
  styles.css          # legacy CSS subset (navbar, tabs, cards, footer)
  lib/api.ts          # fetch wrapper: cookies, CSRF header (+ csrf cookie bootstrap), {success,error} contract
  lib/nav.ts          # legacy navbar buttons + 8 tabs with their permission codes
  auth/AuthContext.tsx  # useAuth(): GET /api/auth/me, can/canAny, login, logout
  auth/guards.tsx     # RequireAuth, GuestOnly, RequirePerm
  layout/AppLayout.tsx  # navbar + tabs + footer of the client portal
  layout/SettingsModal.tsx  # Shop Settings modal (8c), opened from the navbar Settings button
  ui/Toast.tsx        # toast messages
  ui/Modal.tsx        # Bootstrap-class modal (Escape / backdrop / X close, no Bootstrap JS)
  ui/ProductAutocomplete.tsx  # product search dropdown (purchases form)
  ui/ConfirmDeleteModal.tsx, ui/Field.tsx  # shared delete-confirm modal + form row — reuse in new screens
  lib/hooks.ts        # useDebounced, useToastOnError
  lib/format.ts, lib/queries.ts  # fc / todayStr / expiry helpers; shared supplier + product lists
  ui/InvoiceModal.tsx, ui/PaymentModal.tsx  # invoice view / print / WhatsApp / refund + record-payment (shared by Billing, Sales, Ledger, Dashboard)
  lib/sales.ts        # sales / payments / customers / drafts types, saleBalance
  pages/              # LoginPage, DashboardPage (8l), ProductsPage (8e), BillingPage (8h), SalesPage (8i), LedgerPage (8j), SuppliersPage (8d), PurchasesPage (8f), ReportsPage (8g Expiry + returns, 8l SalesReportPanes), ComingSoon (stand-ins for employees / audit logs), StatusPage (/status), Placeholder
```
Login: backend (`uvicorn`, port 8000) chalu rakho, `npm run dev`, http://localhost:5173/login kholo. Koi frontend test tooling nahi hai (sirf `npm run typecheck` + `npm run build`).
8h–8l: user ki machine par typecheck + build + browser chal chuke (koi error nahi, `e953889`).

## Employees / Roles / Audit Logs (Step 8m)
`pages/EmployeesPage.tsx` (Employees + Roles pills), `pages/RolesPane.tsx` (roles + permission-grid modal), `pages/AuditLogsPage.tsx`; shared `Role` / `Employee` types + `useRoles()` in `lib/queries.ts`; `ui/Modal.tsx` has `size="xl"`. Routes `/employees` and `/audit-logs` (navbar buttons, permission `user_management.view`; Audit Logs is owner-only on the server). `pages/ComingSoon.tsx` is gone — every client route has a real page. Backend: `/api/employees`, `/api/roles`, `/api/audit-logs` (D26).
`npm run typecheck` + `npm run build` ran OK in the assistant's sandbox, plus a Playwright click-through against a real backend on PostgreSQL 16; run both on your machine too.

## Super Admin portal (Step 9a)
`src/superadmin/` — ek file per legacy screen (`templates/superadmin/*.html`): `SaLoginPage`, `SaDashboardPage`, `SaClientsPage`, `SaClientFormPage` (new + edit), `SaClientDetailPage`, `SaExecutivesPage`, `SaExecutiveFormPage` (new + edit), `SaBroadcastsPage`, `SaLogsPage`; `SuperAdminAuth.tsx` (own auth context, `GET /api/superadmin/me`), `SuperAdminApp.tsx` (guard + navbar + routes), `saHooks.ts` (`useSaAction`, `confirmAction`), `saTypes.ts`. Backend: `/api/superadmin/*` (D28 / D29, cookie `sa_session`).
Browser: http://localhost:5173/superadmin/login (Super Admin user `python -m scripts.seed` se bana tha; sales executives ab isi portal se bante hain). Routes: `/superadmin/{dashboard,clients,clients/new,clients/:id,clients/:id/edit,sales-executives,sales-executives/new,sales-executives/:id/edit,broadcasts,logs}`.
Support mode: client detail → "Login as Client" browser ko `/api/auth/support-handoff/<token>` par bhejta hai (60 s token); client portal ka **Logout** us session mein browser ko `/api/superadmin/support-return/<token>` par bhejta hai → wapas `/superadmin/dashboard`.
**Aapki machine par abhi chalaya nahi:** `npm run typecheck`, `npm run build`, browser. (Assistant sandbox ne 9b session mein teeno asli packages ke saath chala liye — upar 9b section.)

## Sales Executive portal (Step 9b)
`src/sales/` — ek file per legacy screen (`templates/sales/*.html`): `SalesLoginPage`, `SalesDashboardPage`, `SalesClientFormPage` (new + edit), `SalesClientDetailPage` (renew / assign trial / prepare credentials + payments), `SalesCredentialsPage`, `SalesCommissionPage`; `SalesAuth.tsx` (own auth context, `GET /api/sales-exec/me`), `SalesApp.tsx` (guard + header + routes), `salesHooks.ts` (`useSalesAction`), `salesTypes.ts`. Backend: `/api/sales-exec/*` (D27, cookie `sales_session`).
Browser: http://localhost:5173/sales/login (Sales Executives Super Admin portal se bante hain: `/superadmin/sales-executives/new`). Routes: `/sales/{login,dashboard,clients/new,clients/:id,clients/:id/edit,clients/:id/credentials,commission}`.
"Prepare Message" POSTs and opens `/sales/clients/:id/credentials` (the answer travels in router state; refresh = back-link only).
**Assistant sandbox (2026-10-15):** `npm install`, `npm run typecheck`, `npm run build` OK; Playwright vs uvicorn + SQLite: Sales click-through + Super Admin login-as round trip passed. **Aapki machine par abhi chalaya nahi** — pehle `npm run typecheck`, `npm run build`, phir browser mein dono portals.

## Served by FastAPI (Step 10a)
`npm run build` -> `frontend/dist`; then `uvicorn app.main:app --port 8000` (from `backend/`) serves it at http://localhost:8000 — no `npm run dev` needed. Deep links / refresh work (SPA fallback). `index.html` must not use inline `<script>` / `<style>` tags or `style="…"` markup (CSP has no `unsafe-inline`); React `style={{…}}` props are fine.

## Config screens (Phase 2)
Nav tab **Config** (last tab) = `/config`: pills Manufacturers / Stockists (the old Suppliers screen) / Medicines. `/suppliers` redirects to `/config?tab=stockists`. Bill Entry (Purchases) uses `src/ui/TypeAhead.tsx` for Item and Mfg. Check from `frontend/`: `npm run typecheck`, then `npm run build`.

## Scan Bill (Bill Entry)
Purchases -> Bill Entry has **Scan Bill (Gemini)**: `src/lib/billScan.ts` shrinks the photo (long side 2000 px, JPEG) and calls `POST /api/purchases/scan`; `PurchaseBillForm.tsx` fills the header + rows. Rows the server is unsure about are red until edited. Needs `GEMINI_API_KEY` in `backend/.env` (the browser never sees it).
