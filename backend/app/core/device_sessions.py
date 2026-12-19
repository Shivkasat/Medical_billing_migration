"""Revocable client sessions in cloud and LAN-server modes; single-PC mode remains unchanged.

The signed cookie stays exactly as before (portal, user, last_active, login_at) and gets ONE extra key, `sid`: a random 128-bit id that points at a
row in `device_sessions`. A session whose row is missing or revoked is dead even though its cookie signature is valid, so the owner can end one
PC's session or every session at once, and a lost / stolen PC can be cut off without waiting for the 30-minute idle timeout.
Idle (30 min) and absolute (8 h) timeouts, per-shop users and roles are untouched. The Super Admin force-logout field keeps working as well.
Nothing here stores a password, a cookie value or the raw User-Agent header: only a short label like "Edge on Windows" and the client address.
"""
from __future__ import annotations

import re
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app import runtime
from app.config import settings
from app.core.audit import get_client_ip
from app.models.lan import DeviceSession

TOUCH_EVERY_SECONDS = 60
KEEP_REVOKED_DAYS = 7


def enabled() -> bool:
    return settings.deploy_mode in (runtime.LAN_SERVER, runtime.CLOUD)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def label_from_user_agent(ua: str | None) -> str:
    u = ua or ""
    browser = next((n for p, n in ((r"Edg/", "Edge"), (r"OPR/|Opera", "Opera"), (r"Chrome/", "Chrome"), (r"Firefox/", "Firefox"), (r"Safari/", "Safari")) if re.search(p, u)), "Browser")
    if "WebView2" in u or "MedverseLauncher" in u:
        browser = "Medverse app"
    os_ = next((n for p, n in ((r"Windows", "Windows"), (r"Android", "Android"), (r"iPhone|iPad|iOS", "iOS"), (r"Mac OS X|Macintosh", "macOS"), (r"Linux", "Linux")) if re.search(p, u)), "")
    return f"{browser} on {os_}" if os_ else browser


def register(db: Session, request, session, user) -> str | None:
    """Called right after the login wrote the session. Adds `sid` to the session and a row to the database (same transaction as the login)."""
    if not enabled():
        return None
    sid = secrets.token_hex(16)
    db.add(DeviceSession(id=sid, client_id=user.client_id, tenant_user_id=user.id, ip_address=get_client_ip(request),
                         device_label=label_from_user_agent(request.headers.get("user-agent"))))
    session["sid"] = sid
    _prune(db, user.client_id)
    return sid


def _prune(db: Session, client_id: int) -> None:
    cutoff = _now() - timedelta(days=KEEP_REVOKED_DAYS)
    db.query(DeviceSession).filter(DeviceSession.client_id == client_id, DeviceSession.revoked_at.isnot(None), DeviceSession.revoked_at < cutoff).delete(
        synchronize_session=False)


def is_live(db: Session, session, client_id: int, user_id: int, tasks=None) -> bool:
    """False when this request's session was revoked or never registered. Refreshes last_seen at most once a minute."""
    if not enabled():
        return True
    sid = session.get("sid")
    row = db.get(DeviceSession, sid) if isinstance(sid, str) else None
    if row is None or row.revoked_at is not None or row.client_id != client_id or row.tenant_user_id != user_id:
        return False
    now = _now()
    last = row.last_seen_at if row.last_seen_at.tzinfo else row.last_seen_at.replace(tzinfo=timezone.utc)
    if (now - last).total_seconds() >= TOUCH_EVERY_SECONDS:
        if tasks is not None:
            tasks.add_task(touch, row.id)
    return True


def touch(sid: str) -> None:
    """Refresh presence after the request; never commit its business transaction."""
    from app.database import SessionLocal
    try:
        with SessionLocal() as db:
            now = _now()
            db.query(DeviceSession).filter(
                DeviceSession.id == sid, DeviceSession.revoked_at.is_(None),
                DeviceSession.last_seen_at < now - timedelta(seconds=TOUCH_EVERY_SECONDS),
            ).update({"last_seen_at": now}, synchronize_session=False)
            db.commit()
    except Exception:
        # Presence is advisory; a failed refresh must not change authentication
        # state or turn an already committed bill into an apparent failure.
        import logging
        logging.getLogger(__name__).warning("Could not refresh device-session presence")


def end_current(db: Session, session, reason: str = "logout") -> None:
    if not enabled():
        return
    sid = session.get("sid")
    row = db.get(DeviceSession, sid) if isinstance(sid, str) else None
    if row is not None and row.revoked_at is None:
        row.revoked_at, row.revoked_reason = _now(), reason


def _view(row: DeviceSession, current_sid: str | None, user_name: str | None) -> dict:
    iso = lambda d: d.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if d else None
    return {"id": row.id, "user": user_name, "device": row.device_label, "ip": row.ip_address, "signed_in_at": iso(row.created_at),
            "last_seen_at": iso(row.last_seen_at), "this_device": row.id == current_sid}


def list_active(db: Session, client_id: int, current_sid: str | None) -> list[dict]:
    from app.models.tenant import TenantUser
    rows = (db.query(DeviceSession, TenantUser.name).join(TenantUser, TenantUser.id == DeviceSession.tenant_user_id)
            .filter(DeviceSession.client_id == client_id, DeviceSession.revoked_at.is_(None)).order_by(DeviceSession.last_seen_at.desc()).all())
    return [_view(r, current_sid, name) for r, name in rows]


def revoke(db: Session, client_id: int, sid: str, reason: str = "owner") -> bool:
    row = db.get(DeviceSession, sid)
    if row is None or row.client_id != client_id or row.revoked_at is not None:
        return False
    row.revoked_at, row.revoked_reason = _now(), reason
    return True


def revoke_all(db: Session, client_id: int, keep_sid: str | None = None) -> int:
    n = 0
    for row in db.query(DeviceSession).filter(DeviceSession.client_id == client_id, DeviceSession.revoked_at.is_(None)).all():
        if row.id != keep_sid:
            row.revoked_at, row.revoked_reason = _now(), "logout_all"
            n += 1
    return n
