"""
Super Admin portal as JSON — Step 6b-1 (Flask `app/superadmin/routes.py` L55-L360 in billing_app_full).

6b-1 covers the 14 Flask route rows from `login` to `activate_client` (login, logout, dashboard, client list / new /
detail / edit, reset-password, change-plan, extend-subscription, convert-trial, delete, suspend, activate).
6b-2 (bottom of this file, D29) covers the other 10 rows, Flask L361 onwards: sales-executive CRUD, login-as + return
token (D18), force-logout, broadcasts and audit logs.

Flask had HTML-form pages (flash + redirect + render_template), so there was no JSON to keep 1:1. The contract below is
NEW (**D28**); the rules, the order of checks, the audit rows and the message texts are Flask's. Everything lives under
`/api/superadmin` (D10) so core/session.py picks the `sa_session` cookie (D1).

    POST /api/superadmin/login                              <- Flask POST /superadmin/login          (10/min/IP, like D16 / D27)
    GET  /api/superadmin/logout                             <- Flask GET  /superadmin/logout         (GET kept 1:1, like D18 / D27)
    GET  /api/superadmin/me                                 NEW (like D24 / D27): id / username / email for the SPA header
    GET  /api/superadmin/dashboard                          <- dashboard        {stats{...}}
    GET  /api/superadmin/clients[?q=]                       <- client_list      {clients[], q}
    GET  /api/superadmin/clients/new                        <- new_client GET   {plans[], sales_executives[]}  (the form's <select>s)
    POST /api/superadmin/clients                            <- new_client POST
    GET  /api/superadmin/clients/{id}                       <- client_detail    {client, payments[], plans[]}
    PUT  /api/superadmin/clients/{id}                       <- edit_client POST (the edit form's GET = the detail above)
    POST /api/superadmin/clients/{id}/reset-password        <- reset_client_password
    POST /api/superadmin/clients/{id}/change-plan           <- change_client_plan
    POST /api/superadmin/clients/{id}/extend-subscription   <- extend_subscription
    POST /api/superadmin/clients/{id}/convert-trial         <- convert_trial_to_paid
    POST /api/superadmin/clients/{id}/delete                <- delete_client   (POST kept 1:1)
    POST /api/superadmin/clients/{id}/reset-data            NEW (2026-11-06): wipe the shop's data, keep client + owner login (core/client_reset.py)
    POST /api/superadmin/clients/{id}/suspend               <- suspend_client
    POST /api/superadmin/clients/{id}/activate              <- activate_client

Success always has `"success": true`; errors are `{"success": false, "error": ...}` (D5). Flask `flash()` texts are `message`.

Status codes (D28): 400 validation, 403 not a (live, active) super admin, 404 unknown id / owner account missing,
409 delete blocked by the database. `/clients/abc` is a plain 404 (Flask `<int:client_id>`). Auth (403) is always decided
before the id (404) and before the body is read, so a logged-out caller learns nothing about which ids exist.

Differences from Flask (D28 — all because HTML `required` / `<select>` / flash+redirect no longer exist):
  * shop_name / owner_name / mobile (create + edit), plan_id, subscription_expiry, username, password (create),
    new_password (reset) must be present text; text longer than its column = 400 (Flask: Postgres DataError 500);
    non-string text = 400 (Flask: 500).
  * `plan_id` / `sales_executive_id` accept an int or a digit string (the <select> only ever sent a digit string);
    anything else / unknown id = 400 (`Invalid plan selected.` / `Invalid sales executive.`). Flask would hit a
    Postgres FK error for an unknown sales executive on create (500, surfaced as "Could not create client: ...").
  * `is_trial` (create): JSON true / "on" / "true" / "1" / "yes" / non-zero number = trial (the HTML checkbox sent "on").
  * `days` follows Flask's FORM semantics: missing / null / "" -> default (extend 0, convert-trial 30), anything
    `int()` can not read ("abc", "3.7", 3.7, true) -> default; "0" / 0 are NOT replaced by the default. A date that
    overflows (days ~ 10**9) = 400 (Flask: 500).
  * the client list is ordered `created_at DESC, id DESC` (Flask had only `created_at DESC`, so equal timestamps were
    in no defined order); the payments list is `created_at DESC, id DESC`.
  * delete: Flask `db.session.delete(client)` — see K34 below; an IntegrityError is rolled back and answered 409 with a
    plain message instead of a 500.
  * NEW fields only (nothing removed): `/me`; `/clients/new`; the `client` object in every action's answer;
    list / detail rows carry plan_name, days_until_expiry, is_expired, sales_executive.

Kept 1:1 on purpose (flagged in the tracker as K34 / A61-A69, your call): create does not check `plan.is_active` /
`sales_executive.is_active` (only the form's <select> did), nor that the expiry date is in the future; edit is a FULL
replace (omitted optional fields become "" / NULL); change-plan accepts any plan (inactive, Trial, the same plan again —
still logs "A -> A"), keeps `is_trial` / `status` / expiry untouched and records no Payment; extend records ONE
`plan.price_monthly` payment whatever `days` is and only flips status `expired` -> `active` (a `suspended` shop stays
suspended); convert-trial accepts 0 / negative days, accepts the Trial plan itself, always sets `status = "active"` (it
re-activates a suspended shop) and records a `plan.price_monthly` payment even for 0 days; activate does not look at the
expiry date; extend / convert-trial have no row lock (two simultaneous clicks = last write wins); the `q` search treats
`%` / `_` as LIKE wildcards; the dashboard's `expired_clients` counts `subscription_expiry < today` (not `status`).

K34 (found while reading, NOT fixed): Flask `delete_client` writes a `client.delete` PlatformAuditLog row whose
`target_client_id` points at the client it then deletes, and no foreign key to `clients.id` has `ondelete`. Only
`Client.users` cascades in the ORM. On PostgreSQL the delete therefore hits a FK violation for EVERY client (its audit
row, and also its roles / payments / products / sales ...), i.e. Flask answered 500 — SQLite (tests) does not enforce FKs
so it "works" there and leaves orphan rows. This file keeps the Flask operation as-is and turns the IntegrityError into
a 409; making delete really work needs a cascade design (your call). UNVERIFIED on a real PostgreSQL.

Step 6b-2 (D29) — the other 10 Flask rows (L361 onwards) -> 12 JSON routes, same router, same cookie (`sa_session`):

    GET  /api/superadmin/sales-executives[?q=]               <- sales_exec_list       {q, executives[]}
    POST /api/superadmin/sales-executives                    <- new_sales_exec POST   (Flask's blank-form GET has no data -> no route)
    GET  /api/superadmin/sales-executives/{id}               <- edit_sales_exec GET   {executive}
    PUT  /api/superadmin/sales-executives/{id}               <- edit_sales_exec POST
    POST /api/superadmin/sales-executives/{id}/deactivate    <- deactivate_sales_exec
    POST /api/superadmin/sales-executives/{id}/activate      <- activate_sales_exec
    POST /api/superadmin/clients/{id}/login-as               <- login_as_client       {token, url, owner}  (D18 / D29: see below)
    GET  /api/superadmin/support-return/{token}              <- consume_return_token  (NOT behind auth; 302 -> /superadmin/dashboard)
    POST /api/superadmin/clients/{id}/force-logout           <- force_logout_client_users
    GET  /api/superadmin/broadcasts                          <- broadcasts GET        {broadcasts[], clients[]}
    POST /api/superadmin/broadcasts                          <- broadcasts POST
    GET  /api/superadmin/logs[?page=]                        <- audit_logs            {logs[], page, per_page, total, has_next, has_prev}

Status codes as in 6b-1: 400 validation, 403 auth (decided before id and body), 404 unknown id / owner account missing
(`/sales-executives/abc` plain 404), 409 duplicate username. The password hash is never returned.

Login-as + return token (D18 / D29): Flask answered with a redirect, which only works for a browser navigation. The JSON
route returns `{token, url}`; the SPA then navigates the browser to `url` (`GET /api/auth/support-handoff/{token}` — sets
`client_session`, 302 -> `/`, D17). The way back is mirrored: the client-portal logout returns `return_token` (D18), the
SPA navigates the browser to `GET /api/superadmin/support-return/{token}`, which sets `sa_session` and 302s to
`/superadmin/dashboard`. Both tokens: 60 s, single use. The return route is deliberately not behind `require_superadmin`.

Differences from Flask (D29 — `required` / `<select>` / flash+redirect are gone):
  * name / username / password (create), name (edit), title / message (broadcast) must be present text; text longer than
    its column = 400 (Flask: Postgres DataError 500); non-string = 400. Duplicate username = 409 (also on the unique-index race).
  * commission_percent: Flask's `float(x or 0)` semantics (falsy -> 0; unreadable -> 0 on create, UNCHANGED on edit);
    NaN / Infinity / 1e999 = 400 (Flask stored them; the JSON answer could then not even be serialised).
  * broadcast audience must be all / trial / active / specific (Flask stored any string; > 20 chars = Postgres 500);
    "specific" needs an existing client id (Flask: empty -> NULL, "abc" -> 500, unknown id -> FK 500); for any other
    audience `target_client_id` is ignored (the hidden <select> still posted one, Flask dropped it).
  * logs `?page=`: Flask `max(int(page), 1)`; an unreadable page = 400 (Flask 500); a page past 10**9 = an empty page
    (the OFFSET would overflow bigint); `total` is NEW. Lists are `created_at DESC, id DESC` (id tie-break).
  * NEW fields only: `executive` / `client` objects in answers, `token` / `url` / `owner` on login-as, `force_logout_after`.

Kept 1:1 (flagged as K35 / A70-A77, your call): negative commission accepted (HTML `min=0` was client-side only); edit is a
FULL replace (omitted email / mobile -> NULL, omitted commission -> 0); sales-exec password has no minimum length (client
reset-password has 4) and edit strips it while create does not; deactivate / activate are idempotent and still log, and
deactivate does not kill an already-issued sales cookie by itself (`require_sales_exec` re-checks `is_active` on every
request, so it is dead on the next call); login-as does not look at the owner's status or the shop's expiry / suspension
(an inactive owner gets a client cookie that `require_client` then rejects) and picks the first owner row without ORDER BY;
return-token check-then-use has no row lock (two simultaneous clicks can both pass); force-logout also ends a
Super Admin's own support-mode session for that shop; broadcasts are only STORED — nothing in Flask (or here) shows them to
a client, and `audience` is never enforced (K35).

NOTE: no `from __future__ import annotations` in this file on purpose — slowapi's decorator wraps `login`, and FastAPI must
be able to resolve the real parameter types from the wrapped signature (same as routers/auth.py and sales_exec.py).
"""
import math
import secrets
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.core import auth as core_auth
from app.core.audit import get_client_ip
from app.core.body import lenient_json
from app.core.client_reset import ResetError, reset_client_data
from app.core.deps import DENIED, get_session, require_superadmin
from app.core import gmail as gmail_core
from app.models.gmail import GmailPolicy
from app.core.provisioning import ProvisioningError, create_client_with_owner
from app.core.ratelimit import limiter
from app.core.session import SessionData
from app.core.site_gateway import invalidate_cache as invalidate_site_cache
from app.database import get_db
from app.models.business import Product, Sale
from app.models.platform import (
    Broadcast, Client, Payment, PlatformAuditLog, ReturnHandoff, SalesExecutive, SubscriptionPlan, SuperAdmin,
    SupportHandoff,
)
from app.models.tenant import TenantUser

router = APIRouter(prefix="/api/superadmin", tags=["superadmin"])

# String(n) columns of clients / tenant_users / sales_executives / broadcasts
_LIMITS = {"shop_name": 200, "owner_name": 120, "mobile": 20, "email": 255, "gst_number": 30, "username": 80,
           "name": 120, "title": 200}   # name = sales_executives.name, title = broadcasts.title
_INT_MAX = 2**31 - 1   # Postgres Integer
_BAD_EXTEND_DAYS = "Enter a valid number of days to extend."
_BAD_DAYS = "Enter a valid number of days."


# ── small helpers ─────────────────────────────────────────────────────────────

class LoginBody(BaseModel):
    # Optional + empty-string fallback on purpose: Flask did `(request.form.get("username") or "").strip()`,
    # so a missing / empty field is a plain "Access Denied" (403), never a validation error (same as D16 / D27).
    username: Optional[str] = None
    password: Optional[str] = None


def _as_dict(data: Any) -> dict:
    return data if isinstance(data, dict) else {}


def _label(key: str) -> str:
    return key.replace("_", " ").capitalize()


def _text(data: dict, key: str, *, strip: bool = True) -> str:
    """`(form.get(key) or "").strip()` — missing / null = "", a non-string value is a 400 (JSON-only case)."""
    v = data.get(key)
    if v is None:
        return ""
    if not isinstance(v, str):
        raise HTTPException(status_code=400, detail=f"{_label(key)} must be text.")
    return v.strip() if strip else v


def _required(data: dict, key: str, *, strip: bool = True, label: str | None = None) -> str:
    value = _text(data, key, strip=strip)
    if not value.strip():
        raise HTTPException(status_code=400, detail=f"{label or _label(key)} is required.")
    return value


def _check_len(label: str, value: str | None, key: str) -> None:
    if value is not None and len(value) > _LIMITS[key]:
        raise HTTPException(status_code=400, detail=f"{label} is too long (max {_LIMITS[key]} characters).")


def _days(data: dict, default: int) -> int:
    """Flask `int(request.form.get("days") or <default>)` with `except ValueError: <default>` — see module docstring."""
    raw = data.get("days")
    s = "" if raw is None else str(raw)
    try:
        return int(s or default)
    except ValueError:
        return default


def _truthy(v: Any) -> bool:
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return v != 0
    if isinstance(v, str):
        return v.strip().lower() in ("1", "true", "on", "yes")
    return False


def _id_value(raw: Any) -> int:
    """int, or a string of digits -> that int; anything else (None, bool, float, "abc", "-1", "") -> 0 (= invalid)."""
    if isinstance(raw, int) and not isinstance(raw, bool):
        return raw
    if isinstance(raw, str) and raw.strip().isdigit():
        return int(raw.strip())
    return 0


def _iso(d) -> str | None:
    return d.isoformat() if d else None


def _log(db: Session, request: Request, admin: SuperAdmin, action: str, target_client_id=None, details=None) -> None:
    """Flask `_log` — a PlatformAuditLog row written before the commit by the caller."""
    db.add(PlatformAuditLog(
        actor_type="super_admin",
        actor_id=admin.id,
        actor_label=admin.username,
        action=action,
        target_client_id=target_client_id,
        details=details,
        ip_address=get_client_ip(request),
    ))


def _get_client_or_404(db: Session, client_id: int) -> Client:
    client = db.get(Client, client_id) if 0 < client_id <= _INT_MAX else None
    if client is None:
        raise HTTPException(status_code=404, detail="Client not found.")
    return client


def _get_plan(db: Session, raw: Any) -> SubscriptionPlan | None:
    """Flask `SubscriptionPlan.query.get(request.form.get("plan_id"))` — None when missing / unknown / unreadable."""
    plan_id = _id_value(raw)
    return db.get(SubscriptionPlan, plan_id) if 0 < plan_id <= _INT_MAX else None


def _plan(p: SubscriptionPlan) -> dict:
    return {
        "id": p.id, "name": p.name, "price_monthly": p.price_monthly, "max_users": p.max_users,
        "max_products": p.max_products, "max_bills_per_month": p.max_bills_per_month,
    }


def _client_row(c: Client) -> dict:
    return {
        "id": c.id,
        "client_code": c.client_code,
        "shop_name": c.shop_name,
        "owner_name": c.owner_name,
        "mobile": c.mobile,
        "plan_id": c.plan_id,
        "plan_name": c.plan.name if c.plan else None,
        "status": c.status,
        "is_trial": bool(c.is_trial),
        "subscription_expiry": _iso(c.subscription_expiry),
        "days_until_expiry": c.days_until_expiry,
        "is_expired": c.is_expired,
    }


def _client_full(c: Client) -> dict:
    se = c.sales_executive
    return {
        **_client_row(c),
        "email": c.email,
        "address": c.address,
        "gst_number": c.gst_number,
        "sales_executive_id": c.sales_executive_id,
        "sales_executive_name": se.name if se else None,
        "created_by_type": c.created_by_type,
        "created_at": c.created_at.isoformat() if c.created_at else None,
    }


def _payment(p: Payment) -> dict:
    return {
        "id": p.id,
        "payment_date": _iso(p.payment_date),
        "renewal_date": _iso(p.renewal_date),
        "amount": p.amount,
        "plan_id": p.plan_id,
        "plan_name": p.plan.name if p.plan else None,
        "status": p.status,
        "recorded_by_type": p.recorded_by_type,
        "recorded_by_id": p.recorded_by_id,
        "created_at": p.created_at.isoformat() if p.created_at else None,
    }


def _active_plans(db: Session) -> list[SubscriptionPlan]:
    return db.query(SubscriptionPlan).filter_by(is_active=True).order_by(SubscriptionPlan.id).all()


# ── auth ──────────────────────────────────────────────────────────────────────

@router.post("/login")
@limiter.limit(settings.ratelimit_login)   # Flask: @limiter.limit("10 per minute")
def login(
    request: Request,
    body: Optional[LoginBody] = None,
    db: Session = Depends(get_db),
    session: SessionData = Depends(get_session),
):
    username = ((body.username if body else None) or "").strip()
    password = (body.password if body else None) or ""

    admin = db.query(SuperAdmin).filter_by(username=username).first()
    # Flat, identical message regardless of which check failed (no username enumeration).
    if not admin or not admin.is_active or not core_auth.verify_password(password, admin.password_hash):
        raise HTTPException(status_code=403, detail=DENIED)

    core_auth.start_superadmin_session(session, admin.id)   # clears any stale session first; Flask writes no audit row either
    return {"success": True}


@router.get("/logout")
def logout(admin: SuperAdmin = Depends(require_superadmin), session: SessionData = Depends(get_session)):
    core_auth.end_session(session)   # Flask guard: not logged in -> 403
    return {"success": True}


@router.get("/me")
def me(admin: SuperAdmin = Depends(require_superadmin)):
    return {"success": True, "user": {"id": admin.id, "username": admin.username, "email": admin.email}}


# ── dashboard ─────────────────────────────────────────────────────────────────

@router.get("/dashboard")
def dashboard(admin: SuperAdmin = Depends(require_superadmin), db: Session = Depends(get_db)):
    today = date.today()
    month_start = today.replace(day=1)

    # Cross-tenant aggregates — these intentionally bypass the tenant scope because Super Admin is the one role
    # allowed to see totals ACROSS all tenants. Never reuse this pattern inside the client-portal routers.
    today_sales = db.query(func.coalesce(func.sum(Sale.grand_total), 0)).filter(
        func.date(Sale.sale_date) == today
    ).scalar()
    monthly_revenue = db.query(func.coalesce(func.sum(Sale.grand_total), 0)).filter(
        Sale.sale_date >= month_start
    ).scalar()

    return {
        "success": True,
        "stats": {
            "total_clients": db.query(Client).count(),
            "active_clients": db.query(Client).filter_by(status="active").count(),
            "suspended_clients": db.query(Client).filter_by(status="suspended").count(),
            "trial_clients": db.query(Client).filter_by(is_trial=True).count(),
            "expired_clients": db.query(Client).filter(Client.subscription_expiry < today).count(),
            "total_users": db.query(TenantUser).count(),
            "total_products": db.query(Product).count(),
            "total_bills": db.query(Sale).count(),
            "today_sales": round(float(today_sales or 0), 2),
            "monthly_revenue": round(float(monthly_revenue or 0), 2),
        },
    }


# ── clients: list / create ────────────────────────────────────────────────────

@router.get("/clients")
def client_list(q: str = "", admin: SuperAdmin = Depends(require_superadmin), db: Session = Depends(get_db)):
    q = (q or "").strip()
    query = db.query(Client)
    if q:
        like = f"%{q}%"
        query = query.filter(or_(
            Client.shop_name.ilike(like), Client.owner_name.ilike(like),
            Client.mobile.ilike(like), Client.client_code.ilike(like),
        ))
    clients = query.order_by(Client.created_at.desc(), Client.id.desc()).all()
    return {"success": True, "q": q, "clients": [_client_row(c) for c in clients]}


@router.get("/clients/new")
def new_client_form(admin: SuperAdmin = Depends(require_superadmin), db: Session = Depends(get_db)):
    execs = db.query(SalesExecutive).filter_by(is_active=True).order_by(SalesExecutive.name, SalesExecutive.id).all()
    return {
        "success": True,
        "plans": [_plan(p) for p in _active_plans(db)],
        "sales_executives": [{"id": e.id, "name": e.name, "username": e.username} for e in execs],
    }


@router.post("/clients")
def create_client(
    request: Request,
    data: Any = Depends(lenient_json),
    admin: SuperAdmin = Depends(require_superadmin),
    db: Session = Depends(get_db),
):
    data = _as_dict(data)

    # Flask evaluated the form keys in this order (a missing key was an error there).
    shop_name = _required(data, "shop_name", label="Shop name")
    owner_name = _required(data, "owner_name", label="Owner name")
    mobile = _required(data, "mobile")

    raw_plan = data.get("plan_id")
    if raw_plan is None or (isinstance(raw_plan, str) and not raw_plan.strip()):
        raise HTTPException(status_code=400, detail="Plan is required.")
    plan_id = _id_value(raw_plan)
    if not 0 < plan_id <= _INT_MAX:
        raise HTTPException(status_code=400, detail="Invalid subscription plan.")   # provisioning's message

    expiry = _required(data, "subscription_expiry", label="Subscription expiry")
    username = _required(data, "username")
    password = _required(data, "password", strip=False)   # Flask hashes the raw value

    email = _text(data, "email")
    address = _text(data, "address", strip=False)    # provisioning stores address / gst raw (None when absent)
    gst_number = _text(data, "gst_number", strip=False)
    _check_len("Shop name", shop_name, "shop_name")
    _check_len("Owner name", owner_name, "owner_name")
    _check_len("Mobile", mobile, "mobile")
    _check_len("Email", email, "email")
    _check_len("Gst number", gst_number, "gst_number")
    _check_len("Username", username, "username")

    # Flask: `sales_exec_id = request.form.get("sales_executive_id") or None` -> int(...) if present.
    raw_exec = data.get("sales_executive_id")
    sales_exec_id = None
    if raw_exec is not None and not (isinstance(raw_exec, str) and not raw_exec.strip()):
        sales_exec_id = _id_value(raw_exec)
        if not 0 < sales_exec_id <= _INT_MAX or db.get(SalesExecutive, sales_exec_id) is None:
            raise HTTPException(status_code=400, detail="Invalid sales executive.")

    try:
        client = create_client_with_owner(
            db,
            shop_name=shop_name, owner_name=owner_name, mobile=mobile,
            email=email or None,
            address=data.get("address"),
            gst_number=data.get("gst_number"),
            plan_id=plan_id, subscription_expiry=expiry,
            username=username, password=password,
            is_trial=_truthy(data.get("is_trial")),
            sales_executive_id=sales_exec_id,
            created_by_type="super_admin",
            created_by_id=admin.id,
        )
    except ProvisioningError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))
    return {
        "success": True,
        "id": client.id,
        "client_code": client.client_code,
        "message": f"Client '{client.shop_name}' created. Code: {client.client_code}",
        "client": _client_full(client),
    }


# ── clients: view / edit ──────────────────────────────────────────────────────

@router.get("/clients/{client_id:int}")
def client_detail(client_id: int, admin: SuperAdmin = Depends(require_superadmin), db: Session = Depends(get_db)):
    client = _get_client_or_404(db, client_id)
    payments = (
        db.query(Payment).filter_by(client_id=client.id).order_by(Payment.created_at.desc(), Payment.id.desc()).all()
    )
    return {
        "success": True,
        "client": _client_full(client),
        "payments": [_payment(p) for p in payments],
        "plans": [_plan(p) for p in _active_plans(db)],
    }


@router.get("/clients/{client_id:int}/gmail-policy")
def gmail_policy(client_id: int, admin: SuperAdmin = Depends(require_superadmin), db: Session = Depends(get_db)):
    _get_client_or_404(db, client_id)
    return gmail_core.policy_for(db, client_id)


@router.put("/clients/{client_id:int}/gmail-policy")
def update_gmail_policy(client_id: int, policy: gmail_core.Policy, request: Request,
                       admin: SuperAdmin = Depends(require_superadmin), db: Session = Depends(get_db)):
    _get_client_or_404(db, client_id)
    row = db.get(GmailPolicy, client_id) or GmailPolicy(client_id=client_id)
    row.settings_json = policy.model_dump()
    db.add(row)
    _log(db, request, admin, "gmail.policy", client_id, "Updated Gmail policy")
    db.commit()
    return policy


@router.put("/clients/{client_id:int}")
def edit_client(
    client_id: int,
    request: Request,
    data: Any = Depends(lenient_json),
    admin: SuperAdmin = Depends(require_superadmin),
    db: Session = Depends(get_db),
):
    client = _get_client_or_404(db, client_id)
    data = _as_dict(data)

    shop_name = _required(data, "shop_name", label="Shop name")
    owner_name = _required(data, "owner_name", label="Owner name")
    mobile = _required(data, "mobile")
    email = _text(data, "email")
    address = _text(data, "address")
    gst_number = _text(data, "gst_number")
    _check_len("Shop name", shop_name, "shop_name")
    _check_len("Owner name", owner_name, "owner_name")
    _check_len("Mobile", mobile, "mobile")
    _check_len("Email", email, "email")
    _check_len("Gst number", gst_number, "gst_number")

    client.shop_name = shop_name
    client.owner_name = owner_name
    client.mobile = mobile
    client.email = email or None
    client.address = address
    client.gst_number = gst_number
    _log(db, request, admin, "client.edit", client.id, f"Edited details for {client.shop_name}")
    db.commit()
    return {"success": True, "message": "Client details updated.", "client": _client_full(client)}


# ── clients: actions ──────────────────────────────────────────────────────────

@router.post("/clients/{client_id:int}/reset-password")
def reset_client_password(
    client_id: int,
    request: Request,
    data: Any = Depends(lenient_json),
    admin: SuperAdmin = Depends(require_superadmin),
    db: Session = Depends(get_db),
):
    """Resets the OWNER account's password only (employees are reset by the Owner inside the client portal)."""
    client = _get_client_or_404(db, client_id)
    new_password = _text(_as_dict(data), "new_password")   # Flask: (form.get("new_password") or "").strip()
    if not new_password or len(new_password) < 4:
        raise HTTPException(status_code=400, detail="New password must be at least 4 characters.")

    owner = db.query(TenantUser).filter_by(client_id=client.id, is_owner=True).first()
    if not owner:
        raise HTTPException(status_code=404, detail="No owner account found for this client.")

    owner.password_hash = core_auth.hash_password(new_password)
    _log(db, request, admin, "client.reset_password", client.id, f"Reset owner password for {client.shop_name}")
    db.commit()
    return {
        "success": True,
        "message": f"Password reset for {client.shop_name}'s owner account ({owner.username}).",
        "owner": {"id": owner.id, "name": owner.name, "username": owner.username},
    }


@router.post("/clients/{client_id:int}/change-plan")
def change_client_plan(
    client_id: int,
    request: Request,
    data: Any = Depends(lenient_json),
    admin: SuperAdmin = Depends(require_superadmin),
    db: Session = Depends(get_db),
):
    client = _get_client_or_404(db, client_id)
    plan = _get_plan(db, _as_dict(data).get("plan_id"))
    if not plan:
        raise HTTPException(status_code=400, detail="Invalid plan selected.")

    old_plan_name = client.plan.name
    client.plan_id = plan.id
    _log(db, request, admin, "client.change_plan", client.id, f"{client.shop_name}: {old_plan_name} -> {plan.name}")
    db.commit()
    return {
        "success": True,
        "message": f"Plan changed from {old_plan_name} to {plan.name}.",
        "client": _client_full(client),
    }


@router.post("/clients/{client_id:int}/extend-subscription")
def extend_subscription(
    client_id: int,
    request: Request,
    data: Any = Depends(lenient_json),
    admin: SuperAdmin = Depends(require_superadmin),
    db: Session = Depends(get_db),
):
    client = _get_client_or_404(db, client_id)
    days = _days(_as_dict(data), 0)
    if days <= 0:
        raise HTTPException(status_code=400, detail=_BAD_EXTEND_DAYS)

    # Extend from whichever is later: today or the current expiry date (an expired client must end up not expired).
    base = max(client.subscription_expiry, date.today())
    try:
        new_expiry = base + timedelta(days=days)
    except OverflowError:
        raise HTTPException(status_code=400, detail=_BAD_EXTEND_DAYS)
    client.subscription_expiry = new_expiry

    # Renewal reactivates an EXPIRED shop only — a deliberate suspension is not silently undone.
    if client.status == "expired":
        client.status = "active"

    payment = Payment(
        client_id=client.id,
        payment_date=date.today(),
        renewal_date=client.subscription_expiry,
        amount=client.plan.price_monthly,
        plan_id=client.plan_id,
        status="paid",
        recorded_by_type="super_admin",
        recorded_by_id=admin.id,
    )
    db.add(payment)
    _log(db, request, admin, "client.extend_subscription", client.id,
         f"{client.shop_name}: extended {days} days, new expiry {client.subscription_expiry}")
    db.commit()
    return {
        "success": True,
        "message": f"Subscription extended to {client.subscription_expiry}.",
        "days": days,
        "payment": _payment(payment),
        "client": _client_full(client),
    }


@router.post("/clients/{client_id:int}/convert-trial")
def convert_trial_to_paid(
    client_id: int,
    request: Request,
    data: Any = Depends(lenient_json),
    admin: SuperAdmin = Depends(require_superadmin),
    db: Session = Depends(get_db),
):
    client = _get_client_or_404(db, client_id)
    if not client.is_trial:
        raise HTTPException(status_code=400, detail="This client is not on a trial.")

    data = _as_dict(data)
    plan = _get_plan(db, data.get("plan_id"))
    if not plan:
        raise HTTPException(status_code=400, detail="Select a paid plan to convert to.")

    days = _days(data, 30)
    try:
        new_expiry = max(client.subscription_expiry, date.today()) + timedelta(days=days)
    except OverflowError:
        raise HTTPException(status_code=400, detail=_BAD_DAYS)

    client.is_trial = False
    client.plan_id = plan.id
    client.subscription_expiry = new_expiry
    client.status = "active"

    payment = Payment(
        client_id=client.id,
        payment_date=date.today(),
        renewal_date=client.subscription_expiry,
        amount=plan.price_monthly,
        plan_id=plan.id,
        status="paid",
        recorded_by_type="super_admin",
        recorded_by_id=admin.id,
    )
    db.add(payment)
    _log(db, request, admin, "client.convert_trial", client.id, f"{client.shop_name}: trial -> {plan.name}")
    db.commit()
    return {
        "success": True,
        "message": f"{client.shop_name} converted from Trial to {plan.name}.",
        "days": days,
        "payment": _payment(payment),
        "client": _client_full(client),
    }


@router.post("/clients/{client_id:int}/delete")
def delete_client(
    client_id: int,
    request: Request,
    admin: SuperAdmin = Depends(require_superadmin),
    db: Session = Depends(get_db),
):
    client = _get_client_or_404(db, client_id)
    name = client.shop_name
    _log(db, request, admin, "client.delete", client.id, f"Deleted {name}")
    try:
        db.delete(client)   # Flask: ORM cascades to TenantUser only — see K34 in the module docstring
        db.commit()
    except IntegrityError:
        db.rollback()       # the audit row goes with it: nothing was deleted, so nothing is logged
        raise HTTPException(
            status_code=409,
            detail=f"{name} could not be deleted: it still has data that depends on it. Suspend it instead.",
        )
    return {"success": True, "message": f"{name} deleted permanently."}


@router.post("/clients/{client_id:int}/reset-data")
def reset_client_data_route(
    client_id: int,
    request: Request,
    data: Any = Depends(lenient_json),
    admin: SuperAdmin = Depends(require_superadmin),
    db: Session = Depends(get_db),
):
    """
    Wipes everything the shop entered and keeps only the client record + owner login (see core/client_reset.py).
    Body: {"confirm_code": "<the client's own client_code>"} - anything else is a 400 and nothing is touched. IRREVERSIBLE.
    One transaction: any failure rolls everything back. All sessions of the shop are logged out (force_logout_after).
    """
    client = _get_client_or_404(db, client_id)
    code = _text(_as_dict(data), "confirm_code")
    if code.upper() != client.client_code.upper():
        raise HTTPException(status_code=400, detail=f"Type the client code {client.client_code} exactly to confirm the reset.")
    name = client.shop_name
    try:
        db.execute(select(Client.id).where(Client.id == client.id).with_for_update())   # serialise two resets of the same shop
        result = reset_client_data(db, client)
        _log(db, request, admin, "client.reset_data", client.id, f"Reset all data of {name} ({client.client_code}): {result.summary()}")
        db.commit()
    except ResetError as e:
        db.rollback()
        raise HTTPException(status_code=409, detail=str(e))
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail=f"{name} could not be reset: some data is still in use. Nothing was changed. Try again in a minute.",
        )
    invalidate_site_cache()   # the shop's storefront domains / published site are gone: do not serve them from the host cache
    return {
        "success": True,
        "message": f"All data of {name} was reset. Owner login ({', '.join(result.owner_usernames)}) and subscription were kept.",
        "removed": result.removed,
        "total_removed": result.total,
        "client": _client_full(client),
    }


@router.post("/clients/{client_id:int}/suspend")
def suspend_client(
    client_id: int,
    request: Request,
    admin: SuperAdmin = Depends(require_superadmin),
    db: Session = Depends(get_db),
):
    client = _get_client_or_404(db, client_id)
    client.status = "suspended"
    _log(db, request, admin, "client.suspend", client.id, f"Suspended {client.shop_name}")
    db.commit()
    return {"success": True, "message": f"{client.shop_name} suspended.", "client": _client_full(client)}


@router.post("/clients/{client_id:int}/activate")
def activate_client(
    client_id: int,
    request: Request,
    admin: SuperAdmin = Depends(require_superadmin),
    db: Session = Depends(get_db),
):
    client = _get_client_or_404(db, client_id)
    client.status = "active"
    _log(db, request, admin, "client.activate", client.id, f"Activated {client.shop_name}")
    db.commit()
    return {"success": True, "message": f"{client.shop_name} activated.", "client": _client_full(client)}


# ═══════════════════════════════════════════════════════════════════════════════
# Step 6b-2 (D29) — Flask `superadmin/routes.py` L361 onwards: sales-executive CRUD, login-as-client + return token,
# force-logout, broadcasts, audit logs.  See the "Step 6b-2" block in the module docstring.
# ═══════════════════════════════════════════════════════════════════════════════

_AUDIENCES = ("all", "trial", "active", "specific")   # the Flask <select> options (the server never checked them)
_LOGS_PER_PAGE = 50
_MAX_LOG_PAGE = 10**9      # beyond this the OFFSET would overflow Postgres' bigint -> an (empty) page, not a 500
_RETURN_LINK_INVALID = "This session link is invalid or has expired. Please log in again."


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _commission(raw: Any) -> float | None:
    """
    Flask `float(request.form.get("commission_percent") or 0)`.
    Returns the float; 0.0 for anything falsy (the `or 0`); None when `float()` would have raised ValueError
    (the caller decides: create -> 0, edit -> leave unchanged, exactly like Flask's two `except ValueError` branches).
    A non-finite result (nan / inf / 1e999) is returned as-is — the caller turns it into a 400 (D29).
    """
    if not raw:
        return 0.0
    if isinstance(raw, bool) or not isinstance(raw, (int, float, str)):
        return None
    try:
        return float(raw)
    except (ValueError, OverflowError):
        return None


def _finite_commission(value: float | None) -> None:
    if value is not None and not math.isfinite(value):
        raise HTTPException(status_code=400, detail="Commission % must be a finite number.")


def _exec_row(e: SalesExecutive) -> dict:
    # Never the password hash.
    return {
        "id": e.id,
        "name": e.name,
        "username": e.username,
        "email": e.email,
        "mobile": e.mobile,
        "commission_percent": e.commission_percent,
        "is_active": bool(e.is_active),
        "created_at": _iso(e.created_at),
        "last_login_at": _iso(e.last_login_at),
    }


def _get_exec_or_404(db: Session, exec_id: int) -> SalesExecutive:
    e = db.get(SalesExecutive, exec_id) if 0 < exec_id <= _INT_MAX else None
    if e is None:
        raise HTTPException(status_code=404, detail="Sales executive not found.")
    return e


def _broadcast_row(b: Broadcast) -> dict:
    return {
        "id": b.id,
        "title": b.title,
        "message": b.message,
        "audience": b.audience,
        "target_client_id": b.target_client_id,
        "created_by_id": b.created_by_id,
        "created_at": _iso(b.created_at),
        "expires_at": _iso(b.expires_at),
    }


def _log_row(log: PlatformAuditLog) -> dict:
    return {
        "id": log.id,
        "created_at": _iso(log.created_at),
        "actor_type": log.actor_type,
        "actor_id": log.actor_id,
        "actor_label": log.actor_label,
        "action": log.action,
        "target_client_id": log.target_client_id,
        "details": log.details,
        "ip_address": log.ip_address,
    }


# ── sales executives ──────────────────────────────────────────────────────────

@router.get("/sales-executives")
def sales_exec_list(q: str = "", admin: SuperAdmin = Depends(require_superadmin), db: Session = Depends(get_db)):
    q = (q or "").strip()
    query = db.query(SalesExecutive)
    if q:
        like = f"%{q}%"
        query = query.filter(or_(SalesExecutive.name.ilike(like), SalesExecutive.username.ilike(like)))
    execs = query.order_by(SalesExecutive.created_at.desc(), SalesExecutive.id.desc()).all()
    return {"success": True, "q": q, "executives": [_exec_row(e) for e in execs]}


@router.post("/sales-executives")
def create_sales_exec(
    request: Request,
    data: Any = Depends(lenient_json),
    admin: SuperAdmin = Depends(require_superadmin),
    db: Session = Depends(get_db),
):
    data = _as_dict(data)
    name = _required(data, "name", label="Full name")
    username = _required(data, "username")
    password = _required(data, "password", strip=False)   # Flask hashes the raw value
    email = _text(data, "email")
    mobile = _text(data, "mobile")
    _check_len("Full name", name, "name")
    _check_len("Username", username, "username")
    _check_len("Email", email, "email")
    _check_len("Mobile", mobile, "mobile")

    commission = _commission(data.get("commission_percent"))
    _finite_commission(commission)
    if commission is None:      # Flask: `except ValueError: commission = 0`
        commission = 0.0

    if db.query(SalesExecutive).filter_by(username=username).first():
        raise HTTPException(status_code=409, detail="That username is already taken.")

    exec_ = SalesExecutive(
        name=name,
        username=username,
        email=email or None,
        mobile=mobile or None,
        password_hash=core_auth.hash_password(password),
        commission_percent=commission,
        is_active=True,
    )
    try:
        db.add(exec_)
        db.flush()
        _log(db, request, admin, "sales_exec.create", None, f"Created sales executive '{exec_.username}'")
        db.commit()
    except IntegrityError:      # two simultaneous creates of one username: the unique index decides
        db.rollback()
        raise HTTPException(status_code=409, detail="That username is already taken.")
    return {
        "success": True,
        "id": exec_.id,
        "message": f"Sales Executive '{exec_.username}' created.",
        "executive": _exec_row(exec_),
    }


@router.get("/sales-executives/{exec_id:int}")
def sales_exec_detail(exec_id: int, admin: SuperAdmin = Depends(require_superadmin), db: Session = Depends(get_db)):
    return {"success": True, "executive": _exec_row(_get_exec_or_404(db, exec_id))}


@router.put("/sales-executives/{exec_id:int}")
def edit_sales_exec(
    exec_id: int,
    request: Request,
    data: Any = Depends(lenient_json),
    admin: SuperAdmin = Depends(require_superadmin),
    db: Session = Depends(get_db),
):
    exec_ = _get_exec_or_404(db, exec_id)
    data = _as_dict(data)
    name = _required(data, "name", label="Full name")
    email = _text(data, "email")
    mobile = _text(data, "mobile")
    new_password = _text(data, "password")      # Flask: request.form.get("password", "").strip()
    _check_len("Full name", name, "name")
    _check_len("Email", email, "email")
    _check_len("Mobile", mobile, "mobile")

    commission = _commission(data.get("commission_percent"))
    _finite_commission(commission)

    exec_.name = name
    exec_.email = email or None
    exec_.mobile = mobile or None
    if commission is not None:      # Flask: `except ValueError: pass` -> the old value stays
        exec_.commission_percent = commission
    if new_password:
        exec_.password_hash = core_auth.hash_password(new_password)
    _log(db, request, admin, "sales_exec.edit", None, f"Edited sales executive '{exec_.username}'")
    db.commit()
    return {"success": True, "message": "Sales Executive updated.", "executive": _exec_row(exec_)}


@router.post("/sales-executives/{exec_id:int}/deactivate")
def deactivate_sales_exec(
    exec_id: int,
    request: Request,
    admin: SuperAdmin = Depends(require_superadmin),
    db: Session = Depends(get_db),
):
    exec_ = _get_exec_or_404(db, exec_id)
    exec_.is_active = False
    _log(db, request, admin, "sales_exec.deactivate", None, f"Deactivated '{exec_.username}'")
    db.commit()
    return {
        "success": True,
        "message": f"'{exec_.username}' deactivated — they can no longer log in.",
        "executive": _exec_row(exec_),
    }


@router.post("/sales-executives/{exec_id:int}/activate")
def activate_sales_exec(
    exec_id: int,
    request: Request,
    admin: SuperAdmin = Depends(require_superadmin),
    db: Session = Depends(get_db),
):
    exec_ = _get_exec_or_404(db, exec_id)
    exec_.is_active = True
    _log(db, request, admin, "sales_exec.activate", None, f"Reactivated '{exec_.username}'")
    db.commit()
    return {"success": True, "message": f"'{exec_.username}' reactivated.", "executive": _exec_row(exec_)}


# ── support tools: login-as-client, return token, force-logout ────────────────

@router.post("/clients/{client_id:int}/login-as")
def login_as_client(
    client_id: int,
    request: Request,
    admin: SuperAdmin = Depends(require_superadmin),
    db: Session = Depends(get_db),
):
    """
    "Login as Client" (support mode). Flask answered with a redirect to the client portal's token-consuming route,
    because only a response from a client-portal path may set `client_session`. A JSON API cannot redirect the
    browser from a fetch(), so this returns the one-time token and the URL; the SPA then navigates the BROWSER to
    `url` (GET /api/auth/support-handoff/{token}: sets `client_session`, 302 -> /). Token = 60 s, single use (D17).
    """
    client = _get_client_or_404(db, client_id)
    owner = db.query(TenantUser).filter_by(client_id=client.id, is_owner=True).first()
    if not owner:
        raise HTTPException(status_code=404, detail="No owner account found for this client.")

    token = secrets.token_urlsafe(32)
    db.add(SupportHandoff(
        token=token,
        tenant_user_id=owner.id,
        client_id=client.id,
        acting_super_admin_id=admin.id,
        acting_super_admin_username=admin.username,
    ))
    _log(db, request, admin, "client.login_as", client.id,
         f"Super Admin '{admin.username}' entered support mode as {owner.username} ({client.shop_name})")
    db.commit()
    return {
        "success": True,
        "message": f"Entering support mode as {owner.username} ({client.shop_name}).",
        "token": token,
        "url": f"/api/auth/support-handoff/{token}",
        "expires_in": 60,
        "owner": {"id": owner.id, "name": owner.name, "username": owner.username},
    }


@router.get("/support-return/{token}")
def consume_return_token(
    token: str,
    db: Session = Depends(get_db),
    session: SessionData = Depends(get_session),
):
    """
    The way back from support mode (D18): the client-portal logout returns `return_token`; the SPA navigates the
    browser here. Deliberately NOT behind `require_superadmin` — the Super Admin session is not there yet; the
    single-use, 60-second token (tied to one super_admin_id created server-side by login-as) IS the credential.
    Success -> `sa_session` cookie + 302 -> the SPA dashboard (D17-style). Anything wrong -> 403 JSON.
    """
    handoff = db.query(ReturnHandoff).filter_by(token=token).first()
    if not handoff or handoff.used_at is not None or handoff.is_expired:
        raise HTTPException(status_code=403, detail=_RETURN_LINK_INVALID)

    admin = db.get(SuperAdmin, handoff.super_admin_id)
    if not admin or not admin.is_active:
        raise HTTPException(status_code=403, detail=_RETURN_LINK_INVALID)

    handoff.used_at = _now()
    db.commit()

    core_auth.start_superadmin_session(session, admin.id)   # clears any stale session first; Flask writes no audit row
    return RedirectResponse("/superadmin/dashboard", status_code=302)   # Flask: redirect(url_for("superadmin.dashboard"))


@router.post("/clients/{client_id:int}/force-logout")
def force_logout_client_users(
    client_id: int,
    request: Request,
    admin: SuperAdmin = Depends(require_superadmin),
    db: Session = Depends(get_db),
):
    """Bumps `Client.force_logout_after`; `require_client` rejects every session whose `login_at` is older."""
    client = _get_client_or_404(db, client_id)
    client.force_logout_after = _now()
    _log(db, request, admin, "client.force_logout", client.id, f"Forced logout for all users of {client.shop_name}")
    db.commit()
    return {
        "success": True,
        "message": f"All active sessions for {client.shop_name} will be logged out.",
        "force_logout_after": _iso(client.force_logout_after),
        "client": _client_full(client),
    }


# ── broadcasts ────────────────────────────────────────────────────────────────

@router.get("/broadcasts")
def broadcast_list(admin: SuperAdmin = Depends(require_superadmin), db: Session = Depends(get_db)):
    items = db.query(Broadcast).order_by(Broadcast.created_at.desc(), Broadcast.id.desc()).limit(50).all()
    clients = db.query(Client).order_by(Client.shop_name, Client.id).all()
    return {
        "success": True,
        "broadcasts": [_broadcast_row(b) for b in items],
        "clients": [{"id": c.id, "shop_name": c.shop_name, "client_code": c.client_code} for c in clients],
    }


@router.post("/broadcasts")
def create_broadcast(
    request: Request,
    data: Any = Depends(lenient_json),
    admin: SuperAdmin = Depends(require_superadmin),
    db: Session = Depends(get_db),
):
    data = _as_dict(data)
    title = _required(data, "title")
    message = _required(data, "message")
    _check_len("Title", title, "title")

    # Flask: form.get("audience", "all") — stored as sent. The <select> no longer guards it, so check it here (D29).
    audience = "all" if data.get("audience") is None else _text(data, "audience", strip=False)
    if audience not in _AUDIENCES:
        raise HTTPException(status_code=400, detail="Select a valid audience.")

    target_client_id = None
    if audience == "specific":
        # Flask: an empty target stored NULL, "abc" was a 500, an unknown id a Postgres FK 500. Now 400 (D29).
        raw = data.get("target_client_id")
        if raw is None or (isinstance(raw, str) and not raw.strip()):
            raise HTTPException(status_code=400, detail="Select a client for this broadcast.")
        target_client_id = _id_value(raw)
        if not 0 < target_client_id <= _INT_MAX or db.get(Client, target_client_id) is None:
            raise HTTPException(status_code=400, detail="Invalid client selected.")
    # any other audience: target_client_id is ignored (the hidden <select> still posted one; Flask dropped it)

    b = Broadcast(
        title=title, message=message, audience=audience,
        target_client_id=target_client_id, created_by_id=admin.id,
    )
    db.add(b)
    db.flush()
    _log(db, request, admin, "broadcast.create", b.target_client_id, f"Broadcast '{b.title}' to audience={audience}")
    db.commit()
    return {"success": True, "id": b.id, "message": "Broadcast sent.", "broadcast": _broadcast_row(b)}


# ── audit logs ────────────────────────────────────────────────────────────────

@router.get("/logs")
def audit_logs(request: Request, admin: SuperAdmin = Depends(require_superadmin), db: Session = Depends(get_db)):
    # Flask: page = max(int(request.args.get("page", 1)), 1) — first ?page=, int() semantics, <1 -> 1.
    raw = request.query_params.getlist("page")
    try:
        page = max(int(raw[0] if raw else 1), 1)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid page number.")   # Flask: 500

    query = db.query(PlatformAuditLog).order_by(PlatformAuditLog.created_at.desc(), PlatformAuditLog.id.desc())
    total = query.count()
    logs = [] if page > _MAX_LOG_PAGE else query.offset((page - 1) * _LOGS_PER_PAGE).limit(_LOGS_PER_PAGE).all()
    return {
        "success": True,
        "logs": [_log_row(log) for log in logs],
        "page": page,
        "per_page": _LOGS_PER_PAGE,
        "total": total,
        "has_next": (page * _LOGS_PER_PAGE) < total,
        "has_prev": page > 1,
    }
