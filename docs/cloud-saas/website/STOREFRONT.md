# Website Builder (Storefront) — setup, architecture, limitations

One shared app serves every shop's public website. The shop is chosen **only by the hostname**
(`shop1.lvh.me` locally, `shop1.shivkasat.com` later). No payment code exists in this feature.

> Status: code written and manually reviewed, **automated tests have NOT been run yet**
> (`backend/tests/test_storefront.py` is ready for the next session).

## 1. Run locally (nothing to buy, no DNS, no hosts-file edits)

`lvh.me` and every `*.lvh.me` name always resolve to `127.0.0.1`.

```bash
# backend (terminal 1)
cd backend
cp .env.example .env            # keep STOREFRONT_BASE_DOMAIN=lvh.me, STOREFRONT_PUBLIC_PORT=5173; fill SECRET_KEY as before
alembic upgrade head            # migrations 0007 (8 new storefront_* tables) + 0008 (one nullable photo column); nothing existing is altered
python -m scripts.seed_storefront_demo   # OPTIONAL: 3 demo shops (refuses to run in production)
uvicorn app.main:app --reload --port 8000

# frontend (terminal 2)
cd frontend
npm install
npm run dev                     # Vite on 127.0.0.1:5173
```

| What | URL |
|---|---|
| Billing dashboard (owner) | `http://localhost:5173` → top tab **Website** |
| Shop 1 (Modern Green · Product Grid · delivery+pickup) | `http://shop1.lvh.me:5173` |
| Shop 2 (Professional Blue · Category First · delivery only) | `http://shop2.lvh.me:5173` |
| Shop 3 (Minimal White · Offers First · pickup only) | `http://shop3.lvh.me:5173` |

Demo owner logins: `demo_shop1`, `demo_shop2`, `demo_shop3` / `demo-pass-12345`.
Your own shop: Config → Website → set the address on the **Publish** tab, list products on **Products**, then **Publish**.

Host / proxy / trusted-host settings (already applied in `frontend/vite.config.ts`):
* `server.host = 127.0.0.1` (lvh.me is IPv4) and `server.allowedHosts = [".lvh.me", ...]` (newer Vite rejects unknown Host headers).
* Proxy `changeOrigin: false` — **must stay false**: the backend reads the original `Host` header; `true` would rewrite it to `localhost:8000` and every shop would be "not found".
* Backend serving the built frontend directly (`:8000`): use `http://shop1.lvh.me:8000` and set `STOREFRONT_PUBLIC_PORT=8000`.
* No global trusted-host middleware was added (it could break existing deployments). Safety comes from resolution rules: only active `storefront_domains` rows resolve; everything else gets the same `404 {"success":false,"error":"Store not found."}`.
* `X-Forwarded-Host` is ignored unless `STOREFRONT_TRUST_FORWARDED_HOST=true` **and** the direct peer is in `STOREFRONT_TRUSTED_PROXIES`. Prefer forwarding the original Host header instead.

## 2. How it works

* **Tenant resolution** `core/storefront_host.py`: Host → `storefront_domains` (status `active`) → shop. Shop must be *published*, not suspended, not expired.
* **Draft vs live**: owner edits `draft_settings`; **Publish** copies a snapshot to `published_settings`; the public site and checkout use only the snapshot. Unpublish → public 404. Products and offers are live data.
* **Catalogue**: opt-in. Only products with a `storefront_products` row `is_listed=true` and a selling price > 0 are visible. Customers never see purchase price, supplier, barcode or exact stock (only In stock / Low stock / Out of stock). Rx products are **enquiry-only** unless the owner turns on "Allow online orders for Rx medicines" (then the customer must tick a prescription acknowledgement and staff must tick "prescription checked" before billing).
* **Availability** = `products.stock_qty` − expired batch qty − qty reserved by active web orders.
* **Order flow**: `placed` → `confirmed` | `rejected` → `ready` → **Create bill** → `completed`; `cancelled` possible before completion. Allowed transitions are enforced in `core/storefront_orders.py`; `completed` is reachable only through *Create bill*.
* **Inventory**: placing an order **reserves**, it does not deduct. *Create bill* (`core/storefront_billing.py`) uses the same locks, stock check, FEFO draw-down, invoice numbering and Sale/SaleItem columns as `POST /api/sales`; `routers/sales.py` is untouched. Reject/cancel releases the reservation. Retrying *Create bill* returns the same bill (no second deduction).
* **Concurrency**: placement locks the shop's `clients` row (the same lock billing takes) then the product rows, recomputes availability, then inserts. **Duplicates**: the browser sends one random `idempotency_key` per checkout; unique `(client_id, idempotency_key)` plus a pre-check make retries return the same order and tracking link.
* **Never trusted from the browser**: prices, discounts, totals, stock. It sends product ids + quantities only.
* **Tracking**: order number + 40-char HMAC token (derived from the server secret; nothing to leak from the DB). Public tracking shows no address, masked phone. Same 404 for wrong number or token. Rate limited.
* **Offers**: percent (% of line) or amount (₹ off *per unit*); products/categories/all; start/end date; active flag. Best single offer per line, never stacked. Re-validated server-side on every quote/order.
* **WhatsApp**: safe mode. Server builds a `wa.me/<store number>?text=…` link from server-priced data (nothing is sent by us, no credentials). `core/storefront_whatsapp.py` has an `OrderNotifier` hook (log-only) where WhatsApp Business Platform templates can be added later.
* **Uploads**: PNG/JPEG/WebP only, ≤ 600 KB, type from magic bytes (SVG refused), stored in DB, served only for the owning shop and only if referenced by the published settings.
* **Custom domains**: owner can only *request*; it never resolves until a Super Admin activates it (`POST /api/superadmin/storefront/domains/{id}/activate`).

APIs: public `/api/storefront/public/*`, owner `/api/storefront/admin/*` (permissions: `settings.view/edit`, `billing.view/create`; shop comes from the login, never from a client-sent id), super admin `/api/superadmin/storefront/*`.

## 3. Later: production (not done, nothing deployed)

1. Buy `shivkasat.com`; set `STOREFRONT_BASE_DOMAIN=shivkasat.com`, `STOREFRONT_PUBLIC_SCHEME=https`, `STOREFRONT_PUBLIC_PORT=` (blank) on the server.
2. **Wildcard DNS**: `A`/`CNAME` for `*.shivkasat.com` → your server/host, plus the dashboard host (e.g. `app.shivkasat.com`; `app`, `www`, `api`, `admin` are reserved labels).
3. **Wildcard DNS alone is not enough**:
   * **HTTPS**: a wildcard certificate `*.shivkasat.com` (Let's Encrypt wildcard needs the DNS-01 challenge; Cloudflare/most hosts do it for you).
   * **Host routing**: the platform/reverse proxy must accept arbitrary subdomains and forward the **original Host header** to the backend (nginx `proxy_set_header Host $host;`). Render/Railway/Fly each need wildcard domain support enabled in their dashboard.
   * **Frontend + API on the same hostname**: the SPA calls `/api/...` on the same host, so the proxy must serve both on every subdomain.
4. **Custom domains** (`www.mystore.com`): customer adds a CNAME to your platform, you verify ownership (TXT `_billing-verify.<host>` = token shown in the dashboard), activate in Super Admin, and you need a certificate per domain (on-demand TLS, e.g. Caddy, or the host's custom-domain feature).
5. Cookies are host-only, so the dashboard session is never sent to shop hosts.

## 4. Files

New backend: `app/models/storefront.py`, `alembic/versions/0007_storefront.py`, `app/core/storefront_{host,settings,catalog,orders,billing,whatsapp,views}.py`, `app/routers/storefront_{public,admin,superadmin}.py`, `tests/test_storefront.py`, `scripts/seed_storefront_demo.py`, `scripts/storefront_concurrency_check.py`.
Modified backend: `app/config.py` (storefront settings), `app/main.py` (3 `include_router` lines + imports), `app/models/__init__.py` (import), `.env.example` (storefront block appended), `tests/test_models.py` (expected-table list: see note below).
New frontend: `src/storefront/{types.ts,storeApi.ts,cart.ts,storefront.css,StorefrontShell.tsx,StorefrontApp.tsx}`, `src/pages/Website{Pane,CatalogPane,OffersPane,OrdersPane}.tsx`.
Modified frontend: `src/main.tsx` (boots storefront when the server says the host is a shop), `src/pages/ConfigPage.tsx` (new "Website" pill), `vite.config.ts` (dev host settings above).

## 5. Limitations / follow-ups

* **Tests not run yet.** Also run `tests/test_migrations.py` (migration/model drift) and `npm run build` (type-check) first — I could not run either here.
* `tests/test_models.py` listed 27 tables and did not include the two WhatsApp tables from your last commit, so it looked already stale; I added WhatsApp + the 8 storefront tables.
* Counter billing (`POST /api/sales`) is unchanged and does not know about web reservations: a counter sale can use stock reserved for a web order. *Create bill* then fails with "Insufficient stock" and the owner decides. FEFO (existing behaviour) also draws expired batches first.
* Real parallel-request safety relies on PostgreSQL row locks (no-ops on SQLite): run `scripts/storefront_concurrency_check.py` against Postgres.
* SEO tags are set client-side (SPA); no server-side rendering/sitemap yet, so crawlers that don't run JS see the generic page.
* Offer product picker takes product IDs (no search UI yet). Per-shop delivery PIN-code zones, customer accounts, email notifications, online payment: out of scope.
* Super Admin has the custom-domain API but no screen yet.
* Cart/privacy: customer name/phone/address are stored on the order for fulfilment; define a retention policy (e.g. anonymise completed orders after N months) before launch. Pharmacy/Schedule-drug/e-pharmacy rules differ by state; compliance is the shop owner's responsibility — please get this reviewed locally.
* Public browse endpoints are exempt from the global 200/hour limit; order, track, cancel, quote and WhatsApp-link endpoints have their own limits.

## 6. Design update (v2)

* Storefront is now laid out like a pharmacy marketplace (not a copy): top info strip, big search bar, category menu bar, **moving banner carousel**, trust strip, **category tiles**, **scrolling product shelves** (Trending now / Best offers / one per category), product cards with photo, "x% OFF" ribbon, MRP strike-through, ADD → quantity stepper.
* **Product photos**: Website → Products → *Add* photo per medicine (shrunk in the browser to 800 px JPEG; stored in the DB; served only for listed products of that shop). Category tiles use the first photo of that category. No photo = coloured letter placeholder.
* **Banners are optional** (0-5). With none, a coloured header with store name + tagline is shown. With 2+ they slide automatically (switch in Design tab; visitors get arrows, dots and pause).
* "Trending now" = most ordered through the website (cancelled/rejected excluded), topped up with newest listed products.
* **Website is its own top tab** (permission `settings.view`), no longer inside Config.
* Not added (needs separate legal/storage design): prescription upload, ratings/reviews, lab tests, subscriptions.

## 7. Design update (v3) and fixes

* **Bug fixed - images did not show / uploads looked broken.** PostgreSQL returns stored image bytes as a `memoryview`; the image endpoints passed that straight to the response, which failed with HTTP 500 (SQLite in the tests returns real bytes, so the tests did not catch it). Both image endpoints now use `bytes(...)`. Logo, banners and product photos need this fix.
* **Banner switch** (Website -> Design): *Show banner on the home page*. ON = carousel (or a branded header when no image was added). OFF = no banner and no trust strip: customers see categories and products straight away.
* **About us section**: description, address, phone, email and opening hours in one card at the bottom of the home page; switch in Store info -> *Show the About us section* (hidden automatically when nothing is filled in).
* New look: sticky blurred header with pill search, circular category tiles, lifted product cards, gradient offer cards, dark footer with quick links and hours, floating "View cart" button, loading skeletons, two-column product page. Three themes change colours, corner radius and shadows (Minimal White = square corners, black footer, uppercase headings).

## 8. Categories (v4)

* **Config -> Categories** (new pill): the shop's category list (add / rename / delete). Rename also updates every medicine and website offer that used the old name; delete is refused while medicines use it. Names that medicines already use show as "from medicines" with an *Add to list* button, so old data needs no migration.
* **Medicine form (Config -> Medicines and Inventory form)**: Category is an optional **searchable dropdown** (type to filter, "No category" clears, "+ Add ..." creates a new one if you may). Stored as plain text in `products.category`, so billing, reports and the website are unchanged.
* **Website -> Categories** (new tab): every category (list + names already used by medicines) with a picture upload. The website's round category tile uses this picture first, then the first photo of a medicine in that category, then a coloured letter.
* Migration `0010_product_categories` (one new table). Chain: 0006 -> 0007 -> 0008 -> 0009 -> 0010. Run `alembic upgrade head`.
* **Billing**: optional Email field next to the customer. It is saved with the customer (by phone) and pre-filled next time. Invoice -> **Email** now sends straight away when an address is on file, and asks for one only when there is none.

* **Hide a category from the website**: Website -> Categories has an *On website* checkbox per category. Unticked = removed from the website menu bar, round tiles and category shelves (its medicines are not changed; list/unlist them in the Products tab). Migration `0011_category_show_on_website` (chain ... -> 0010 -> 0011).
