"""
Client audit-log page as JSON — Step 4r (Flask `audit_logs`, app/client/routes.py L332-L344 in billing_app_full).

    GET /api/audit-logs   <- Flask GET /audit-logs   (HTML page -> JSON, **D26**)

Owner only (`TenantUser.is_owner`, NOT a permission code — Flask checked `g.current_user.is_owner`, so a role
holding every permission still cannot read it). Everyone else gets 403 "Only the shop owner can view audit logs."
(Flask flashed the same sentence and redirected to `/`). Not logged in / inactive / force-logout = the usual 403
"Access Denied". GET, so it works for an expired / suspended shop too (read-only mode only blocks writes).

Response: {"success": true, "logs": [{id, created_at (ISO or null), user_label, action, details, ip_address}, ...]}
Newest id first, **last 200 only** (Flask `.order_by(id.desc()).limit(200)`, no paging / filters). `user_label` /
`details` / `ip_address` may be null (the template rendered "—" / ""; the React screen does the same).
"""
from fastapi import APIRouter, Depends, HTTPException

from app.core.branches import Scope, branch_scope
from app.core.deps import ClientContext, get_tenant, require_client
from app.core.tenancy import TenantScope
from app.models.tenant import AuditLog

router = APIRouter(prefix="/api", tags=["audit-logs"])

AUDIT_LOG_LIMIT = 200   # Flask `.limit(200)`


def _log(a: AuditLog) -> dict:
    return {
        "id": a.id,
        "created_at": a.created_at.isoformat() if a.created_at else None,
        "user_label": a.user_label,
        "action": a.action,
        "details": a.details,
        "ip_address": a.ip_address,
    }


@router.get("/audit-logs")
def list_audit_logs(ctx: ClientContext = Depends(require_client), t: TenantScope = Depends(get_tenant),
                    scope: Scope = Depends(branch_scope)):
    if not ctx.user.is_owner:
        raise HTTPException(status_code=403, detail="Only the shop owner can view audit logs.")
    # D40: the selector narrows the activity history; untagged rows (older ones, shop-level actions) show for "All" / the default branch
    rows = scope.apply(t.query(AuditLog), AuditLog.branch_id).order_by(AuditLog.id.desc()).limit(AUDIT_LOG_LIMIT).all()
    return {"success": True, "logs": [_log(a) for a in rows]}
