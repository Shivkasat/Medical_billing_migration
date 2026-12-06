"""
Email invoices + payment reminders. NOTE: no `from __future__ import annotations` (keeps FastAPI's annotation resolution simple).

  EMAIL (one bill / provider)
  GET  /api/email/config                         notifications.view        mode + sender (never a key)
  POST /api/email/config/validate                notifications.manage      local checks; with {"to"} also sends a test mail
  GET  /api/email/invoice-context/{sale_id}      notifications.invoice_email   default address + what was already sent for this bill
  POST /api/email/send-invoice/{sale_id}         notifications.invoice_email   PDF + HTML mail; answers 200 {sent:false,...} on soft failures
  PUT  /api/email/contacts                       notifications.invoice_email   save a customer's e-mail (opt-out flag: notifications.manage)
  POST /api/email/webhook                        PUBLIC, Svix signature        delivered / bounced / complained
  GET|POST /api/email/unsubscribe                PUBLIC, signed token          customer stops reminders
  REMINDERS
  GET  /api/reminders/summary | /customers       notifications.view
  POST /api/reminders/preview | /estimate        notifications.view
  GET|POST /api/reminders/campaigns, GET|PUT /campaigns/{id}, POST /campaigns/{id}/schedule|cancel|approve, GET /campaigns/{id}/recipients
  POST /api/reminders/recipients/{id}/retry      notifications.send        (approve: notifications.manage)
  GET|PUT /api/reminders/settings, GET|POST /rules, PUT|DELETE /rules/{id}, POST /rules/{id}/pause|resume   notifications.manage
  GET  /api/notifications/history, POST /api/notifications/{id}/retry
All data goes through TenantScope: a phone / id from another shop is simply "not found". Bulk sends are NEVER done in the request:
the request only writes rows; `python -m app.worker` sends them (core/reminders.py).
"""
import json
import logging
import secrets
import uuid
from datetime import date, datetime, timedelta, timezone
from html import escape
from typing import Any
from urllib.parse import parse_qs
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.core import email_provider as ep
from app.core import email_render as er
from app.core import gmail
from app.core.gmail_invoices import paid_total, queue_invoice
from app.core import reminders as rem
from app.core.audit import log_tenant_action
from app.core.branches import can_access_branch
from app.core.body import lenient_json
from app.core.deps import ClientContext, get_tenant, require_permission
from app.core.outstanding import CustomerOutstanding, PendingInvoice
from app.core.ratelimit import limiter
from app.core.tenancy import TenantScope
from app.database import SessionLocal, get_db
from app.models.business import Sale
from app.models.gmail import GmailAuthorization, GmailConnection
from app.models.tenant import AuditLog, TenantUser
from app.models.notifications import (
    CustomerContact, NotificationLog, ReminderCampaign, ReminderRecipient, ReminderRule, ReminderSettings,
)

logger = logging.getLogger("billing.notifications")
router = APIRouter(prefix="/api", tags=["notifications"])


class _GmailOAuthAccessFilter(logging.Filter):
    def filter(self, record):
        # Uvicorn includes the query string in its access record, including Google's authorization code.
        return not any(isinstance(value, str) and value.startswith("/api/email/gmail/callback")
                       for value in record.args) if isinstance(record.args, tuple) else True


logging.getLogger("uvicorn.access").addFilter(_GmailOAuthAccessFilter())

_GENERIC = "Something went wrong. Please try again."
MODE_TEXT = {
    "off": "Email is switched off on the server (EMAIL_ENABLED).",
    "dry_run": "Dry-run mode: emails are logged as skipped, nothing is sent.",
    "sandbox": "Test mode: only addresses in EMAIL_TEST_RECIPIENTS can receive email.",
    "live": "Live: emails are sent to customers.",
}


def _iso(dt):
    return rem._aware(dt).isoformat() if dt else None


def _body(data: Any) -> dict:
    return data if isinstance(data, dict) else {}


def _bool(d: dict, k: str, default: bool) -> bool:
    if k not in d:
        return default
    if isinstance(d[k], bool):
        return d[k]
    raise HTTPException(status_code=400, detail=f"{k} must be true or false.")


def _int(d: dict, k: str, default: int, lo: int, hi: int, label: str) -> int:
    if k not in d:
        return default
    try:
        v = int(d[k])
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail=f"{label} must be a number.")
    if not lo <= v <= hi:
        raise HTTPException(status_code=400, detail=f"{label} must be between {lo} and {hi}.")
    return v


def _hhmm(v, label: str) -> str:
    try:
        h, m = str(v).split(":")
        assert 0 <= int(h) <= 23 and 0 <= int(m) <= 59 and len(m) == 2
        return f"{int(h):02d}:{m}"
    except Exception:
        raise HTTPException(status_code=400, detail=f"{label} must look like HH:MM (24 hour).")


def _templates(d: Any) -> dict:
    out = {}
    for k in er.LIMITS:
        if isinstance(d, dict) and k in d:
            try:
                v = er.clean_template_field(k, d[k])
            except ValueError as e:
                raise HTTPException(status_code=400, detail=str(e))
            if v:
                out[k] = v
    return out


def _log_view(l: NotificationLog) -> dict:
    return {"id": l.id, "channel": l.channel, "kind": l.kind, "status": l.status, "to": l.to_address, "customer_name": l.customer_name,
            "customer_phone": l.customer_phone, "subject": l.subject, "sale_id": l.sale_id, "campaign_id": l.campaign_id,
            "attempts": l.attempts, "error": l.error, "created_at": _iso(l.created_at), "sent_at": _iso(l.sent_at),
            "delivered_at": _iso(l.delivered_at)}


def _page(q, page: int, size: int):
    total = q.count()
    return total, q.offset((page - 1) * size).limit(size).all()


# ═══ EMAIL: config / contacts ═══════════════════════════════════════════════════════════════
@router.get("/email/gmail")
def gmail_status(request: Request, ctx: ClientContext = Depends(require_permission("notifications.view")), db: Session = Depends(get_db)):
    available = gmail.oauth_config() is not None
    account = db.get(GmailConnection, ctx.client.id) if available else None
    used, first = gmail.usage(db, account.subject, gmail.utcnow()) if account else (0, None)
    policy = gmail.policy_for(db, ctx.client.id)
    daily_limit = min(gmail.daily_limit(), policy.daily_limit or gmail.daily_limit())
    monthly_used, _ = gmail.usage(db, account.subject, gmail.utcnow(), cutoff=gmail.utcnow().replace(day=1, hour=0, minute=0, second=0, microsecond=0)) if account else (0, None)
    return {"success": True, "available": available, "connected": bool(account and account.refresh_ciphertext),
            "can_connect_here": not settings.is_desktop or _gmail_local(request), "desktop": settings.is_desktop,
            "address": account.address if account else None, "connected_at": _iso(account.connected_at) if account else None,
            "daily_limit": daily_limit, "used": used, "remaining": max(0, daily_limit - used),
            "policy_enabled": policy.enabled, "monthly_used": monthly_used, "monthly_limit": policy.monthly_limit,
            "auto_invoice": bool(account and account.auto_invoice), "allow_auto_invoice": policy.enabled and policy.automatic and policy.invoice,
            "next_slot_at": _iso(gmail.utc(first) + timedelta(days=1)) if first and used >= daily_limit else None}


def _gmail_local(request):
    return request.client and request.client.host in ("127.0.0.1", "::1")


@router.put("/email/gmail/automatic-invoices")
def gmail_automatic_invoices(request: Request, data: Any = Depends(lenient_json),
                             ctx: ClientContext = Depends(require_permission("notifications.manage")), db: Session = Depends(get_db)):
    enabled = _body(data).get("enabled")
    if not isinstance(enabled, bool):
        raise HTTPException(status_code=400, detail="Choose whether to send invoices automatically.")
    account = db.get(GmailConnection, ctx.client.id)
    policy = gmail.policy_for(db, ctx.client.id)
    if not account or (enabled and not (policy.enabled and policy.automatic and policy.invoice and account.refresh_ciphertext)):
        raise HTTPException(status_code=409, detail="Connect Gmail and enable automatic invoice sending in the email policy first.")
    account.auto_invoice = enabled
    log_tenant_action(db, ctx, request, "gmail.auto_invoice", "Enabled automatic invoice email" if enabled else "Disabled automatic invoice email")
    db.commit()
    return {"success": True, "auto_invoice": enabled}


def _gmail_save(db, client_id, config, code, verifier):
    subject, address, refresh = gmail.exchange(config, code, verifier)
    account = db.get(GmailConnection, client_id) or GmailConnection(client_id=client_id)
    account.subject, account.address, account.connected_at = subject, address, gmail.utcnow()
    account.refresh_ciphertext = config[3].encrypt(refresh.encode()).decode()
    db.add(account)


def _gmail_desktop_connect(ctx, state, verifier):
    from app.core.gmail_desktop import start_listener

    user_id, client_id = ctx.user.id, ctx.client.id

    def complete(code, port):
        config = gmail.oauth_config(port)
        if not config:
            return False
        with SessionLocal() as db:
            user = db.get(TenantUser, user_id)
            if not user or user.client_id != client_id or user.status != "active" or not user.has_permission("notifications.manage"):
                return False
            try:
                _gmail_save(db, client_id, config, code, verifier)
                db.add(AuditLog(client_id=client_id, user_id=user_id, user_label=user.name, action="gmail.connect",
                                details="Connected Gmail for email sending", ip_address="127.0.0.1"))
                db.commit()
            except (ep.EmailError, OSError, IntegrityError):
                return False
        return True

    try:
        port = start_listener(state, complete)
    except (RuntimeError, OSError) as exc:
        raise HTTPException(status_code=409, detail="A Gmail connection is already starting or the loopback listener could not start.") from exc
    return gmail.authorization_url(gmail.oauth_config(port), state, verifier)


@router.post("/email/gmail/connect")
@limiter.limit("12 per hour")
def gmail_connect(request: Request, ctx: ClientContext = Depends(require_permission("notifications.manage")), db: Session = Depends(get_db)):
    config = gmail.oauth_config()
    if not config:
        raise HTTPException(status_code=503, detail="Gmail connection is unavailable on this installation.")
    if not gmail.policy_for(db, ctx.client.id).enabled:
        raise HTTPException(status_code=403, detail="Gmail is disabled for this pharmacy.")
    state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(64)
    if settings.is_desktop:
        if not _gmail_local(request):
            raise HTTPException(status_code=403, detail="Connect Gmail on the computer running the Medverse service.")
        url = _gmail_desktop_connect(ctx, state, verifier)
        return JSONResponse({"success": True, "url": url}, headers={"Cache-Control": "no-store"})
    now = gmail.utcnow()
    db.query(GmailAuthorization).filter(GmailAuthorization.expires_at <= now).delete(synchronize_session=False)
    db.add(GmailAuthorization(state_hash=gmail.digest(state), client_id=ctx.client.id, user_id=ctx.user.id,
                              verifier_ciphertext=config[3].encrypt(verifier.encode()).decode(), expires_at=now + timedelta(minutes=10)))
    db.commit()
    return JSONResponse({"success": True, "url": gmail.authorization_url(config, state, verifier)}, headers={"Cache-Control": "no-store"})


@router.get("/email/gmail/callback")
@limiter.limit("24 per hour")
def gmail_callback(request: Request, state: str = Query(max_length=128), code: str | None = Query(None, max_length=2048),
                   ctx: ClientContext = Depends(require_permission("notifications.manage")), db: Session = Depends(get_db)):
    config = gmail.oauth_config()
    pending = db.query(GmailAuthorization).filter_by(state_hash=gmail.digest(state), client_id=ctx.client.id, user_id=ctx.user.id).with_for_update().first()
    if settings.is_desktop or not config or pending is None or gmail.utc(pending.expires_at) <= gmail.utcnow():
        raise HTTPException(status_code=400, detail="Gmail authorization expired. Start again from Email configuration.")
    encrypted = pending.verifier_ciphertext
    db.delete(pending)
    db.commit()
    result = "cancelled"
    if code:
        try:
            _gmail_save(db, ctx.client.id, config, code, gmail.decrypt(config, encrypted))
        except ep.EmailError:
            result = "failed"
        else:
            log_tenant_action(db, ctx, request, "gmail.connect", "Connected Gmail for email sending")
            db.commit()
            result = "connected"
    return RedirectResponse("/reminders?gmail=" + result, status_code=303,
                            headers={"Referrer-Policy": "no-referrer", "Cache-Control": "no-store"})


@router.post("/email/gmail/disconnect")
def gmail_disconnect(request: Request, ctx: ClientContext = Depends(require_permission("notifications.manage")), db: Session = Depends(get_db)):
    config = gmail.oauth_config()
    account = db.get(GmailConnection, ctx.client.id)
    encrypted = account.refresh_ciphertext if account else None
    if account:
        account.refresh_ciphertext = None
        db.query(GmailAuthorization).filter_by(client_id=ctx.client.id).delete()
        log_tenant_action(db, ctx, request, "gmail.disconnect", "Disconnected Gmail from email sending")
        shared = db.query(GmailConnection).filter(GmailConnection.subject == account.subject,
            GmailConnection.client_id != ctx.client.id, GmailConnection.refresh_ciphertext.is_not(None)).first() is not None
        db.commit()
    revoked = False
    if config and encrypted and not shared:
        try:
            gmail._request(gmail.REVOKE_URL, form={"token": gmail.decrypt(config, encrypted)}, empty=True)
            revoked = True
        except ep.EmailError:
            pass
    return {"success": True, "revoked": revoked}


@router.get("/email/config")
def email_config(ctx: ClientContext = Depends(require_permission("notifications.view")), db: Session = Depends(get_db)):
    if gmail.selected(db, ctx.client.id):
        account = db.get(GmailConnection, ctx.client.id)
        ready = bool(gmail.oauth_config() and account.refresh_ciphertext and settings.email_enabled and not settings.email_dry_run)
        return {"success": True, "mode": "live" if ready else "off", "enabled": settings.email_enabled,
                "configured": ready, "from_address": account.address, "from_name": "Gmail", "reply_to": None,
                "mode_text": "Gmail sends through your connected account." if ready else "Gmail needs to be reconnected or enabled.",
                "webhook_ready": False, "unsubscribe_ready": bool(settings.public_base_url)}
    m = ep.mode()
    return {"success": True, "mode": m, "mode_text": MODE_TEXT[m], "enabled": settings.email_enabled, "configured": ep.is_configured(),
            "from_address": settings.email_from_address, "from_name": settings.email_from_name, "reply_to": settings.email_reply_to,
            "test_recipients": len(settings.email_test_recipients), "webhook_ready": (not settings.is_desktop) and bool(settings.resend_webhook_secret),
            "unsubscribe_ready": bool(settings.public_base_url), "bulk_confirm_threshold": settings.email_bulk_confirm_threshold,
            "is_production": settings.env == "production"}


@router.post("/email/config/validate")
@limiter.limit("20 per hour")
def email_validate(request: Request, data: Any = Depends(lenient_json), ctx: ClientContext = Depends(require_permission("notifications.manage")),
                   t: TenantScope = Depends(get_tenant), db: Session = Depends(get_db)):
    d = _body(data)
    if settings.is_desktop:      # desktop: e-mail is a cloud service of the licence; there is no key or sender address to check here
        checks = [{"name": "Medverse cloud address set and licence active", "ok": ep.is_configured()}]
    else:
        checks = [
            {"name": "EMAIL_ENABLED", "ok": settings.email_enabled},
            {"name": "RESEND_API_KEY set", "ok": bool(settings.resend_api_key)},
            {"name": "EMAIL_FROM_ADDRESS valid", "ok": bool(ep.normalize_email(settings.email_from_address))},
            {"name": "RESEND_WEBHOOK_SECRET set (delivery tracking)", "ok": bool(settings.resend_webhook_secret)},
            {"name": "PUBLIC_BASE_URL set (unsubscribe link)", "ok": bool(settings.public_base_url)},
        ]
    if gmail.selected(db, t.client_id):
        account = db.get(GmailConnection, t.client_id)
        checks = [{"name": "Gmail connection", "ok": bool(account.refresh_ciphertext and gmail.oauth_config())},
                  {"name": "Email sending enabled", "ok": settings.email_enabled and not settings.email_dry_run}]
    result = {"success": True, "checks": checks, "mode": ep.mode(), "test": None}
    to = ep.normalize_email(d.get("to")) if d.get("to") else None
    if d.get("to") and not to:
        raise HTTPException(status_code=400, detail="Test address is not a valid email.")
    if to:
        shop = rem.shop_for_email(t)
        subject, html, text = f"Test email from {shop['name']}", er._shell(shop, "<p>This is a test email. Your email setup works.</p>"), "This is a test email. Your email setup works."
        log = t.create(NotificationLog, channel="email", kind="test", to_address=to, subject=subject, status="sending", attempts=1,
                       idempotency_key=f"test:{uuid.uuid4().hex}")
        db.commit()
        log_id = log.id
        status, reason, mid = _send_and_classify(t.client_id, ep.OutgoingEmail(to=to, subject=subject, html=html, text=text, idempotency_key=f"test:{log_id}:{uuid.uuid4().hex[:8]}"))
        _finish_log(db, log_id, status, reason, mid)
        result["test"] = {"sent": status == "sent", "status": status, "message": reason or "Accepted by the email provider. Check the recipient's inbox to confirm delivery."}
    return result


@router.get("/email/contact")
def get_contact(phone: str = "", ctx: ClientContext = Depends(require_permission("notifications.invoice_email")), t: TenantScope = Depends(get_tenant)):
    """Saved email of a customer (by phone) - used to pre-fill the Billing screen."""
    phone = phone.strip()[:20]
    c = t.query(CustomerContact).filter_by(phone=phone).first() if phone else None
    return {"success": True, "email": (c.email if c and c.email else "")}


@router.put("/email/contacts")
def save_contact(request: Request, data: Any = Depends(lenient_json), ctx: ClientContext = Depends(require_permission("notifications.invoice_email")),
                 t: TenantScope = Depends(get_tenant), db: Session = Depends(get_db)):
    d = _body(data)
    phone = str(d.get("phone") or "").strip()
    if not phone or len(phone) > 20:
        raise HTTPException(status_code=400, detail="Customer phone is required (max 20 characters).")
    raw = str(d.get("email") or "").strip()
    email = ep.normalize_email(raw) if raw else None
    if raw and not email:
        raise HTTPException(status_code=400, detail="That is not a valid email address.")
    c = t.query(CustomerContact).filter_by(phone=phone).first()
    if c is None:
        c = t.create(CustomerContact, phone=phone, email_opt_out=False)
    if "email" in d:
        c.email = email
    if "email_opt_out" in d:
        if not ctx.user.has_permission("notifications.manage"):
            raise HTTPException(status_code=403, detail="Missing permission: notifications.manage")
        if not isinstance(d["email_opt_out"], bool):
            raise HTTPException(status_code=400, detail="email_opt_out must be true or false.")
        c.email_opt_out, c.opt_out_at = d["email_opt_out"], (rem.utcnow() if d["email_opt_out"] else None)
    log_tenant_action(db, ctx, request, "notifications.contact", f"Updated email / reminder preference for customer {phone}")
    db.commit()
    return {"success": True, "phone": phone, "email": c.email, "email_opt_out": bool(c.email_opt_out)}


# ═══ EMAIL: invoice ═════════════════════════════════════════════════════════════════════════
def _send_and_classify(client_id: int, msg: ep.OutgoingEmail):
    """(status, reason, provider_id) - status is sent | skipped | failed. NO database session is open while this runs."""
    try:
        return "sent", None, gmail.send_for_tenant(client_id, msg)
    except ep.EmailSkipped as e:
        return "skipped", e.message, None
    except ep.EmailError as e:
        return "failed", e.message, None


def _finish_log(db: Session, log_id: int, status: str, reason: str | None, mid: str | None) -> None:
    log = db.get(NotificationLog, log_id)
    log.status, log.error, log.provider_message_id = status, (reason or "")[:300] or None, mid
    if status == "sent":
        log.sent_at = rem.utcnow()
    db.commit()


def _invoice_result(sent: bool, status: str, reason: str, message: str, log_id=None, to=None) -> dict:
    return {"success": True, "sent": sent, "status": status, "reason": reason, "message": message, "log_id": log_id, "to": to}


def _deliver_invoice(db: Session, t: TenantScope, sale: Sale, to: str, retry_of: NotificationLog | None = None) -> dict:
    m = ep.mode()
    use_gmail = gmail.selected(db, t.client_id)
    if use_gmail:
        if retry_of and not (retry_of.idempotency_key or "").startswith("gmail-inv:"):
            return _invoice_result(False, "skipped", "provider_changed", "This email was attempted with another provider. Check the delivery history before resending.")
        log = queue_invoice(t, sale, to, previous=retry_of)
        key = log.idempotency_key
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            if t.query(NotificationLog).filter_by(idempotency_key=key).first():
                return _invoice_result(False, "skipped", "already_requested", "This invoice already has an email request. Check email history.")
            raise
        return _invoice_result(False, "queued", "queued", "Invoice email queued. Check email history for its status.", log.id, to)
    if m == "off" and not use_gmail:
        return _invoice_result(False, "skipped", "email_off", MODE_TEXT["off"])
    if not use_gmail and not ep.is_configured():
        return _invoice_result(False, "skipped", "not_configured", ep.not_configured_message())
    recent = (t.query(NotificationLog).filter(NotificationLog.kind == "invoice", NotificationLog.sale_id == sale.id, NotificationLog.to_address == to,
                                              NotificationLog.status.in_(("sending", "sent", "delivered")),
                                              NotificationLog.created_at >= rem.utcnow() - timedelta(seconds=60)).first())
    if recent is not None and retry_of is None:
        return _invoice_result(False, "skipped", "already_sent", "This bill was just emailed to that address.", recent.id, to)
    try:
        shop = rem.shop_for_email(t)
        paid = paid_total(t, sale)
        items = list(sale.items)
        pdf = er.build_invoice_pdf(shop, sale, items, paid)
        subject, html, text = er.render_invoice_email(shop, sale, items, paid, True)
    except Exception:
        logger.exception("invoice email build failed (sale %s)", sale.id)
        return _invoice_result(False, "failed", "build_failed", "Could not build the invoice PDF / email. Nothing was sent.")
    key = f"inv:{sale.id}:{uuid.uuid4().hex}"
    log = retry_of or t.create(NotificationLog, channel="email", kind="invoice", sale_id=sale.id, customer_phone=sale.customer_phone,
                               customer_name=sale.customer_name, attempts=0)
    log.to_address, log.subject, log.status, log.idempotency_key, log.error = to, subject[:250], "sending", key, None
    log.attempts = (log.attempts or 0) + 1
    db.commit()                                                        # no transaction stays open during the provider call
    log_id = log.id
    status, reason, mid = _send_and_classify(t.client_id, ep.OutgoingEmail(to=to, subject=subject, html=html, text=text,
                                                              attachments=[ep.Attachment(f"{sale.invoice_no}.pdf", pdf)], idempotency_key=key))
    _finish_log(db, log_id, status, reason, mid)
    if status == "sent":
        return _invoice_result(True, "sent", "sent", "Invoice submitted to the email provider. This does not confirm delivery.", log_id, to)
    return _invoice_result(False, status, "send_failed" if status == "failed" else "skipped",
                           reason or "Email was not sent.", log_id, to)


@router.get("/email/invoice-context/{sale_id:int}")
def invoice_context(sale_id: int, ctx: ClientContext = Depends(require_permission("notifications.invoice_email")), t: TenantScope = Depends(get_tenant)):
    sale = t.query(Sale).filter_by(id=sale_id).first()
    if not sale or not can_access_branch(t.db, ctx, sale.branch_id):   # D40: another branch's bill is "not found" for staff
        raise HTTPException(status_code=404, detail="Invoice not found.")
    ct = t.query(CustomerContact).filter_by(phone=sale.customer_phone).first() if sale.customer_phone else None
    logs = t.query(NotificationLog).filter_by(sale_id=sale.id, kind="invoice").order_by(NotificationLog.id.desc()).limit(5).all()
    m = ep.mode()
    mode_text = MODE_TEXT[m]
    if gmail.selected(t.db, t.client_id):
        gmail_cfg = email_config(ctx, t.db)
        m, mode_text = gmail_cfg["mode"], gmail_cfg["mode_text"]
    return {"success": True, "default_email": ct.email if ct and ct.email else "", "default_email_valid": bool(ct and ep.normalize_email(ct.email)),
            "customer_phone": sale.customer_phone, "can_save_to_customer": bool(sale.customer_phone) and ctx.user.has_permission("customer.edit"),
            "mode": m, "mode_text": mode_text, "history": [_log_view(l) for l in logs], "refund": float(sale.grand_total or 0) <= 0}


@router.post("/email/send-invoice/{sale_id:int}")
@limiter.limit("120 per hour")
def send_invoice_email(sale_id: int, request: Request, data: Any = Depends(lenient_json),
                       ctx: ClientContext = Depends(require_permission("notifications.invoice_email")),
                       t: TenantScope = Depends(get_tenant), db: Session = Depends(get_db)):
    d = _body(data)
    sale = t.query(Sale).filter_by(id=sale_id).first()
    if not sale or not can_access_branch(db, ctx, sale.branch_id):   # D40
        raise HTTPException(status_code=404, detail="Invoice not found.")
    if float(sale.grand_total or 0) <= 0:
        raise HTTPException(status_code=400, detail="Refund bills cannot be emailed.")
    ct = t.query(CustomerContact).filter_by(phone=sale.customer_phone).first() if sale.customer_phone else None
    raw = str(d.get("to") or (ct.email if ct else "") or "").strip()
    to = ep.normalize_email(raw)
    if not to:
        return _invoice_result(False, "skipped", "no_valid_email", "This customer has no valid email address. Enter one to send the bill by email.")
    if d.get("save_to_customer") and sale.customer_phone:
        if not ctx.user.has_permission("customer.edit"):
            raise HTTPException(status_code=403, detail="Missing permission: customer.edit")
        c = ct or t.create(CustomerContact, phone=sale.customer_phone, email_opt_out=False)
        c.email = to
        db.commit()
    res = _deliver_invoice(db, t, sale, to)
    log_tenant_action(db, ctx, request, "notifications.invoice_email", f"Invoice {sale.invoice_no} email: {res['status']}")
    db.commit()
    return res


@router.post("/notifications/{log_id:int}/retry")
def retry_notification(log_id: int, request: Request, ctx: ClientContext = Depends(require_permission("notifications.invoice_email")),
                       t: TenantScope = Depends(get_tenant), db: Session = Depends(get_db)):
    log = t.query(NotificationLog).filter_by(id=log_id).first()
    if not log or log.kind != "invoice" or log.channel != "email":
        raise HTTPException(status_code=404, detail="Notification not found.")
    if log.status != "failed":
        raise HTTPException(status_code=409, detail="Only failed emails can be retried.")
    sale = t.query(Sale).filter_by(id=log.sale_id).first()
    if not sale or not can_access_branch(db, ctx, sale.branch_id) or not log.to_address:
        raise HTTPException(status_code=404, detail="Invoice not found.")
    if gmail.unresolved_submission(db, t.client_id, log.idempotency_key):
        raise HTTPException(status_code=409, detail="A previous Gmail attempt may have been submitted. Check Gmail Sent before resending.")
    return _deliver_invoice(db, t, sale, log.to_address, retry_of=log)


# ═══ EMAIL: public endpoints ════════════════════════════════════════════════════════════════
@router.post("/email/webhook")
@limiter.exempt
async def email_webhook(request: Request, db: Session = Depends(get_db)):
    raw = await request.body()
    if not ep.verify_webhook_signature(raw, request.headers):
        logger.warning("email webhook rejected: bad / missing signature (RESEND_WEBHOOK_SECRET)")
        raise HTTPException(status_code=403, detail="Invalid signature.")
    try:
        ev = json.loads(raw)
        rem.apply_provider_event(db, str(ev.get("type") or ""), str((ev.get("data") or {}).get("email_id") or ""))
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid JSON.")
    return JSONResponse({"success": True})


def _unsub_page(title: str, body: str, token: str = "", button: str = "") -> HTMLResponse:
    form = (f'<form method="post" action="/api/email/unsubscribe"><input type="hidden" name="token" value="{escape(token, quote=True)}">'
            f'<button type="submit">{escape(button)}</button></form>') if button else ""
    return HTMLResponse(f'<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
                        f'<title>{escape(title)}</title></head><body><h2>{escape(title)}</h2><p>{escape(body)}</p>{form}</body></html>')


@router.get("/email/unsubscribe")
def unsubscribe_page(token: str = ""):
    if not er.read_unsub_token(token):
        return _unsub_page("Link not valid", "This unsubscribe link is invalid or incomplete.")
    return _unsub_page("Stop payment reminders", "Press the button to stop receiving payment reminder emails from this store.", token, "Unsubscribe")


@router.post("/email/unsubscribe")
async def unsubscribe_do(request: Request, db: Session = Depends(get_db)):
    token = request.query_params.get("token") or ""
    if not token:
        form = parse_qs((await request.body()).decode("utf-8", "ignore"))
        token = (form.get("token") or [""])[0]
    parsed = er.read_unsub_token(token)
    if not parsed:
        return _unsub_page("Link not valid", "This unsubscribe link is invalid or incomplete.")
    cid, phone = parsed
    t = TenantScope(db, cid)
    c = t.query(CustomerContact).filter_by(phone=phone).first() or t.create(CustomerContact, phone=phone, email_opt_out=False)
    c.email_opt_out, c.opt_out_at = True, rem.utcnow()
    db.commit()
    return _unsub_page("Unsubscribed", "You will no longer receive payment reminder emails from this store.")


# ═══ REMINDERS: customers / preview / summary ═══════════════════════════════════════════════
@router.get("/reminders/customers")
def reminder_customers(
    q: str = "", min_balance: float | None = None, max_balance: float | None = None, min_overdue: int | None = None,
    max_overdue: int | None = None, invoice_from: date | None = None, invoice_to: date | None = None,
    has_email: bool | None = None, reminded: str = "", sort: str = "total", ids_only: bool = False,
    page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100),
    ctx: ClientContext = Depends(require_permission("notifications.view")), t: TenantScope = Depends(get_tenant), db: Session = Depends(get_db),
):
    if reminded not in ("", "never", "recent", "ever") or sort not in ("total", "overdue", "name"):
        raise HTTPException(status_code=400, detail="Invalid filter value.")
    rs = rem.get_settings(t)
    db.commit()
    rows = rem.customer_rows(t, rs, rem.utcnow(), dict(q=q, min_balance=min_balance, max_balance=max_balance, min_overdue=min_overdue,
                                                          max_overdue=max_overdue, invoice_from=invoice_from, invoice_to=invoice_to,
                                                          has_email=has_email, reminded=reminded or None, sort=sort))
    totals = {"customers": len(rows), "balance": round(sum(r["total"] for r in rows), 2),
              "with_email": sum(1 for r in rows if r["email_valid"] and not r["email_opt_out"]),
              "missing_email": sum(1 for r in rows if not r["email_valid"])}
    if ids_only:
        cut = rows[:rem.MAX_PHONES]
        return {"success": True, "phones": [r["phone"] for r in cut], "balances": {r["phone"]: r["total"] for r in cut}, "totals": totals, "truncated": len(rows) > rem.MAX_PHONES}
    start = (page - 1) * page_size
    return {"success": True, "rows": rows[start:start + page_size], "total": len(rows), "page": page, "page_size": page_size, "totals": totals}


@router.post("/reminders/estimate")
def reminder_estimate(data: Any = Depends(lenient_json), ctx: ClientContext = Depends(require_permission("notifications.view")),
                      t: TenantScope = Depends(get_tenant), db: Session = Depends(get_db)):
    d = _body(data)
    phones = {str(p).strip() for p in (d.get("phones") or []) if str(p).strip()} if d.get("audience") == "selected" else None
    rs = rem.get_settings(t)
    db.commit()
    return {"success": True, **rem.estimate(t, rs, rem.utcnow(), phones)}


@router.post("/reminders/preview")
def reminder_preview(data: Any = Depends(lenient_json), ctx: ClientContext = Depends(require_permission("notifications.view")),
                     t: TenantScope = Depends(get_tenant), db: Session = Depends(get_db)):
    d = _body(data)
    rs = rem.get_settings(t)
    db.commit()
    now = rem.utcnow()
    lang = d.get("language") if d.get("language") in ("en", "hi") else rs.language
    tpl = er.effective_templates(lang, rem.saved_templates(rs) if lang == rs.language else {}, _templates(d.get("templates")))
    phone = str(d.get("phone") or "").strip()
    cust = rem.find_customers(t, rs, now, {phone} if phone else None)
    sample = False
    if phone and phone not in cust:
        raise HTTPException(status_code=404, detail="That customer has no outstanding balance.")
    if cust:
        c = max(cust.values(), key=lambda o: o.total) if not phone else cust[phone]
    else:
        sample = True
        today = now.astimezone(rem.tz_of(rs)).date()
        c = CustomerOutstanding("0000000000", "Sample Customer", [PendingInvoice(0, "INV-SAMPLE-0001", today - timedelta(days=20), 1500.0, 500.0, 1000.0, today - timedelta(days=5), 5)])
    subject, html, text = er.render_reminder(rem.shop_for_email(t), c, tpl, lang, "https://example.invalid/unsubscribe" if settings.public_base_url else None)
    return {"success": True, "subject": subject, "html": html, "text": text, "sample": sample, "customer": {"name": c.name, "phone": c.phone, "total": c.total}}


@router.get("/reminders/summary")
def reminder_summary(ctx: ClientContext = Depends(require_permission("notifications.view")), t: TenantScope = Depends(get_tenant), db: Session = Depends(get_db)):
    rs = rem.get_settings(t)
    db.commit()
    now = rem.utcnow()
    est = rem.estimate(t, rs, now, None)
    since = now - timedelta(days=30)
    rows = (db.query(NotificationLog.status, func.count(NotificationLog.id))
            .filter(NotificationLog.client_id == t.client_id, NotificationLog.channel == "email", NotificationLog.kind != "test", NotificationLog.created_at >= since)
            .group_by(NotificationLog.status).all())
    by = {s: int(n) for s, n in rows}
    queued = (db.query(func.count(ReminderRecipient.id)).filter(ReminderRecipient.client_id == t.client_id, ReminderRecipient.channel == "email",
                                                                  ReminderRecipient.status.in_(("pending", "processing"))).scalar() or 0)
    upcoming = (t.query(ReminderCampaign).filter(ReminderCampaign.status.in_(("scheduled", "awaiting_approval"))).order_by(ReminderCampaign.scheduled_at.asc()).limit(5).all())
    recent = t.query(NotificationLog).order_by(NotificationLog.id.desc()).limit(8).all()
    return {"success": True, "customers": est["customers"], "total_outstanding": est["total_outstanding"], "missing_email": est["missing_email"],
            "email_30d": {"queued": int(queued), "sent": by.get("sent", 0), "delivered": by.get("delivered", 0),
                          "failed": by.get("failed", 0) + by.get("bounced", 0) + by.get("complained", 0), "skipped": by.get("skipped", 0)},
            "upcoming": [_campaign_view(t, c, False) for c in upcoming], "recent": [_log_view(l) for l in recent],
            "automation_on": rs.automation_on, "mode": ep.mode(), "mode_text": MODE_TEXT[ep.mode()]}


# ═══ REMINDERS: campaigns ═══════════════════════════════════════════════════════════════════
def _campaign_view(t: TenantScope, c: ReminderCampaign, counts: bool = True) -> dict:
    d = {"id": c.id, "name": c.name, "kind": c.kind, "audience": c.audience, "status": c.status, "email": c.channel_email,
         "whatsapp": c.channel_whatsapp, "scheduled_at": _iso(c.scheduled_at), "created_at": _iso(c.created_at), "started_at": _iso(c.started_at),
         "completed_at": _iso(c.completed_at), "attach_invoices": c.attach_invoices, "templates": rem.campaign_options(c).get("t") or {}}
    if counts:
        d["counts"] = rem.campaign_counts(t, c.id)
    return d


def _when(rs: ReminderSettings, v) -> datetime | None:
    if v in (None, ""):
        return None
    try:
        dt = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        raise HTTPException(status_code=400, detail="schedule_at must be an ISO date-time.")
    return dt.replace(tzinfo=rem.tz_of(rs)) if dt.tzinfo is None else dt


def _campaign_error(e: rem.CampaignError):
    return HTTPException(status_code=e.status, detail=e.message)


@router.post("/reminders/campaigns")
@limiter.limit("30 per hour")
def create_campaign(request: Request, data: Any = Depends(lenient_json), ctx: ClientContext = Depends(require_permission("notifications.send")),
                    t: TenantScope = Depends(get_tenant), db: Session = Depends(get_db)):
    d = _body(data)
    key = str(d.get("idempotency_key") or "").strip()
    if not 8 <= len(key) <= 100:
        raise HTTPException(status_code=400, detail="idempotency_key (8-100 characters) is required.")
    ch = d.get("channels") if isinstance(d.get("channels"), dict) else {}
    rs = rem.get_settings(t)
    try:
        c, created = rem.create_campaign(
            t, rs, rem.utcnow(), user_id=ctx.user.id, name=str(d.get("name") or ""), audience=str(d.get("audience") or "selected"),
            phones=d.get("phones") if isinstance(d.get("phones"), list) else [], email=bool(ch.get("email")), whatsapp=bool(ch.get("whatsapp")),
            schedule_at=_when(rs, d.get("schedule_at")), as_draft=bool(d.get("save_as_draft")), templates=_templates(d.get("templates")),
            attach_invoices=bool(d.get("attach_invoices")), key=key, force=bool(d.get("force")), confirm_large=bool(d.get("confirm_large")))
    except rem.CampaignError as e:
        db.rollback()
        raise _campaign_error(e)
    except IntegrityError:
        db.rollback()                                   # two identical requests at once: the unique key is the real guard
        c = t.query(ReminderCampaign).filter_by(idempotency_key=key).first()
        if c is None:
            raise HTTPException(status_code=500, detail=_GENERIC)
        return {"success": True, "duplicate": True, "campaign": _campaign_view(t, c)}
    if created:
        log_tenant_action(db, ctx, request, "reminders.campaign", f"Created reminder campaign '{c.name}' ({c.audience}, status {c.status})")
    db.commit()
    return {"success": True, "duplicate": not created, "campaign": _campaign_view(t, c)}


@router.get("/reminders/campaigns")
def list_campaigns(status: str = "", page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100),
                   ctx: ClientContext = Depends(require_permission("notifications.view")), t: TenantScope = Depends(get_tenant)):
    q = t.query(ReminderCampaign)
    if status:
        q = q.filter(ReminderCampaign.status == status)
    total, rows = _page(q.order_by(ReminderCampaign.id.desc()), page, page_size)
    return {"success": True, "total": total, "page": page, "page_size": page_size, "campaigns": [_campaign_view(t, c) for c in rows]}


def _get_campaign(t: TenantScope, cid: int) -> ReminderCampaign:
    c = t.query(ReminderCampaign).filter_by(id=cid).first()
    if not c:
        raise HTTPException(status_code=404, detail="Campaign not found.")
    return c


@router.get("/reminders/campaigns/{cid:int}")
def get_campaign(cid: int, ctx: ClientContext = Depends(require_permission("notifications.view")), t: TenantScope = Depends(get_tenant)):
    return {"success": True, "campaign": _campaign_view(t, _get_campaign(t, cid))}


@router.get("/reminders/campaigns/{cid:int}/recipients")
def campaign_recipients(cid: int, status: str = "", page: int = Query(1, ge=1), page_size: int = Query(50, ge=1, le=200),
                        ctx: ClientContext = Depends(require_permission("notifications.view")), t: TenantScope = Depends(get_tenant)):
    _get_campaign(t, cid)
    q = t.query(ReminderRecipient).filter_by(campaign_id=cid)
    if status:
        q = q.filter(ReminderRecipient.status == status)
    total, rows = _page(q.order_by(ReminderRecipient.id), page, page_size)
    logs = {l.id: l for l in t.query(NotificationLog).filter(NotificationLog.id.in_([r.log_id for r in rows if r.log_id] or [0])).all()}
    return {"success": True, "total": total, "page": page, "page_size": page_size, "recipients": [
        {"id": r.id, "name": r.customer_name, "phone": r.customer_phone, "channel": r.channel, "status": r.status, "skip_reason": r.skip_reason,
         "amount": r.amount_snapshot, "attempts": r.attempts, "error": r.error, "to": logs[r.log_id].to_address if r.log_id in logs else None,
         "next_attempt_at": _iso(r.next_attempt_at)} for r in rows]}


@router.put("/reminders/campaigns/{cid:int}")
def edit_campaign(cid: int, request: Request, data: Any = Depends(lenient_json), ctx: ClientContext = Depends(require_permission("notifications.send")),
                  t: TenantScope = Depends(get_tenant), db: Session = Depends(get_db)):
    c = _get_campaign(t, cid)
    if c.status not in ("draft", "scheduled"):
        raise HTTPException(status_code=409, detail="Only a draft or scheduled campaign can be edited.")
    d = _body(data)
    rs = rem.get_settings(t)
    if "name" in d:
        c.name = str(d["name"]).strip()[:120] or c.name
    if "schedule_at" in d:
        when = _when(rs, d["schedule_at"])
        if when is not None and when < rem.utcnow() + timedelta(minutes=1):
            raise HTTPException(status_code=400, detail="Schedule time must be in the future.")
        c.scheduled_at = when
        c.status = "scheduled" if when else "draft"
    if isinstance(d.get("channels"), dict):
        c.channel_email, c.channel_whatsapp = bool(d["channels"].get("email")), bool(d["channels"].get("whatsapp"))
        if not (c.channel_email or c.channel_whatsapp):
            raise HTTPException(status_code=400, detail="Choose at least one channel.")
    if "templates" in d or "force" in d:
        o = rem.campaign_options(c)
        c.template_json = json.dumps({"t": _templates(d["templates"]) if "templates" in d else o.get("t", {}), "force": bool(d.get("force", o.get("force")))})
    if "attach_invoices" in d:
        c.attach_invoices = bool(d["attach_invoices"])
    if c.audience == "selected" and isinstance(d.get("phones"), list):
        phones = list(dict.fromkeys(str(p).strip() for p in d["phones"] if str(p).strip()))
        if not phones or len(phones) > rem.MAX_PHONES:
            raise HTTPException(status_code=400, detail="Select between 1 and 5000 customers.")
        t.query(ReminderRecipient).filter_by(campaign_id=c.id).delete()
        rem._add_recipients(t, c, rs, rem.utcnow(), {p: None for p in phones})
    elif c.audience == "selected" and ("channels" in d):
        phones = [r[0] for r in db.query(ReminderRecipient.customer_phone).filter_by(client_id=t.client_id, campaign_id=c.id).distinct().all()]
        t.query(ReminderRecipient).filter_by(campaign_id=c.id).delete()
        rem._add_recipients(t, c, rs, rem.utcnow(), {p: None for p in phones})
    log_tenant_action(db, ctx, request, "reminders.campaign", f"Edited campaign '{c.name}' (id={c.id})")
    db.commit()
    return {"success": True, "campaign": _campaign_view(t, c)}


@router.post("/reminders/campaigns/{cid:int}/schedule")
def schedule_campaign(cid: int, request: Request, data: Any = Depends(lenient_json), ctx: ClientContext = Depends(require_permission("notifications.send")),
                      t: TenantScope = Depends(get_tenant), db: Session = Depends(get_db)):
    """Draft -> scheduled (with schedule_at) or queued (without). Large audiences need confirm_large."""
    c = _get_campaign(t, cid)
    if c.status != "draft":
        raise HTTPException(status_code=409, detail="Only a draft can be scheduled.")
    d = _body(data)
    rs = rem.get_settings(t)
    when = _when(rs, d.get("schedule_at"))
    now = rem.utcnow()
    if when is not None and when < now + timedelta(minutes=1):
        raise HTTPException(status_code=400, detail="Schedule time must be in the future.")
    if when is None:
        phones = {r[0] for r in db.query(ReminderRecipient.customer_phone).filter_by(client_id=t.client_id, campaign_id=c.id).all()}
        n = len(rem.find_customers(t, rs, now, phones if c.audience == "selected" else None))
        if n == 0:
            raise HTTPException(status_code=400, detail="No customer with an outstanding balance in this selection.")
        if n > settings.email_bulk_confirm_threshold and not d.get("confirm_large"):
            raise HTTPException(status_code=409, detail=f"This will message {n} customers. Please confirm the large send.")
    c.scheduled_at, c.status = when, ("scheduled" if when else "queued")
    if c.status == "queued":
        rem.materialize_all(t, c, rs, now)
    log_tenant_action(db, ctx, request, "reminders.campaign", f"Scheduled campaign '{c.name}' (id={c.id}) -> {c.status}")
    db.commit()
    return {"success": True, "campaign": _campaign_view(t, c)}


@router.post("/reminders/campaigns/{cid:int}/cancel")
def cancel_campaign(cid: int, request: Request, ctx: ClientContext = Depends(require_permission("notifications.send")),
                    t: TenantScope = Depends(get_tenant), db: Session = Depends(get_db)):
    c = _get_campaign(t, cid)
    try:
        rem.cancel_campaign(t, c)
    except rem.CampaignError as e:
        raise _campaign_error(e)
    log_tenant_action(db, ctx, request, "reminders.campaign", f"Cancelled campaign '{c.name}' (id={c.id})")
    db.commit()
    return {"success": True, "campaign": _campaign_view(t, c)}


@router.post("/reminders/campaigns/{cid:int}/approve")
def approve_campaign(cid: int, request: Request, ctx: ClientContext = Depends(require_permission("notifications.manage")),
                     t: TenantScope = Depends(get_tenant), db: Session = Depends(get_db)):
    c = _get_campaign(t, cid)
    if c.status != "awaiting_approval":
        raise HTTPException(status_code=409, detail="This campaign is not waiting for approval.")
    c.status = "queued"
    log_tenant_action(db, ctx, request, "reminders.campaign", f"Approved campaign '{c.name}' (id={c.id})")
    db.commit()
    return {"success": True, "campaign": _campaign_view(t, c)}


@router.post("/reminders/recipients/{rid:int}/retry")
def retry_recipient(rid: int, request: Request, ctx: ClientContext = Depends(require_permission("notifications.send")),
                    t: TenantScope = Depends(get_tenant), db: Session = Depends(get_db)):
    r = t.query(ReminderRecipient).filter_by(id=rid).first()
    if not r:
        raise HTTPException(status_code=404, detail="Recipient not found.")
    try:
        rem.retry_recipient(t, r)
    except rem.CampaignError as e:
        raise _campaign_error(e)
    log_tenant_action(db, ctx, request, "reminders.retry", f"Retry reminder for {r.customer_phone} (campaign {r.campaign_id})")
    db.commit()
    return {"success": True}


# ═══ REMINDERS: settings / rules / history ══════════════════════════════════════════════════
def _settings_view(rs: ReminderSettings) -> dict:
    return {"automation_on": rs.automation_on, "channel_email": rs.channel_email, "channel_whatsapp": rs.channel_whatsapp, "credit_days": rs.credit_days,
            "language": rs.language, "subject": rs.subject_tpl or "", "greeting": rs.greeting_tpl or "", "body": rs.body_tpl or "",
            "signature": rs.signature_tpl or "", "attach_invoices": rs.attach_invoices, "timezone": rs.timezone, "send_time": rs.send_time,
            "active_days": [int(x) for x in (rs.active_days or "").split(",") if x != ""], "max_reminders": rs.max_reminders,
            "min_gap_days": rs.min_gap_days, "daily_limit": rs.daily_limit, "quiet_start": rs.quiet_start, "quiet_end": rs.quiet_end,
            "require_approval": rs.require_approval}


@router.get("/reminders/settings")
def get_reminder_settings(ctx: ClientContext = Depends(require_permission("notifications.view")), t: TenantScope = Depends(get_tenant), db: Session = Depends(get_db)):
    rs = rem.get_settings(t)
    db.commit()
    return {"success": True, "settings": _settings_view(rs), "defaults": er.DEFAULTS, "placeholders": list(er.PLACEHOLDERS), "limits": er.LIMITS}


@router.put("/reminders/settings")
def save_reminder_settings(request: Request, data: Any = Depends(lenient_json), ctx: ClientContext = Depends(require_permission("notifications.manage")),
                           t: TenantScope = Depends(get_tenant), db: Session = Depends(get_db)):
    d = _body(data)
    rs = rem.get_settings(t)
    rs.automation_on = _bool(d, "automation_on", rs.automation_on)
    rs.channel_email = _bool(d, "channel_email", rs.channel_email)
    rs.channel_whatsapp = _bool(d, "channel_whatsapp", rs.channel_whatsapp)
    rs.attach_invoices = _bool(d, "attach_invoices", rs.attach_invoices)
    rs.require_approval = _bool(d, "require_approval", rs.require_approval)
    rs.credit_days = _int(d, "credit_days", rs.credit_days, 0, 365, "Credit days")
    rs.max_reminders = _int(d, "max_reminders", rs.max_reminders, 1, 20, "Maximum reminders")
    rs.min_gap_days = _int(d, "min_gap_days", rs.min_gap_days, 0, 90, "Minimum gap")
    rs.daily_limit = _int(d, "daily_limit", rs.daily_limit, 1, 2000, "Daily limit")
    if "language" in d:
        if d["language"] not in ("en", "hi"):
            raise HTTPException(status_code=400, detail="Language must be en or hi.")
        rs.language = d["language"]
    if "timezone" in d:
        try:
            ZoneInfo(str(d["timezone"]))
        except Exception:
            raise HTTPException(status_code=400, detail="Unknown timezone.")
        rs.timezone = str(d["timezone"])
    for k, attr in (("send_time", "send_time"), ("quiet_start", "quiet_start"), ("quiet_end", "quiet_end")):
        if k in d:
            setattr(rs, attr, _hhmm(d[k], k.replace("_", " ").title()))
    if "active_days" in d:
        days = d["active_days"]
        if not isinstance(days, list) or not days or not all(isinstance(x, int) and 0 <= x <= 6 for x in days):
            raise HTTPException(status_code=400, detail="Choose at least one active day.")
        rs.active_days = ",".join(str(x) for x in sorted(set(days)))
    for k, attr in (("subject", "subject_tpl"), ("greeting", "greeting_tpl"), ("body", "body_tpl"), ("signature", "signature_tpl")):
        if k in d:
            try:
                setattr(rs, attr, er.clean_template_field(k, d[k]) or None)
            except ValueError as e:
                raise HTTPException(status_code=400, detail=str(e))
    log_tenant_action(db, ctx, request, "reminders.settings", "Changed payment reminder settings")
    db.commit()
    return {"success": True, "settings": _settings_view(rs)}


def _rule_view(rule: ReminderRule, rs: ReminderSettings, now: datetime) -> dict:
    nxt = None
    if rs.automation_on and rule.enabled:
        tz = rem.tz_of(rs)
        local = now.astimezone(tz)
        day = local.date() if (rule.last_run_on != local.date() and local.time() < rem.parse_hhmm(rs.send_time, "10:00")) else local.date() + timedelta(days=1)
        active = [int(x) for x in (rs.active_days or "").split(",") if x != ""] or list(range(7))
        for _ in range(8):
            if day.weekday() in active:
                break
            day += timedelta(days=1)
        nxt = datetime.combine(day, rem.parse_hhmm(rs.send_time, "10:00"), tzinfo=tz).isoformat()
    return {"id": rule.id, "name": rule.name, "trigger": rule.trigger, "offset_days": rule.offset_days, "repeat_days": rule.repeat_days,
            "channel": rule.channel, "enabled": rule.enabled, "last_run_on": rule.last_run_on.isoformat() if rule.last_run_on else None, "next_check_at": nxt}


def _rule_fields(d: dict, rule: ReminderRule | None = None) -> dict:
    name = str(d.get("name", rule.name if rule else "") or "").strip()
    if not name or len(name) > 120:
        raise HTTPException(status_code=400, detail="Rule name is required (max 120 characters).")
    trigger = d.get("trigger", rule.trigger if rule else None)
    if trigger not in ("before_due", "on_due", "after_due"):
        raise HTTPException(status_code=400, detail="Trigger must be before_due, on_due or after_due.")
    offset = _int(d, "offset_days", rule.offset_days if rule else 0, 0, 365, "Days")
    if trigger == "on_due":
        offset = 0
    elif offset < 1 and trigger == "before_due":
        raise HTTPException(status_code=400, detail="'Before due' needs at least 1 day.")
    repeat = d.get("repeat_days", rule.repeat_days if rule else None)
    if repeat in ("", 0):
        repeat = None
    if repeat is not None:
        if trigger != "after_due":
            raise HTTPException(status_code=400, detail="Repeat is only available for 'after due date' rules.")
        try:
            repeat = int(repeat)
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail="Repeat must be a number of days.")
        if not 1 <= repeat <= 365:
            raise HTTPException(status_code=400, detail="Repeat must be between 1 and 365 days.")
    channel = d.get("channel", rule.channel if rule else "email")
    if channel not in ("email", "whatsapp", "both"):
        raise HTTPException(status_code=400, detail="Channel must be email, whatsapp or both.")
    return {"name": name, "trigger": trigger, "offset_days": offset, "repeat_days": repeat, "channel": channel}


@router.get("/reminders/rules")
def list_rules(ctx: ClientContext = Depends(require_permission("notifications.view")), t: TenantScope = Depends(get_tenant), db: Session = Depends(get_db)):
    rs = rem.get_settings(t)
    db.commit()
    now = rem.utcnow()
    return {"success": True, "rules": [_rule_view(r, rs, now) for r in t.query(ReminderRule).order_by(ReminderRule.id).all()]}


@router.post("/reminders/rules")
def add_rule(request: Request, data: Any = Depends(lenient_json), ctx: ClientContext = Depends(require_permission("notifications.manage")),
             t: TenantScope = Depends(get_tenant), db: Session = Depends(get_db)):
    d = _body(data)
    if t.query(ReminderRule).count() >= 20:
        raise HTTPException(status_code=400, detail="At most 20 rules.")
    rule = t.create(ReminderRule, enabled=True, **_rule_fields(d))
    db.flush()
    log_tenant_action(db, ctx, request, "reminders.rule", f"Added reminder rule '{rule.name}'")
    db.commit()
    return {"success": True, "rule": _rule_view(rule, rem.get_settings(t), rem.utcnow())}


def _get_rule(t: TenantScope, rid: int) -> ReminderRule:
    r = t.query(ReminderRule).filter_by(id=rid).first()
    if not r:
        raise HTTPException(status_code=404, detail="Rule not found.")
    return r


@router.put("/reminders/rules/{rid:int}")
def edit_rule(rid: int, request: Request, data: Any = Depends(lenient_json), ctx: ClientContext = Depends(require_permission("notifications.manage")),
              t: TenantScope = Depends(get_tenant), db: Session = Depends(get_db)):
    rule = _get_rule(t, rid)
    d = _body(data)
    for k, v in _rule_fields(d, rule).items():
        setattr(rule, k, v)
    if "enabled" in d:
        rule.enabled = _bool(d, "enabled", rule.enabled)
    log_tenant_action(db, ctx, request, "reminders.rule", f"Edited reminder rule '{rule.name}' (id={rule.id})")
    db.commit()
    return {"success": True, "rule": _rule_view(rule, rem.get_settings(t), rem.utcnow())}


@router.post("/reminders/rules/{rid:int}/pause")
def pause_rule(rid: int, request: Request, ctx: ClientContext = Depends(require_permission("notifications.manage")), t: TenantScope = Depends(get_tenant), db: Session = Depends(get_db)):
    rule = _get_rule(t, rid)
    rule.enabled = False
    log_tenant_action(db, ctx, request, "reminders.rule", f"Paused reminder rule '{rule.name}'")
    db.commit()
    return {"success": True, "rule": _rule_view(rule, rem.get_settings(t), rem.utcnow())}


@router.post("/reminders/rules/{rid:int}/resume")
def resume_rule(rid: int, request: Request, ctx: ClientContext = Depends(require_permission("notifications.manage")), t: TenantScope = Depends(get_tenant), db: Session = Depends(get_db)):
    rule = _get_rule(t, rid)
    rule.enabled = True
    log_tenant_action(db, ctx, request, "reminders.rule", f"Resumed reminder rule '{rule.name}'")
    db.commit()
    return {"success": True, "rule": _rule_view(rule, rem.get_settings(t), rem.utcnow())}


@router.delete("/reminders/rules/{rid:int}")
def delete_rule(rid: int, request: Request, ctx: ClientContext = Depends(require_permission("notifications.manage")), t: TenantScope = Depends(get_tenant), db: Session = Depends(get_db)):
    rule = _get_rule(t, rid)
    name = rule.name
    db.delete(rule)
    log_tenant_action(db, ctx, request, "reminders.rule", f"Deleted reminder rule '{name}'")
    db.commit()
    return {"success": True}


@router.get("/notifications/history")
def notification_history(kind: str = "", channel: str = "", status: str = "", q: str = "", page: int = Query(1, ge=1), page_size: int = Query(25, ge=1, le=100),
                         ctx: ClientContext = Depends(require_permission("notifications.view")), t: TenantScope = Depends(get_tenant)):
    query = t.query(NotificationLog)
    if kind:
        query = query.filter(NotificationLog.kind == kind)
    if channel:
        query = query.filter(NotificationLog.channel == channel)
    if status:
        query = query.filter(NotificationLog.status == status)
    if q.strip():
        like = f"%{q.strip()}%"
        query = query.filter((NotificationLog.customer_name.ilike(like)) | (NotificationLog.customer_phone.ilike(like)) | (NotificationLog.to_address.ilike(like)))
    total, rows = _page(query.order_by(NotificationLog.id.desc()), page, page_size)
    return {"success": True, "total": total, "page": page, "page_size": page_size, "items": [_log_view(l) for l in rows]}


@router.post("/reminders/run-now")
def run_now(ctx: ClientContext = Depends(require_permission("notifications.manage"))):
    """Development / testing only: runs one worker pass inside this request (so you do not need `python -m app.worker` while trying things)."""
    if not settings.debug:
        raise HTTPException(status_code=404, detail="Not found.")
    from app.database import SessionLocal
    return {"success": True, **rem.tick(SessionLocal, sleep=lambda s: None)}
