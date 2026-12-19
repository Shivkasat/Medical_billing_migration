"""
CSRF protection — signed double-submit cookie (replaces Flask-WTF CSRFProtect; decision D1).

  * Every response makes sure a `csrf_token` cookie exists (NOT httpOnly — the SPA reads it).
    The token is "<random>.<HMAC(secret_key, random)>", so a cookie injected by an attacker
    (e.g. from a sibling subdomain) fails the signature check.
  * Every mutating request (POST/PUT/PATCH/DELETE) must send the same value in the
    `X-CSRF-Token` header (frontend/src/lib/api.ts does this automatically).
  * Failure -> 400 {"success": false, "error": "Your session security token expired..."},
    the same message/status the Flask CSRFError handler used for /api/*.

Switched off when APP_ENV=testing (settings.csrf_enabled), like Flask's WTF_CSRF_ENABLED=False.
"""
from __future__ import annotations

import hashlib
import hmac
import secrets

from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app.config import settings

CSRF_COOKIE = "csrf_token"
CSRF_HEADER = "X-CSRF-Token"
UNSAFE_METHODS = ("POST", "PUT", "PATCH", "DELETE")
# Server-to-server callbacks that can never carry a browser CSRF cookie. EXACT paths only; each one must authenticate
# the caller itself (WhatsApp webhook: X-Hub-Signature-256 HMAC in routers/whatsapp.py).
CSRF_EXEMPT_PATHS = ("/api/whatsapp/webhook", "/api/email/webhook", "/api/email/unsubscribe", "/api/scanner/pairing/connect")   # email webhook = Svix signature; unsubscribe = signed token; pairing/connect = pairing token/code
CSRF_ERROR = "Your session security token expired. Please refresh the page and try again."


def _sign(raw: str) -> str:
    return hmac.new(settings.secret_key.encode(), f"csrf:{raw}".encode(), hashlib.sha256).hexdigest()


def generate_token() -> str:
    raw = secrets.token_urlsafe(32)
    return f"{raw}.{_sign(raw)}"


def is_valid_token(token: str | None) -> bool:
    if not token or "." not in token:
        return False
    raw, _, sig = token.rpartition(".")
    return bool(raw) and hmac.compare_digest(sig, _sign(raw))


def _ensure_cookie(request: Request, response: Response) -> None:
    if is_valid_token(request.cookies.get(CSRF_COOKIE)):
        return
    response.set_cookie(
        CSRF_COOKIE, generate_token(),
        max_age=settings.session_lifetime_seconds,
        httponly=False,   # the SPA must read it to echo it back in the header
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        path="/",
    )


async def csrf_middleware(request: Request, call_next):
    is_bearer_scanner = request.url.path in ("/api/scanner/scan", "/api/scanner/disconnect") and (request.headers.get("Authorization") or "").lower().startswith("bearer ")
    if settings.csrf_enabled and request.method in UNSAFE_METHODS and request.url.path not in CSRF_EXEMPT_PATHS and not is_bearer_scanner:
        cookie = request.cookies.get(CSRF_COOKIE)
        header = request.headers.get(CSRF_HEADER)
        if not (is_valid_token(cookie) and header and hmac.compare_digest(cookie, header)):
            rejected = JSONResponse({"success": False, "error": CSRF_ERROR}, status_code=400)
            _ensure_cookie(request, rejected)   # hand the client a fresh token so a retry can succeed
            return rejected
    response = await call_next(request)
    _ensure_cookie(request, response)
    return response
