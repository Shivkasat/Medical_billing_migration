"""
Serve the Medverse marketing (landing) website for its own public host(s).

The landing site is a separate static Vite build (`<repo>/website/dist`, see MARKETING_SITE.md). This pure ASGI middleware
hands it out ONLY when the request's Host header is listed in MARKETING_HOSTS (a dedicated marketing host); every other host - the
app, the shop storefronts, localhost - is passed straight through untouched, exactly as before.

  * MARKETING_GUEST_ROOT_HOSTS (optional, e.g. localhost): on those hosts only "/" (plus the landing's own files) shows the landing,
    and only to a visitor with no client login cookie. A logged-in user, /login and every other path keep getting the app.
  * feature off (MARKETING_HOSTS empty) / not a plain GET or HEAD / no build present  -> straight to the app
  * path is /api or /healthz (or below)                                               -> straight to the app
  * host is not a marketing host                                                      -> straight to the app
  * otherwise: the requested file of `dist/`; an extension-less path is the page shell (index.html); a missing file with an
    extension is a real 404. `/site-assets/*` (content-hashed) is cached for a year, index.html is no-cache.

The Host header only is used (X-Forwarded-Host is ignored - it is spoofable), the same rule as the storefront gateway.
Marketing responses carry their own strict security headers; the page loads nothing from third parties (fonts are bundled).
Any error here is logged and falls back to the app: the landing site can never take the billing app down.
"""
from __future__ import annotations

import logging
from pathlib import Path

from starlette.responses import FileResponse, PlainTextResponse, Response

from app.config import BASE_DIR, settings
from app.core.spa import _pin_mime_types

logger = logging.getLogger("billing.marketing")

_API_PREFIXES = ("/api", "/healthz")
_ASSET_PREFIX = "site-assets/"
_LANDING_FILES = ("/favicon.svg",)
_CLIENT_COOKIE = "client_session"   # core/session.COOKIE_CLIENT - the cookie of the billing app's login

_CSP = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self'; "
    "img-src 'self' data:; "
    "font-src 'self' data:; "
    "connect-src 'self'; "
    "frame-ancestors 'none'; "
    "base-uri 'self'; "
    "form-action 'self'; "
    "object-src 'none'"
)


def _is_api_path(path: str) -> bool:
    return any(path == p or path.startswith(p + "/") for p in _API_PREFIXES)


def marketing_dist() -> Path:
    """`MARKETING_DIST` env var, else `<repo>/website/dist` (backend/ sits next to website/)."""
    return Path(settings.marketing_dist) if settings.marketing_dist else BASE_DIR.parent / "website" / "dist"


def _host_of(scope) -> str:
    for name, value in scope.get("headers", []):
        if name == b"host":
            host = value.decode("latin-1").strip().lower()
            if host.startswith("["):                      # [::1]:8000
                return host[1:].split("]", 1)[0]
            return host.split(":", 1)[0].rstrip(".")
    return ""


def _has_cookie(scope, name: str) -> bool:
    for key, value in scope.get("headers", []):
        if key == b"cookie":
            for part in value.decode("latin-1").split(";"):
                if part.strip().startswith(name + "="):
                    return True
    return False


def _guest_root_match(scope, host: str, path: str) -> bool:
    """A guest-root host shows the landing for "/" (visitor not logged in) and the landing's own static files."""
    if host not in settings.marketing_guest_root_hosts:
        return False
    if path.startswith("/" + _ASSET_PREFIX) or path in _LANDING_FILES:
        return True
    return path == "/" and not _has_cookie(scope, _CLIENT_COOKIE)


def _with_headers(response: Response, cache: str) -> Response:
    response.headers["Cache-Control"] = cache
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "geolocation=(), camera=(), microphone=()"
    response.headers["Content-Security-Policy"] = _CSP
    if not settings.debug:
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response


def serve_marketing(path: str, dist: Path) -> Response | None:
    """The response for `path`, or None when there is no build (= let the app answer)."""
    index = dist / "index.html"
    if not index.is_file():
        return None
    root = dist.resolve()
    name = path.lstrip("/")
    if name:
        candidate = (root / name).resolve()
        # only plain files that really live inside dist/ (no `..`, no directories, no symlink escapes)
        if root in candidate.parents and candidate.is_file():
            cache = "public, max-age=31536000, immutable" if name.startswith(_ASSET_PREFIX) else "public, max-age=3600"
            return _with_headers(FileResponse(candidate), cache)
        if "." in name.rsplit("/", 1)[-1] or name.startswith(_ASSET_PREFIX):
            return _with_headers(PlainTextResponse("Not found", status_code=404), "no-store")
    return _with_headers(FileResponse(index), "no-cache")


class MarketingSiteGateway:
    def __init__(self, app):
        self.app = app
        _pin_mime_types()

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "/")
        if (scope["type"] != "http" or scope["method"] not in ("GET", "HEAD") or _is_api_path(path)
                or not (settings.marketing_hosts or settings.marketing_guest_root_hosts)):
            return await self.app(scope, receive, send)
        host = _host_of(scope)
        if host not in settings.marketing_hosts and not _guest_root_match(scope, host, path):
            return await self.app(scope, receive, send)
        try:
            response = serve_marketing(path, marketing_dist())
        except Exception:   # the landing site must never take the billing app down
            logger.exception("marketing site gateway failed; falling back to the app")
            response = None
        if response is None:
            return await self.app(scope, receive, send)
        await response(scope, receive, send)
