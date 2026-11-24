from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.engine import Engine

from . import __version__
from .clock import Clock
from .config import Settings, load_settings
from .context import Context
from .ratelimit import RateLimiter
from .db import make_engine, make_sessionmaker
from .errors import ApiError
from .keys import PURPOSE_DEVICE, PURPOSE_OPS, KeyRegistry
from .routers import device_api, ops_api

log = logging.getLogger("sync_server")


def build_context(settings: Settings, *, clock: Clock | None = None, engine: Engine | None = None) -> Context:
    """Start-up: load the PUBLIC key files; any problem stops the server here. No private key is ever needed."""
    device_keys = KeyRegistry.load(settings.device_keys_file, PURPOSE_DEVICE)
    ops_keys = KeyRegistry.load(settings.ops_keys_file, PURPOSE_OPS) if settings.ops_keys_file else None
    if settings.env == "prod":
        from .config import ConfigError
        for reg in (device_keys, ops_keys):
            if reg is not None and reg.environment != "prod":
                raise ConfigError(f"public key file is marked environment={reg.environment!r}; a prod server needs prod keys")
    engine = engine or make_engine(settings.database_url, lock_timeout_ms=settings.lock_timeout_ms, statement_timeout_ms=settings.statement_timeout_ms,
                                   pool_size=settings.pool_size)
    return Context(settings=settings, device_keys=device_keys, ops_keys=ops_keys, clock=clock or Clock(), engine=engine, sessionmaker=make_sessionmaker(engine),
                   limiter=RateLimiter(settings.limits.rate_device_per_min, settings.limits.rate_tenant_per_min))


def create_app(settings: Settings | None = None, **kw) -> FastAPI:
    settings = settings or load_settings()
    owns_engine = kw.get("engine") is None
    ctx = build_context(settings, **kw)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        log.info("sync server %s started: %s", __version__, settings.safe_dict())
        yield
        if owns_engine:
            ctx.engine.dispose()

    app = FastAPI(title="Medverse sync server", version=__version__, lifespan=lifespan, docs_url="/docs" if settings.docs_enabled else None, redoc_url=None,
                  openapi_url="/openapi.json" if settings.docs_enabled else None)
    app.state.ctx = ctx

    @app.exception_handler(ApiError)
    async def api_error(_: Request, exc: ApiError):
        return JSONResponse({"error": {"code": exc.code, "message": exc.message, "details": exc.details}}, status_code=exc.status, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError):
        problems = [{"field": ".".join(str(p) for p in e.get("loc", []) if p != "body"), "problem": e.get("msg", "invalid")} for e in exc.errors()]   # never echo `input`
        return JSONResponse({"error": {"code": "invalid_request", "message": "The request is not valid.", "details": {"fields": problems}}}, status_code=422)

    @app.exception_handler(Exception)
    async def unexpected(_: Request, exc: Exception):
        log.error("unhandled %s", type(exc).__name__)          # type only: messages may carry request data
        return JSONResponse({"error": {"code": "internal_error", "message": "Something went wrong on the server.", "details": {}}}, status_code=500)

    @app.middleware("http")
    async def headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    @app.get("/healthz", tags=["ops"])
    def healthz():
        try:
            with ctx.engine.connect() as c:
                c.execute(text("select 1"))
            return {"status": "ok", "version": __version__}
        except Exception:
            return JSONResponse({"status": "error", "version": __version__}, status_code=503)

    app.include_router(device_api.router)
    app.include_router(ops_api.router)
    return app


def app_factory() -> FastAPI:          # uvicorn sync_server.main:app_factory --factory
    return create_app()
