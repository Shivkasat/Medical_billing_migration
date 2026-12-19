"""
Client portal auth router — Step 4a (port of app/client/routes.py: login 207, consume_support_token 235,
logout 260 in billing_app_full).

    POST /api/auth/login                      <- Flask  POST /login            (form + HTML redirect -> JSON, D10)
    GET  /api/auth/support-handoff/{token}    <- Flask  GET  /support-handoff/<token>
    GET  /api/auth/logout                     <- Flask  GET  /logout
    GET  /api/auth/me                         <- NEW (D24): Flask had no endpoint; index() (routes.py L351) injected the same four
                                                 values into the HTML template (permission_codes, is_owner, current_user_name,
                                                 current_role_name) — the React app needs them as JSON.

All three live outside the /api/superadmin and /api/sales-exec prefixes, so core/session.py picks the
`client_session` cookie for them (that is what makes support-mode handoff land in the right cookie).

NOTE: no `from __future__ import annotations` in this file on purpose — slowapi's decorator wraps the
endpoint, and FastAPI must be able to resolve the real parameter types from the wrapped signature.
"""
import secrets
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.config import settings
from app.core import auth as core_auth
from app.core import device_sessions
from app.core.audit import get_client_ip
from app.core.deps import DENIED, ClientContext, get_session, require_client
from app.core.ratelimit import limiter
from app.core.session import SessionData
from app.database import get_db
from app.models.platform import ReturnHandoff, SupportHandoff
from app.models.tenant import AuditLog, TenantUser

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _now() -> datetime:
    return datetime.now(timezone.utc)


class LoginBody(BaseModel):
    # Optional + empty-string fallback on purpose: Flask did `(request.form.get("username") or "").strip()`,
    # so a missing / empty field was a plain "Access Denied" (403), never a validation error.
    username: Optional[str] = None
    password: Optional[str] = None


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

    # Usernames are only unique PER SHOP — two shops can both have "manager1".
    # Check the password against every active candidate with that username (same as Flask).
    candidates = db.query(TenantUser).filter_by(username=username, status="active").all()
    user = next((u for u in candidates if core_auth.verify_password(password, u.password_hash)), None)

    # Same message for "no such user" and "wrong password" — prevents username enumeration.
    if not user:
        raise HTTPException(status_code=403, detail=DENIED)

    core_auth.start_client_session(session, user.id, user.client_id)
    device_sessions.register(db, request, session, user)      # LAN Server only (no-op elsewhere): makes this PC's session listable / revocable
    db.add(AuditLog(
        client_id=user.client_id, user_id=user.id, user_label=user.name,
        action="user.login", ip_address=get_client_ip(request),
    ))
    user.last_login_at = _now()
    db.commit()
    return {"success": True}


@router.get("/support-handoff/{token}")
def consume_support_token(
    token: str,
    request: Request,
    db: Session = Depends(get_db),
    session: SessionData = Depends(get_session),
):
    """Browser navigation target of Super Admin "Login as Client": one-time, 60-second token."""
    handoff = db.query(SupportHandoff).filter_by(token=token).first()
    if not handoff or handoff.used_at is not None or handoff.is_expired:
        raise HTTPException(status_code=403, detail="This support link is invalid or has expired.")

    handoff.used_at = _now()
    db.add(AuditLog(
        client_id=handoff.client_id,
        user_id=handoff.tenant_user_id,
        user_label=f"Super Admin '{handoff.acting_super_admin_username}' (Support Mode)",
        action="user.login_support_mode",
        details=f"Entered via support handoff by super admin id={handoff.acting_super_admin_id}",
        ip_address=get_client_ip(request),
    ))
    core_auth.start_client_session(session, handoff.tenant_user_id, handoff.client_id)
    user = db.get(TenantUser, handoff.tenant_user_id)
    device_sessions.register(db, request, session, user)
    session["support_mode"] = True
    session["acting_super_admin_id"] = handoff.acting_super_admin_id
    session["acting_super_admin_username"] = handoff.acting_super_admin_username
    db.commit()
    return RedirectResponse("/", status_code=302)   # Flask: redirect(url_for("client.index"))


@router.get("/logout")
def logout(
    request: Request,
    ctx: ClientContext = Depends(require_client),   # Flask guard: not logged in -> 403 (even for /logout)
    db: Session = Depends(get_db),
):
    session = ctx.session
    was_support_mode = session.get("support_mode")
    acting_admin_id = session.get("acting_super_admin_id")
    acting_admin_user = session.get("acting_super_admin_username")

    label = (
        f"Super Admin '{acting_admin_user}' (Support Mode)"
        if was_support_mode else ctx.user.name
    )
    db.add(AuditLog(
        client_id=ctx.client.id, user_id=ctx.user.id, user_label=label,
        action="user.logout_support_mode" if was_support_mode else "user.logout",
        ip_address=get_client_ip(request),
    ))

    # Support mode: hand the Super Admin a one-time token to get back into their own portal.
    # (Flask redirected the browser to superadmin.consume_return_token; the JSON API returns the
    #  token instead — the SPA navigates the browser to GET /api/superadmin/support-return/{token}, Step 6b-2.)
    return_token = None
    if was_support_mode and acting_admin_id:
        return_token = secrets.token_urlsafe(32)
        db.add(ReturnHandoff(token=return_token, super_admin_id=acting_admin_id))

    device_sessions.end_current(db, session, "logout")
    db.commit()
    core_auth.end_session(session)
    return {"success": True, "return_token": return_token}


@router.get("/me")
def me(response: Response, ctx: ClientContext = Depends(require_client)):
    """
    D24 — "who am I" for the SPA. Same four values Flask `index()` (routes.py L351) rendered into index.html:
    permission_codes (sorted; owners get the single wildcard "*"), is_owner, name, role name.
    Not logged in / inactive / force-logged-out -> 403 `Access Denied` via require_client (like every client route).
    """
    user = ctx.user
    # A cache namespace, not an authentication credential. Stable across this
    # user's re-login so uncertain writes can be retried with their original key.
    response.headers["X-Medverse-Write-Scope"] = f"{ctx.client.id}:{user.id}"
    return {
        "success": True,
        "user": {
            "name": user.name,
            "role_name": user.role.name,
            "is_owner": bool(user.is_owner),
            "permission_codes": sorted(user.permission_codes),
        },
    }
