"""
FastAPI dependencies that protect the three portals (port of app/core/decorators.py and the
client blueprint's before_request guard).

Each dependency:
  1. Confirms the session is tagged for ITS portal (core/auth.py).
  2. Loads the relevant DB row.
  3. Raises 403 "Access Denied" — never a redirect to another portal — so a client can't tell the
     super-admin / sales portals exist. (Errors reach the browser as {"success": false, "error": ...}.)

    @router.get("/api/products")
    def list_products(ctx: ClientContext = Depends(require_permission("inventory.view"))): ...
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from fastapi import BackgroundTasks, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.config import settings
from app.core import auth, device_sessions
from app.core.session import SessionData
from app.core.tenancy import TenantScope
from app.database import get_db
from app.models.platform import Client, SalesExecutive, SuperAdmin
from app.models.tenant import TenantUser

WRITE_METHODS = ("POST", "PUT", "DELETE", "PATCH")
DENIED = "Access Denied"


def get_session(request: Request) -> SessionData:
    session = getattr(request.state, "session", None)
    if session is None:   # session_middleware not installed — fail closed
        raise HTTPException(status_code=403, detail=DENIED)
    return session


def require_superadmin(session: SessionData = Depends(get_session), db: Session = Depends(get_db)) -> SuperAdmin:
    if not auth.session_belongs_to(session, auth.PORTAL_SUPERADMIN):
        raise HTTPException(status_code=403, detail=DENIED)
    admin_id = session.get("super_admin_id")
    admin = db.get(SuperAdmin, admin_id) if admin_id is not None else None
    if not admin or not admin.is_active:
        raise HTTPException(status_code=403, detail=DENIED)
    auth.touch_session(session)
    return admin


def require_sales_exec(session: SessionData = Depends(get_session), db: Session = Depends(get_db)) -> SalesExecutive:
    if not auth.session_belongs_to(session, auth.PORTAL_SALES):
        raise HTTPException(status_code=403, detail=DENIED)
    exec_id = session.get("sales_exec_id")
    exec_ = db.get(SalesExecutive, exec_id) if exec_id is not None else None
    if not exec_ or not exec_.is_active:
        raise HTTPException(status_code=403, detail=DENIED)
    auth.touch_session(session)
    return exec_


@dataclass
class ClientContext:
    user: TenantUser
    client: Client
    session: SessionData


def require_client(
    request: Request, session: SessionData = Depends(get_session), db: Session = Depends(get_db), background_tasks: BackgroundTasks = None
) -> ClientContext:
    """
    Protects every Client Portal endpoint (Owner/Manager/Cashier/Worker). Same order of checks as the
    Flask before_request guard: portal -> active user -> tenant match -> force-logout -> read-only
    block for expired / suspended tenants on write methods -> touch.
    """
    if not auth.session_belongs_to(session, auth.PORTAL_CLIENT):
        raise HTTPException(status_code=403, detail=DENIED)

    user_id = session.get("tenant_user_id")
    user = db.get(TenantUser, user_id) if user_id is not None else None
    if not user or user.status != "active":
        raise HTTPException(status_code=403, detail=DENIED)
    if user.client_id != session.get("client_id"):
        # Defensive: the user's tenant must match the tenant stored in the session exactly.
        raise HTTPException(status_code=403, detail=DENIED)

    client = user.client

    # Super Admin "Force Logout": sessions created before Client.force_logout_after are dead even
    # though the signed cookie is still valid.
    force_logout_after = client.force_logout_after
    login_at = auth._parse(session.get("login_at"))
    if force_logout_after and login_at:
        if force_logout_after.tzinfo is None:
            force_logout_after = force_logout_after.replace(tzinfo=timezone.utc)
        if login_at < force_logout_after:
            auth.end_session(session)
            raise HTTPException(status_code=403, detail=DENIED)

    # Cloud/LAN client sessions require a live server-side row, even with a valid cookie signature.
    if not device_sessions.is_live(db, session, client.id, user.id, tasks=background_tasks):
        auth.end_session(session)
        raise HTTPException(status_code=403, detail=DENIED)

    # Expired / suspended tenant = read-only (checked live on every write).
    if request.method in WRITE_METHODS and ((not settings.is_desktop and client.is_expired) or client.status == "suspended"):
        raise HTTPException(status_code=403, detail="Subscription expired or account suspended. Read-only mode.")
    # Desktop installs (S3b): the signed licence decides too (expiry, offline grace, revoked, clock rollback). Cloud never enters this branch.
    if request.method in WRITE_METHODS and settings.is_desktop:
        from app.licensing.gate import write_block_reason

        reason = write_block_reason(client.client_code)
        if reason:
            raise HTTPException(status_code=403, detail=reason)

    auth.touch_session(session)
    return ClientContext(user=user, client=client, session=session)


def require_permission(code: str):
    """Dependency factory — checks the dynamic permission catalog (Owner always passes)."""

    def dependency(ctx: ClientContext = Depends(require_client)) -> ClientContext:
        if not ctx.user.has_permission(code):
            raise HTTPException(status_code=403, detail=f"Missing permission: {code}")
        return ctx

    return dependency


def get_tenant(ctx: ClientContext = Depends(require_client), db: Session = Depends(get_db)) -> TenantScope:
    return TenantScope(db, ctx.client.id)
