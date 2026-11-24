"""
WhatsApp enquiry bot router.

  GET  /api/whatsapp/webhook      Meta's one-time "verify" handshake (hub.mode / hub.verify_token / hub.challenge)
  POST /api/whatsapp/webhook      incoming messages. NOT a browser endpoint: no session, no CSRF (core/csrf.py skips this exact
                                  path), no per-IP rate limit (Meta posts from its own IPs). Its protection is the
                                  X-Hub-Signature-256 HMAC, checked on the raw body BEFORE anything else happens.
  GET  /api/whatsapp/settings     this shop's connection (token never returned)             whatsapp.view
  PUT  /api/whatsapp/settings     connect / change number, token, switches                  whatsapp.edit
  DELETE /api/whatsapp/settings   disconnect (deletes the stored token)                     whatsapp.edit
  GET  /api/whatsapp/activity     last messages the bot saw / sent for this shop            whatsapp.view
  POST /api/whatsapp/send-invoice/{sale_id}   send a bill to the customer on WhatsApp       billing.whatsapp_invoice

The POST answers 200 at once and does the work in a background task: Meta retries slow / failed deliveries, and a retry
must never become a second billed reply (message ids are de-duplicated in core/whatsapp_bot.py).

NOTE: no `from __future__ import annotations` - keeps FastAPI's dependency/annotation resolution simple.
"""
import json
import logging
import re
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from sqlalchemy.orm import Session

from app.core import whatsapp as wa
from app.core.audit import log_tenant_action
from app.core.branches import can_access_branch
from app.core.body import lenient_json
from app.core.deps import ClientContext, get_tenant, require_permission
from app.core.ratelimit import limiter
from app.core.tenancy import TenantScope
from app.core.whatsapp_bot import process_webhook_payload
from app.core.whatsapp_invoice import send_invoice
from app.database import SessionLocal, get_db
from app.models.business import Sale
from app.models.whatsapp import WhatsAppConnection, WhatsAppMessage

logger = logging.getLogger("billing.whatsapp")
router = APIRouter(prefix="/api/whatsapp", tags=["whatsapp"])

WEBHOOK_PATH = "/api/whatsapp/webhook"
_PNID = re.compile(r"^\d{5,32}$")


# ── Meta -> us ──────────────────────────────────────────────────────────────

@router.get("/webhook")
@limiter.exempt
def verify_webhook(
    request: Request,
    mode: str = Query("", alias="hub.mode"),
    verify_token: str = Query("", alias="hub.verify_token"),
    challenge: str = Query("", alias="hub.challenge"),
):
    if mode == "subscribe" and wa.verify_token_matches(verify_token):
        return PlainTextResponse(challenge)   # Meta wants the bare challenge value, not JSON
    raise HTTPException(status_code=403, detail="Verification failed.")


@router.post("/webhook")
@limiter.exempt
async def receive_webhook(request: Request, background: BackgroundTasks):
    raw = await request.body()
    if not wa.verify_signature(raw, request.headers.get("X-Hub-Signature-256")):
        logger.warning("webhook POST rejected: bad or missing signature (WHATSAPP_APP_SECRET in backend/.env wrong, empty, or server not restarted after editing .env)")
        raise HTTPException(status_code=403, detail="Invalid signature.")
    try:
        payload = json.loads(raw)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid JSON.")
    background.add_task(process_webhook_payload, payload, SessionLocal)
    return JSONResponse({"success": True})


# ── shop owner -> settings ──────────────────────────────────────────────────

def _view(conn) -> dict:
    return {
        "configured": conn is not None,
        "phone_number_id": conn.phone_number_id if conn else "",
        "waba_id": (conn.waba_id if conn else "") or "",
        "display_phone_number": (conn.display_phone_number if conn else "") or "",
        "verified_name": (conn.verified_name if conn else "") or "",
        "has_token": bool(conn and conn.access_token_enc) and not wa.settings.is_desktop,
        "token_hint": (conn.token_hint if conn else "") or "",
        "is_enabled": bool(conn and conn.is_enabled),
        "show_price": conn.show_price if conn else True,
        "show_quantity": conn.show_quantity if conn else False,
        "daily_reply_limit": conn.daily_reply_limit if conn else 200,
        "last_webhook_at": conn.last_webhook_at.isoformat() if conn and conn.last_webhook_at else None,
    }


@router.get("/settings")
def get_whatsapp_settings(ctx: ClientContext = Depends(require_permission("whatsapp.view")), t: TenantScope = Depends(get_tenant)):
    conn = t.query(WhatsAppConnection).first()
    return {
        "success": True, "connection": _view(conn),
        # Operator-level state (env vars), shown so the owner / operator can see why Meta's handshake would fail.
        "platform": {"webhook_path": WEBHOOK_PATH, "ready": (not wa.settings.is_desktop) and bool(wa.settings.whatsapp_verify_token and wa.settings.whatsapp_app_secret),
                     "dry_run": wa.settings.whatsapp_dry_run, "managed_by_gateway": wa.settings.is_desktop},
    }


def _flag(data: dict, key: str, current: bool) -> bool:
    if key not in data:
        return current
    v = data[key]
    if isinstance(v, bool):
        return v
    raise HTTPException(status_code=400, detail=f"{key} must be true or false.")


@router.put("/settings")
def save_whatsapp_settings(
    request: Request,
    data: Any = Depends(lenient_json),
    ctx: ClientContext = Depends(require_permission("whatsapp.edit")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    if wa.settings.is_desktop:     # no Meta token can be typed or stored on a desktop (S3d); messages go through the Medverse cloud
        raise HTTPException(status_code=409, detail="On this installation WhatsApp bills and reminders are sent through the Medverse cloud, so there is nothing to connect here. The WhatsApp enquiry bot is not available on a desktop.")
    if not isinstance(data, dict):
        data = {}
    conn = t.query(WhatsAppConnection).first()

    pnid = str(data.get("phone_number_id") if data.get("phone_number_id") is not None else (conn.phone_number_id if conn else "")).strip()
    if not _PNID.match(pnid):
        raise HTTPException(status_code=400, detail="Phone Number ID must be the numeric ID from Meta (not the phone number itself).")
    token = data.get("access_token")
    token = token.strip() if isinstance(token, str) else ""
    changed_number = conn is None or pnid != conn.phone_number_id
    if changed_number and not token:
        raise HTTPException(status_code=400, detail="Access token is required when connecting or changing the number.")

    waba_id = str(data.get("waba_id") or (conn.waba_id if conn else "") or "").strip()[:40] or None
    if waba_id and not re.match(r"^\d{5,40}$", waba_id):
        raise HTTPException(status_code=400, detail="WhatsApp Business Account ID must be numeric.")

    try:
        limit = int(data["daily_reply_limit"]) if "daily_reply_limit" in data else (conn.daily_reply_limit if conn else 200)
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="Daily reply limit must be a number.")
    if not 1 <= limit <= 5000:
        raise HTTPException(status_code=400, detail="Daily reply limit must be between 1 and 5000.")

    show_price = _flag(data, "show_price", conn.show_price if conn else True)
    show_quantity = _flag(data, "show_quantity", conn.show_quantity if conn else False)
    is_enabled = _flag(data, "is_enabled", conn.is_enabled if conn else False)

    info = None
    if token or changed_number:
        # Ownership proof: only someone holding a token that Meta accepts for THIS number may route it to their shop.
        try:
            info = wa.fetch_phone_number(token, pnid)
        except wa.WhatsAppError as e:
            raise HTTPException(status_code=400, detail=str(e))
    if is_enabled and not (token or (conn and conn.access_token_enc)):
        raise HTTPException(status_code=400, detail="Save an access token before switching the bot on.")

    # Deliberately NOT tenant-scoped: a number may belong to one shop only, across the whole platform.
    clash = db.query(WhatsAppConnection).filter(WhatsAppConnection.phone_number_id == pnid, WhatsAppConnection.client_id != t.client_id).first()
    if clash:
        raise HTTPException(status_code=409, detail="This WhatsApp number is already connected to another shop.")

    if conn is None:
        conn = t.create(WhatsAppConnection, phone_number_id=pnid)
    conn.phone_number_id = pnid
    conn.waba_id = waba_id
    if token:
        conn.access_token_enc = wa.encrypt_token(token)
        conn.token_hint = token[-4:]
    if info:
        conn.display_phone_number = str(info.get("display_phone_number") or "")[:40] or conn.display_phone_number
        conn.verified_name = str(info.get("verified_name") or "")[:200] or conn.verified_name
    conn.show_price, conn.show_quantity, conn.is_enabled, conn.daily_reply_limit = show_price, show_quantity, is_enabled, limit
    log_tenant_action(db, ctx, request, "whatsapp.settings", f"WhatsApp bot saved (number id {pnid}, enabled={is_enabled}).")
    db.commit()
    return {"success": True, "message": "WhatsApp settings saved.", "connection": _view(conn)}


@router.delete("/settings")
def disconnect_whatsapp(
    request: Request,
    ctx: ClientContext = Depends(require_permission("whatsapp.edit")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    conn = t.query(WhatsAppConnection).first()
    if conn is None:
        raise HTTPException(status_code=404, detail="WhatsApp is not connected.")
    db.delete(conn)
    log_tenant_action(db, ctx, request, "whatsapp.disconnect", "WhatsApp bot disconnected; stored token deleted.")
    db.commit()
    return {"success": True, "message": "WhatsApp disconnected."}


@router.get("/activity")
def whatsapp_activity(
    limit: int = 30,
    ctx: ClientContext = Depends(require_permission("whatsapp.view")),
    t: TenantScope = Depends(get_tenant),
):
    limit = max(1, min(limit, 100))
    rows = t.query(WhatsAppMessage).order_by(WhatsAppMessage.id.desc()).limit(limit).all()
    conn = t.query(WhatsAppConnection).first()
    # last_webhook_at rides along here because this endpoint is the one the screen polls (the settings query must not be polled: it feeds the form fields)
    return {"success": True, "last_webhook_at": conn.last_webhook_at.isoformat() if conn and conn.last_webhook_at else None, "messages": [{
        "id": m.id, "direction": m.direction, "customer": m.customer_wa_id, "body": m.body,
        "outcome": m.outcome, "error": m.error, "created_at": m.created_at.isoformat() if m.created_at else None,
    } for m in rows]}


# ── shop staff -> send a bill to the customer ───────────────────────────────

@router.post("/send-invoice/{sale_id:int}")
def whatsapp_send_invoice(
    sale_id: int,
    request: Request,
    ctx: ClientContext = Depends(require_permission("billing.whatsapp_invoice")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    sale = t.query(Sale).filter_by(id=sale_id).first()
    if not sale or not can_access_branch(db, ctx, sale.branch_id):   # D40
        raise HTTPException(status_code=404, detail="Invoice not found.")
    result = send_invoice(db, t, sale)
    if result["sent"]:
        log_tenant_action(db, ctx, request, "billing.whatsapp_invoice", f"Invoice {sale.invoice_no} sent on WhatsApp.")
    db.commit()
    return result
