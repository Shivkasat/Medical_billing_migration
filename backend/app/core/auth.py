"""
Authentication core shared by all three portals (port of app/core/auth.py).

Session isolation — how it works:
  1. Every session is tagged with session["portal"]: "superadmin" | "sales" | "client"
  2. Each portal's dependency (core/deps.py) checks BOTH that the relevant id key is present AND
     that session["portal"] matches. Portal-tag mismatch -> treated as not logged in.
  3. Different cookie name per portal (core/session.py), so the browser doesn't even attach the
     wrong portal's cookie.
  4. Idle timeout: every authenticated request stamps session["last_active"]; requests are
     rejected after settings.session_timeout_seconds (30 min) of inactivity.
  5. Absolute timeout: sessions also die settings.session_lifetime_seconds (8 h) after login_at.
     (DIFFERENCE vs Flask: there the 8 h cookie lifetime was re-issued on every request, so it was
     effectively sliding. Decision D1 says "8-hr absolute", so it is now truly absolute.)
"""
from __future__ import annotations

from datetime import datetime, timezone

import bcrypt

from app.config import settings
from app.core.session import SessionData

PORTAL_SUPERADMIN = "superadmin"
PORTAL_SALES = "sales"
PORTAL_CLIENT = "client"


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ── Password hashing ─────────────────────────────────────────────────────────
# bcrypt only looks at the first 72 bytes. bcrypt >= 5 raises on longer input instead of silently
# truncating, so truncate here explicitly (same effective behaviour as the old hashes).

def _pw_bytes(plain: str) -> bytes:
    return (plain or "").encode("utf-8")[:72]


def hash_password(plain: str) -> str:
    return bcrypt.hashpw(_pw_bytes(plain), bcrypt.gensalt(rounds=12)).decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    if not hashed:
        return False
    try:
        return bcrypt.checkpw(_pw_bytes(plain), hashed.encode("utf-8"))
    except ValueError:   # malformed hash in the DB must mean "no", never a 500
        return False


# ── Session writers ───────────────────────────────────────────────────────────

def _start(session: SessionData, portal: str, **ids) -> None:
    session.clear()
    now = _now().isoformat()
    session["portal"] = portal
    for key, value in ids.items():
        session[key] = value
    session["last_active"] = now
    session["login_at"] = now   # absolute-timeout anchor; for clients also the force-logout check


def start_superadmin_session(session: SessionData, super_admin_id: int) -> None:
    _start(session, PORTAL_SUPERADMIN, super_admin_id=super_admin_id)


def start_sales_session(session: SessionData, sales_exec_id: int) -> None:
    _start(session, PORTAL_SALES, sales_exec_id=sales_exec_id)


def start_client_session(session: SessionData, tenant_user_id: int, client_id: int) -> None:
    _start(session, PORTAL_CLIENT, tenant_user_id=tenant_user_id, client_id=client_id)


def end_session(session: SessionData) -> None:
    session.clear()


# ── Session guards ────────────────────────────────────────────────────────────

def current_portal(session: SessionData):
    return session.get("portal")


def _parse(value) -> datetime | None:
    try:
        dt = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def is_session_expired(session: SessionData) -> bool:
    last = _parse(session.get("last_active"))
    login = _parse(session.get("login_at"))
    if last is None or login is None:
        return True
    now = _now()
    if (now - last).total_seconds() > settings.session_timeout_seconds:
        return True
    return (now - login).total_seconds() > settings.session_lifetime_seconds


def touch_session(session: SessionData) -> None:
    session["last_active"] = _now().isoformat()


def session_belongs_to(session: SessionData, expected_portal: str) -> bool:
    """
    The single check every dependency relies on. False unless the session is explicitly tagged
    for this exact portal AND not expired. An expired session is wiped.
    """
    if current_portal(session) != expected_portal:
        return False
    if is_session_expired(session):
        end_session(session)
        return False
    return True
