"""
Serve the built React app (`frontend/dist/`) from FastAPI — Step 10a.

Production = ONE process: `/api/*` + `/healthz` are the API, everything else is the single-page app:
  * `/assets/*`  — Vite's hashed bundles (content-hashed file names -> cached for a year, immutable)
  * any other GET that is not an API path — the file from `dist/` if it exists, else `index.html`
    (client-side routes such as `/login`, `/superadmin/clients/3`, `/sales/dashboard` are not files),
    so a browser refresh or a bookmark on a deep link works.
`index.html` is `no-cache` so a new build is picked up immediately; it references the new hashed bundles.

The fallback is done in the 404 handler (not with a catch-all route) so API behaviour is untouched: an unknown
`/api/...` path still answers the JSON 404 contract, a POST to an unknown path still 404 / 405 as before.
If `dist/index.html` does not exist (development: Vite serves the UI on 5173; tests) nothing is mounted and the
app behaves exactly as before.
"""
import logging
import mimetypes
from pathlib import Path
from typing import Optional

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.responses import Response

logger = logging.getLogger("billing")

# Paths that belong to the API (or to the assets mount): a miss there is a real 404, never index.html.
_API_PREFIXES = ("/api", "/healthz", "/assets")


class _HashedAssets(StaticFiles):
    """Vite writes `assets/<name>-<content hash>.<ext>`: a changed file gets a new URL, so cache it for good."""

    def file_response(self, *args, **kwargs) -> Response:
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response


# Starlette picks a file's Content-Type from Python's `mimetypes`, which on Windows reads the machine's registry.
# A registry with `.css` = application/x-css (seen on a real Windows PC) makes the browser drop the stylesheet,
# because every response carries `X-Content-Type-Options: nosniff`. So the types the build needs are pinned here.
_PINNED_MIME_TYPES = {
    ".css": "text/css",
    ".js": "text/javascript",
    ".mjs": "text/javascript",
    ".json": "application/json",
    ".map": "application/json",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".ico": "image/x-icon",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".ttf": "font/ttf",
    ".wasm": "application/wasm",
    ".txt": "text/plain",
    ".html": "text/html",
}


def _pin_mime_types() -> None:
    for ext, mime in _PINNED_MIME_TYPES.items():
        mimetypes.add_type(mime, ext)


def _is_api_path(path: str) -> bool:
    return any(path == p or path.startswith(p + "/") for p in _API_PREFIXES)


def mount_frontend(app: FastAPI, dist: Path, blocked_prefixes: tuple = ()) -> Optional["SpaFallback"]:
    """Mount `dist/assets` and return the fallback object for the 404 handler (None when there is no build)."""
    index = dist / "index.html"
    _pin_mime_types()
    if not index.is_file():
        logger.info("No frontend build at %s — serving the API only (run `npm run build` in frontend/).", dist)
        return None
    if (dist / "assets").is_dir():
        app.mount("/assets", _HashedAssets(directory=dist / "assets"), name="assets")
    return SpaFallback(dist, blocked_prefixes)


class SpaFallback:
    def __init__(self, dist: Path, blocked_prefixes: tuple = ()):
        self.dist = dist.resolve()
        self.index = self.dist / "index.html"
        # Desktop modes: client-side routes of portals that do not exist there (/superadmin, /sales) stay a real 404.
        self.blocked_prefixes = tuple(blocked_prefixes)

    def response_for(self, method: str, path: str) -> Optional[Response]:
        """The response for a missed GET / HEAD, or None when the miss must stay a normal 404."""
        if method not in ("GET", "HEAD") or _is_api_path(path):
            return None
        if any(path == p or path.startswith(p + "/") for p in self.blocked_prefixes):
            return None
        name = path.lstrip("/")
        if name:
            candidate = (self.dist / name).resolve()
            # only plain files that really live inside dist/ (no `..`, no directories, no symlink escapes)
            if self.dist in candidate.parents and candidate.is_file():
                return FileResponse(candidate)
            if "." in name.rsplit("/", 1)[-1]:
                return None   # a missing file (favicon.ico, foo.map ...) is a 404, not the app shell
        return FileResponse(self.index, headers={"Cache-Control": "no-cache"})
