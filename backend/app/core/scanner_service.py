"""Core business logic for Mobile QR & Barcode Scanner pairing, resolution, and security."""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.core import branch_stock as bs
from app.core.barcode_intel import ParsedBarcode, parse_barcode
from app.core.batches import _batch
from app.core.tenancy import TenantScope
from app.models.branch import Branch
from app.models.business import Product, ProductBatch
from app.models.platform import Client
from app.models.scanner import (
    SCANNER_FORMATS,
    SCANNER_MODULES,
    ScannerAuditLog,
    ScannerBarcodeMapping,
    ScannerConfig,
    ScannerCounter,
    ScannerDevice,
    ScannerPairingSession,
    ScannerScanEvent,
)

# Modules that require positive available stock to add to an outbound bill/transfer.
OUTBOUND_STOCK_MODULES = frozenset({
    "retail_billing",
    "wholesale_billing",
    "stock_transfer",
    "purchase_return",
})


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _sha256(val: str) -> str:
    return hashlib.sha256(val.encode("utf-8")).hexdigest()


def _sign_token(raw: str) -> str:
    sig = hmac.new(settings.secret_key.encode("utf-8"), f"scanner:{raw}".encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{raw}.{sig}"


def _verify_signed_token(token: str) -> Optional[str]:
    if not token or "." not in token:
        return None
    raw, _, sig = token.rpartition(".")
    expected = hmac.new(settings.secret_key.encode("utf-8"), f"scanner:{raw}".encode("utf-8"), hashlib.sha256).hexdigest()
    if not raw or not hmac.compare_digest(sig, expected):
        return None
    return raw


def get_or_create_config(db: Session, client_id: int) -> ScannerConfig:
    cfg = db.query(ScannerConfig).filter_by(client_id=client_id).first()
    if cfg:
        return cfg
    cfg = ScannerConfig(
        client_id=client_id,
        allowed_modules_json=json.dumps(list(SCANNER_MODULES)),
        allowed_formats_json=json.dumps(list(SCANNER_FORMATS)),
        updated_at=_now(),
    )
    db.add(cfg)
    db.flush()
    return cfg


def serialize_config(cfg: ScannerConfig) -> dict[str, Any]:
    try:
        modules = json.loads(cfg.allowed_modules_json or "[]") or list(SCANNER_MODULES)
    except Exception:
        modules = list(SCANNER_MODULES)
    try:
        formats = json.loads(cfg.allowed_formats_json or "[]") or list(SCANNER_FORMATS)
    except Exception:
        formats = list(SCANNER_FORMATS)
    return {
        "mobile_scanner_enabled": bool(cfg.mobile_scanner_enabled),
        "wifi_lan_enabled": bool(cfg.wifi_lan_enabled),
        "usb_tethering_enabled": bool(cfg.usb_tethering_enabled),
        "cloud_remote_enabled": bool(cfg.cloud_remote_enabled),
        "direct_mobile_billing_enabled": bool(cfg.direct_mobile_billing_enabled),
        "max_devices_per_counter": cfg.max_devices_per_counter,
        "max_devices_per_store": cfg.max_devices_per_store,
        "pairing_expiry_seconds": cfg.pairing_expiry_seconds,
        "session_inactivity_seconds": cfg.session_inactivity_seconds,
        "auto_increment_qty": bool(cfg.auto_increment_qty),
        "duplicate_debounce_ms": cfg.duplicate_debounce_ms,
        "continuous_mode_default": bool(cfg.continuous_mode_default),
        "sound_feedback_default": bool(cfg.sound_feedback_default),
        "vibration_feedback_default": bool(cfg.vibration_feedback_default),
        "allow_unknown_barcode_mapping": bool(cfg.allow_unknown_barcode_mapping),
        "batch_selection_policy": cfg.batch_selection_policy or "fefo",
        "allowed_modules": modules,
        "allowed_formats": formats,
        "custom_server_url": cfg.custom_server_url or "",
    }


def ensure_default_counter(db: Session, client_id: int, branch_id: Optional[int] = None) -> ScannerCounter:
    q = db.query(ScannerCounter).filter_by(client_id=client_id, is_active=True)
    if branch_id is not None:
        counter = q.filter_by(branch_id=branch_id).order_by(ScannerCounter.id.asc()).first()
        if counter:
            return counter
    counter = q.order_by(ScannerCounter.id.asc()).first()
    if counter:
        return counter
    code = f"CTR-B{branch_id or 0}-1"
    counter = ScannerCounter(
        client_id=client_id,
        branch_id=branch_id,
        name="Counter 1",
        code=code,
        active_module="retail_billing",
        is_active=True,
        created_at=_now(),
    )
    db.add(counter)
    db.flush()
    return counter


def log_scanner_audit(
    db: Session,
    *,
    client_id: int,
    action: str,
    detail: str = "",
    branch_id: Optional[int] = None,
    user_id: Optional[int] = None,
    device_id: Optional[str] = None,
    session_id: Optional[str] = None,
    ip_address: Optional[str] = None,
) -> None:
    db.add(
        ScannerAuditLog(
            client_id=client_id,
            branch_id=branch_id,
            user_id=user_id,
            device_id=device_id,
            session_id=session_id,
            action=action,
            detail=detail,
            ip_address=ip_address,
            created_at=_now(),
        )
    )


def detect_lan_base_url(request_base_url: str, custom_server_url: Optional[str] = None) -> str:
    """Resolve a mobile-reachable base URL (never localhost / 127.0.0.1 if a LAN IP is available)."""
    override = (custom_server_url or "").strip().rstrip("/")
    if override:
        return override
    base = (request_base_url or "").strip().rstrip("/")
    if "localhost" not in base and "127.0.0.1" not in base:
        return base
    try:
        from app.desktop.lan_cert import private_ips
        ips = private_ips()
        if ips:
            # Preserve scheme & port from request_base_url
            from urllib.parse import urlparse
            u = urlparse(base)
            port_part = f":{u.port}" if u.port else ""
            return f"{u.scheme or 'http'}://{ips[0]}{port_part}"
    except Exception:
        pass
    return base


def _generate_pairing_code() -> str:
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "".join(secrets.choice(alphabet) for _ in range(6))


def create_pairing_session(
    db: Session,
    *,
    client_id: int,
    branch_id: Optional[int],
    counter_id: Optional[int],
    user_id: int,
    module: str,
    connection_mode: str,
    draft_token: Optional[str],
    request_base_url: str,
    ip_address: Optional[str] = None,
) -> dict[str, Any]:
    cfg = get_or_create_config(db, client_id)
    if not cfg.mobile_scanner_enabled:
        raise ValueError("Mobile scanner is disabled by administrator settings.")
    if connection_mode == "wifi_lan" and not cfg.wifi_lan_enabled:
        raise ValueError("Wi-Fi/LAN mobile scanning is disabled.")
    if connection_mode == "usb_tether" and not cfg.usb_tethering_enabled:
        raise ValueError("USB tethering mobile scanning is disabled.")
    if connection_mode == "cloud" and not cfg.cloud_remote_enabled:
        raise ValueError("Cloud remote mobile scanning is disabled.")

    allowed_modules = set(serialize_config(cfg)["allowed_modules"])
    if module not in allowed_modules:
        raise ValueError(f"Module '{module}' is not enabled for mobile scanning.")

    counter = (
        db.query(ScannerCounter).filter_by(id=counter_id, client_id=client_id, is_active=True).first()
        if counter_id is not None
        else ensure_default_counter(db, client_id, branch_id)
    )
    if not counter:
        raise ValueError("Selected billing counter not found.")

    counter.active_module = module
    if draft_token:
        counter.active_draft_token = draft_token

    # Expire any stale pending sessions for this counter
    now = _now()
    db.query(ScannerPairingSession).filter(
        ScannerPairingSession.client_id == client_id,
        ScannerPairingSession.counter_id == counter.id,
        ScannerPairingSession.status == "pending",
    ).update({"status": "expired"})

    session_id = secrets.token_hex(16)
    raw_pairing_token = secrets.token_urlsafe(24)
    pairing_code = _generate_pairing_code()
    expiry_secs = max(60, min(3600, int(cfg.pairing_expiry_seconds or 300)))
    expires_at = now + timedelta(seconds=expiry_secs)

    row = ScannerPairingSession(
        id=session_id,
        client_id=client_id,
        branch_id=branch_id if branch_id is not None else counter.branch_id,
        counter_id=counter.id,
        module=module,
        connection_mode=connection_mode,
        pairing_code=pairing_code,
        pairing_token_hash=_sha256(raw_pairing_token),
        created_by_user_id=user_id,
        draft_token=draft_token or counter.active_draft_token,
        status="pending",
        expires_at=expires_at,
        last_activity_at=now,
        created_at=now,
    )
    db.add(row)
    log_scanner_audit(
        db,
        client_id=client_id,
        branch_id=row.branch_id,
        user_id=user_id,
        session_id=session_id,
        action="pairing.created",
        detail=f"Counter={counter.name}, mode={connection_mode}, module={module}",
        ip_address=ip_address,
    )
    db.flush()

    base_url = detect_lan_base_url(request_base_url, cfg.custom_server_url)
    pair_url = f"{base_url}/mobile-scanner?session={session_id}&token={raw_pairing_token}"
    branch = db.get(Branch, row.branch_id) if row.branch_id else None

    return {
        "session_id": session_id,
        "pairing_code": pairing_code,
        "pairing_token": raw_pairing_token,
        "pair_url": pair_url,
        "expires_at": expires_at.isoformat(),
        "expires_in_seconds": expiry_secs,
        "counter": {"id": counter.id, "name": counter.name, "code": counter.code},
        "branch": {"id": branch.id, "name": branch.name} if branch else None,
        "module": module,
        "connection_mode": connection_mode,
        "status": "pending",
    }


def connect_pairing_session(
    db: Session,
    *,
    session_id: Optional[str],
    pairing_token: Optional[str],
    pairing_code: Optional[str],
    device_name: str,
    device_type: str = "mobile_web",
    ip_address: Optional[str] = None,
) -> dict[str, Any]:
    now = _now()
    sess: Optional[ScannerPairingSession] = None
    if session_id:
        sess = db.query(ScannerPairingSession).filter_by(id=session_id).first()
    elif pairing_code:
        code_clean = pairing_code.strip().upper()
        sess = (
            db.query(ScannerPairingSession)
            .filter_by(pairing_code=code_clean, status="pending")
            .order_by(ScannerPairingSession.created_at.desc())
            .first()
        )
    if not sess:
        raise ValueError("Invalid pairing session or code.")

    if sess.status in ("revoked", "disconnected", "expired"):
        raise ValueError(f"Pairing session is {sess.status}.")

    exp = sess.expires_at if sess.expires_at.tzinfo else sess.expires_at.replace(tzinfo=timezone.utc)
    if sess.status == "pending" and exp < now:
        sess.status = "expired"
        db.flush()
        raise ValueError("Pairing code has expired. Please regenerate on the billing counter.")

    if sess.status != "pending":
        raise ValueError("Pairing code has already been used. Please generate a new QR code.")

    # Validate credential: either pairing_token matches hash OR pairing_code matches exactly
    token_ok = bool(pairing_token and hmac.compare_digest(_sha256(pairing_token), sess.pairing_token_hash))
    code_ok = bool(pairing_code and hmac.compare_digest(pairing_code.strip().upper(), sess.pairing_code.upper()))
    if not (token_ok or code_ok):
        raise ValueError("Invalid pairing credential.")

    cfg = get_or_create_config(db, sess.client_id)
    active_store_devices = (
        db.query(ScannerDevice)
        .filter_by(client_id=sess.client_id, is_revoked=False)
        .count()
    )
    if active_store_devices >= int(cfg.max_devices_per_store or 10):
        raise ValueError("Store paired scanner limit reached. Revoke an unused scanner device first.")

    if sess.counter_id:
        active_counter_devices = (
            db.query(ScannerDevice)
            .filter_by(client_id=sess.client_id, counter_id=sess.counter_id, is_revoked=False)
            .count()
        )
        if active_counter_devices >= int(cfg.max_devices_per_counter or 2):
            raise ValueError("Counter paired scanner limit reached. Disconnect an existing scanner on this counter.")

    device_id = secrets.token_hex(16)
    raw_device_secret = secrets.token_urlsafe(32)
    signed_scanner_token = _sign_token(f"{device_id}:{raw_device_secret}")

    device = ScannerDevice(
        id=device_id,
        client_id=sess.client_id,
        branch_id=sess.branch_id,
        counter_id=sess.counter_id,
        device_name=(device_name or "Mobile Scanner").strip()[:120] or "Mobile Scanner",
        device_type=device_type[:32],
        connection_mode=sess.connection_mode,
        paired_by_user_id=sess.created_by_user_id,
        token_hash=_sha256(signed_scanner_token),
        is_revoked=False,
        last_seen_at=now,
        last_ip=ip_address,
        created_at=now,
    )
    db.add(device)
    db.flush()

    sess.device_id = device.id
    sess.status = "paired"
    sess.connected_at = now
    sess.last_activity_at = now

    log_scanner_audit(
        db,
        client_id=sess.client_id,
        branch_id=sess.branch_id,
        user_id=sess.created_by_user_id,
        device_id=device.id,
        session_id=sess.id,
        action="pairing.connected",
        detail=f"Device '{device.device_name}' connected via {sess.connection_mode}",
        ip_address=ip_address,
    )
    db.flush()

    counter = db.get(ScannerCounter, sess.counter_id) if sess.counter_id else None
    branch = db.get(Branch, sess.branch_id) if sess.branch_id else None
    client = db.get(Client, sess.client_id)

    return {
        "session_id": sess.id,
        "device_id": device.id,
        "device_name": device.device_name,
        "scanner_token": signed_scanner_token,
        "shop_name": client.shop_name if client else "Mediverse",
        "counter": {"id": counter.id, "name": counter.name, "code": counter.code} if counter else None,
        "branch": {"id": branch.id, "name": branch.name} if branch else None,
        "module": sess.module,
        "connection_mode": sess.connection_mode,
        "draft_token": sess.draft_token,
        "config": serialize_config(cfg),
    }


def verify_scanner_token(db: Session, token: str) -> tuple[ScannerDevice, ScannerPairingSession]:
    raw = _verify_signed_token(token)
    if not raw or ":" not in raw:
        raise ValueError("Invalid scanner token.")
    device_id = raw.split(":", 1)[0]
    device = db.query(ScannerDevice).filter_by(id=device_id).first()
    if not device or device.is_revoked:
        raise ValueError("Scanner device has been revoked.")
    if not hmac.compare_digest(device.token_hash, _sha256(token)):
        raise ValueError("Scanner token mismatch.")

    client = db.get(Client, device.client_id)
    if not client or client.is_expired or client.status == "suspended":
        raise ValueError("Store subscription expired or suspended.")

    sess = (
        db.query(ScannerPairingSession)
        .filter_by(client_id=device.client_id, device_id=device.id, status="paired")
        .order_by(ScannerPairingSession.connected_at.desc())
        .first()
    )
    if not sess:
        raise ValueError("Scanner session is not active.")

    cfg = get_or_create_config(db, device.client_id)
    inactivity = max(60, int(cfg.session_inactivity_seconds or 3600))
    last = sess.last_activity_at if sess.last_activity_at.tzinfo else sess.last_activity_at.replace(tzinfo=timezone.utc)
    if (_now() - last).total_seconds() > inactivity:
        sess.status = "expired"
        db.flush()
        raise ValueError("Scanner session timed out due to inactivity.")

    return device, sess


def _lookup_product_for_tenant(
    t: TenantScope, parsed: ParsedBarcode
) -> tuple[Optional[Product], Optional[ScannerBarcodeMapping]]:
    candidates = [c for c in parsed.lookup_candidates if c]
    if not candidates and parsed.raw:
        candidates = [parsed.raw]

    if candidates:
        p = t.query(Product).filter(Product.barcode.in_(candidates)).first()
        if p:
            return p, None
        mapping = t.query(ScannerBarcodeMapping).filter(ScannerBarcodeMapping.barcode.in_(candidates)).first()
        if mapping:
            p = t.query(Product).filter_by(id=mapping.product_id).first()
            if p:
                return p, mapping
    if parsed.gtin:
        mapping = t.query(ScannerBarcodeMapping).filter_by(gtin=parsed.gtin).first()
        if mapping:
            p = t.query(Product).filter_by(id=mapping.product_id).first()
            if p:
                return p, mapping
    return None, None


def resolve_and_record_scan(
    db: Session,
    *,
    client_id: int,
    session_id: str,
    device_id: Optional[str],
    branch_id: Optional[int],
    counter_id: Optional[int],
    module: str,
    event_id: str,
    raw_code: str,
    barcode_format: Optional[str] = None,
    draft_token: Optional[str] = None,
    expected_draft_token: Optional[str] = None,
) -> dict[str, Any]:
    # 1. Idempotency check
    existing = db.query(ScannerScanEvent).filter_by(session_id=session_id, event_id=event_id).first()
    if existing:
        return {
            "idempotent_replay": True,
            "event_id": event_id,
            "status": existing.status,
            "classification": existing.classification,
            "detail": existing.detail,
            "product_id": existing.resolved_product_id,
            "batch_no": existing.resolved_batch_no,
        }

    # 2. Draft mismatch guard (prevents delayed scans hitting a newly opened/unrelated bill)
    if expected_draft_token and draft_token and draft_token != expected_draft_token:
        ev = ScannerScanEvent(
            client_id=client_id,
            session_id=session_id,
            device_id=device_id,
            branch_id=branch_id,
            counter_id=counter_id,
            event_id=event_id,
            raw_code=raw_code[:500],
            barcode_format=barcode_format,
            classification="rejected",
            status="rejected",
            detail="Active billing draft changed on counter; scan discarded.",
            created_at=_now(),
        )
        db.add(ev)
        db.flush()
        return {
            "event_id": event_id,
            "status": "rejected",
            "classification": "rejected",
            "detail": ev.detail,
            "found": False,
        }

    # 3. Parse & classify barcode/QR
    parsed = parse_barcode(raw_code, barcode_format)
    if parsed.classification in ("upi_payment", "url", "pairing_qr", "rejected"):
        ev = ScannerScanEvent(
            client_id=client_id,
            session_id=session_id,
            device_id=device_id,
            branch_id=branch_id,
            counter_id=counter_id,
            event_id=event_id,
            raw_code=parsed.raw[:500],
            barcode_format=parsed.barcode_format,
            classification=parsed.classification,
            status="rejected",
            detail=parsed.reason,
            created_at=_now(),
        )
        db.add(ev)
        db.flush()
        return {
            "event_id": event_id,
            "status": "rejected",
            "classification": parsed.classification,
            "barcode_format": parsed.barcode_format,
            "detail": parsed.reason,
            "found": False,
        }

    t = TenantScope(db, client_id)
    cfg = get_or_create_config(db, client_id)
    product, mapping = _lookup_product_for_tenant(t, parsed)

    if not product:
        ev = ScannerScanEvent(
            client_id=client_id,
            session_id=session_id,
            device_id=device_id,
            branch_id=branch_id,
            counter_id=counter_id,
            event_id=event_id,
            raw_code=parsed.raw[:500],
            barcode_format=parsed.barcode_format,
            classification=parsed.classification,
            status="not_found",
            detail="Product not found for scanned barcode.",
            created_at=_now(),
        )
        db.add(ev)
        db.flush()
        return {
            "event_id": event_id,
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

    # 4. Branch-scoped stock & FEFO batches
    batch_q = t.query(ProductBatch).filter_by(product_id=product.id)
    if branch_id is not None:
        batch_q = batch_q.filter(ProductBatch.branch_id == branch_id)
    if module in OUTBOUND_STOCK_MODULES:
        batch_q = batch_q.filter(ProductBatch.qty_remaining > 0)
    batches = batch_q.order_by(ProductBatch.expiry_date.is_(None), ProductBatch.expiry_date.asc()).all()

    available_stock = (
        bs.available(db, client_id, product, branch_id)
        if branch_id is not None
        else int(product.stock_qty or 0)
    )

    selected_batch: Optional[ProductBatch] = None
    if parsed.batch_no:
        selected_batch = next((b for b in batches if (b.batch_no or "").upper() == parsed.batch_no.upper()), None)
    if not selected_batch and batches:
        selected_batch = batches[0]

    today = date.today()
    is_expired = bool(selected_batch and selected_batch.expiry_date and selected_batch.expiry_date < today)

    status = "accepted"
    detail = f"{product.name} resolved."
    if module in OUTBOUND_STOCK_MODULES:
        if available_stock <= 0:
            status = "out_of_stock"
            detail = f"{product.name} is out of stock."
        elif is_expired:
            status = "expired"
            detail = f"{product.name} (Batch {selected_batch.batch_no}) is expired ({selected_batch.expiry_date})."

    ev = ScannerScanEvent(
        client_id=client_id,
        session_id=session_id,
        device_id=device_id,
        branch_id=branch_id,
        counter_id=counter_id,
        event_id=event_id,
        raw_code=parsed.raw[:500],
        barcode_format=parsed.barcode_format,
        classification=parsed.classification,
        resolved_product_id=product.id,
        resolved_batch_no=selected_batch.batch_no if selected_batch else parsed.batch_no,
        status=status,
        detail=detail,
        created_at=_now(),
    )
    try:
        db.add(ev)
        db.flush()
    except IntegrityError:
        db.rollback()
        return {
            "idempotent_replay": True,
            "event_id": event_id,
            "status": status,
            "classification": parsed.classification,
            "detail": detail,
            "product_id": product.id,
        }

    return {
        "event_id": event_id,
        "status": status,
        "classification": parsed.classification,
        "barcode_format": parsed.barcode_format,
        "found": True,
        "detail": detail,
        "module": module,
        "auto_increment_qty": bool(cfg.auto_increment_qty),
        "batch_selection_policy": cfg.batch_selection_policy,
        "requires_batch_choice": (
            cfg.batch_selection_policy == "prompt" and len(batches) > 1 and not parsed.batch_no
        ),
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
