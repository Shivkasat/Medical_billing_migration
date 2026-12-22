"""
FastAPI entrypoint (port of app/__init__.py — create_app).

Done so far:  Sentry (optional), security headers + CSP, JSON error contract,
              rate-limit-storage guard, /healthz,
              per-portal cookie sessions (core/session.py), CSRF (core/csrf.py),
              rate limiting (core/ratelimit.py).
              client auth router (Step 4a: /api/auth/login, support-handoff, logout),
              settings router (Step 4b: GET/POST /api/settings),
              suppliers router (Step 4c: /api/suppliers),
              products router (Step 4d: /api/products),
              purchases router (Step 4e: /api/purchases, /api/purchases/bulk),
              4f-4q (batches, reports, returns, billing, refunds, payments, customers, drafts, dashboard, export),
              audit logs (4r), employees (5a), roles (5b),
              Sales Executive portal (6a: /api/sales-exec/*),
              Super Admin portal, part 1 (6b-1: /api/superadmin/* login, dashboard, clients),
              Super Admin portal, part 2 (6b-2: sales-exec CRUD, login-as + return token, force-logout, broadcasts, logs).
Phase 6 UI (9a Super Admin / 9b Sales) lives in frontend/; Step 10a: this app serves `frontend/dist` (core/spa.py).
Phase 7 (10a-10d) is done (no Flask code left in the repo); what remains before go-live is the "Pre-go-live checklist" in MIGRATION_TRACKER.md.

Run (from backend/):   uvicorn app.main:app --reload --port 8000
"""
import importlib
import logging
from pathlib import Path
from typing import Optional

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware
from sqlalchemy import text
from sqlalchemy.orm import Session
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import runtime
from app.core import ledger as _ledger  # noqa: F401  (S5a: registers the session hooks; they do nothing unless enabled() = desktop modes)
from app.config import BASE_DIR, settings
from app.core.csrf import csrf_middleware
from app.core.ratelimit import limiter, rate_limit_handler
from app.core.session import session_middleware
from app.core.spa import mount_frontend
from app.database import get_db
from app.version import RELEASE_VERSION, app_version

logger = logging.getLogger("billing")

# Single routes that exist inside a router we DO keep in desktop modes but must not be served there.
# GET /api/auth/support-handoff/{token} is the receiving end of Super Admin "login as shop"; a desktop install has no
# Super Admin, so nothing could ever issue its token (owner rule D6: no Super Admin leftovers on a customer PC).
_DESKTOP_EXCLUDED_ROUTES: dict[str, frozenset] = {
    "auth": frozenset({("GET", "/api/auth/support-handoff/{token}")}),
}


def _db_revision(db: Session) -> Optional[str]:
    """Alembic revision of the connected database for /healthz (desktop modes). None when it cannot be read; never raises."""
    try:
        return db.execute(text("SELECT version_num FROM alembic_version")).scalar()
    except Exception:
        db.rollback()
        return None


def _without_excluded(router, excluded: frozenset):
    """A copy of `router` minus the given (METHOD, path) routes, in the same order. The original router is not touched."""
    from fastapi import APIRouter

    kept = APIRouter()
    for route in router.routes:
        methods = getattr(route, "methods", None) or set()
        if any((m, route.path) in excluded for m in methods):
            continue
        kept.routes.append(route)
    return kept

# Every router, in the exact registration order the app always had (order matters for overlapping paths).
# Column 2 = cloud-only: Super Admin, Sales Executive, Storefront, Website Manager / publish. Those modules are
# imported LAZILY below and only when DEPLOY_MODE=cloud, so a desktop run never even loads their code (owner rule, D6).
_ROUTERS: tuple[tuple[str, bool, str], ...] = (
    ("auth", False, "Step 4a — /api/auth/*"),
    ("settings", False, "Step 4b — /api/settings"),
    ("suppliers", False, "Step 4c — /api/suppliers"),
    ("products", False, "Step 4d — /api/products"),
    ("batches", False, "Step 4f — /api/products/{pid}/batches"),
    ("purchases", False, "Step 4e — /api/purchases"),
    ("purchase_scan", False, "Bill Entry scan (Gemini) — POST /api/purchases/scan"),
    ("reports", False, "Step 4g — /api/reports/expiring-stock"),
    ("purchase_returns", False, "Step 4h — /api/purchase-returns"),
    ("sales", False, "Steps 4i / 4j — /api/billing/new-invoice-no, /api/sales"),
    ("refunds", False, "Step 4k — /api/sales/{sid}/refund"),
    ("payments", False, "Step 4l — /api/sales/{sid}/payments"),
    ("customers", False, "Step 4m — /api/customers"),
    ("drafts", False, "Step 4n — /api/drafts"),
    ("dashboard", False, "Step 4o — /api/dashboard"),
    ("export", False, "Step 4q — /api/export/sales-csv, /api/backup/*"),
    ("audit_logs", False, "Step 4r — /api/audit-logs (owner only)"),
    ("employees", False, "Step 5a — /api/employees"),
    ("roles", False, "Step 5b — /api/roles, /api/roles/{id}/permissions"),
    ("sales_exec", True, "Step 6a — /api/sales-exec/* (Sales Executive portal, sales_session cookie)"),
    ("manufacturers", False, "Config B2 — /api/manufacturers"),
    ("customer_records", False, "D34 — /api/customers (POST / {id} / merged); old customers.py untouched"),
    ("doctors", False, "D34 — /api/doctors"),
    ("expenses", False, "module 5 — /api/expenses"),
    ("whatsapp", False, "WhatsApp enquiry bot — /api/whatsapp/* (webhook = Meta, signature-checked; settings = client portal)"),
    ("sale_edit", False, "Edit a saved bill — PUT /api/sales/{id}"),
    ("purchase_edit", False, "Edit a purchase bill — PUT /api/purchases/bill"),
    ("stock_transfers", False, "D38 — /api/stock-transfers"),
    ("branches", False, "D37 — /api/branches (owner manages branches)"),
    ("superadmin_branches", True, "D37 — /api/superadmin/clients/{id}/branches*"),
    ("purchase_bills", False, "Stockist ledger — /api/purchase-bills, /stockists, /{id}/payments"),
    ("categories", False, "Category master list — /api/categories"),
    ("scanner", False, "Mobile QR & Barcode Scanner — /api/scanner/*, /ws/scanner/*"),
    ("notifications", False, "Email invoices + payment reminders: /api/email/*, /api/reminders/*, /api/notifications/*"),
    ("invoice_templates", False, "Invoice templates & print/PDF config (local + cloud) - /api/invoice-templates/*"),
    ("storefront_admin", True, "Website builder (owner) — /api/storefront/admin/*"),
    ("storefront_public", True, "Website builder (public, hostname-resolved) — /api/storefront/public/*"),
    ("storefront_superadmin", True, "Custom-domain activation — /api/superadmin/storefront/*"),
    ("website_manager", True, "Custom Website Manager (frontend ZIP versions) — /api/superadmin/clients/{id}/website/*"),
    ("website_publish", True, "Custom Website Manager release 1 (build / publish / rollback / verify) — same prefix"),
    ("superadmin", True, "Steps 6b-1 + 6b-2 — /api/superadmin/* (Super Admin portal, sa_session cookie)"),
)


def _init_sentry() -> None:
    """No-ops entirely if SENTRY_DSN isn't set (safe for local dev)."""
    if not settings.sentry_dsn:
        return
    import sentry_sdk

    sentry_sdk.init(
        dsn=settings.sentry_dsn,
        environment=settings.sentry_environment,
        # Billing data can appear in request bodies (prices, GST numbers) —
        # keep PII capture off by default rather than opting in blind.
        send_default_pii=False,
        traces_sample_rate=settings.sentry_traces_sample_rate,
    )


def _check_production_guards(mode: str = runtime.CLOUD) -> None:
    if not settings.debug:
        logging.basicConfig(
            level=logging.INFO,
            format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        )
        if settings.ratelimit_storage_url == "memory://" and runtime.is_desktop(mode):
            # Desktop installs have no Redis. In-memory limits are correct there because there is exactly ONE process
            # (runtime.check_single_worker enforces it), so no ALLOW_MEMORY_RATELIMIT is needed.
            logger.info("RATELIMIT storage is memory:// (desktop mode %s, single process).", mode)
        elif settings.ratelimit_storage_url == "memory://":
            # Hard failure, same as the Flask version: per-worker limits that reset on every
            # deploy are a real security gap, so production refuses to start unless explicitly allowed.
            if not settings.allow_memory_ratelimit:
                raise RuntimeError(
                    "REDIS_URL is not set, so rate limiting would fall back to memory:// in "
                    "production — per-worker (looser with multiple workers) and reset on every "
                    "deploy. Set REDIS_URL, or set ALLOW_MEMORY_RATELIMIT=true to explicitly "
                    "accept this for a staging/low-stakes deployment."
                )
            logger.warning(
                "RATELIMIT storage is memory:// — ALLOW_MEMORY_RATELIMIT=true is set, so continuing "
                "anyway. This should not be set on a real production deployment."
            )


def _frontend_dist() -> Path:
    """`FRONTEND_DIST` env var, else `<repo>/frontend/dist` (backend/ sits next to frontend/)."""
    import os

    from app import frozen   # a compiled desktop build keeps the bundle next to the program, not in a sibling frontend/ folder

    return Path(os.environ.get("FRONTEND_DIST") or frozen.default_frontend_dist())


# CSP (Step 10a). The React build has NO inline <script> and no inline <style> in its markup (React sets style
# properties through the CSSOM, which CSP does not block), so 'unsafe-inline' is gone from script-src and style-src.
# 'wasm-unsafe-eval' + the jsdelivr CDN stay for Tesseract.js (OCR, deferred) — drop them when OCR is decided.
_CSP = (
    "default-src 'self'; "
    "script-src 'self' 'wasm-unsafe-eval' https://cdn.jsdelivr.net; "
    "style-src 'self' https://cdn.jsdelivr.net; "
    "img-src 'self' data: blob:; "
    "font-src 'self' https://cdn.jsdelivr.net data:; "
    "connect-src 'self' ws: wss: https://cdn.jsdelivr.net; "
    "worker-src 'self' blob: https://cdn.jsdelivr.net; "
    "media-src 'self' blob:; "
    "frame-ancestors 'none'; "
    "base-uri 'self'; "
    "form-action 'self'; "
    "object-src 'none'"
)
# Swagger UI (/api/docs, development / testing only) is an inline-script page: it keeps the old, looser policy.
_CSP_DOCS = _CSP.replace("script-src 'self'", "script-src 'self' 'unsafe-inline'").replace(
    "style-src 'self'", "style-src 'self' 'unsafe-inline'"
)


def create_app(frontend_dist: Optional[Path] = None, deploy_mode: Optional[str] = None) -> FastAPI:
    """Build the app. `deploy_mode` (default: settings.deploy_mode, i.e. DEPLOY_MODE) decides what is registered:
    cloud = everything, exactly as before; desktop modes = no Super Admin / Sales Exec / Storefront / Website Manager /
    marketing site / site gateway. The argument exists so tests and scripts can build one app per mode in one process."""
    mode = runtime.parse_mode(deploy_mode) if deploy_mode is not None else settings.deploy_mode
    runtime.require_backend_mode(mode)
    runtime.check_single_worker(mode)
    desktop = runtime.is_desktop(mode)
    _init_sentry()
    _check_production_guards(mode)
    from app.core.scanner_ws import broker
    broker.configure_redis(
        settings.ratelimit_storage_url
        if not desktop and str(settings.ratelimit_storage_url).startswith("redis")
        else None
    )

    # Swagger/OpenAPI docs only in development — don't advertise the API surface in prod.
    app = FastAPI(
        title="Pharmacy Billing API",
        docs_url="/api/docs" if settings.debug else None,
        redoc_url=None,
        openapi_url="/api/openapi.json" if settings.debug else None,
    )

    # Middleware order: the LAST one added is the OUTERMOST. Request flows
    #   security headers -> rate limit -> CSRF -> session -> endpoint
    # so even rejected requests (429 / CSRF 400) still get the security headers.
    app.state.limiter = limiter
    app.add_exception_handler(RateLimitExceeded, rate_limit_handler)
    # Innermost: authentication cookies are loaded before idempotency checks.
    from app.core.idempotency import idempotency_middleware
    app.middleware("http")(idempotency_middleware)
    app.middleware("http")(session_middleware)
    app.middleware("http")(csrf_middleware)
    app.add_middleware(SlowAPIMiddleware)


    # ── Security headers (same values as the Flask after_request hook) ───────────

    @app.middleware("http")
    async def set_security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        # Camera/mic stay enabled for this origin — OCR invoice scanner + voice billing need them.
        response.headers["Permissions-Policy"] = "geolocation=(), camera=(self), microphone=(self)"
        if settings.hsts_enabled:   # cloud and not debug (same as before); never in desktop modes, HSTS is sticky on a LAN host
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        docs = settings.debug and request.url.path.startswith("/api/docs")
        response.headers["Content-Security-Policy"] = _CSP_DOCS if docs else _CSP
        return response

    # Custom Website Manager: serves a shop host's PUBLISHED uploaded site. Added LAST = outermost, so it answers before the /assets mount
    # and the SPA fallback; /api, /healthz and every host without a verified, ready publication pass straight through. Off by default.
    # Cloud only: desktop modes never add (or even import) the site gateway and the marketing site.
    if not desktop:
        from app.core.site_gateway import CustomSiteGateway
        app.add_middleware(CustomSiteGateway)

        # Medverse landing website: answers only for the hosts in MARKETING_HOSTS (off when empty); added after = outermost.
        from app.core.marketing_site import MarketingSiteGateway
        app.add_middleware(MarketingSiteGateway)


    # ── Error contract: every error is {"success": false, "error": "<message>"} ──
    # The existing frontend JS already expects exactly this shape.

    spa = mount_frontend(
        app,
        frontend_dist if frontend_dist is not None else _frontend_dist(),
        blocked_prefixes=runtime.DESKTOP_BLOCKED_SPA_PREFIXES if desktop else (),
    )

    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(request: Request, exc: StarletteHTTPException):
        if exc.status_code == 404 and spa is not None:
            # Step 10a: a GET to a non-API path that is not a file = a client-side route -> the React shell.
            page = spa.response_for(request.method, request.url.path)
            if page is not None:
                return page
        return JSONResponse(
            {"success": False, "error": str(exc.detail)},
            status_code=exc.status_code,
            headers=getattr(exc, "headers", None),
        )


    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(request: Request, exc: RequestValidationError):
        parts = []
        for err in exc.errors():
            field = ".".join(str(p) for p in err["loc"] if p not in ("body", "query", "path"))
            parts.append(f"{field}: {err['msg']}" if field else err["msg"])
        return JSONResponse(
            {"success": False, "error": "; ".join(parts) or "Invalid request."},
            status_code=400,   # the Flask version used 400 for validation errors
        )


    @app.exception_handler(Exception)
    async def unhandled_exception_handler(request: Request, exc: Exception):
        logger.exception("Unhandled error on %s %s", request.method, request.url.path)
        return JSONResponse(
            {"success": False, "error": "Something went wrong. Please try again."},
            status_code=500,
        )


    # ── Routers ──────────────────────────────────────────────────────────────────
    # (more are added to _ROUTERS as each migration step lands; see MIGRATION_TRACKER.md)
    for module_name, cloud_only, _note in _ROUTERS:
        if cloud_only and desktop:
            continue
        router = importlib.import_module(f"app.routers.{module_name}").router
        if desktop and module_name in _DESKTOP_EXCLUDED_ROUTES:
            router = _without_excluded(router, _DESKTOP_EXCLUDED_ROUTES[module_name])
        app.include_router(router)

    if mode == runtime.LAN_SERVER:   # S4a: server identity (pre-login), CA download, active sessions. Never in cloud / single / sync.
        from app.routers.lan import router as lan_router

        app.include_router(lan_router)

    if desktop:   # S6b: the updater's 'safe to update' question + the last update result (never registered in cloud)
        from app.desktop.update_gate import install as install_update_gate

        install_update_gate(app)
        from app.desktop.backup_router import router as backup_router, MaintenanceMiddleware
        app.include_router(backup_router)
        app.add_middleware(MaintenanceMiddleware)


    if desktop:   # S3b: licence endpoints + read-only gate manager (never registered in cloud)
        from app.database import SessionLocal
        from app.licensing.factory import install as install_licensing

        install_licensing(app, settings=settings, session_factory=SessionLocal)

    if mode == runtime.SYNC:   # S5c: outbox hooks + the device sync agent + /api/sync/status. Never imported in cloud / single / lan_server / lan_client.
        from app.database import SessionLocal as _SessionLocal
        from app.sync.factory import install as install_sync

        install_sync(app, settings=settings, session_factory=_SessionLocal)


    # ── Health check (same path as the Flask app: /healthz) ──────────────────────
    # Confirms the app can actually reach its database, not just that the process is alive.
    # Exempt from rate limiting so load balancers can poll freely.

    @app.get("/healthz", include_in_schema=False)
    @limiter.exempt
    def healthz(db: Session = Depends(get_db)):
        try:
            db.execute(text("SELECT 1"))
        except Exception:
            logger.exception("Health check DB connectivity failure")
            if desktop:   # the launcher shows this to the shop owner; never a connection string or a password
                return JSONResponse({"status": "error", "detail": "database unreachable", "version": app_version(),
                                     "mode": mode, "database": {"status": "unreachable"}}, status_code=503)
            return JSONResponse({"status": "error", "detail": "database unreachable"}, status_code=503)
        if not desktop:
            return {"status": "ok"}     # cloud: byte-for-byte what it always returned
        return {"status": "ok", "version": app_version(), "mode": mode,
                "database": {"status": "ok", "revision": _db_revision(db)}}

    @app.get("/api/app-version", include_in_schema=False)
    def version_info():
        return {"version": app_version() if desktop else RELEASE_VERSION, "mode": mode, "capabilities": {"sync": mode == runtime.SYNC, "lan": mode == runtime.LAN_SERVER}}

    return app


app = create_app()
