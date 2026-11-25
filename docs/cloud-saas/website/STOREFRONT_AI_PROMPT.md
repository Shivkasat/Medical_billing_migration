> **Outdated (docs step, 24 Nov 2026):** this prompt asks the AI tool for a Next.js project (static export), but [REACT_FIRST_WEBSITE_MANAGER.md](REACT_FIRST_WEBSITE_MANAGER.md) says Next.js is refused by the Website Manager. Nothing below was changed. Listed in docs/INVENTORY.md under DELETE CANDIDATES (owner decides).

# ShivBilling custom storefront: AI prompt (v0 / Lovable / Claude / Cursor)

Copy everything inside the box below into your AI tool, then add your own design wish at the end
(for example "pharmacy for a small town, calm green, big search bar").
When the AI finishes, zip the project folder (see "How to upload" at the bottom) and upload that ZIP in
Super Admin → Client → Custom Website. The system builds it for you.

---------------------------------------------------------------------------------------------------

```text
You are building the CUSTOMER-FACING WEBSITE of one pharmacy / medical store. Build a complete, polished,
mobile-first storefront as a Next.js project (static export). All shop data comes from an existing backend
API on the SAME domain. Never invent shop data.

========================= 1. PROJECT RULES (must follow exactly) =========================
- Next.js (App Router) + React + TypeScript. Client-side data fetching (SWR or fetch + useEffect).
- next.config.ts MUST contain `output: "export"` and `images: { unoptimized: true }`.
  Do NOT use: server actions, API routes (app/api), middleware, getServerSideProps, next/image optimisation,
  cookies()/headers(), rewrites/redirects/headers() in next.config for production.
- package.json "scripts": { "dev": "next dev", "build": "next build" }. The build script must be EXACTLY `next build`.
- Commit a lockfile (pnpm-lock.yaml or package-lock.json). No postinstall/preinstall scripts.
- Dynamic routes (product page, order tracking) must NOT use [id] folders. Use ONE client-side page and read the
  id from query string, e.g. /product?id=12 and /track?order=SB-123 (static export cannot pre-render unknown ids).
- Every page that uses browser APIs must be a client component ("use client").
- Do not put any secrets, API keys, tenant ids, shop ids or domain names in the code.
- Do not add sample / demo / fixture / placeholder products, offers, banners, phone numbers or text. If data is
  missing, hide that section. Never ship "Sample ...", "Lorem ipsum", "Demo ..." content.
- Only same-origin relative URLs: fetch("/api/storefront/public/home"). Never a full http(s) host for the API.
  No external CDNs for scripts. Google Fonts via next/font/google is NOT allowed in static export builds
  that run without network; use system fonts (font-family: system-ui, ...).
- For local development add next.config rewrites ONLY when process.env.NODE_ENV === "development":
  /api/:path* and /healthz → http://localhost:8000. In production those do not exist.
- NO third-party scripts or tracking of any kind: do NOT add @vercel/analytics, <Analytics />, @vercel/speed-insights,
  Google Analytics / Tag Manager, Meta pixel, Hotjar, chat widgets, or any <script src="https://..."> / external
  CDN link. The published site only allows its own files; anything external is blocked and throws console errors.
  Remove any such package from package.json and the code (v0 / Lovable add Vercel Analytics by default: remove it).
- Do not leave unused packages or leftover template files (no v0/Lovable boilerplate, no starter placeholder pages).
- The lockfile must match package.json exactly (run the package manager install after the last change).

========================= 2. HOW THE API WORKS =========================
The shop is identified by the website's host name; the browser never sends a shop id.
All endpoints are under /api/storefront/public and return JSON. Errors: { "success": false, "error": "message" }.
- GET requests need nothing special.
- Every POST needs the CSRF header: first call GET /healthz once (sets cookie `csrf_token`), then send
  header `X-CSRF-Token: <value of the csrf_token cookie>` and `credentials: "include"`, `Content-Type: application/json`.
  If a POST returns 400 with a CSRF message, call GET /healthz again and retry once.
- Money values are STRINGS like "220.00". Show them with ₹ and never calculate the final price yourself:
  the server's quote/order response is the truth.
- Image URLs (logo_url, banner_urls[], image_url) are ready to use as <img src>. They may be null/empty.

ENDPOINTS
1) GET /api/storefront/public/home?branch=<id optional>
   → { success, preview, store, categories, offers, trending, deals, category_rows, products, total_products, page_size }
   store = {
     theme, layout, store_name, tagline, description, primary_color, accent_color,   // colours are hex like "#0f766e"
     logo_url|null, banner_urls: string[], banner_autoplay: boolean, show_banner: boolean, show_about: boolean,
     phone, email, address, opening_hours,
     whatsapp_enabled, delivery_enabled, pickup_enabled,
     delivery_fee, free_delivery_above|null, min_order_amount, delivery_note, pickup_note,
     offers_enabled, show_availability, allow_rx_orders,
     meta_title, meta_description }
   categories[] = { name, count, image_url|null }
   offers[] = { id, title, description, discount_type: "percent"|"amount", discount_value, applies_to, categories[], ends_on|null }
   product = { id, name, brand, category, pack_size, price, offer_price|null, offer_title|null, discount_pct,
               availability: "in_stock"|"low_stock"|"out_of_stock", max_qty, requires_prescription, enquiry_only, image_url|null }
   trending[] / deals[] / products[] are product lists; category_rows[] = { name, count, products[] }.
2) GET /api/storefront/public/branches → { success, default_branch_id, branches: [{ id, name, address, phone }] }
3) GET /api/storefront/public/products?q=&category=&page=&branch= → { success, products[], page, page_size, total }
4) GET /api/storefront/public/products/{id}?branch= → { success, product }
5) POST /api/storefront/public/cart/quote   body { items:[{product_id, quantity}], fulfilment_type:"delivery"|"pickup", branch_id|null }
   → { success, ok, issues:[{product_id,message,available?}], requires_prescription, lines:[{product_id,name,pack_size,quantity,
       unit_price,line_subtotal,discount_amount,line_total,offer_title}], totals:{subtotal,discount_total,delivery_fee,grand_total,tax_included} }
6) POST /api/storefront/public/orders   body { idempotency_key (uuid, make one per checkout attempt), items:[{product_id,quantity}],
   fulfilment_type, customer_name, customer_phone, delivery_address, delivery_pincode, notes, rx_acknowledged, branch_id|null }
   → { success, created, order_number, token, status, grand_total, whatsapp_url|null }
   Save {order_number, token} in localStorage so the customer can track the order.
7) POST /api/storefront/public/orders/track   body { order_number, token } → { success, order:{ order_number, status, status_label,
   fulfilment_type, created_at, branch, customer_name, phone_masked, rejection_reason, can_cancel, requires_prescription,
   items[], totals, timeline[] }, whatsapp_url, store:{ name, phone, address, opening_hours } }
8) POST /api/storefront/public/orders/cancel   body { order_number, token }  (only when order.can_cancel)
9) POST /api/storefront/public/whatsapp-link   (optional; used for an enquiry button)

========================= 3. WHAT THE SITE MUST SHOW (all from the API) =========================
Header: store.logo_url (if present) + store.store_name, search box, cart button with count, phone link.
Hero: banner carousel from store.banner_urls when store.show_banner && banner_urls.length (autoplay only if banner_autoplay);
      headline store.tagline (fallback store.description); if there are no banners show a clean colour hero.
Theme: use store.primary_color / accent_color as CSS variables for buttons, links, badges. Keep contrast accessible.
Sections in this order (hide any that are empty):
  Offers (only if store.offers_enabled && offers.length, show real offer title/description/ends_on),
  Categories (name, count, image_url), Deals, Trending, category_rows, full product grid with "Load more".
Product card: image (or a neutral placeholder icon), name, brand, pack_size, price (strike-through price when offer_price),
  offer badge (offer_title / discount_pct%), availability label only if store.show_availability, "Rx required" badge,
  Add button (disabled when out_of_stock; for enquiry_only show an "Enquire" button instead of cart).
Product page: bigger image, all fields, quantity selector limited by max_qty.
Cart + checkout: quantities, server quote (call /cart/quote on every change, show issues[] messages), choose delivery or pickup
  according to delivery_enabled / pickup_enabled, show delivery_fee, free_delivery_above, min_order_amount, delivery_note, pickup_note,
  branch picker when branches.length > 1, customer fields, Rx acknowledgement checkbox when requires_prescription.
Order tracking page: order number + token form, status timeline, cancel button when can_cancel.
About band (only if store.show_about && store.description), Branches list with address and phone, footer with
  address, opening_hours, phone, email, WhatsApp button when whatsapp_enabled.
Set <title> and meta description from store.meta_title / store.meta_description after load (document.title in an effect).

========================= 4. QUALITY BAR =========================
- Mobile first. Works at 360 px wide, nothing overflows horizontally, tap targets ≥ 44 px, sticky bottom cart bar on mobile.
- The layout is FULL WIDTH: use a centered container (max-width ~1200px, padding 16px) and make sure the page background and
  hero span the whole viewport. Never put the app inside a narrow fixed-width column.
- Loading skeletons, friendly error + Retry button, empty states ("No products found").
- Accessible: labels on inputs, alt text, focus states, prefers-reduced-motion respected.
- Fast: lazy-load images (loading="lazy"), no heavy libraries.
- Currency format: ₹ with 2 decimals (Number(value).toLocaleString("en-IN", {minimumFractionDigits:2})) for display only.
- Never hard-code prices, stock, discounts, offers, branch lists or contact details.

========================= 5. SELF-CHECK BEFORE YOU ANSWER =========================
Verify and fix, then state "checked" for each:
 [ ] next.config.ts has output: "export"; build script is exactly `next build`; no [id] / [slug] dynamic folders
 [ ] no @vercel/analytics, no external scripts / fonts / CDNs anywhere (search the project for "http" and "analytics")
 [ ] every API call is a relative /api/storefront/public/... URL; every POST sends X-CSRF-Token (via GET /healthz)
 [ ] no sample / demo / lorem text or hard-coded products, prices, offers, phone numbers
 [ ] logo, banners, tagline, About, offers, branches, opening hours, primary_color and accent_color all come from the API
     (the hero and buttons really use the shop's colours, not a fixed blue)
 [ ] empty data hides its section (no banners -> colour hero, no offers -> no offers section)
 [ ] works at 360 px wide, full-width background, no horizontal scroll
 [ ] `pnpm build` passes with no TypeScript errors and creates out/

Deliver: the full project (all files), plus a short README with `pnpm install` / `pnpm dev` / `pnpm build` and a note
that `pnpm build` must create the `out/` folder.

DESIGN WISH: <write your own here>
```

---------------------------------------------------------------------------------------------------

## How to upload (no `v1` / `out` handling by hand)

1. Put the AI's project in a folder (without `node_modules`, `.next`, `out`, `.env*`, `.git`).
2. Zip the folder contents (Windows 10/11: `tar -a -cf storefront.zip *` from inside the folder; or right-click → Compress,
   but not PowerShell 5 `Compress-Archive`, it writes backslash paths).
3. Super Admin → Clients → the client → **Custom Website** → upload the ZIP → it must say *validated, Next.js source*.
4. Click **Build & process** → wait for "Ready" → **Publish** → **Verify**.
5. If the build fails, the card shows the compiler error; paste it back to your AI tool and re-upload.

The server builds with dependencies installed without install scripts, and only a plain `next build` is accepted.
