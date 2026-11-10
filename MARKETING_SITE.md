# Medverse landing website (billing product marketing site)

Hosting plan: the landing lives on the **app host** (`app.<your-domain>`), together with the billing app.
`<your-domain>` itself is reserved for the future global online storefront and is not touched by anything here.

* `https://app.<your-domain>/`       -> landing page for visitors who are not logged in
* `https://app.<your-domain>/login`  -> billing app login (unchanged)
* logged-in users at `/` still get the dashboard

The site lives in `website/`: a **separate** React 19 + Vite + Tailwind + Framer Motion project with its own `package.json`.
It shares no code, styles or dependencies with the billing app in `frontend/` (React 18 + Bootstrap), so neither can break the other.

## How it is wired

* `website/` builds to `website/dist/` (bundles go to `/site-assets/`, so they never clash with the app's `/assets/`).
* `backend/app/core/marketing_site.py` is a small ASGI middleware. On the hosts listed in `MARKETING_GUEST_ROOT_HOSTS` it serves the
  landing for `/` (only when the visitor has no client login cookie) and the landing's own files. Every other path, every other host
  (shop storefronts, the root domain) and every `/api` or `/healthz` call is untouched.
* A missing build, or an empty setting, means the app answers exactly as before. The feature is **off by default**.
* Landing responses carry a strict CSP (`default-src 'self'`). Fonts are bundled (`@fontsource`); nothing is loaded from third parties.
  The billing app's CSP is unchanged.
* The check is "has a client login cookie", not "is the session valid": an expired session shows the landing until the visitor
  clicks "Log in".

## Build

```bash
cd website
npm install        # first time: also refreshes package-lock.json, commit it
npm run build      # type-check + production build -> website/dist
```

Run it in the same deploy step that builds `frontend/`; the built site must exist on the server that runs the backend.

## Turn it on

`backend/.env`:

```
# local
MARKETING_GUEST_ROOT_HOSTS=localhost,127.0.0.1
# production
MARKETING_GUEST_ROOT_HOSTS=app.<your-domain>
```

The host must reach the backend with its original `Host` header (X-Forwarded-Host is intentionally ignored).
`MARKETING_HOSTS` (serve the landing for ALL paths of a dedicated marketing host) also exists but is not needed for this setup.

## Develop

```bash
cd website && npm run dev     # http://localhost:5174
```

## Content to confirm before launch

* `website/src/config.ts` -> `CONTACT_EMAIL` (the demo form opens a mail to this address; no backend involved) and `APP_LOGIN_URL`
  (`/login` is right while the landing and the app share a host).
* Privacy / Terms open a placeholder notice until the real documents exist (`website/src/dialog.tsx`).
* Items marked "Upcoming" on the page are roadmap items, not released features.

## Tests

`backend/tests/test_marketing_site.py` covers host matching, headers, asset caching, 404s, path traversal, pass-through for
other hosts / API / non-GET, guest-root behaviour and the off-by-default behaviour.
