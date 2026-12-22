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

## Windows installer download

The published pilot version and installer link are in `src/desktop-release.json`.
`VITE_MEDVERSE_WINDOWS_DOWNLOAD_URL` and `VITE_MEDVERSE_DESKTOP_VERSION` can
override them at build time. Update the signed beta manifest, versioned manifest,
checksum, guide and redirect together before rebuilding and deploying. Publishing
a beta pilot is separate from stable promotion. See the
[Cloudflare pilot runbook](../docs/local-first/runbooks/CLOUDFLARE_DESKTOP_PILOT.md).

## Where to edit

| What | File |
| --- | --- |
| Contact email used by the demo form and CTA | `src/config.ts` (`CONTACT_EMAIL`) |
| Section order | `src/App.tsx` |
| Copy and layout of a section | `src/components/<Section>.tsx` |
| Product screens and film selection | `src/components/ProductTour.tsx` |
| Current screenshots | `public/product/*.png`, selected by the screen IDs in `ProductTour.tsx` |
| Cinematic films and posters | `public/product/films/<film.id>.mp4` and `.jpg`; Billing uses `counter` |
| Scroll animation | `src/components/ScrollStory.tsx` |
| Colours, fonts | `src/index.css`, `tailwind.config.js`, locally bundled font packages |

## Notes

- "Get a Demo" opens a form that prepares an email to `CONTACT_EMAIL`; there is no backend.
- Privacy and Terms open a notice until the real documents are published (see `src/dialog.tsx`).
- Screenshots and films use sample pharmacy data; they are not customer records.
- The current site uses real product captures. The unused mockup-based site and
  superseded WebM recordings were removed after checking the active import and
  dynamic media references. Retained films are the approved cinematic gallery.
