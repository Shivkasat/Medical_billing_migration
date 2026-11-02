"""
Tenant-aware gateway that serves the PUBLISHED custom website of a shop host (Custom Website Manager, release 1).

A pure ASGI middleware, registered LAST in main.py so it is the outermost layer. For every request it decides, in this order:
  1. gateway off (WEBSITE_SERVING_ENABLED not true) / not a plain HTTP GET or HEAD            -> straight to the app, untouched
  2. path is /api or /healthz (or below)                                                      -> straight to the app, before ANY lookup
  3. host -> shop: the SAME resolver the built-in storefront uses (core/storefront_host.resolve_store): the Host header only
     (X-Forwarded-Host is ignored unless STOREFRONT_TRUST_FORWARDED_HOST + a trusted peer), an ACTIVE storefront_domains row, a
     published, non-suspended, non-expired shop                                              -> otherwise straight to the app
  4. that shop's publication row -> a validated version whose build is `ready`, same client id at every hop -> otherwise straight to
     the app (= the built-in storefront / SPA keeps working: this is the fallback)
  5. the requested file of THAT version (exact stored path - there is no file system, so no path traversal exists), SPA fallback to
     index.html for extension-less paths, 404 for a missing file with an extension.
Any error inside the gateway is logged and falls back to the app: a broken custom site can never take the built-in storefront down.

Custom-site responses are built here, with their own security headers (nosniff, DENY framing, CSP with exactly the inline-script /
style hashes recorded for that HTML file, SVG sandboxed). They bypass the session / CSRF / rate-limit middleware on purpose: static
files set no cookies. The page's own calls to /api/storefront/public/* are ordinary requests on the same host and go through the full
normal stack (CSRF cookie via GET /healthz, rate limits, tenant resolution by Host).
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
from dataclasses import dataclass

from fastapi import HTTPException
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import Response

from app.config import settings
from app.core.storefront_host import request_host, resolve_store
from app.database import SessionLocal
from app.models.website import WebsiteVersion
from app.models.website_publish import WebsiteBuild, WebsiteFile, WebsitePublication

logger = logging.getLogger("billing.website")

_API_PREFIXES = ("/api", "/healthz")
_HASHED = re.compile(r"(^|/)[^/]+[-.][A-Za-z0-9_-]{8,}\.[a-z0-9]+$")
_BAD_CHARS = re.compile(r"[\x00-\x1f\x7f\\]")
MAX_KEY = 400
# Extension-less paths below these folders are (missing) build assets, never a client-side route: they get a real 404, not index.html.
# `_next/` is kept only so that an already published legacy static export keeps behaving exactly as before.
_NO_SHELL_PREFIXES = ("assets/", "static/", "_next/")


@dataclass(frozen=True)
class Site:
    client_id: int
    version_id: int
    version_no: int
    manifest: str


_cache: dict[str, tuple[float, Site | None]] = {}
_cache_lock = threading.Lock()


def invalidate_cache() -> None:
    with _cache_lock:
        _cache.clear()


def _is_api_path(path: str) -> bool:
    return any(path == p or path.startswith(p + "/") for p in _API_PREFIXES)


def resolve_site(request: Request, db: Session) -> Site | None:
    """The published, ready custom site for this request's host, or None (= use the built-in app)."""
    host = request_host(request)
    if not host:
        return None
    ttl = settings.website_host_cache_seconds
    if ttl > 0:
        with _cache_lock:
            hit = _cache.get(host)
        if hit and hit[0] > time.monotonic():
            return hit[1]
    site = _lookup(request, db)
    if ttl > 0:
        with _cache_lock:
            if len(_cache) > 2000:
                _cache.clear()
            _cache[host] = (time.monotonic() + ttl, site)
    return site


def _lookup(request: Request, db: Session) -> Site | None:
    try:
        store = resolve_store(request, db)   # active domain + published / non-suspended / non-expired shop, Host header only
    except HTTPException:
        return None
    cid = store.client.id
    pub = db.query(WebsitePublication).filter_by(client_id=cid).first()
    if pub is None:
        return None
    ver = db.query(WebsiteVersion).filter_by(id=pub.version_id, client_id=cid, status="validated").first()
    if ver is None:
        return None
    build = db.query(WebsiteBuild).filter_by(version_id=ver.id, client_id=cid, status="ready").first()
    if build is None or not build.manifest_sha256:
        return None
    return Site(client_id=cid, version_id=ver.id, version_no=ver.version_no, manifest=build.manifest_sha256)


def _clean_key(path: str) -> str | None:
    """Request path -> stored file key, or None when the path is not acceptable."""
    key = path.lstrip("/")
    if len(key) > MAX_KEY or _BAD_CHARS.search(key):
        return None
    if any(seg in ("..", ".") for seg in key.split("/")):
        return None
    return key


def _candidates(key: str) -> list[str]:
    if key == "" or key.endswith("/"):
        return [key + "index.html"]
    last = key.rsplit("/", 1)[-1]
    out = [key]
    if "." not in last:
        out += [key + ".html", key + "/index.html"]
        if not key.startswith(_NO_SHELL_PREFIXES):
            out.append("index.html")   # client-side route (React Router etc.) -> the app shell
    return out


def _find(db: Session, site: Site, key: str) -> WebsiteFile | None:
    for cand in _candidates(key):
        row = db.query(WebsiteFile).filter_by(client_id=site.client_id, version_id=site.version_id, path=cand).first()
        if row is not None:
            return row
    return None


def _csp(row: WebsiteFile) -> str:
    try:
        ih = json.loads(row.inline_hashes) if row.inline_hashes else {}
    except ValueError:
        ih = {}
    scripts = " ".join(f"'{h}'" for h in ih.get("script", []))
    styles = " ".join(f"'{h}'" for h in ih.get("style", []))
    parts = ["default-src 'self'", f"script-src 'self' {scripts}".strip(), f"style-src 'self' {styles}".strip(),
             "img-src 'self' data:", "font-src 'self' data:", "connect-src 'self'", "media-src 'self'",
             "frame-ancestors 'none'", "base-uri 'self'", "form-action 'self'", "object-src 'none'"]
    if row.content_type.startswith("image/svg"):
        parts.append("sandbox")   # an SVG opened directly may not run script
    return "; ".join(parts)


def _immutable(path: str) -> bool:
    """Content-hashed build output may be cached for a year. Next.js writes everything under _next/static/ with content-hashed (or build-id) names;
    elsewhere only a file name that ends in a hash (Vite: assets/app-AbC123xy.js) counts. HTML and everything else is revalidated by ETag."""
    if path.endswith((".html", ".htm", ".txt", ".json", ".xml")) and not path.startswith("_next/static/"):
        return False
    return path.startswith("_next/static/") or bool(_HASHED.search(path))


def _headers(site: Site, row: WebsiteFile, etag: str) -> dict:
    h = {
        "ETag": etag,
        "Cache-Control": "public, max-age=31536000, immutable" if _immutable(row.path) else "no-cache",
        "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "strict-origin-when-cross-origin",
        "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
        "Content-Security-Policy": _csp(row), "Vary": "Host",
        "X-Site-Version": f"v{site.version_no}-{site.manifest[:12]}",
    }
    if not settings.debug:
        h["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return h


def _not_found(site: Site | None = None) -> Response:
    return Response("Not found", status_code=404, media_type="text/plain",
                    headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store", "X-Frame-Options": "DENY",
                             **({"X-Site-Version": f"v{site.version_no}-{site.manifest[:12]}"} if site else {})})


def serve(scope: dict) -> Response | None:
    """Sync part (runs in a worker thread): a Response for a custom-site request, or None to hand the request to the app."""
    request = Request(scope)
    with SessionLocal() as db:
        site = resolve_site(request, db)
        if site is None:
            return None
        key = _clean_key(request.url.path)
        if key is None:
            return _not_found(site)
        row = _find(db, site, key)
        if row is None:
            return _not_found(site)
        etag = f'"{row.sha256[:32]}"'
        headers = _headers(site, row, etag)
        inm = request.headers.get("if-none-match", "")
        if inm and (inm.strip() == "*" or etag in [t.strip().removeprefix("W/") for t in inm.split(",")]):
            return Response(status_code=304, headers=headers)
        data = bytes(row.data)
        resp = Response(content=b"" if request.method == "HEAD" else data, media_type=None, headers={**headers, "Content-Type": row.content_type})
        resp.headers["content-length"] = str(len(data))
        return resp


class CustomSiteGateway:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if (scope["type"] != "http" or not settings.website_serving_enabled or scope["method"] not in ("GET", "HEAD")
                or _is_api_path(scope.get("path", "/"))):
            return await self.app(scope, receive, send)
        try:
            response = await run_in_threadpool(serve, scope)
        except Exception:   # a broken custom site must never take the built-in app down
            logger.exception("custom site gateway failed; falling back to the built-in app")
            response = None
        if response is None:
            return await self.app(scope, receive, send)
        await response(scope, receive, send)
