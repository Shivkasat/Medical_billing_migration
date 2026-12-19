"""The gateway API (see docs/API_CONTRACT.md). Order for every service call:
failed-auth throttle -> token check -> request validation -> rate limit + quota (one transaction) -> provider call -> refund on failure.
"""
from __future__ import annotations

import logging
import time
import uuid
from datetime import datetime, timezone
from typing import Callable

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict
from sqlalchemy.engine import Engine

from . import __version__
from . import errors as E
from . import usage
from .auth import Identity, authenticate
from .config import ENDPOINTS, Settings
from .db import ping
from .denylist import Denylist
from .keys import KeySet, load_key_file
from .logging_setup import install as install_log_filter
from .vendors import resend as resend_mod
from .vendors.base import HttpFn, urllib_http
from .vendors.gemini import ALLOWED_MIME, GeminiScanner, decode_image
from .vendors.resend import ResendMailer
from .vendors.whatsapp import WhatsAppSender

log = logging.getLogger("cloud_gateway")

BODY_LIMITS = {"/v1/bill-scan": 12 * 1024 * 1024, "/v1/email/send": 16 * 1024 * 1024, "/v1/whatsapp/send": 32 * 1024}


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class BillScanIn(_Strict):
    image_base64: str
    mime_type: str = "image/jpeg"
    model: str | None = None
    thinking: str | None = None


class AttachmentIn(_Strict):
    filename: str
    content_base64: str


class EmailIn(_Strict):
    to: str
    subject: str
    html: str = ""
    text: str = ""
    attachments: list[AttachmentIn] = []
    headers: dict[str, str] = {}
    idempotency_key: str | None = None
    from_name: str | None = None
    reply_to: str | None = None


class WhatsappIn(_Strict):
    to: str
    kind: str
    template: str | None = None
    params: list[str] | None = None
    text: str | None = None


def client_ip(request: Request, hops: int) -> str:
    if hops > 0:
        parts = [p.strip() for p in (request.headers.get("x-forwarded-for") or "").split(",") if p.strip()]
        if len(parts) >= hops:
            return parts[-hops]
    return request.client.host if request.client else "unknown"


def error_response(exc: E.ApiError, request_id: str) -> JSONResponse:
    headers = {"X-Request-Id": request_id, **exc.headers}
    return JSONResponse({"error": {"code": exc.code, "message": exc.message, "details": exc.details}}, status_code=exc.status, headers=headers)


def create_app(settings: Settings, *, http: HttpFn | None = None, clock: Callable[[], datetime] | None = None, keys: KeySet | None = None,
               engine: Engine | None = None, sleep: Callable[[float], None] = time.sleep) -> FastAPI:
    from .db import make_engine
    from .models import Base

    install_log_filter(settings.secrets())
    http = http or urllib_http
    clock = clock or (lambda: datetime.now(timezone.utc).replace(microsecond=0))
    keys = keys or load_key_file(settings.public_keys_file, run_env=settings.env)
    engine = engine or make_engine(settings.database_url)
    if settings.env != "prod":
        Base.metadata.create_all(engine)         # dev/test convenience; production uses `python -m cloud_gateway migrate`

    app = FastAPI(title="Medverse cloud gateway", version=__version__, docs_url="/docs" if settings.docs_enabled else None,
                  redoc_url=None, openapi_url="/openapi.json" if settings.docs_enabled else None)
    app.state.settings, app.state.engine, app.state.keys = settings, engine, keys
    denylist = Denylist(settings.denylist_file)
    scanner, mailer, whatsapp = GeminiScanner(settings, http, sleep), ResendMailer(settings, http), WhatsAppSender(settings, http)
    app.state.denylist = denylist
    failed_auth = usage.FailedAuthLimiter(settings.auth_fail_per_min_per_ip)

    @app.middleware("http")
    async def guard(request: Request, call_next):
        request_id = uuid.uuid4().hex[:16]
        request.state.request_id = request_id
        t0 = time.monotonic()
        limit = BODY_LIMITS.get(request.url.path)
        try:
            if request.method == "POST" and limit is not None:
                length = request.headers.get("content-length")
                if length is None or not length.isdigit():
                    raise E.InvalidRequest("Content-Length is required.")
                if int(length) > limit:
                    raise E.PayloadTooLarge()
                chunks, actual = [], 0
                async for chunk in request.stream():
                    actual += len(chunk)
                    if actual > limit:
                        raise E.PayloadTooLarge()
                    chunks.append(chunk)
                if actual != int(length):
                    raise E.InvalidRequest("Content-Length does not match the request body.")
                request._body = b"".join(chunks)

            response = await call_next(request)
        except E.ApiError as exc:
            response = error_response(exc, request_id)
        except Exception as exc:                 # never leak a traceback, a header or a body
            log.error("req %s unhandled %s", request_id, type(exc).__name__)
            response = error_response(E.InternalError(), request_id)
        response.headers["X-Request-Id"] = request_id
        response.headers["Cache-Control"] = "no-store"
        log.info("req %s %s %s -> %s %dms", request_id, request.method, request.url.path, response.status_code, int((time.monotonic() - t0) * 1000))
        return response

    @app.exception_handler(E.ApiError)
    async def _api_error(request: Request, exc: E.ApiError):
        return error_response(exc, getattr(request.state, "request_id", "-"))

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError):
        fields = sorted({str(e["loc"][-1]) for e in exc.errors() if e.get("loc")})           # field names only: input values are NOT echoed
        return error_response(E.InvalidRequest(details={"fields": fields}), getattr(request.state, "request_id", "-"))

    def who(request: Request) -> Identity:
        ip = client_ip(request, settings.trust_proxy_hops)
        wait = failed_auth.blocked(ip)
        if wait:
            raise E.RateLimited("Too many failed attempts. Try again shortly.", details={"retry_after_seconds": wait}, headers={"Retry-After": str(wait)})
        try:
            return authenticate(request.headers.get("authorization"), request.headers.get("x-medverse-tenant"), keys=keys, denylist=denylist,
                                now=clock(), max_age_hours=settings.token_max_age_hours)
        except (E.TokenMissing, E.TokenInvalid, E.WrongTenant):
            failed_auth.fail(ip)
            raise

    def run(request: Request, ident: Identity, endpoint: str, work: Callable[[Identity], dict]) -> dict:
        res = usage.reserve(engine, ident.tenant_id, endpoint, settings.limits_for(ident.tenant_id, endpoint), clock())
        try:
            out = work(ident)
        except BaseException as exc:
            usage.release(engine, res)
            if isinstance(exc, E.ApiError):
                log.info("req %s tenant=%s %s failed: %s", request.state.request_id, ident.tenant_id, endpoint, exc.code)
                raise
            log.error("req %s tenant=%s %s unhandled %s", request.state.request_id, ident.tenant_id, endpoint, type(exc).__name__)
            raise E.InternalError() from None
        if out.get("status") == "skipped":
            usage.release(engine, res)                      # nothing was sent, so nothing is counted
        log.info("req %s tenant=%s %s ok", request.state.request_id, ident.tenant_id, endpoint)
        return {"success": True, **out}

    @app.get("/healthz")
    def healthz():
        if not ping(engine):
            return JSONResponse({"status": "error"}, status_code=503)
        return {"status": "ok", "version": __version__}

    @app.get("/v1/usage")
    def get_usage(ident: Identity = Depends(who)):
        now = clock()
        limits = {ep: settings.limits_for(ident.tenant_id, ep) for ep in ENDPOINTS}
        return {"success": True, "tenant_id": ident.tenant_id, "usage": usage.snapshot(engine, ident.tenant_id, limits, now),
                "per_minute": {ep: v[0] for ep, v in limits.items()}}

    @app.post("/v1/bill-scan")
    def bill_scan(body: BillScanIn, request: Request, ident: Identity = Depends(who)):
        def work(_ident: Identity) -> dict:
            mime = body.mime_type.strip().lower()
            mime = "image/jpeg" if mime == "image/jpg" else mime
            if mime not in ALLOWED_MIME:
                raise E.InvalidRequest("Choose a JPG, PNG, WEBP or PDF file.", details={"fields": ["mime_type"]})
            image = decode_image(body.image_base64)
            if mime == "application/pdf" and not image.startswith(b"%PDF-"):
                raise E.InvalidRequest("Choose a valid PDF file.", details={"fields": ["image_base64"]})
            return scanner.scan(image, mime, body.model, body.thinking)
        return run(request, ident, "bill_scan", work)

    @app.post("/v1/email/send")
    def email_send(body: EmailIn, request: Request, ident: Identity = Depends(who)):
        def work(_ident: Identity) -> dict:
            msg = resend_mod.validate({**body.model_dump(), "attachments": [a.model_dump() for a in body.attachments]})
            if msg.idempotency_key:
                import hashlib
                msg.idempotency_key = hashlib.sha256((_ident.tenant_id + "\0" + msg.idempotency_key).encode()).hexdigest()
            return mailer.send(msg)
        return run(request, ident, "email", work)

    @app.post("/v1/whatsapp/send")
    def whatsapp_send(body: WhatsappIn, request: Request, ident: Identity = Depends(who)):
        def work(ident: Identity) -> dict:
            return whatsapp.send(ident.tenant_id, body.model_dump())
        return run(request, ident, "whatsapp", work)

    return app
