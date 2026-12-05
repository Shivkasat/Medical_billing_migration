# Medverse admin dashboard (S7)

A small React + TypeScript app for the licence server's admin API (`/admin/v1`). It is served by the licence server itself under `/admin-ui/` (same origin, strict Content-Security-Policy).

```
npm install            # first time
npm run build          # tsc + vite build  -> dist/
npm test               # helper and source-rule tests (Node 22)
# run the licence server with  LICENSE_ADMIN_UI_DIR=<this folder>/dist  and open  https://<server>/admin-ui/
# development: LICENSE_ADMIN_URL=http://127.0.0.1:8480 npm run dev   (proxies /admin/v1)
```

Pages: Overview (counts, stale computers, versions), Customers, Licences (create, renew, revoke, reinstate, deactivate a computer, live sync status of the shop), Computers (fleet list and refused requests), Releases (register a signed manifest), Audit log, Account (password, two-step sign-in), Admin users (owner).
The server decides what each role may do; the page only hides what would answer 403. The session token lives in `sessionStorage` (gone when the tab closes), is sent only as a Bearer header and is never put in a URL or logged. No screen touches a customer's local database; the dashboard cannot sign, upload or promote a release.
