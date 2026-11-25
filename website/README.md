# Medverse landing website

Marketing site for Medverse. React + Vite + TypeScript + Tailwind CSS + Framer Motion + Lucide.
It is fully static and independent from the billing application.

## Run

```bash
npm install
npm run dev        # local development
npm run build      # type-check + production build into dist/
npm run preview    # serve the production build
```

The site can be deployed to any static host, or served by the billing backend on the app host (landing at "/", login at "/login") (see `../docs/cloud-saas/website/MARKETING_SITE.md`).
Dev server port: 5174. Bundles are emitted to `dist/site-assets/`.

## Where to edit

| What | File |
| --- | --- |
| Contact email used by the demo form and CTA | `src/config.ts` (`CONTACT_EMAIL`) |
| Section order | `src/App.tsx` |
| Copy and layout of a section | `src/components/<Section>.tsx` |
| Product mockups (HTML/CSS/SVG, sample data) | `src/components/mockups.tsx` |
| Colours, fonts | `tailwind.config.js`, `index.html` (Google Fonts link) |

## Notes

- "Get a Demo" opens a form that prepares an email to `CONTACT_EMAIL`; there is no backend.
- Privacy and Terms open a notice until the real documents are published (see `src/dialog.tsx`).
- All figures inside mockups are illustrative sample data and are labelled as such.
- Capabilities that are not yet released (Windows installer, shared-network setups, offline desktop,
  mobile access, multi-location sync, WhatsApp ordering) are marked "Upcoming" on the page.
