"""
Rate limiting (port of Flask-Limiter) with slowapi.

  * cloud default: settings.ratelimit_default ("200 per hour") per endpoint/IP, fixed window
  * desktop: ordinary route defaults off; explicit login/recovery/identity limits remain
  * login endpoints add `@limiter.limit(settings.ratelimit_login)` ("10 per minute") in Step 4a/6
    (the endpoint must take a `request: Request` parameter — slowapi requirement)
  * /healthz is exempt
  * storage: REDIS_URL in production (main.py refuses to start with memory:// unless
    ALLOW_MEMORY_RATELIMIT=true); switched off when APP_ENV=testing
"""
from __future__ import annotations

from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from slowapi.util import get_remote_address
from starlette.requests import Request
from starlette.responses import JSONResponse

from app.config import Settings, settings


def build_limiter(cfg: Settings = settings) -> Limiter:
    return Limiter(
        key_func=get_remote_address,
        # Desktop polling/billing is not an abuse quota. Explicit login/recovery
        # decorators still apply; never disable the limiter itself in production.
        default_limits=[] if cfg.deploy_mode in ("single", "sync", "lan_server") else [cfg.ratelimit_default],
        storage_uri=cfg.ratelimit_storage_url,
        strategy="fixed-window",
        enabled=cfg.ratelimit_enabled,
    )


limiter = build_limiter()


async def rate_limit_handler(request: Request, exc: RateLimitExceeded) -> JSONResponse:
    return JSONResponse(
        {"success": False, "error": "Too many requests. Please slow down and try again in a moment."},
        status_code=429,
    )
