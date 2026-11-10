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

from app.config import BASE_DIR, settings
from app.core.csrf import csrf_middleware
from app.core.ratelimit import limiter, rate_limit_handler
from app.core.session import session_middleware
from app.core.site_gateway import CustomSiteGateway
from app.core.marketing_site import MarketingSiteGateway
from app.core.spa import mount_frontend
from app.database import get_db
from app.routers import audit_logs as audit_logs_router
from app.routers import branches as branches_router
from app.routers import stock_transfers as stock_transfers_router
from app.routers import superadmin_branches as superadmin_branches_router
from app.routers import auth as auth_router
from app.routers import batches as batches_router
from app.routers import customers as customers_router
from app.routers import dashboard as dashboard_router
from app.routers import drafts as drafts_router
from app.routers import employees as employees_router
from app.routers import export as export_router
from app.routers import manufacturers as manufacturers_router
from app.routers import customer_records as customer_records_router
from app.routers import doctors as doctors_router
from app.routers import expenses as expenses_router
from app.routers import products as products_router
from app.routers import payments as payments_router
from app.routers import purchases as purchases_router
from app.routers import purchase_scan as purchase_scan_router
from app.routers import purchase_returns as purchase_returns_router
from app.routers import refunds as refunds_router
from app.routers import reports as reports_router
from app.routers import roles as roles_router
from app.routers import sales as sales_router
from app.routers import sales_exec as sales_exec_router
from app.routers import settings as settings_router
from app.routers import suppliers as suppliers_router
from app.routers import superadmin as superadmin_router
from app.routers import whatsapp as whatsapp_router
from app.routers import categories as categories_router
from app.routers import purchase_edit as purchase_edit_router
from app.routers import purchase_bills as purchase_bills_router
from app.routers import sale_edit as sale_edit_router
from app.routers import notifications as notifications_router
from app.routers import storefront_admin as storefront_admin_router
from app.routers import storefront_public as storefront_public_router
from app.routers import storefront_superadmin as storefront_superadmin_router
from app.routers import website_manager as website_manager_router
from app.routers import website_publish as website_publish_router

logger = logging.getLogger("billing")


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


def _check_production_guards() -> None:
    if not settings.debug:
        logging.basicConfig(
            level=logging.INFO,
            format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        )
        if settings.ratelimit_storage_url == "memory://":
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

    return Path(os.environ.get("FRONTEND_DIST") or BASE_DIR.parent / "frontend" / "dist")


# CSP (Step 10a). The React build has NO inline <script> and no inline <style> in its markup (React sets style
# properties through the CSSOM, which CSP does not block), so 'unsafe-inline' is gone from script-src and style-src.
# 'wasm-unsafe-eval' + the jsdelivr CDN stay for Tesseract.js (OCR, deferred) — drop them when OCR is decided.
_CSP = (
    "default-src 'self'; "
    "script-src 'self' 'wasm-unsafe-eval' https://cdn.jsdelivr.net; "
    "style-src 'self' https://cdn.jsdelivr.net; "
    "img-src 'self' data: blob:; "
    "font-src 'self' https://cdn.jsdelivr.net data:; "
    "connect-src 'self' https://cdn.jsdelivr.net; "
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


def create_app(frontend_dist: Optional[Path] = None) -> FastAPI:
    _init_sentry()
    _check_production_guards()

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
        if not settings.debug:
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        docs = settings.debug and request.url.path.startswith("/api/docs")
        response.headers["Content-Security-Policy"] = _CSP_DOCS if docs else _CSP
        return response

    # Custom Website Manager: serves a shop host's PUBLISHED uploaded site. Added LAST = outermost, so it answers before the /assets mount
    # and the SPA fallback; /api, /healthz and every host without a verified, ready publication pass straight through. Off by default.
    app.add_middleware(CustomSiteGateway)

    # Medverse landing website: answers only for the hosts in MARKETING_HOSTS (off when empty); added after = outermost.
    app.add_middleware(MarketingSiteGateway)


    # ── Error contract: every error is {"success": false, "error": "<message>"} ──
    # The existing frontend JS already expects exactly this shape.

    spa = mount_frontend(app, frontend_dist if frontend_dist is not None else _frontend_dist())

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
    # (more are added here as each migration step lands; see MIGRATION_TRACKER.md)
    app.include_router(auth_router.router)   # Step 4a — /api/auth/*
    app.include_router(settings_router.router)   # Step 4b — /api/settings
    app.include_router(suppliers_router.router)   # Step 4c — /api/suppliers
    app.include_router(products_router.router)   # Step 4d — /api/products
    app.include_router(batches_router.router)   # Step 4f — /api/products/{pid}/batches
    app.include_router(purchases_router.router)   # Step 4e — /api/purchases
    app.include_router(purchase_scan_router.router)   # Bill Entry scan (Gemini) — POST /api/purchases/scan
    app.include_router(reports_router.router)   # Step 4g — /api/reports/expiring-stock
    app.include_router(purchase_returns_router.router)   # Step 4h — /api/purchase-returns
    app.include_router(sales_router.router)   # Steps 4i / 4j — /api/billing/new-invoice-no, /api/sales
    app.include_router(refunds_router.router)   # Step 4k — /api/sales/{sid}/refund
    app.include_router(payments_router.router)   # Step 4l — /api/sales/{sid}/payments
    app.include_router(customers_router.router)   # Step 4m — /api/customers
    app.include_router(drafts_router.router)   # Step 4n — /api/drafts
    app.include_router(dashboard_router.router)   # Step 4o — /api/dashboard
    app.include_router(export_router.router)   # Step 4q — /api/export/sales-csv, /api/backup/*
    app.include_router(audit_logs_router.router)   # Step 4r — /api/audit-logs (owner only)
    app.include_router(employees_router.router)   # Step 5a — /api/employees
    app.include_router(roles_router.router)   # Step 5b — /api/roles, /api/roles/{id}/permissions
    app.include_router(sales_exec_router.router)   # Step 6a — /api/sales-exec/* (Sales Executive portal, sales_session cookie)
    app.include_router(manufacturers_router.router)   # Config B2 — /api/manufacturers
    app.include_router(customer_records_router.router)   # D34 — /api/customers (POST / {id} / merged); old customers.py untouched
    app.include_router(doctors_router.router)   # D34 — /api/doctors
    app.include_router(expenses_router.router)   # module 5 — /api/expenses
    app.include_router(whatsapp_router.router)   # WhatsApp enquiry bot — /api/whatsapp/* (webhook = Meta, signature-checked; settings = client portal)
    app.include_router(sale_edit_router.router)   # Edit a saved bill — PUT /api/sales/{id}
    app.include_router(purchase_edit_router.router)   # Edit a purchase bill — PUT /api/purchases/bill
    app.include_router(stock_transfers_router.router)   # D38 — /api/stock-transfers
    app.include_router(branches_router.router)   # D37 — /api/branches (owner manages branches)
    app.include_router(superadmin_branches_router.router)   # D37 — /api/superadmin/clients/{id}/branches*
    app.include_router(purchase_bills_router.router)   # Stockist ledger — /api/purchase-bills, /stockists, /{id}/payments
    app.include_router(categories_router.router)   # Category master list — /api/categories
    app.include_router(notifications_router.router)   # Email invoices + payment reminders: /api/email/*, /api/reminders/*, /api/notifications/*
    app.include_router(storefront_admin_router.router)   # Website builder (owner) — /api/storefront/admin/*
    app.include_router(storefront_public_router.router)   # Website builder (public, hostname-resolved) — /api/storefront/public/*
    app.include_router(storefront_superadmin_router.router)   # Custom-domain activation — /api/superadmin/storefront/*
    app.include_router(website_manager_router.router)   # Custom Website Manager (frontend ZIP versions) — /api/superadmin/clients/{id}/website/*
    app.include_router(website_publish_router.router)   # Custom Website Manager release 1 (build / publish / rollback / verify) — same prefix
    app.include_router(superadmin_router.router)   # Steps 6b-1 + 6b-2 — /api/superadmin/* (Super Admin portal, sa_session cookie)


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
            return JSONResponse({"status": "error", "detail": "database unreachable"}, status_code=503)
        return {"status": "ok"}

    return app


app = create_app()
