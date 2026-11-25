> **Superseded in part:** Next.js is no longer supported. See `REACT_FIRST_WEBSITE_MANAGER.md` for the current architecture.

# Custom Website Manager — audit, gap analysis and phase 1

Base commit `394a532` (user-given). Rule of the whole feature: **frontend presentation only**. Business data and operations stay in the existing ShivBilling admin panel / backend; a custom frontend only *displays* them through the existing APIs.

## 1. Audit — what already exists (reuse, do not rebuild)

| Requirement (spec §) | Existing capability | Where |
|---|---|---|
| Products, categories, prices, MRP, GST | Medicines / categories master; storefront lists only opted-in products (`storefront_products.is_listed`), selling price > 0 | `core/storefront_catalog.py`, `routers/products.py`, `routers/categories.py` |
| Offers | `storefront_offers` (percent / amount, products / categories / all, dates, active flag); best single offer per line, re-validated server-side | `models/storefront.py`, `core/storefront_catalog.py`, owner screen `WebsiteOffersPane.tsx` |
| Branch-wise stock | `branch_stock`; public `?branch=` (active branch of THIS shop only, else 404); availability = stock − expired − web reservations; only In / Low / Out of stock shown | `core/branch_stock.py`, `routers/storefront_public.py` |
| Cart, checkout, orders, tracking | `POST /cart/quote`, `POST /orders` (idempotency key, server-side pricing, no browser prices), `/orders/track`, `/orders/cancel`; statuses placed → confirmed → ready → completed / rejected / cancelled | `core/storefront_orders.py` |
| Payments / refunds | Counter billing + refunds + payments exist; **the website has no online payment by design** (orders are paid / billed at the shop) | `routers/payments.py`, `routers/refunds.py`, `STOREFRONT.md` §2 |
| Store information | Published settings snapshot: name, phone, address, hours, delivery / pickup, WhatsApp, SEO | `core/storefront_settings.py` |
| Banners / marketing content | 0–5 banner images, logo, category pictures, product photos, About section | `StorefrontAsset`, `WebsitePane.tsx` |
| WhatsApp ordering | Server-built `wa.me` link from server-priced data | `core/storefront_whatsapp.py` |
| Tenant resolution | Host name → active `storefront_domains` row → published, non-suspended, non-expired shop; unknown host = generic 404; no tenant id in URL or body | `core/storefront_host.py` |
| Tenant isolation in code | `TenantScope`; every public query is scoped by the resolved client | `core/tenancy.py` |
| Presentation settings | 3 themes, 3 homepage layouts, 2 colours, banner / About switches — the *built-in* template only | `core/storefront_settings.py` |
| Super Admin | Per-client detail page with cards (branches), audit log (`PlatformAuditLog`) | `SaClientDetailPage.tsx`, `routers/superadmin_branches.py` |
| Security headers | CSP `default-src 'self'`, `frame-ancestors 'none'`, nosniff, CSRF double-submit | `main.py`, `core/csrf.py` |

**Not present before this change:** any ZIP upload, archive inspection, website version table, custom-frontend storage, deployment pipeline, or per-client custom frontend serving. (`grep` for `zipfile`, `UploadFile`, `website_version`: no hits.)

## 2. Gap analysis

| # | Gap | Decision |
|---|---|---|
| G1 | Super Admin cannot select a client and upload a frontend ZIP | **Built (phase 1)** |
| G2 | No secure ZIP inspection / type detection (static HTML, Vite source, built output) | **Built (phase 1)** `core/website_zip.py` |
| G3 | No separate website versions; failed upload must keep the active one | **Built (phase 1)** `website_versions`, `is_current` untouched by a refused upload |
| G4 | No place to see what a ZIP is and why it was refused | **Built (phase 1)** per-version report in the Super Admin card |
| G5 | Deployment pipeline / serving a custom site on the shop host | **Integration dependency — NOT built.** The API and UI say "Not deployed". Needs: build sandbox (Vite build with install scripts disabled, no secrets, no network except registry), static output store, host router that serves the active version for the shop's host and still sends `/api/*` to the app, per-site CSP. Uploaded code must never run on the app server |
| G6 | Design-only settings for the **built-in** storefront beyond 3 themes / 3 layouts / 2 colours (typography, section order, spacing, card style, header/footer, responsive options) | **Not built.** Candidate phase 2 as extra *presentation* keys in `storefront_settings.py` (validated like the existing ones). Needs your decision on which options |
| G7 | Public API surface a custom frontend would want | Existing endpoints cover products, categories (in `/home`), offers, branches, store info, quote, order, track, cancel, WhatsApp link. **Gaps to verify when the first real custom site is built:** no `GET /categories` on its own (use `/home`), no public offer list on its own (use `/home`), no product search facets. Add only on a concrete need |
| G8 | CORS / CSP for a custom site | A site served on the shop host is same-origin, so no CORS. Per-site CSP belongs to G5 |
| G9 | Existing content-management gaps (the spec says document, do not silently add) | Business content is already editable in the admin panel. Not editable there today: homepage section *text blocks* beyond tagline / description / About, and custom pages. A custom frontend must therefore keep static copy inside its own code or wait for a decision on a content module |
| G10 | Sales Executive / owner access to the manager | Super Admin only in phase 1 (the spec's "administrator"). Owners keep the existing Website tab |

## 3. What phase 1 adds

* Tables `website_versions`, `website_packages` (migration `0020`, additive). No business columns, no copy of products / prices / stock / offers / orders.
* `GET /api/superadmin/clients/{id}/website` · `POST …/versions?filename=&label=` (raw ZIP body) · `GET …/versions/{vid}` · `GET …/versions/{vid}/download` · `POST …/versions/{vid}/select` · `DELETE …/versions/{vid}`. Super Admin session only (403 before 404); client id and version id are both in every query; every action writes a `PlatformAuditLog` row.
* Frontend: `superadmin/SaWebsiteCard.tsx` on the client detail page; `lib/api.ts` `uploadFile`.
* `select` only **records** the intended current version. `deployment_status` stays `not_deployed`; the response and the card say so. Nothing is called live or published.

### ZIP inspection (in memory, nothing extracted, nothing executed)

Refused: not a ZIP; > 25 MB; > 3000 files; > 150 MB unpacked; file > 30 MB; absolute / drive / `..` / backslash / control-character paths; symlinks; encrypted members; case-insensitive duplicates; a member whose real bytes differ from its declared size (checked by reading every member) or a bad CRC; compression ratio > 200 on files > 1 MB; nested archives; server-side or executable types (`.php .py .sh .exe .dll .jar …`); secrets (`.env`, `.pem`, `.npmrc` …); `.git`; `node_modules`; any file type outside the web allow-list; no `index.html` at the root (or inside a single top-level folder); a `package.json` that is not a Vite project or has no `build` script; `index.html` pointing at `/src/` without a `package.json`.
Detected: `built_static` (index.html loads hashed `/assets/*.js`), `static_site` (plain HTML / CSS / JS), `react_vite_source`.
Warnings (heuristic, not a guarantee): no use of `/api/storefront/public`; other hosts referenced; `client_id` / `tenant_id` in code; JSON that looks like hard-coded price / stock data; install lifecycle scripts in `package.json`; scripts inside SVG.

Limits per client: 30 stored validated versions (delete one to upload more); the 20 newest refused uploads are kept as report-only rows (no bytes).

## 4. Security notes

* The inspection is a hygiene gate, **not** the security boundary. Prices, stock, discounts, tenant, branch and order validation are enforced by the existing backend for every request, whoever wrote the frontend.
* The ZIP is stored as DB bytes (same approach as the storefront images). Raise `MAX_ZIP_BYTES` only together with the DB / host limits.
* The deployment phase must re-run the inspection, build in an isolated sandbox with install scripts disabled, and serve the output from a separate origin / path with its own CSP.

## 5. Testing

`backend/tests/test_website_manager.py` (inspector rules, upload permissions, per-client isolation, failed-upload preservation, download / select / delete, caps, "no business-data endpoints" guard). Not covered: a browser run of the Super Admin card; deployment (does not exist).

## 6. Release 1 - process, serve, publish, roll back a STATIC site (verified locally only)

Status: implemented and verified on `localhost` (real uvicorn + worker + Chromium, throw-away SQLite). **Not verified:** DNS, TLS, a production reverse proxy, Postgres. Do not call a site live for customers until `Verify` passes on the real address.

### What a Super Admin can do now
Upload (phase 1, unchanged) -> **Process** (background worker) -> **Publish** -> **Verify** -> **Roll back** / **Unpublish**. The built-in Website Builder storefront is the fallback at every step: unpublish, a failed or missing build, a suspended / expired / unpublished shop, an unknown host, the kill switch, or any gateway error all leave the built-in storefront in place.
Only `built_static` and `static_site` ZIPs can be processed. A `react_vite_source` project is stored but cannot be published (no build sandbox yet): upload the exported output instead (Next.js `output: 'export'` -> `out/`, Vite -> `dist/`). The ready-made storefront patch + ZIP are described in the storefront's own README.

### Architecture
* `core/website_build.py` (worker process, `python -m app.worker`): re-checks the stored ZIP's sha256, re-runs `inspect_zip`, keeps only web file types (no `.map`, `.ts`, `.md`, lock files, dot-folders), requires `index.html`, caps the served size, stores every file with its sha256 and, for HTML, the CSP hashes of its inline `<script>` / `<style>`. All rows are written in one transaction; the build becomes `ready` last. Nothing from the archive is executed; nothing is extracted to disk.
* `core/site_gateway.py` (ASGI middleware, outermost, **off unless `WEBSITE_SERVING_ENABLED=true`**): `/api*` and `/healthz*` go straight to the app before any lookup; the host is resolved by the SAME `resolve_store()` the built-in storefront uses (Host header only, `X-Forwarded-Host` ignored unless trusted + trusted peer); then publication -> validated version -> `ready` build, with the client id checked at every hop; then the exact stored file (no file system = no path traversal), SPA fallback to `index.html` for extension-less paths, 404 for a missing file. It answers before the `/assets` mount, so a custom site's `/assets/*` and `/_next/*` cannot collide with the built-in app's.
* `core/website_publish.py` + `routers/website_publish.py`: the single `website_publications` row per client is the only thing that makes a site visible. Publish / rollback / unpublish run in ONE transaction with their audit event under a row lock, and require `expected_live_version_id` (stale screen -> 409). `is_current` ("Select") is unrelated and never read by serving.
* `core/website_verify.py`: probes the real HTTP path (site served with the expected `X-Site-Version`, SPA fallback, missing file 404, `/healthz` and `/api` answered by the app, CSRF cookie, spoofed `X-Forwarded-Host` ignored).
* Tables (migration 0021, additive): `website_builds`, `website_files`, `website_publications`, `website_publish_events` (append-only audit trail; the platform audit log gets a row too).

### Storage decision
Built files live in the database (`website_files`), like the storefront images. + Works on SQLite and Postgres, no persistent disk, visible to web and worker alike (they may be different machines on a PaaS), activation / rollback are one atomic pointer flip because files are immutable per version. - Every static request reads the DB (hashed assets are cached by the browser; a disk / object-store backend can later sit behind `site_gateway._find`), and the DB grows by the served size of each processed version (~0.8 MB for the storefront). There is no automatic purge yet: delete versions you no longer need (a live version cannot be deleted).

### Settings (environment)
`WEBSITE_SERVING_ENABLED` (default false), `WEBSITE_MAX_SERVED_MB` (50), `WEBSITE_HOST_CACHE_SECONDS` (3: publish / rollback is visible within this on every worker; the process that handled the change is updated immediately), `WEBSITE_VERIFY_BASE_URL` (LOCAL testing only: send the Verify probe there with the shop's Host header; leave blank in production), `WEBSITE_VERIFY_ALLOW_PRIVATE` (development only).

### Run it locally (no domain needed)
1. `WEBSITE_SERVING_ENABLED=true`, `STOREFRONT_BASE_DOMAIN=lvh.me` in `backend/.env`; run the app and `python -m app.worker`. `alembic upgrade head`.
2. Make a shop's website address active (existing flow), upload the ZIP in Super Admin -> client -> Website, Process, Publish, Verify. `shopN.lvh.me:<port>` resolves to 127.0.0.1 in your browser.
3. One-command proof on a throw-away DB: `python scripts/local_custom_site_e2e.py --zip <storefront-out.zip> --frontend-dist ../frontend/dist --browser`.
`database.py`: a SQLite FILE now uses a normal connection pool (in-memory SQLite, used by the tests, keeps the shared connection). The old single shared connection made parallel requests collide (`sqlite3.InterfaceError`), which a browser loading a page's scripts triggers immediately.

### Security rules
Host from the Host header only; tenant id never from the URL / body; custom-site responses carry nosniff, DENY framing, `Vary: Host` and a CSP of `'self'` + the hashes of that HTML file's inline scripts (no `unsafe-inline` / `unsafe-eval`, `connect-src 'self'`, SVG sandboxed); no cookies on static files; the site's own API calls run through the normal stack (CSRF double-submit, rate limit, tenant resolution). A site's JavaScript is same-origin with the shop's API: it can call every `/api/*` endpoint of that host (it has no session there). Restricting a custom host to `/api/storefront/public/*` is a possible hardening, not done.

### Not done / remaining blockers
Build sandbox for source projects; wildcard DNS / TLS / reverse proxy (any CDN or proxy cache key MUST include the Host, because every site shares `/assets/*` and `/_next/*`); Postgres run of migrations 0020 / 0021; rate limiting of static requests (they bypass SlowAPI - use the proxy / CDN); purge of old processed versions; a Super Admin card browser test (the card builds and type-checks, but was not clicked through).

## 7. Release 1.1: upload a SOURCE project, the server builds it

A Super Admin can now upload the project source (Next.js static export, or Vite) instead of a built `out/` / `dist/` folder.

* **Validator** (`core/website_zip.py`): a package.json that depends on `next` is classified `next_source` (checked before Vite). It is refused unless
  `next.config.*` sets `output: "export"`, an `app/` or `pages/` folder exists, and the `build` script is exactly `next build` (or `vite build`).
  Custom build commands are refused (`BUILD_SCRIPT_OK`).
* **Runner** (`core/website_sandbox.py`, called by the worker only): OFF by default. `WEBSITE_BUILD_RUNNER=local` turns it on. It extracts the inspected archive
  into a temp dir, installs with `--ignore-scripts` (pnpm `--frozen-lockfile` / `npm ci`), then runs `<pm> run build` as an unprivileged user (`nobody` when the
  worker is root), in its own process group, with timeouts (300 s install + 300 s build), CPU / file-size / process limits, a scrubbed environment
  (no DATABASE_URL / SECRET_KEY; only proxy / CA settings reach the install step) and an empty network namespace for the build step when the OS allows it
  (the build note says "network isolated" or "NOT isolated").
* **Output is untrusted**: `out/` (or `dist/`) is zipped and passes the SAME inspector + static processing as an uploaded built ZIP before anything is stored.
* UI: source versions show "Build & process"; a failed build shows the compiler error in the card.
* **Limits / honest status**: running a project's build executes the project's config code (next.config / plugins). Local mode is for development and trusted tenants.
  For production run the worker's build step in a container / microVM that has no access to the database or application files. Verified locally only
  (single Linux host, SQLite, pnpm 10 with the project's packageManager pin).
* AI prompt for generating compatible storefronts: `STOREFRONT_AI_PROMPT.md`.
* **Windows**: the module imports on Windows (no `pwd` / `resource` needed) and builds source projects, but WITHOUT privilege drop, resource limits or network isolation (the build note says "NOT isolated"). Fine for your own machine, not for untrusted tenants. Windows path was simulated on Linux only, not run on a real Windows host.
