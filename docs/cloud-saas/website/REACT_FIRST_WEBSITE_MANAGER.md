# Website Manager - React-first static hosting

Supported: **React + Vite** (source project, built on the server, `dist/` published as static files) and **plain HTML/CSS/JavaScript**
(also an already built output folder). **Next.js is refused** (SSR, static export, App Router, Pages Router, source or exported `out/`).
No Node server is ever run for a published site.

## Workflow
Upload ZIP -> inspect in memory (traversal, bombs, symlinks, secrets, file types) -> framework detection + deployment manifest -> Next.js refused
immediately -> worker builds React + Vite (`npm ci` / `pnpm install --frozen-lockfile` / `yarn install --frozen-lockfile`, always with
lifecycle scripts disabled, then `<pm> run build`) -> build OUTPUT is inspected again like an uploaded ZIP -> files stored -> Publish ->
Verify -> Rollback available. A failed upload or build never touches the published pointer.

## What was added
* `core/website_zip.py`: Next.js detection (`next` dependency, `next.config.*`, `_next/` / `.next/` folders, Next markers in index.html),
  Vite detection (package manager from lockfile / `packageManager`, configured `build.outDir`, `base` check, entry point check, router),
  deployment manifest in the report, `describe()` for the UI.
* `core/website_sandbox.py`: Vite-only; output folder from the manifest; per-build npm/yarn cache inside the throw-away home; node heap cap;
  `VITE_*` variables passed to the build step only; build log captured.
* `core/website_build.py`: legacy Next.js rows fail with the standard message (data kept); log + env fingerprint stored.
* `core/website_env.py`, `GET/PUT .../website/env`, `GET .../versions/{id}/build-log`.
* `core/site_gateway.py`: extension-less paths under `assets/`, `static/`, `_next/` return 404 (never the app shell); other client routes
  return `index.html`. Missing files with an extension were already 404.
* `core/website_verify.py`: missing-file probe now uses `/assets/...`.
* UI `SaWebsiteCard.tsx`: framework / deployment type / manifest, supported vs not supported, Next.js error, build log, last successful
  build, "rebuild needed" marker, VITE_* editor.

## Database migration (additive)
`cd backend && alembic upgrade head` -> revision **0022**: new table `website_build_env`; nullable columns `website_builds.log`,
`website_builds.env_sha256`. Nothing is dropped or rewritten. Downgrade: `alembic downgrade 0021`.

## Environment variables
No new server settings. Existing: `WEBSITE_BUILD_RUNNER=local` (enables building in the worker), `WEBSITE_SERVING_ENABLED=true`.
Per-client build variables are managed in the Website Manager card (Super Admin) and are **public once built**.

## Existing data
Previously uploaded Next.js versions (`next_source`) stay in the database and stay downloadable; they cannot be built or published again.
Already published sites (including earlier static exports) keep being served unchanged; rollback to an already published version still works.

## Limitations (read before production)
* `WEBSITE_BUILD_RUNNER=local` is NOT a container. It drops privileges, scrubs the environment, disables install scripts, applies timeouts,
  CPU/file/process limits and (Linux, when the OS allows) an empty network namespace for the build step. The RAM cap is a Node heap flag,
  not a cgroup. The dependency INSTALL step needs network. For untrusted tenants run the worker in a container / microVM.
* yarn commands are selected and unit-tested, but yarn was not installed here, so a real yarn build was not run. pnpm was not run either.
* The old `scripts/local_custom_site_e2e.py` still assumes a Next.js export and has not been updated.
* Per-store runtime health / resource usage does not apply: sites are static files served by the existing gateway.
