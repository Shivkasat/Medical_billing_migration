"""
Sales Executive portal as JSON — Step 6a (Flask `app/sales/routes.py`, 284 lines in billing_app_full).

Flask had HTML-form pages (flash + redirect + render_template), so there was no JSON to keep 1:1. The contract below is
NEW (**D27**); the rules, the order of checks, the audit rows and the message texts are Flask's. Everything lives under
`/api/sales-exec` (D10) so core/session.py picks the `sales_session` cookie (D1) — a client / super-admin cookie is
structurally invisible here and vice versa.

    POST /api/sales-exec/login                         <- Flask POST /sales/login            (10/min/IP, like D16)
    GET  /api/sales-exec/logout                        <- Flask GET  /sales/logout           (GET kept 1:1, like D18)
    GET  /api/sales-exec/me                            NEW (like D24): name / username / commission rate for the SPA header
    GET  /api/sales-exec/dashboard                     <- dashboard      {commission_total, commission_percent, clients[]}
    GET  /api/sales-exec/clients/new                   <- new_client GET {plans[]}   (the form's <select>: active plans)
    POST /api/sales-exec/clients                       <- new_client POST
    GET  /api/sales-exec/clients/{id}                  <- client_detail  {client, payments[], commission_earned}
    PUT  /api/sales-exec/clients/{id}                  <- edit_client POST  (the edit form's GET = the detail above)
    POST /api/sales-exec/clients/{id}/assign-trial     <- assign_trial
    POST /api/sales-exec/clients/{id}/send-credentials <- send_credentials  {credential_message, whatsapp_url, ...}
    POST /api/sales-exec/clients/{id}/renew            <- renew_subscription
    GET  /api/sales-exec/commission                    <- commission_detail {commission_percent, total, rows[]}

Success always has `"success": true`; errors are `{"success": false, "error": ...}` (D5). Flask `flash()` texts are `message`.

IDOR guard (kept EXACTLY): every route that takes a client id goes through `_get_own_client_or_403` — unknown id = 404,
a client that exists but is not assigned to THIS executive (another executive's, or unassigned / Super-Admin-created) = 403
`Access Denied`, checked BEFORE the body is read and before anything is written. (Flask order is get_or_404 first, so the
404-vs-403 difference still tells an executive whether an id exists — kept 1:1, see tracker A53.)

Status codes (D27): 400 validation, 403 guard, 404 unknown id / owner account missing, 409 no `Trial` plan configured.
`/clients/abc` is a plain 404 (Flask `<int:client_id>`).

Differences from Flask (D27 — all because HTML `required` / `<select>` / flash+redirect no longer exist):
  * shop_name / owner_name / mobile (create + edit), plan_id, subscription_expiry, username, password (create) must be
    non-blank text; text longer than its column = 400 (Flask: Postgres DataError 500); non-string text = 400 (Flask: 500).
  * `is_trial`: JSON true / "on" / "true" / "1" / "yes" / non-zero number = trial (the HTML checkbox only ever sent "on").
  * `days` (assign-trial 14, renew 30) follows Flask's FORM semantics: missing / null / "" -> default, anything that
    `int()` can not read ("abc", "3.7", 3.7) -> default, "0" / 0 are NOT replaced by the default. A date that overflows
    (days ~ 10**9) = 400 `Enter a valid number of days.` (Flask: 500).
  * the dashboard / commission lists are ordered by client id (Flask had no ORDER BY on the client query);
    a NULL `commission_percent` counts as 0 (Flask: 500).
  * NEW fields only (nothing removed): dashboard rows also carry expiry / trial info; `/me`; `/clients/new`; the `client`
    object in the edit / assign-trial / renew answers.

Kept 1:1 on purpose (flagged in the tracker as K33 / A53-A59, your call): create does not check `plan.is_active` (only the form's <select>
did); edit is a FULL replace (omitted optional fields become "" / NULL); assign-trial accepts 0 / negative days and also
sets `status = "active"` (it re-activates a suspended shop) and creates no Payment; renew records ONE `plan.price_monthly`
payment whatever `days` is, never clears `is_trial`, only flips status `expired` -> `active`; renew / assign-trial have no
row lock (two simultaneous renews = last write wins); dashboard commission = every Payment of the executive's clients
(any status) while the Commission page rounds per row first (the two totals can differ by a paisa); the credentials
message text still says "Mobile Shop Manager" and mentions a "Forgot password" feature that does not exist.

NOTE: no `from __future__ import annotations` in this file on purpose — slowapi's decorator wraps `login`, and FastAPI must
be able to resolve the real parameter types from the wrapped signature (same as routers/auth.py).
"""
from datetime import date, timedelta
from typing import Any, Optional
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.config import settings
from app.core import auth as core_auth
from app.core.audit import get_client_ip
from app.core.body import lenient_json
from app.core.deps import DENIED, get_session, require_sales_exec
from app.core.provisioning import ProvisioningError, create_client_with_owner
from app.core.ratelimit import limiter
from app.core.session import SessionData
from app.database import get_db
from app.models.platform import Client, Payment, PlatformAuditLog, SalesExecutive, SubscriptionPlan
from app.models.tenant import TenantUser

router = APIRouter(prefix="/api/sales-exec", tags=["sales-exec"])

# String(n) columns of clients (Text columns have no limit)
_LIMITS = {"shop_name": 200, "owner_name": 120, "mobile": 20, "email": 255, "gst_number": 30, "username": 80}
_INT_MAX = 2**31 - 1   # Postgres Integer
_BAD_DAYS = "Enter a valid number of days."


# ── small helpers ─────────────────────────────────────────────────────────────

class LoginBody(BaseModel):
    # Optional + empty-string fallback on purpose: Flask did `(request.form.get("username") or "").strip()`,
    # so a missing / empty field is a plain "Access Denied" (403), never a validation error (same as D16).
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


def _iso(d) -> str | None:
    return d.isoformat() if d else None


def _pct(exec_: SalesExecutive) -> float:
    return exec_.commission_percent or 0.0   # NULL -> 0 (Flask would 500)


def _earned(amount: float, pct: float) -> float:
    return amount * (pct / 100)


def _log(db: Session, request: Request, exec_: SalesExecutive, action: str, target_client_id=None, details=None) -> None:
    """Flask `_log` — a PlatformAuditLog row written before the commit by the caller."""
    db.add(PlatformAuditLog(
        actor_type="sales_executive",
        actor_id=exec_.id,
        actor_label=exec_.username,
        action=action,
        target_client_id=target_client_id,
        details=details,
        ip_address=get_client_ip(request),
    ))


def _own_clients(db: Session, exec_: SalesExecutive):
    """All client queries MUST go through this — never query Client by id alone."""
    return db.query(Client).filter_by(sales_executive_id=exec_.id)


def _get_own_client_or_403(db: Session, exec_: SalesExecutive, client_id: int) -> Client:
    """
    Loads a client by id, but ONLY if it belongs to the logged-in Sales Executive. Single choke point every
    client-id route goes through, so "Access Other Salesman's Clients" is structurally impossible.
    """
    client = db.get(Client, client_id) if 0 < client_id <= _INT_MAX else None
    if client is None:
        raise HTTPException(status_code=404, detail="Client not found.")
    if client.sales_executive_id != exec_.id:
        raise HTTPException(status_code=403, detail=DENIED)
    return client


def _client_row(c: Client) -> dict:
    return {
        "id": c.id,
        "client_code": c.client_code,
        "shop_name": c.shop_name,
        "plan_id": c.plan_id,
        "plan_name": c.plan.name if c.plan else None,
        "status": c.status,
        "is_trial": bool(c.is_trial),
        "subscription_expiry": _iso(c.subscription_expiry),
        "days_until_expiry": c.days_until_expiry,
        "is_expired": c.is_expired,
    }


def _client_full(c: Client) -> dict:
    return {
        **_client_row(c),
        "owner_name": c.owner_name,
        "mobile": c.mobile,
        "email": c.email,
        "address": c.address,
        "gst_number": c.gst_number,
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
        "created_at": p.created_at.isoformat() if p.created_at else None,
    }


def _plan(p: SubscriptionPlan) -> dict:
    return {
        "id": p.id, "name": p.name, "price_monthly": p.price_monthly, "max_users": p.max_users,
        "max_products": p.max_products, "max_bills_per_month": p.max_bills_per_month,
    }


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

    exec_ = db.query(SalesExecutive).filter_by(username=username).first()
    # Same message for "no such user", "inactive" and "wrong password" (no username enumeration).
    if not exec_ or not exec_.is_active or not core_auth.verify_password(password, exec_.password_hash):
        raise HTTPException(status_code=403, detail=DENIED)

    core_auth.start_sales_session(session, exec_.id)   # Flask writes no audit row and no last_login_at here either
    return {"success": True}


@router.get("/logout")
def logout(exec_: SalesExecutive = Depends(require_sales_exec), session: SessionData = Depends(get_session)):
    core_auth.end_session(session)   # Flask guard: not logged in -> 403
    return {"success": True}


@router.get("/me")
def me(exec_: SalesExecutive = Depends(require_sales_exec)):
    return {
        "success": True,
        "user": {"id": exec_.id, "name": exec_.name, "username": exec_.username, "commission_percent": _pct(exec_)},
    }


# ── dashboard / commission ────────────────────────────────────────────────────

@router.get("/dashboard")
def dashboard(exec_: SalesExecutive = Depends(require_sales_exec), db: Session = Depends(get_db)):
    my_clients = _own_clients(db, exec_).order_by(Client.id).all()
    pct = _pct(exec_)
    total = 0.0
    for c in my_clients:
        for p in db.query(Payment).filter_by(client_id=c.id).order_by(Payment.id).all():
            total += _earned(p.amount, pct)
    return {
        "success": True,
        "commission_percent": pct,
        "commission_total": round(total, 2),
        "clients": [_client_row(c) for c in my_clients],
    }


@router.get("/commission")
def commission_detail(exec_: SalesExecutive = Depends(require_sales_exec), db: Session = Depends(get_db)):
    pct = _pct(exec_)
    rows = []
    total = 0.0
    for c in _own_clients(db, exec_).order_by(Client.id).all():
        payments = (
            db.query(Payment).filter_by(client_id=c.id).order_by(Payment.payment_date.desc(), Payment.id.desc()).all()
        )
        for p in payments:
            earned = round(_earned(p.amount, pct), 2)
            total += earned
            rows.append({
                "payment_id": p.id,
                "payment_date": _iso(p.payment_date),
                "client_id": c.id,
                "shop_name": c.shop_name,
                "plan_name": p.plan.name if p.plan else None,
                "amount": p.amount,
                "earned": earned,
            })
    rows.sort(key=lambda r: r["payment_date"], reverse=True)   # stable, like Flask's list.sort on payment_date
    return {"success": True, "commission_percent": pct, "total": round(total, 2), "rows": rows}


# ── clients: create ───────────────────────────────────────────────────────────

@router.get("/clients/new")
def new_client_form(exec_: SalesExecutive = Depends(require_sales_exec), db: Session = Depends(get_db)):
    plans = db.query(SubscriptionPlan).filter_by(is_active=True).order_by(SubscriptionPlan.id).all()
    return {"success": True, "plans": [_plan(p) for p in plans]}


@router.post("/clients")
def create_client(
    request: Request,
    data: Any = Depends(lenient_json),
    exec_: SalesExecutive = Depends(require_sales_exec),
    db: Session = Depends(get_db),
):
    data = _as_dict(data)

    # Flask evaluated the form keys in this order (a missing key was a 400 there).
    shop_name = _required(data, "shop_name", label="Shop name")
    owner_name = _required(data, "owner_name", label="Owner name")
    mobile = _required(data, "mobile")

    raw_plan = data.get("plan_id")
    if raw_plan is None or (isinstance(raw_plan, str) and not raw_plan.strip()):
        raise HTTPException(status_code=400, detail="Plan is required.")
    if isinstance(raw_plan, int) and not isinstance(raw_plan, bool):
        plan_id = raw_plan
    elif isinstance(raw_plan, str) and raw_plan.strip().isdigit():
        plan_id = int(raw_plan.strip())
    else:
        plan_id = 0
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
            sales_executive_id=exec_.id,           # never taken from the body
            created_by_type="sales_executive",
            created_by_id=exec_.id,
        )
    except ProvisioningError as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(e))
    return {
        "success": True,
        "id": client.id,
        "client_code": client.client_code,
        "message": f"Client '{client.shop_name}' created. Code: {client.client_code}",
    }


# ── clients: view / edit ──────────────────────────────────────────────────────

@router.get("/clients/{client_id:int}")
def client_detail(client_id: int, exec_: SalesExecutive = Depends(require_sales_exec), db: Session = Depends(get_db)):
    client = _get_own_client_or_403(db, exec_, client_id)
    payments = (
        db.query(Payment).filter_by(client_id=client.id).order_by(Payment.created_at.desc(), Payment.id.desc()).all()
    )
    pct = _pct(exec_)
    return {
        "success": True,
        "client": _client_full(client),
        "payments": [_payment(p) for p in payments],
        "commission_earned": round(sum(_earned(p.amount, pct) for p in payments), 2),
    }


@router.put("/clients/{client_id:int}")
def edit_client(
    client_id: int,
    request: Request,
    data: Any = Depends(lenient_json),
    exec_: SalesExecutive = Depends(require_sales_exec),
    db: Session = Depends(get_db),
):
    """Edits only the Client record's own contact / business fields — never the shop's business data, plan, status or expiry."""
    client = _get_own_client_or_403(db, exec_, client_id)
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
    _log(db, request, exec_, "client.edit", client.id, f"Edited details for {client.shop_name}")
    db.commit()
    return {"success": True, "message": "Client details updated.", "client": _client_full(client)}


# ── clients: actions ──────────────────────────────────────────────────────────

@router.post("/clients/{client_id:int}/assign-trial")
def assign_trial(
    client_id: int,
    request: Request,
    data: Any = Depends(lenient_json),
    exec_: SalesExecutive = Depends(require_sales_exec),
    db: Session = Depends(get_db),
):
    client = _get_own_client_or_403(db, exec_, client_id)
    trial_plan = db.query(SubscriptionPlan).filter_by(name="Trial").first()
    if not trial_plan:
        raise HTTPException(status_code=409, detail="No Trial plan is configured. Contact Super Admin.")

    days = _days(_as_dict(data), 14)
    try:
        expiry = date.today() + timedelta(days=days)
    except OverflowError:
        raise HTTPException(status_code=400, detail=_BAD_DAYS)

    client.plan_id = trial_plan.id
    client.is_trial = True
    client.subscription_expiry = expiry
    client.status = "active"
    _log(db, request, exec_, "client.assign_trial", client.id, f"Assigned {days}-day trial to {client.shop_name}")
    db.commit()
    return {
        "success": True,
        "message": f"{client.shop_name} moved to a {days}-day Trial.",
        "days": days,
        "client": _client_full(client),
    }


@router.post("/clients/{client_id:int}/send-credentials")
def send_credentials(
    client_id: int,
    request: Request,
    exec_: SalesExecutive = Depends(require_sales_exec),
    db: Session = Depends(get_db),
):
    """
    No SMS / WhatsApp provider is wired up, so this only PREPARES the message text (and the wa.me link the Flask page
    built) for the executive to copy / send manually. The login URL is this site's SPA `/login` (D10).
    """
    client = _get_own_client_or_403(db, exec_, client_id)
    owner = db.query(TenantUser).filter_by(client_id=client.id, is_owner=True).first()
    if not owner:
        raise HTTPException(status_code=404, detail="No owner account found for this client.")

    login_url = f"{request.url.scheme}://{request.url.netloc}/login"
    message = (
        f"Welcome to {client.shop_name}'s account on Mobile Shop Manager!\n"
        f"Login here: {login_url}\n"
        f"Username: {owner.username}\n"
        f"(Password was set at signup — use 'Forgot password' or contact support to reset.)"
    )
    # Flask template: https://wa.me/{{ mobile|replace('+','')|replace(' ','') }}?text={{ message|urlencode }}
    whatsapp_url = (
        "https://wa.me/" + (client.mobile or "").replace("+", "").replace(" ", "") + "?text=" + quote(message, safe="/")
    )

    _log(db, request, exec_, "client.send_credentials", client.id, f"Prepared credential message for {client.shop_name}")
    db.commit()
    return {
        "success": True,
        "client": {"id": client.id, "shop_name": client.shop_name, "mobile": client.mobile},
        "owner": {"id": owner.id, "name": owner.name, "username": owner.username},
        "credential_message": message,
        "whatsapp_url": whatsapp_url,
    }


@router.post("/clients/{client_id:int}/renew")
def renew_subscription(
    client_id: int,
    request: Request,
    data: Any = Depends(lenient_json),
    exec_: SalesExecutive = Depends(require_sales_exec),
    db: Session = Depends(get_db),
):
    """Only extends expiry on the client's CURRENT plan and records a Payment — never accepts a plan_id (Super Admin only)."""
    client = _get_own_client_or_403(db, exec_, client_id)
    days = _days(_as_dict(data), 30)
    if days <= 0:
        raise HTTPException(status_code=400, detail=_BAD_DAYS)

    base = max(client.subscription_expiry, date.today())
    try:
        new_expiry = base + timedelta(days=days)
    except OverflowError:
        raise HTTPException(status_code=400, detail=_BAD_DAYS)
    client.subscription_expiry = new_expiry
    if client.status == "expired":
        client.status = "active"

    payment = Payment(
        client_id=client.id,
        payment_date=date.today(),
        renewal_date=client.subscription_expiry,
        amount=client.plan.price_monthly,
        plan_id=client.plan_id,
        status="paid",
        recorded_by_type="sales_executive",
        recorded_by_id=exec_.id,
    )
    db.add(payment)
    _log(db, request, exec_, "client.renew", client.id, f"Renewed {client.shop_name} for {days} days")
    db.commit()
    return {
        "success": True,
        "message": f"Subscription renewed. New expiry: {client.subscription_expiry}.",
        "days": days,
        "payment": _payment(payment),
        "client": _client_full(client),
    }
