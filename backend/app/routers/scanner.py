"""Mobile QR & Barcode Scanner API router + WebSocket endpoint."""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone
from typing import Any, Optional
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Request, WebSocket, WebSocketDisconnect
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.core import auth, scanner_service as svc
from app.core.audit import log_tenant_action
from app.core.body import lenient_json
from app.core.branches import Scope, active_branch, branch_scope, can_access_branch
from app.core.deps import ClientContext, get_tenant, require_client, require_permission
from app.core.ratelimit import limiter
from app.core.scanner_ws import broker
from app.core.session import COOKIE_CLIENT, _serializer
from app.core.tenancy import TenantScope
from app.database import SessionLocal, get_db
from app.models.branch import Branch
from app.models.business import Product, ProductBatch
from app.models.scanner import (
    SCANNER_FORMATS,
    SCANNER_MODULES,
    ScannerAuditLog,
    ScannerBarcodeMapping,
    ScannerCounter,
    ScannerDevice,
    ScannerPairingSession,
)
from app.models.tenant import TenantUser

logger = logging.getLogger("billing.scanner")

router = APIRouter(tags=["scanner"])


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _client_ip(request: Request) -> Optional[str]:
    return request.client.host if request.client else None


def _bearer_token(request: Request) -> Optional[str]:
    hdr = request.headers.get("Authorization") or ""
    if hdr.lower().startswith("bearer "):
        return hdr[7:].strip()
    return None


def _require_scanner_auth(request: Request, db: Session) -> tuple[ScannerDevice, ScannerPairingSession]:
    tok = _bearer_token(request)
    if not tok:
        raise HTTPException(status_code=401, detail="Missing scanner authorization token.")
    try:
        return svc.verify_scanner_token(db, tok)
    except ValueError as exc:
        raise HTTPException(status_code=403, detail=str(exc))


# ── Network & Counters ────────────────────────────────────────────────────────

@router.get("/api/scanner/network-info")
def get_network_info(request: Request, ctx: ClientContext = Depends(require_client), db: Session = Depends(get_db)):
    lan_ips: list[str] = []
    try:
        from app.desktop.lan_cert import private_ips
        lan_ips = private_ips()
    except Exception:
        pass
    cfg = svc.get_or_create_config(db, ctx.client.id)
    db.commit()
    base_url = str(request.base_url).rstrip("/")
    recommended_url = svc.detect_lan_base_url(base_url, cfg.custom_server_url)
    return {
        "success": True,
        "deploy_mode": settings.deploy_mode,
        "is_https": request.url.scheme == "https",
        "request_base_url": base_url,
        "recommended_url": recommended_url,
        "lan_ips": lan_ips,
        "custom_server_url": cfg.custom_server_url or "",
    }


@router.get("/api/scanner/counters")
def list_counters(
    ctx: ClientContext = Depends(require_client),
    db: Session = Depends(get_db),
    branch: Branch = Depends(active_branch),
):
    svc.ensure_default_counter(db, ctx.client.id, branch.id)
    db.commit()
    rows = (
        db.query(ScannerCounter)
        .filter_by(client_id=ctx.client.id, is_active=True)
        .filter((ScannerCounter.branch_id == branch.id) | (ScannerCounter.branch_id.is_(None)))
        .order_by(ScannerCounter.id.asc())
        .all()
    )
    return {
        "success": True,
        "counters": [
            {
                "id": c.id,
                "name": c.name,
                "code": c.code,
                "branch_id": c.branch_id,
                "active_module": c.active_module,
            }
            for c in rows
        ],
    }


@router.post("/api/scanner/counters")
def create_counter(
    data: Any = Depends(lenient_json),
    ctx: ClientContext = Depends(require_permission("billing.create")),
    db: Session = Depends(get_db),
    branch: Branch = Depends(active_branch),
):
    name = (data.get("name") or "").strip()[:80]
    if not name:
        raise HTTPException(status_code=400, detail="Counter name is required.")
    code = (data.get("code") or name.upper().replace(" ", "-")[:24]).strip().upper()
    c = ScannerCounter(
        client_id=ctx.client.id,
        branch_id=branch.id,
        name=name,
        code=code,
        active_module=(data.get("module") or "retail_billing").strip(),
        is_active=True,
        created_at=_now(),
    )
    try:
        db.add(c)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="A counter with that code already exists.")
    return {
        "success": True,
        "counter": {"id": c.id, "name": c.name, "code": c.code, "branch_id": c.branch_id, "active_module": c.active_module},
    }


# ── Pairing ───────────────────────────────────────────────────────────────────

@router.post("/api/scanner/pairing/create")
def create_pairing(
    request: Request,
    data: Any = Depends(lenient_json),
    ctx: ClientContext = Depends(require_permission("billing.create")),
    db: Session = Depends(get_db),
    branch: Branch = Depends(active_branch),
):
    module = (data.get("module") or "retail_billing").strip()
    connection_mode = (data.get("connection_mode") or ("cloud" if settings.deploy_mode == "cloud" else "wifi_lan")).strip()
    counter_id = data.get("counter_id")
    if counter_id is not None:
        try:
            counter_id = int(counter_id)
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail="Invalid counter_id.")
    draft_token = (data.get("draft_token") or "").strip()[:64] or None
    base_url = (data.get("client_origin") or str(request.base_url)).strip().rstrip("/")
    try:
        result = svc.create_pairing_session(
            db,
            client_id=ctx.client.id,
            branch_id=branch.id,
            counter_id=counter_id,
            user_id=ctx.user.id,
            module=module,
            connection_mode=connection_mode,
            draft_token=draft_token,
            request_base_url=base_url,
            ip_address=_client_ip(request),
        )
        db.commit()
        return {"success": True, **result}
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/api/scanner/pairing/connect")
@limiter.limit("20 per minute")
async def connect_pairing(
    request: Request,
    data: Any = Depends(lenient_json),
    db: Session = Depends(get_db),
):
    session_id = (data.get("session_id") or "").strip() or None
    pairing_token = (data.get("pairing_token") or "").strip() or None
    pairing_code = (data.get("pairing_code") or "").strip() or None
    device_name = (data.get("device_name") or "Smartphone Scanner").strip()
    device_type = (data.get("device_type") or "mobile_web").strip()

    try:
        result = svc.connect_pairing_session(
            db,
            session_id=session_id,
            pairing_token=pairing_token,
            pairing_code=pairing_code,
            device_name=device_name,
            device_type=device_type,
            ip_address=_client_ip(request),
        )
        db.commit()
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc))

    await broker.publish(
        result["session_id"],
        {
            "type": "pairing.connected",
            "session_id": result["session_id"],
            "device_id": result["device_id"],
            "device_name": result["device_name"],
            "connection_mode": result["connection_mode"],
        },
        target_role="desktop",
    )
    return {"success": True, **result}


@router.get("/api/scanner/session/status")
def session_status(
    request: Request,
    session_id: Optional[str] = None,
    db: Session = Depends(get_db),
):
    tok = _bearer_token(request)
    if tok:
        try:
            device, sess = svc.verify_scanner_token(db, tok)
        except ValueError as exc:
            raise HTTPException(status_code=403, detail=str(exc))
    else:
        # Desktop browser session cookie
        session_cookie = getattr(request.state, "session", None)
        if not session_cookie or not auth.session_belongs_to(session_cookie, auth.PORTAL_CLIENT):
            raise HTTPException(status_code=403, detail="Access Denied")
        client_id = session_cookie.get("client_id")
        if not session_id:
            raise HTTPException(status_code=400, detail="session_id is required.")
        sess = db.query(ScannerPairingSession).filter_by(id=session_id, client_id=client_id).first()
        if not sess:
            raise HTTPException(status_code=404, detail="Scanner session not found.")
        device = db.get(ScannerDevice, sess.device_id) if sess.device_id else None

    counter = db.get(ScannerCounter, sess.counter_id) if sess.counter_id else None
    branch = db.get(Branch, sess.branch_id) if sess.branch_id else None
    ws_counts = broker.active_counts(sess.id)
    return {
        "success": True,
        "session": {
            "session_id": sess.id,
            "status": sess.status,
            "module": sess.module,
            "connection_mode": sess.connection_mode,
            "expires_at": sess.expires_at.isoformat() if sess.expires_at else None,
            "connected_at": sess.connected_at.isoformat() if sess.connected_at else None,
            "device": {
                "id": device.id,
                "name": device.device_name,
                "type": device.device_type,
                "last_seen_at": device.last_seen_at.isoformat() if device.last_seen_at else None,
            } if device else None,
            "counter": {"id": counter.id, "name": counter.name, "code": counter.code} if counter else None,
            "branch": {"id": branch.id, "name": branch.name} if branch else None,
            "ws": ws_counts,
        },
    }


# ── Scan Submission & Direct Resolution ───────────────────────────────────────

@router.post("/api/scanner/scan")
@limiter.limit("180 per minute")
async def submit_scan(
    request: Request,
    data: Any = Depends(lenient_json),
    db: Session = Depends(get_db),
):
    device, sess = _require_scanner_auth(request, db)
    raw_code = (data.get("raw_code") or "").strip()
    event_id = (data.get("event_id") or "").strip()[:64]
    barcode_format = (data.get("barcode_format") or "").strip() or None
    draft_token = (data.get("draft_token") or "").strip() or None
    if not raw_code or not event_id:
        raise HTTPException(status_code=400, detail="raw_code and event_id are required.")

    counter = db.get(ScannerCounter, sess.counter_id) if sess.counter_id else None
    expected_draft = counter.active_draft_token if counter else sess.draft_token
    module = counter.active_module if counter else sess.module

    result = svc.resolve_and_record_scan(
        db,
        client_id=sess.client_id,
        session_id=sess.id,
        device_id=device.id,
        branch_id=sess.branch_id,
        counter_id=sess.counter_id,
        module=module,
        event_id=event_id,
        raw_code=raw_code,
        barcode_format=barcode_format,
        draft_token=draft_token,
        expected_draft_token=expected_draft,
    )
    device.last_seen_at = _now()
    device.last_ip = _client_ip(request)
    sess.last_activity_at = _now()
    db.commit()

    await broker.publish(
        sess.id,
        {
            "type": "scan.result",
            "session_id": sess.id,
            "counter_id": sess.counter_id,
            "module": module,
            **result,
        },
        target_role="desktop",
    )
    return {"success": True, **result}


@router.post("/api/scanner/resolve")
def resolve_barcode_direct(
    data: Any = Depends(lenient_json),
    ctx: ClientContext = Depends(require_client),
    db: Session = Depends(get_db),
    branch: Branch = Depends(active_branch),
):
    """Direct barcode/GS1 resolution for Direct Mobile Billing, physical USB/BT scanners, and inventory modules."""
    raw_code = (data.get("raw_code") or "").strip()
    barcode_format = (data.get("barcode_format") or "").strip() or None
    module = (data.get("module") or "retail_billing").strip()
    if not raw_code:
        raise HTTPException(status_code=400, detail="raw_code is required.")

    from app.core.barcode_intel import parse_barcode
    parsed = parse_barcode(raw_code, barcode_format)
    if parsed.classification in ("upi_payment", "url", "pairing_qr", "rejected"):
        return {
            "success": True,
            "status": "rejected",
            "classification": parsed.classification,
            "barcode_format": parsed.barcode_format,
            "found": False,
            "detail": parsed.reason,
        }

    t = TenantScope(db, ctx.client.id)
    cfg = svc.get_or_create_config(db, ctx.client.id)
    product, _ = svc._lookup_product_for_tenant(t, parsed)
    if not product:
        db.commit()
        return {
            "success": True,
            "status": "not_found",
            "classification": parsed.classification,
            "barcode_format": parsed.barcode_format,
            "raw_code": parsed.raw,
            "found": False,
            "allow_mapping": bool(cfg.allow_unknown_barcode_mapping),
            "parsed": {
                "gtin": parsed.gtin,
                "product_code": parsed.product_code,
                "batch_no": parsed.batch_no,
                "mfg_date": parsed.mfg_date,
                "expiry_date": parsed.expiry_date,
                "serial_no": parsed.serial_no,
            },
            "detail": "Product not found.",
        }

    from app.core import branch_stock as bs
    from app.core.batches import _batch
    from datetime import date as _date
    batch_q = t.query(ProductBatch).filter_by(product_id=product.id, branch_id=branch.id)
    if module in svc.OUTBOUND_STOCK_MODULES:
        batch_q = batch_q.filter(ProductBatch.qty_remaining > 0)
    batches = batch_q.order_by(ProductBatch.expiry_date.is_(None), ProductBatch.expiry_date.asc()).all()
    available_stock = bs.available(db, ctx.client.id, product, branch.id)

    selected_batch = None
    if parsed.batch_no:
        selected_batch = next((b for b in batches if (b.batch_no or "").upper() == parsed.batch_no.upper()), None)
    if not selected_batch and batches:
        selected_batch = batches[0]

    is_expired = bool(selected_batch and selected_batch.expiry_date and selected_batch.expiry_date < _date.today())
    status = "accepted"
    detail = f"{product.name} resolved."
    if module in svc.OUTBOUND_STOCK_MODULES:
        if available_stock <= 0:
            status = "out_of_stock"
            detail = f"{product.name} is out of stock."
        elif is_expired:
            status = "expired"
            detail = f"{product.name} (Batch {selected_batch.batch_no}) is expired ({selected_batch.expiry_date})."

    db.commit()
    return {
        "success": True,
        "status": status,
        "classification": parsed.classification,
        "barcode_format": parsed.barcode_format,
        "found": True,
        "detail": detail,
        "batch_selection_policy": cfg.batch_selection_policy,
        "requires_batch_choice": cfg.batch_selection_policy == "prompt" and len(batches) > 1 and not parsed.batch_no,
        "product": {
            "id": product.id,
            "name": product.name,
            "brand": product.brand,
            "barcode": product.barcode,
            "selling_price": float(product.selling_price or 0),
            "purchase_price": float(product.purchase_price or 0),
            "gst_percent": float(product.gst_percent or 0),
            "hsn_code": product.hsn_code,
            "pack_size": product.pack_size,
            "tablets_per_strip": product.tablets_per_strip,
            "shelf_location": product.shelf_location,
            "stock_qty": available_stock,
        },
        "selected_batch": _batch(selected_batch) if selected_batch else None,
        "batches": [_batch(b) for b in batches],
        "parsed": {
            "gtin": parsed.gtin,
            "batch_no": parsed.batch_no,
            "mfg_date": parsed.mfg_date,
            "expiry_date": parsed.expiry_date,
            "serial_no": parsed.serial_no,
        },
    }


@router.post("/api/scanner/draft-sync")
def sync_active_draft(
    data: Any = Depends(lenient_json),
    ctx: ClientContext = Depends(require_client),
    db: Session = Depends(get_db),
):
    session_id = (data.get("session_id") or "").strip()
    draft_token = (data.get("draft_token") or "").strip()[:64] or None
    module = (data.get("module") or "").strip() or None
    sess = db.query(ScannerPairingSession).filter_by(id=session_id, client_id=ctx.client.id).first()
    if not sess:
        raise HTTPException(status_code=404, detail="Session not found.")
    sess.draft_token = draft_token
    if module:
        sess.module = module
    if sess.counter_id:
        counter = db.get(ScannerCounter, sess.counter_id)
        if counter and counter.client_id == ctx.client.id:
            counter.active_draft_token = draft_token
            if module:
                counter.active_module = module
    db.commit()
    return {"success": True}


# ── Disconnect, Devices & Revocation ──────────────────────────────────────────

@router.post("/api/scanner/disconnect")
async def disconnect_session(
    request: Request,
    data: Any = Depends(lenient_json),
    db: Session = Depends(get_db),
):
    tok = _bearer_token(request)
    session_id = (data.get("session_id") or "").strip()
    if tok:
        device, sess = _require_scanner_auth(request, db)
        client_id = sess.client_id
        session_id = sess.id
        user_id = device.paired_by_user_id
    else:
        session_cookie = getattr(request.state, "session", None)
        if not session_cookie or not auth.session_belongs_to(session_cookie, auth.PORTAL_CLIENT):
            raise HTTPException(status_code=403, detail="Access Denied")
        client_id = session_cookie.get("client_id")
        user_id = session_cookie.get("tenant_user_id")
        sess = db.query(ScannerPairingSession).filter_by(id=session_id, client_id=client_id).first()
        if not sess:
            raise HTTPException(status_code=404, detail="Scanner session not found.")

    sess.status = "disconnected"
    sess.disconnected_at = _now()
    if sess.device_id:
        dev = db.get(ScannerDevice, sess.device_id)
        if dev and dev.client_id == client_id:
            dev.is_revoked = True
            dev.revoked_at = _now()
            dev.revoked_reason = "disconnected"

    svc.log_scanner_audit(
        db,
        client_id=client_id,
        branch_id=sess.branch_id,
        user_id=user_id,
        device_id=sess.device_id,
        session_id=sess.id,
        action="session.disconnected",
        detail="Scanner session disconnected.",
        ip_address=_client_ip(request),
    )
    db.commit()

    await broker.publish(
        sess.id,
        {"type": "session.disconnected", "session_id": sess.id},
    )
    return {"success": True}


@router.get("/api/scanner/devices")
def list_devices(
    ctx: ClientContext = Depends(require_client),
    db: Session = Depends(get_db),
    scope: Scope = Depends(branch_scope),
):
    q = db.query(ScannerDevice).filter_by(client_id=ctx.client.id)
    q = scope.apply(q, ScannerDevice.branch_id)
    devices = q.order_by(ScannerDevice.created_at.desc()).limit(100).all()
    counters = {c.id: c for c in db.query(ScannerCounter).filter_by(client_id=ctx.client.id).all()}
    branches = {b.id: b for b in db.query(Branch).filter_by(client_id=ctx.client.id).all()}
    return {
        "success": True,
        "devices": [
            {
                "id": d.id,
                "device_name": d.device_name,
                "device_type": d.device_type,
                "connection_mode": d.connection_mode,
                "is_revoked": bool(d.is_revoked),
                "revoked_reason": d.revoked_reason,
                "counter": counters[d.counter_id].name if d.counter_id in counters else None,
                "branch": branches[d.branch_id].name if d.branch_id in branches else None,
                "last_seen_at": d.last_seen_at.isoformat() if d.last_seen_at else None,
                "created_at": d.created_at.isoformat() if d.created_at else None,
            }
            for d in devices
        ],
    }


@router.delete("/api/scanner/devices/{device_id}")
async def revoke_device(
    device_id: str,
    request: Request,
    ctx: ClientContext = Depends(require_permission("billing.create")),
    db: Session = Depends(get_db),
):
    dev = db.query(ScannerDevice).filter_by(id=device_id, client_id=ctx.client.id).first()
    if not dev:
        raise HTTPException(status_code=404, detail="Scanner device not found.")
    if dev.branch_id is not None and not can_access_branch(db, ctx, dev.branch_id):
        raise HTTPException(status_code=403, detail="Access Denied")

    dev.is_revoked = True
    dev.revoked_at = _now()
    dev.revoked_reason = "revoked_by_user"

    active_sessions = (
        db.query(ScannerPairingSession)
        .filter_by(client_id=ctx.client.id, device_id=dev.id, status="paired")
        .all()
    )
    for s in active_sessions:
        s.status = "revoked"
        s.disconnected_at = _now()

    svc.log_scanner_audit(
        db,
        client_id=ctx.client.id,
        branch_id=dev.branch_id,
        user_id=ctx.user.id,
        device_id=dev.id,
        action="device.revoked",
        detail=f"Revoked device '{dev.device_name}'",
        ip_address=_client_ip(request),
    )
    log_tenant_action(db, ctx, request, "scanner.revoke", f"Revoked mobile scanner {dev.device_name}")
    db.commit()

    for s in active_sessions:
        await broker.publish(s.id, {"type": "device.revoked", "session_id": s.id, "device_id": dev.id})
    return {"success": True}


# ── Unknown Barcode Mapping ───────────────────────────────────────────────────

@router.post("/api/scanner/mappings")
def create_barcode_mapping(
    request: Request,
    data: Any = Depends(lenient_json),
    ctx: ClientContext = Depends(require_permission("inventory.edit")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    cfg = svc.get_or_create_config(db, ctx.client.id)
    if not cfg.allow_unknown_barcode_mapping:
        raise HTTPException(status_code=403, detail="Barcode mapping is disabled by administrator settings.")

    product_id = data.get("product_id")
    barcode = (data.get("barcode") or "").strip()[:128]
    barcode_type = (data.get("barcode_type") or "EAN_13").strip()[:40]
    gtin = (data.get("gtin") or "").strip()[:32] or None
    if not product_id or not barcode:
        raise HTTPException(status_code=400, detail="product_id and barcode are required.")

    product = t.query(Product).filter_by(id=int(product_id)).first()
    if not product:
        raise HTTPException(status_code=404, detail="Product not found.")

    # Prevent accidental overwriting of an existing barcode mapping
    existing_prod = t.query(Product).filter_by(barcode=barcode).first()
    if existing_prod and existing_prod.id != product.id:
        raise HTTPException(status_code=409, detail=f"Barcode is already assigned to '{existing_prod.name}'.")
    existing_map = t.query(ScannerBarcodeMapping).filter_by(barcode=barcode).first()
    if existing_map and existing_map.product_id != product.id:
        raise HTTPException(status_code=409, detail="Barcode is already mapped to another product.")

    if not product.barcode:
        product.barcode = barcode

    if not existing_map:
        db.add(
            ScannerBarcodeMapping(
                client_id=ctx.client.id,
                product_id=product.id,
                barcode=barcode,
                barcode_type=barcode_type,
                gtin=gtin,
                is_primary=False,
                created_by_user_id=ctx.user.id,
                created_at=_now(),
            )
        )
    svc.log_scanner_audit(
        db,
        client_id=ctx.client.id,
        user_id=ctx.user.id,
        action="barcode.mapped",
        detail=f"Mapped barcode '{barcode}' to '{product.name}' (id={product.id})",
        ip_address=_client_ip(request),
    )
    db.commit()
    return {"success": True, "product_id": product.id, "barcode": barcode}


# ── Admin Settings & Audit Logs ───────────────────────────────────────────────

@router.get("/api/scanner/settings")
def get_scanner_settings(ctx: ClientContext = Depends(require_client), db: Session = Depends(get_db)):
    cfg = svc.get_or_create_config(db, ctx.client.id)
    db.commit()
    return {
        "success": True,
        "settings": svc.serialize_config(cfg),
        "available_modules": list(SCANNER_MODULES),
        "available_formats": list(SCANNER_FORMATS),
    }


@router.post("/api/scanner/settings")
def save_scanner_settings(
    request: Request,
    data: Any = Depends(lenient_json),
    ctx: ClientContext = Depends(require_permission("settings.edit")),
    db: Session = Depends(get_db),
):
    cfg = svc.get_or_create_config(db, ctx.client.id)
    bool_fields = (
        "mobile_scanner_enabled",
        "wifi_lan_enabled",
        "usb_tethering_enabled",
        "cloud_remote_enabled",
        "direct_mobile_billing_enabled",
        "auto_increment_qty",
        "continuous_mode_default",
        "sound_feedback_default",
        "vibration_feedback_default",
        "allow_unknown_barcode_mapping",
    )
    for f in bool_fields:
        if f in data:
            setattr(cfg, f, bool(data[f]))

    if "max_devices_per_counter" in data:
        cfg.max_devices_per_counter = max(1, min(20, int(data["max_devices_per_counter"] or 2)))
    if "max_devices_per_store" in data:
        cfg.max_devices_per_store = max(1, min(200, int(data["max_devices_per_store"] or 10)))
    if "pairing_expiry_seconds" in data:
        cfg.pairing_expiry_seconds = max(60, min(3600, int(data["pairing_expiry_seconds"] or 300)))
    if "session_inactivity_seconds" in data:
        cfg.session_inactivity_seconds = max(300, min(86400, int(data["session_inactivity_seconds"] or 3600)))
    if "duplicate_debounce_ms" in data:
        cfg.duplicate_debounce_ms = max(200, min(10000, int(data["duplicate_debounce_ms"] or 1500)))
    if "batch_selection_policy" in data and data["batch_selection_policy"] in ("fefo", "prompt", "exact_then_fefo"):
        cfg.batch_selection_policy = data["batch_selection_policy"]
    if "allowed_modules" in data and isinstance(data["allowed_modules"], list):
        valid = [m for m in data["allowed_modules"] if m in SCANNER_MODULES]
        cfg.allowed_modules_json = json.dumps(valid)
    if "allowed_formats" in data and isinstance(data["allowed_formats"], list):
        valid_f = [f for f in data["allowed_formats"] if f in SCANNER_FORMATS]
        cfg.allowed_formats_json = json.dumps(valid_f)
    if "custom_server_url" in data:
        cfg.custom_server_url = (str(data["custom_server_url"] or "")).strip()[:255] or None

    cfg.updated_at = _now()
    svc.log_scanner_audit(
        db,
        client_id=ctx.client.id,
        user_id=ctx.user.id,
        action="settings.updated",
        detail="Updated mobile scanner configuration.",
        ip_address=_client_ip(request),
    )
    log_tenant_action(db, ctx, request, "settings.edit", "Updated mobile scanner settings")
    db.commit()
    return {"success": True, "settings": svc.serialize_config(cfg)}


@router.get("/api/scanner/audit")
def list_scanner_audit(
    ctx: ClientContext = Depends(require_permission("settings.view")),
    db: Session = Depends(get_db),
):
    rows = (
        db.query(ScannerAuditLog)
        .filter_by(client_id=ctx.client.id)
        .order_by(ScannerAuditLog.created_at.desc())
        .limit(100)
        .all()
    )
    return {
        "success": True,
        "logs": [
            {
                "id": r.id,
                "action": r.action,
                "detail": r.detail,
                "device_id": r.device_id,
                "session_id": r.session_id,
                "ip_address": r.ip_address,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ],
    }


# ── WebSocket Real-Time Channel ───────────────────────────────────────────────

def _origin_allowed(ws: WebSocket) -> bool:
    origin = ws.headers.get("origin")
    if not origin:
        return True
    host = (ws.headers.get("host") or "").split(":")[0].lower()
    parsed = urlparse(origin)
    orig_host = (parsed.hostname or "").lower()
    if not orig_host:
        return False
    if orig_host == host or orig_host in ("localhost", "127.0.0.1"):
        return True
    if settings.debug and orig_host.endswith((".lvh.me", ".trycloudflare.com")):
        return True
    return False


@router.websocket("/ws/scanner/{session_id}")
async def scanner_websocket(ws: WebSocket, session_id: str, role: str = "desktop"):
    if not _origin_allowed(ws):
        await ws.close(code=1008)
        return
    if role not in ("desktop", "mobile"):
        await ws.close(code=1008)
        return

    accepted = False
    token = ""
    if role == "mobile":
        # Credentials travel in the encrypted first frame, never in access-log URLs.
        if "token" in ws.query_params:
            await ws.close(code=4401)
            return
        await ws.accept()
        accepted = True
        try:
            frame = await asyncio.wait_for(ws.receive_text(), timeout=5)
            if len(frame) > 4096:
                raise ValueError("oversized authentication frame")
            message = json.loads(frame)
            if not isinstance(message, dict) or message.get("type") != "authenticate":
                raise ValueError("authentication required")
            token = message.get("token")
            if not isinstance(token, str) or not token or len(token) > 2048:
                raise ValueError("authentication required")
        except (asyncio.TimeoutError, ValueError, WebSocketDisconnect):
            await ws.close(code=4401)
            return

    db = SessionLocal()
    try:
        if role == "mobile":
            if not token:
                await ws.close(code=4401)
                return
            try:
                device, sess = svc.verify_scanner_token(db, token)
            except ValueError:
                await ws.close(code=4403)
                return
            if sess.id != session_id:
                await ws.close(code=4403)
                return
        else:
            raw_cookie = ws.cookies.get(COOKIE_CLIENT)
            try:
                session_data = _serializer(COOKIE_CLIENT).loads(raw_cookie, max_age=settings.session_lifetime_seconds) if raw_cookie else {}
            except Exception:
                session_data = {}
            if not auth.session_belongs_to(session_data, auth.PORTAL_CLIENT):
                await ws.close(code=4401)
                return
            user_id = session_data.get("tenant_user_id")
            client_id = session_data.get("client_id")
            user = db.get(TenantUser, user_id) if user_id is not None else None
            if not user or user.status != "active" or user.client_id != client_id:
                await ws.close(code=4403)
                return
            sess = db.query(ScannerPairingSession).filter_by(id=session_id, client_id=client_id).first()
            if not sess:
                await ws.close(code=4404)
                return
    finally:
        db.close()

    if not accepted:
        await ws.accept()
    await broker.register(session_id, role, ws)
    try:
        await ws.send_text(json.dumps({"type": "ws.ready", "session_id": session_id, "role": role}))
        while True:
            raw_msg = await ws.receive_text()
            try:
                msg = json.loads(raw_msg)
            except Exception:
                continue
            mtype = msg.get("type")
            if mtype == "ping":
                await ws.send_text(json.dumps({"type": "pong", "ts": msg.get("ts")}))
            elif mtype == "scan.ack" and role == "desktop":
                await broker.publish(
                    session_id,
                    {
                        "type": "scan.ack",
                        "event_id": msg.get("event_id"),
                        "accepted": bool(msg.get("accepted", True)),
                        "message": msg.get("message") or "",
                        "product_name": msg.get("product_name") or "",
                        "qty_in_bill": msg.get("qty_in_bill"),
                    },
                    target_role="mobile",
                )
    except WebSocketDisconnect:
        pass
    finally:
        await broker.unregister(session_id, role, ws)
