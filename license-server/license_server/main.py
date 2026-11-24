from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.engine import Engine

from . import __version__
from .clock import Clock
from .config import Settings, load_settings
from .context import Context
from .db import make_engine, make_sessionmaker
from .errors import ApiError
from .keys import KeyRegistry, Signer, build_signer
from .routers import admin as admin_router
from .routers import public as public_router

log = logging.getLogger("license_server")


def build_context(settings: Settings, *, signer: Signer | None = None, clock: Clock | None = None, engine: Engine | None = None,
                  kms_client: Any = None, secrets_client: Any = None) -> Context:
    """Start-up: load the signer, load the public key file and prove they belong together. Any problem stops the server here."""
    signer = signer or build_signer(settings, kms_client=kms_client, secrets_client=secrets_client)
    registry = KeyRegistry.load(settings.public_keys_file)
    registry.check_signer(signer)
    if settings.env == "prod" and registry.environment != "prod":
        from .config import ConfigError
        raise ConfigError(f"public key file is marked environment={registry.environment!r}; a prod server needs a prod key")
    engine = engine or make_engine(settings.database_url)
    return Context(settings=settings, signer=signer, registry=registry, clock=clock or Clock(), engine=engine, sessionmaker=make_sessionmaker(engine))


def create_app(settings: Settings | None = None, **kw) -> FastAPI:
    settings = settings or load_settings()
    owns_engine = kw.get("engine") is None
    ctx = build_context(settings, **kw)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        log.info("licence server %s started: %s", __version__, settings.safe_dict())
        yield
        if owns_engine:
            ctx.engine.dispose()

    app = FastAPI(title="Medverse licence server", version=__version__, lifespan=lifespan,
                  docs_url="/docs" if settings.docs_enabled else None, redoc_url=None, openapi_url="/openapi.json" if settings.docs_enabled else None)
    app.state.ctx = ctx

    @app.exception_handler(ApiError)
    async def api_error(_: Request, exc: ApiError):
        return JSONResponse({"error": {"code": exc.code, "message": exc.message, "details": exc.details}}, status_code=exc.status, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError):
        # never echo `input`: it can contain a licence key or a device secret
        problems = [{"field": ".".join(str(p) for p in e.get("loc", []) if p != "body"), "problem": e.get("msg", "invalid")} for e in exc.errors()]
        return JSONResponse({"error": {"code": "invalid_request", "message": "The request is not valid.", "details": {"fields": problems}}}, status_code=422)

    @app.exception_handler(Exception)
    async def unexpected(_: Request, exc: Exception):
        log.error("unhandled %s", type(exc).__name__)      # type only: messages may carry request data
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

    app.include_router(public_router.router)
    app.include_router(admin_router.router)
    return app


def app_factory() -> FastAPI:          # uvicorn license_server.main:app_factory --factory
    return create_app()
