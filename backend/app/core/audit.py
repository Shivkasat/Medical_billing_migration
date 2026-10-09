"""
Tenant-level AuditLog writer (port of app/core/audit.py).

Tags entries made during a Super Admin "Login as Client" support session with the real actor, so the
audit trail never shows the Owner doing something the Owner never did.
"""
from __future__ import annotations

from fastapi import Request
from sqlalchemy.orm import Session

from app.core.deps import ClientContext
from app.models.tenant import AuditLog


def get_client_ip(request: Request) -> str | None:
    """Same as Flask's request.remote_addr (behind a proxy, run uvicorn with --proxy-headers)."""
    return request.client.host if request.client else None


def log_tenant_action(db: Session, ctx: ClientContext, request: Request, action: str, details: str | None = None) -> None:
    """Call after a mutation, e.g. log_tenant_action(db, ctx, request, "product.delete", "Deleted 'X'")."""
    label = ctx.user.name
    if ctx.session.get("support_mode"):
        admin_username = ctx.session.get("acting_super_admin_username", "unknown")
        label = f"{ctx.user.name} (via Support Mode — Super Admin '{admin_username}')"

    db.add(AuditLog(
        client_id=ctx.client.id,
        user_id=ctx.user.id,
        user_label=label,
        action=action,
        details=details,
        ip_address=get_client_ip(request),
    ))
