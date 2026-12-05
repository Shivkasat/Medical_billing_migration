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
    if settings.admin_ui_dir is not None:
        _mount_admin_ui(app, settings.admin_ui_dir)
    return app


def _mount_admin_ui(app: FastAPI, ui_dir) -> None:
    """S7: the built dashboard (admin-dashboard/dist) is served under /admin-ui/ by this same server (same origin: no CORS, no second host). Only files that are
    really inside that folder are served; any other path under /admin-ui/ gets index.html (the page routes itself)."""
    from pathlib import Path

    from fastapi.responses import FileResponse, Response
    root = Path(ui_dir).resolve()
    index = root / "index.html"
    if not index.is_file():
        raise RuntimeError(f"LICENSE_ADMIN_UI_DIR {root} has no index.html (build it: cd admin-dashboard && npm run build)")

    # The page may load only its own script and style, talk only to this server and not be framed (clickjacking). Inline style attributes are allowed, inline scripts are not.
    secure = {"Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' data:; "
                                         "base-uri 'none'; form-action 'self'; frame-ancestors 'none'",
              "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY", "Referrer-Policy": "no-referrer"}
    page = {**secure, "Cache-Control": "no-store"}

    @app.get("/admin-ui/{path:path}", include_in_schema=False)
    def admin_ui(path: str):
        target = (root / path).resolve() if path else index
        if path and target.is_file() and (root == target.parent or root in target.parents):
            return FileResponse(target, headers=secure)
        if path and "." in path.rsplit("/", 1)[-1]:
            return Response(status_code=404)                 # a missing asset is a 404, not the page
        return FileResponse(index, headers=page)

    @app.get("/admin-ui", include_in_schema=False)
    def admin_ui_root():
        return FileResponse(index, headers=page)


def app_factory() -> FastAPI:          # uvicorn license_server.main:app_factory --factory
    return create_app()
