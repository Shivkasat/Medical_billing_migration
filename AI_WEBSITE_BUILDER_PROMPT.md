# PROMPT FOR BOLT.NEW / V0 / LOVABLE — ShivBilling Medical Store Website

> Paste everything below this line into the website-builder AI.
> Endpoint and field contracts below were checked against the ShivBilling backend source (`backend/app/routers/storefront_public.py`, `core/storefront_*.py`, `core/csrf.py`, `core/ratelimit.py`) and, where noted, the existing storefront client (`frontend/src/storefront/types.ts`, `storeApi.ts`, `cart.ts`). Deployment-specific behavior is identified separately where it has not been verified. Do not add anything that is not listed here.

---

## 1. Your task

Build a complete, production-quality **React 18 + TypeScript + Vite** customer-facing website for ONE medical store (pharmacy). The design is yours to choose — make it modern, trustworthy, responsive (mobile first) and accessible. The **business logic is NOT yours**: an existing backend (ShivBilling) is the single source of truth for products, prices, offers, stock, tax, orders and store settings.

**Hard rules**
- Do NOT create a second backend, database, auth system, inventory, offer engine or order store. No Supabase/Firebase/localStorage "database".
- Do NOT hardcode any business data (store name, phone, address, products, prices, offers, categories, hours, banners, delivery fee, colours that come from the store). `GET /api/storefront/public/home` provides store settings, homepage content, selected product sections, and the first product page; it is not the complete paginated catalogue. Use `GET /api/storefront/public/branches` for branch choices, `GET /api/storefront/public/products` for catalogue search and pagination, and `GET /api/storefront/public/products/{id}` for an individual product. The backend remains authoritative for prices, availability, offers, quotes, and order totals.
- Do NOT invent endpoints, fields, headers or enum values. If a feature you want is not in section 4, it is **unsupported** — either omit it or show it as a clearly labelled "coming soon" UI with no fake behaviour.
- Never compute final prices, discounts, tax, delivery fee or stock in the browser. For cart pricing and order lines, send **product ids + quantities only**; checkout also sends the customer and fulfilment fields documented in section 4.6.
- No secrets, API keys, tokens or credentials anywhere in the source. There are none needed.
- No payment UI of any kind (the backend has no payment feature; orders are "pay at store / on delivery" handled offline).

## 2. How the backend identifies the shop (critical)

- The shop is resolved from the request hostname. By default this is the HTTP `Host` header (e.g. `shop1.lvh.me`); `X-Forwarded-Host` is ignored unless `STOREFRONT_TRUST_FORWARDED_HOST=true` and the direct peer is in `STOREFRONT_TRUSTED_PROXIES`. Never trust a forwarded host from an untrusted proxy. There is **no tenant id, store id or API key** in any URL, header or body. Never ask the user for one and never send one.
- Host resolution requires an active domain registration and a published, non-suspended, non-expired store. Unknown or unusable hosts return the generic store-not-found response. For a reverse proxy, configure it to forward the original host (for example, nginx `proxy_set_header Host $host`) and pass `/api` and `/healthz` to the backend. Do not enable forwarded-host trust unless the proxy peer list is correctly restricted.
- Branch selection is endpoint-specific; see each endpoint in section 4. Where accepted, an omitted branch uses the store's default branch. A supplied branch must be active and belong to the host-resolved store; otherwise the endpoint returns `404 {"success":false,"error":"Branch not found."}`. The WhatsApp-link endpoint does not accept a branch.
- **Same-origin only.** The backend has **no CORS middleware**, and every POST needs a CSRF cookie when CSRF protection is enabled (the normal non-test configuration). Therefore the site must call the API with **relative URLs** (`/api/...`) from the same hostname that the backend resolves. Never hardcode an absolute backend URL and never call the API from a different origin.
- Local development proxy (put exactly this in `vite.config.ts`):

```ts
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
const BACKEND = process.env.VITE_BACKEND_URL ?? "http://localhost:8000";
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    host: "127.0.0.1",
    allowedHosts: [".lvh.me", "localhost", "127.0.0.1"],
    proxy: {
      "/api": { target: BACKEND, changeOrigin: false },   // MUST stay false: backend reads the original Host header
      "/healthz": { target: BACKEND, changeOrigin: false },
    },
  },
});
```

  Open the dev site at `http://shop1.lvh.me:5173` if `shop1.lvh.me` resolves to 127.0.0.1 in the development environment. The DNS behavior of `*.lvh.me` is external to this repository and was not verified. `changeOrigin: true` replaces the Host header with the backend target host and breaks the intended host-based tenant resolution.
- Environment variables: `VITE_BACKEND_URL` is optional and configures only the Vite development proxy target (default `http://localhost:8000`); browser API calls remain relative same-origin URLs. `VITE_USE_FIXTURES` is an optional development/testing-only opt-in for the fixture adapter in section 8. It must default to disabled, be gated by `import.meta.env.DEV`, and never cause a production build or runtime to use fixture data; production must use the real API and must not silently fall back to fixtures. No other environment variables or keys are needed.

## 3. HTTP client contract

Write ONE small module (`src/api/http.ts`) used by all calls:

- Always `fetch(relativePath, { credentials: "include", headers: { Accept: "application/json" } })`.
- For POST: `Content-Type: application/json`, and header `X-CSRF-Token` = value of the `csrf_token` cookie (readable by JS, not httpOnly). When CSRF protection is enabled (the normal non-test configuration), middleware ensures a valid cookie exists on responses and issues one if it is missing or invalid. If the cookie is missing before the first POST, first call `GET /healthz` (to receive it), then read the cookie. CSRF is disabled by the test configuration.
- Success = JSON body. Application API failures use non-2xx with body `{"success": false, "error": "<message>"}`. Request-validation failures return HTTP 400 with this same envelope (the `error` contains a field/message summary). Throw an `ApiError(message, status)`; display the server-provided message where appropriate. For non-JSON responses, use a generic message. `GET /healthz` is an exception to the common error envelope when its database check fails: it returns HTTP 503 with `{"status":"error","detail":"database unreachable"}`. On success it returns `{"status":"ok"}`; it is a health check, not a storefront-resolution endpoint.
- Status codes you must handle:
  - `404` "Store not found." → the hostname is not a published store: show a neutral "This store is not available" page. Do not retry.
  - `404` "Branch not found." → forget the saved branch, retry once without it.
  - `404` "Product not found." / "Order not found." → not-found UI.
  - `409` → cart/order conflict (stock changed, product unlisted, below minimum, etc.). Re-quote. If the server message includes an exact available quantity, use a general availability/conflict message instead of displaying the count, as described in section 4.5.
  - `400` → input problem (invalid phone, short address, Rx not acknowledged, CSRF expired). For the CSRF message ("session security token expired") refresh the cookie via `GET /healthz` and let the user retry.
  - `429` → display the server-provided `error` message (currently: "Too many requests. Please slow down and try again in a moment.").
  - `5xx` / network → friendly retry state.
- Money values are **decimal strings** (e.g. `"125.50"`). Format with `Intl.NumberFormat("en-IN", { style: "currency", currency: "INR" })` for display only; never do arithmetic that is shown as a price.
- Image URLs are **relative** (e.g. `/api/storefront/public/asset/12`). Use them as-is in `<img src>`. They are same-origin and cached 1 hour. If a URL is `null`, show a neutral placeholder.

## 4. Verified API (all under the store's own hostname, no login required)

### 4.1 `GET /api/storefront/public/home?branch=<id?>`
Returns (plus `"success": true`):
```ts
interface HomeData {
  store: StoreSettings;
  preview: boolean;                  // always false on the public site
  categories: { name: string; count: number; image_url: string | null }[];
  offers: SfOffer[];
  trending: SfProduct[];             // most ordered via website, topped up with newest
  deals: SfProduct[];                // discounted products
  category_rows: { name: string; count: number; products: SfProduct[] }[];
  products: SfProduct[];             // first page (page size 24)
  total_products: number;
  page_size: number;
}
interface StoreSettings {
  theme: "modern_green" | "professional_blue" | "minimal_white";   // owner's preference; you may ignore and use your own design
  layout: "product_grid" | "category_first" | "offers_first";      // same
  store_name: string; tagline: string; description: string;
  primary_color: string; accent_color: string;                     // hex; use as brand colours
  logo_url: string | null; banner_urls: string[]; banner_autoplay: boolean;
  show_banner: boolean; show_about: boolean;
  phone: string; email: string; address: string; opening_hours: string;
  whatsapp_enabled: boolean;
  delivery_enabled: boolean; pickup_enabled: boolean;
  delivery_fee: string; free_delivery_above: string | null; min_order_amount: string;
  delivery_note: string; pickup_note: string;
  offers_enabled: boolean; show_availability: boolean; allow_rx_orders: boolean;
  meta_title: string; meta_description: string;
}
interface SfProduct {
  id: number; name: string; brand: string; category: string; pack_size: string;
  price: string;                       // server selling price (shown as the "was" price when offer_price exists)
  offer_price: string | null; offer_title: string | null; discount_pct: number;
  availability: "in_stock" | "low_stock" | "out_of_stock";
  max_qty: number;                     // server-computed quantity ceiling (0..50); do not display as a stock count
  requires_prescription: boolean;
  enquiry_only: boolean;               // true => cannot be added to cart; show "Enquire" (WhatsApp if enabled, else phone)
  image_url: string | null;
}
interface SfOffer {
  id: number; title: string; description: string;
  discount_type: "percent" | "amount";   // percent = % off the line; amount = Rs off PER UNIT
  discount_value: string;
  applies_to: "all" | "products" | "categories";
  categories: string[];                  // filled only when applies_to === "categories"
  ends_on: string | null;                // ISO date
}
```
The `applies_to` values are defined by the offer request schema and used by the offer application logic. `categories` is populated only when `applies_to === "categories"`; the public offer response does not include `product_ids`.

### 4.2 `GET /api/storefront/public/branches`
```ts
{ success: true; default_branch_id: number; branches: { id: number; name: string; address: string; phone: string }[] }
```
This endpoint accepts no branch parameter. Show a branch picker only if `branches.length > 1`. Persist the chosen id per hostname (localStorage is fine for this UI preference). Pass the selection to the endpoints that support it, as specified below.

### 4.3 `GET /api/storefront/public/products?q=&category=&page=&branch=`
```ts
{ success: true; products: SfProduct[]; page: number; page_size: number; total: number }
```
- `q`: free text, trimmed to 80 chars, matches name, brand or category (case-insensitive).
- `category`: exact category name (case-insensitive), trimmed to 120 chars.
- `page`: 1-based, clamped to 1..500. **Page size is fixed at 24. Sorting is fixed (name A–Z). There are no sort, price-filter or brand-filter parameters** — do not render controls for them.
- Optional branch selection is the `branch` query parameter. An omitted branch uses the default branch.
- Debounce search input (~300 ms).

### 4.4 `GET /api/storefront/public/products/{id}?branch=`
```ts
{ success: true; product: SfProduct }
```
`404 "Product not found."` if not listed on the website. **There is no description, ingredients, gallery or composition field** — the product page may only show the `SfProduct` fields above.
Optional branch selection is the `branch` query parameter. An omitted branch uses the default branch.

### 4.5 `POST /api/storefront/public/cart/quote`  (limit: 120/min per IP)
Request:
```json
{ "items": [ { "product_id": 12, "quantity": 2 } ], "fulfilment_type": "pickup", "branch_id": null }
```
Rules: `items` 1–30 lines; `quantity` 1–50; duplicate product ids are merged server-side (merged qty must be <= 50, else 400 "Maximum 50 units of one product per order."); `fulfilment_type` is a string defaulting to `"pickup"`; only `"delivery"` and `"pickup"` are accepted for successful pricing (other values produce a blocking quote issue); `branch_id` is optional and must identify an active branch of this store. Omitted branch uses the store's default branch.
Response:
```ts
interface Quote {
  success: true;
  ok: boolean;                         // true only when there are lines and no issues
  issues: { product_id: number | null; message: string; available?: number }[];
  requires_prescription: boolean;
  lines: { product_id: number; name: string; pack_size: string; quantity: number;
           unit_price: string; line_subtotal: string; discount_amount: string; line_total: string;
           offer_title: string | null }[];
  totals: { subtotal: string; discount_total: string; delivery_fee: string; grand_total: string; tax_included: string };
}
```
- `issues` can include out-of-stock, unavailable/unlisted, Rx-not-allowed, minimum-order, or fulfilment issues. Lines with blocking issues are omitted from `lines`. `available` may contain an exact available quantity, and an issue message may also include a quantity. Do not display `available`, `max_qty`, or exact inventory numbers as stock counters. Where an issue includes a quantity, present a general availability/conflict message rather than exposing the number. Show other server messages next to the relevant line (by `product_id`) or at the top (`product_id: null`). Disable "Place order" while `ok` is false.
- Lines with issues are omitted from `lines`. `tax_included` is informational (prices already include GST) — label it "includes GST of ₹x" if you show it.
- Re-quote on every cart change and whenever fulfilment type or branch changes. Show a loading state on totals while quoting.

### 4.6 `POST /api/storefront/public/orders`  (limit: 20/hour per IP) — response header `Cache-Control: no-store`
Request:
```json
{
  "idempotency_key": "3f9c1b7e2a4d4c0e9a1b5d6c7e8f9012",
  "items": [ { "product_id": 12, "quantity": 2 } ],
  "fulfilment_type": "delivery",
  "customer_name": "Asha Verma",
  "customer_phone": "9876543210",
  "delivery_address": "Flat 4B, Example Apartments, Sample Road, City",
  "delivery_pincode": "440001",
  "notes": "",
  "rx_acknowledged": false,
  "branch_id": null
}
```
Validation (server-enforced; mirror it in the form for UX only):
- `idempotency_key`: 16–64 chars of `[A-Za-z0-9_-]`. Generate ONE per checkout attempt with `crypto.randomUUID().replace(/-/g, "")` (fallback: 32 random hex chars). Reuse the same key on retry/double-click; create a new one only after a successful order or when the cart contents change.
- Branch selection is the optional `branch_id` body field; it must identify an active branch of this store. If omitted, the store's default branch is used.
- `customer_name` 2–120 chars. `customer_phone` 8–20 chars and must normalise to a valid mobile number (else 400 "Enter a valid mobile number.").
- `delivery_address` is a string defaulting to `""`, up to 500 chars. When `fulfilment_type` is `"delivery"`, the backend trims it and requires at least 10 characters (else HTTP 400 "Enter your full delivery address."); mirror that check in the UI only when delivery is selected. For `"pickup"`, no address is required and the backend stores no delivery address.
- `delivery_pincode` is optional and up to 10 chars; it is stored only for delivery and is ignored for pickup. Do not make it required or add format rules not enforced by the backend. `notes` up to 500 chars.
- `rx_acknowledged`: must be `true` when the quote has `requires_prescription: true` (else 400). Show a checkbox: "I will show a valid prescription for the prescription medicines" only when needed.

Response:
```json
{ "success": true, "created": true, "order_number": "WEB-20261028-0001", "token": "<40-char secret>", "status": "placed", "grand_total": "250.00", "whatsapp_url": null }
```
- `created: false` means the same idempotency key was already used: it is the same order — treat as success.
- `order_number` format is `WEB-YYYYMMDD-NNNN`. `whatsapp_url` is a `wa.me` link or `null`.
- Placing an order **reserves** stock; it does not deduct it and takes **no payment**. Say so honestly on the confirmation page ("Your order request has been received. The store will confirm it.").
- On `409` show the message, re-quote, and let the customer fix the cart. The server re-prices from the database — the total on the confirmation is authoritative.
- The returned `token` is a bearer secret: anyone possessing it and the order number can access the public tracking response. Do not put it in a path or query string, or send it to analytics, third-party scripts, or referrers. Do not log it in application or proxy logs; configure deployment access/error logging to omit or redact tracking secrets in request/response bodies. `Cache-Control: no-store` on create/track responses does not prevent URL, browser-history, or proxy logging.
- After success: clear the cart, store `{order_number, token}` only for this site's "recent orders" feature on this device, and navigate to `/order/:number` without putting the token in the URL. Treat browser storage as sensitive: do not expose the token to analytics or logs, and allow the customer to remove saved recent orders. A bookmark containing only the order number cannot authenticate tracking on another device; use the `/track` number-and-token form there.

### 4.7 `POST /api/storefront/public/orders/track`  (limit: 60/min)
Request: `{ "order_number": "WEB-20261028-0001", "token": "<token>" }` (`order_number` 6–30 chars, `token` 20–64 chars). Wrong number and wrong token give the **same** `404 "Order not found."`. This endpoint takes no branch input; it resolves the order under the host's store and returns the order's stored branch, if any.
Response:
```ts
{ success: true;
  order: {
    order_number: string; status: "placed" | "confirmed" | "ready" | "completed" | "rejected" | "cancelled";
    status_label: string; fulfilment_type: string; created_at: string | null;
    branch?: { name: string; address: string | null; phone: string | null } | null;
    customer_name: string; phone_masked: string; rejection_reason: string | null;
    can_cancel: boolean; requires_prescription: boolean;
    items: { name: string; pack_size: string; quantity: number; unit_price: string; line_total: string; offer_title: string | null }[];
    totals: { subtotal: string; discount_total: string; delivery_fee: string; grand_total: string };
    timeline: { status: string | null; label: string; at: string | null }[];
  };
  whatsapp_url: string | null;
  store: { name: string; phone: string; address: string; opening_hours: string } }
```
The generated website should use `/order/:number` and obtain the token from same-site storage after checkout, or ask for both number and token through `/track`. Do not put the bearer token in the path or query string. Poll no faster than every 30 s while the page is visible. Delivery address is never returned. The existing storefront uses `/order/:number?t=<token>`; this puts the token in the query string and is not the recommended pattern for the generated website.

Status labels used by the backend: placed = "Order received", confirmed = "Confirmed by the store", ready = "Ready for pickup / out for delivery", completed = "Completed", rejected = "Rejected by the store", cancelled = "Cancelled". Status flow: placed → confirmed | rejected | cancelled; confirmed → ready | cancelled; ready → cancelled; completed is set only by the store.

### 4.8 `POST /api/storefront/public/orders/cancel`  (limit: 10/hour)
Request: same `{order_number, token}`. Works only while status is `placed` (show the button only if `can_cancel` is true). This endpoint takes no branch input; it resolves and cancels the order under the host's store. Response: `{ "success": true, "order": <same order object as track> }`. Unlike create and track, the current implementation does not set `Cache-Control: no-store` on this response; do not assume it does.

### 4.9 `POST /api/storefront/public/whatsapp-link`  (limit: 60/min)
Request accepts optional `items` and/or optional `product_id` (the schema does not enforce that one is supplied): `{ "items": [ { "product_id": 12, "quantity": 2 } ] }` or `{ "product_id": 12 }`. Response: `{ "success": true, "url": "https://wa.me/..." }`. `404 "WhatsApp ordering is not available for this store."` when disabled. This endpoint accepts no branch selection; cart items are priced without the selected branch context. Use only if `store.whatsapp_enabled` is true; open the URL in a new tab (`rel="noopener noreferrer"`). The backend sends nothing itself.

### 4.10 `GET /api/storefront/public/asset/{id}` — images only (logo, banners, product and category photos). Use the `*_url` values returned by other endpoints; never construct ids yourself.

### 4.11 `GET /api/storefront/public/host-kind` — returns `{ success: true, kind: "storefront" | "app" }`. Optional; the standalone site does not need it.

## 5. Business rules the UI must respect (all enforced by the backend)

1. **Tenant isolation**: the request hostname resolves the store; the UI has no way and no need to specify a store. By default resolution uses Host; forwarded-host behavior depends on the trusted-proxy configuration in section 2.
2. **Catalogue**: only products the owner explicitly listed, with selling price > 0, are returned. Purchase price, supplier and barcode are not included in the public product shape. The API does expose `max_qty` (a server-computed ceiling from 0 to 50), and quote issues may expose `available` or an exact quantity in their message. These are not a stock-display feature: use `max_qty` only to constrain the quantity control, do not show it as stock, and do not display exact inventory counts unnecessarily. Availability is `in_stock` / `low_stock` / `out_of_stock`; honour `store.show_availability` and hide availability badges when false.
3. **Stock** is computed by the server from branch stock, expired batches, and reservations by active web orders. Use `max_qty` only as the stepper ceiling; disable ordering when it is below 1 and still expect a `409` at checkout. Do not compute or display stock quantities in the UI.
4. **Prescription (Rx)**: if `enquiry_only` is true the product cannot be ordered — show an "Enquire" action instead of "Add to cart". If it is orderable and `requires_prescription` is true, require the acknowledgement checkbox at checkout. Show an Rx badge on such products.
5. **Offers**: shown only when `store.offers_enabled`. The server applies the single best offer per line (never stacked) and re-validates on every quote/order. Show `offer_price` with `price` struck through and `discount_pct`.
6. **Delivery/pickup**: only offer a fulfilment option whose `*_enabled` flag is true. `delivery_fee`, `free_delivery_above`, `min_order_amount` are display hints; the quote is authoritative. At least one option may be disabled; if both are disabled, show a "ordering unavailable, please contact the store" state.
7. **Order creation**: guest checkout only (name and phone; delivery address required only for delivery as specified in section 4.6). There are no customer accounts.
8. **Privacy**: do not log or send phone/address anywhere except the order POST. No analytics trackers that receive form contents or bearer tokens. Treat the order tracking token as a secret as described in sections 4.6–4.8. The backend's public tracking response masks the phone and does not return the delivery address.

## 6. Required pages and behaviour

Build a router-based SPA (React Router v6 is fine). For the generated website, use these routes: `/` home, `/catalog` (query params `q`, `category`, `page`), `/product/:id`, `/cart`, `/checkout`, `/order/:number` (token obtained from same-site storage, never from the URL), `/track` (form to enter order number + token; also list this device's recent orders from localStorage), `/contact` (shows store phone/address/hours/email from `home.store`, plus WhatsApp button if enabled), and a 404 page.

Route compatibility note: the existing storefront in `frontend/src/storefront/StorefrontApp.tsx` currently uses `/shop` for catalog and `/order/:number?t=<token>` for tracking; it has no `/track` route or recent-orders screen, and its catalog route does not use a `page` query parameter. Those are existing-UI implementation details, not backend endpoints. The route list above is the requested design for the generated website; if replacing or integrating with the existing storefront, explicitly reconcile these routes rather than assuming it already implements them. Keep tracking tokens out of paths and query strings.

- **Header/footer**: store name + logo, search box, category menu, cart icon with count, phone, branch selector (only when multiple branches). Footer: address, hours, phone, email (from `home.store`).
- **Home**: optional banner carousel (`show_banner` and `banner_urls`; autoplay per `banner_autoplay`, pausable, keyboard accessible), category tiles, offers section (if enabled and non-empty), trending, deals, per-category shelves (`category_rows`), About section when `show_about`. Hide any empty section.
- **Catalog**: search, category chips from `home.categories`, paginated grid (24/page), skeleton loading, empty state ("No medicines found"), error state with retry.
- **Product card/page**: image or placeholder, name, brand, pack size, category, price/offer, availability badge, Rx badge, quantity stepper (1..`max_qty`), "Add to cart" or "Enquire" per rules above.
- **Cart**: keep only `{product_id, name, quantity}` per item in localStorage under a key that includes `window.location.hostname` (cap quantity at 50, validate on load). Names are display-only. Always show server-quoted lines and totals; show per-line issues; allow remove and quantity change; fulfilment toggle; minimum-order and free-delivery hints from settings.
- **Checkout**: form per section 4.6 with inline validation, a single submit with a disabled/loading button, idempotency key handling, Rx checkbox when required, final quote summary. On success → order page.
- **Order page**: status badge + timeline, items and totals, pickup branch info, cancel button (if `can_cancel`, with confirm dialog), WhatsApp link if returned, store contact details.
- **States everywhere**: loading skeletons, empty, error with retry, store-unavailable (404 "Store not found."), rate-limited, offline.
- **Accessibility**: semantic landmarks, labelled form controls with error text tied via `aria-describedby`, visible focus, keyboard-operable carousel/steppers/menus, sufficient contrast (verify brand colours from `primary_color`/`accent_color` and fall back to a safe text colour), `alt` text, `prefers-reduced-motion` respected, live region for cart/quote updates.
- **SEO**: set `document.title` and meta description from `meta_title` / `meta_description` (client-side only; there is no server rendering).
- Use `home.store.primary_color` / `accent_color` as CSS variables for theming. Other styling is entirely your choice.

## 7. Code structure and build

- `src/api/http.ts` (client above), `src/api/storefront.ts` (one typed function per endpoint in section 4, using the TypeScript interfaces given), `src/types.ts`, `src/state/cart.ts`, `src/state/branch.ts`, `src/pages/*`, `src/components/*`. UI components must not call `fetch` directly.
- Strict TypeScript, no `any`. ESLint-clean.
- Scripts: `dev`, `build` (`tsc --noEmit && vite build`), `preview`. Output directory `dist/`. The project must install and build from a clean checkout with `npm install && npm run build` and be delivered as a complete ZIP-able project with `package.json`, lockfile, `index.html`, `vite.config.ts`, `tsconfig*.json`, `README.md`.
- `README.md` must explain: run locally with the proxy and `shopN.lvh.me` where DNS resolves as required, and that the built `dist/` must be served from the **same hostname** the backend uses to resolve the shop (reverse proxy forwarding the original `Host` header and passing `/api` and `/healthz` to the backend). Deployment proxy behavior has not been independently verified.

## 8. If you cannot reach the real backend (Bolt/Lovable preview)

Online builder previews usually cannot reach a local backend. In that case you may add a **development-only fixture adapter**:
- Select fixtures only inside a compile-time guard equivalent to `import.meta.env.DEV && import.meta.env.VITE_USE_FIXTURES === "true"`; the flag defaults to disabled. Keep the guard statically evaluable so Vite can tree-shake fixture-only code from production builds. Production must always use the real API and must never silently fall back to fixture data; if the API is unavailable, show the normal API/network error state. This flag is permitted only for development/testing and is not a production configuration option.
- It implements the **same** `storefront.ts` interface using fixture objects typed with the interfaces in section 4, with obviously fake names (e.g. "Sample Pharmacy") and a visible "DEMO DATA" banner while active.
- It must never be the default and must not replicate pricing/stock logic beyond static sample numbers.

## 9. Features that DO NOT exist in the backend — do not build or fake

Customer registration/login, saved addresses, password reset, server-side order history list (only per-device recent orders via stored number+token), online payment, payment status, refunds, delivery tracking/maps, PIN-code delivery zones, coupon codes, product reviews/ratings, wishlists, prescription upload, product descriptions/gallery, a UI for stock quantities, sorting/price/brand filters, product recommendations beyond `trending`/`deals`, email/SMS notifications, server-rendered SEO/sitemap, a separate "offers" endpoint (offers arrive inside `/home`). Note: the API does return the quantity-hint fields `max_qty` and, on quote issues, optional `available`; do not present these as inventory counts.

## 10. Delivery checklist (verify before finishing)

- [ ] Only the endpoints in section 4 are called, all via relative `/api/...` paths.
- [ ] No hardcoded store/business data; no secrets; no absolute backend URL.
- [ ] POSTs send `X-CSRF-Token` from the `csrf_token` cookie with `credentials: "include"`.
- [ ] No price/discount/tax/delivery/stock calculation shown to the user that did not come from the server; do not display `max_qty` or quote `available` as stock counts.
- [ ] Idempotency key reused on retry; double-submit impossible.
- [ ] All loading/empty/error/404/429 states implemented; keyboard and screen-reader pass done.
- [ ] `npm install && npm run build` succeeds; ZIP contains the full project.
- [ ] List any requested feature you left out because it is in section 9.

---

# Verification status (for the human; the builder AI can ignore this)

- Read from source and confirmed: router registration and paths, request models (`CartIn`, `OrderIn`, `CartLine`, `TrackIn`, `WhatsAppIn`), validation limits, rate limits, host-based tenant resolution, branch validation, CSRF double-submit, absence of CORS middleware, order status transitions, quote/order response keys, track/cancel flow, asset visibility rules, `applies_to` values (`all`, `products`, `categories`), and the common HTTP 400 validation-error envelope.
- Confirmed the documented public response fields against the backend builders and existing frontend types. No live production response was fetched, so production data edge cases remain unverified.
- NOT VERIFIED: behavior under real PostgreSQL concurrency, deployed reverse-proxy Host forwarding and logging/redaction, live DNS resolution, or browser integration. The `lvh.me` DNS example is conditional on the development environment resolving it to 127.0.0.1.
- Tests run during the source audit: `backend/tests/test_storefront.py` (31 passed) and `backend/tests/test_csrf_ratelimit.py` (12 passed), both using the test environment's in-memory SQLite. These do not verify PostgreSQL concurrency or deployed behavior.
