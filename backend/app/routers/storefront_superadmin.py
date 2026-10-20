"""
Super Admin side of custom domains. A shop owner can only REQUEST a custom domain (status 'pending', never served). Only a
Super Admin activates it, after checking DNS ownership (TXT _billing-verify.<host> = token) - this is what prevents one shop
from binding somebody else's domain. Uses the sa_session cookie (path prefix /api/superadmin).

  GET  /api/superadmin/storefront/domains?status=pending
  POST /api/superadmin/storefront/domains/{id}/activate | /disable
"""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.core.audit import get_client_ip
from app.core.deps import require_superadmin
from app.database import get_db
from app.models.platform import Client, PlatformAuditLog, SuperAdmin
from app.models.storefront import StorefrontDomain

router = APIRouter(prefix="/api/superadmin/storefront", tags=["storefront-superadmin"])


def _row(d: StorefrontDomain, shop: str | None) -> dict:
    return {"id": d.id, "client_id": d.client_id, "shop_name": shop, "hostname": d.hostname, "kind": d.kind, "status": d.status,
            "verification_token": d.verification_token, "created_at": d.created_at.isoformat() if d.created_at else None}


@router.get("/domains")
def list_domains(status: str = "", admin: SuperAdmin = Depends(require_superadmin), db: Session = Depends(get_db)):
    q = db.query(StorefrontDomain, Client.shop_name).join(Client, Client.id == StorefrontDomain.client_id)
    if status in ("pending", "active", "disabled"):
        q = q.filter(StorefrontDomain.status == status)
    return {"success": True, "domains": [_row(d, n) for d, n in q.order_by(StorefrontDomain.id.desc()).limit(500).all()]}


def _set(db: Session, request: Request, admin: SuperAdmin, did: int, status: str) -> dict:
    d = db.get(StorefrontDomain, did)
    if not d:
        raise HTTPException(status_code=404, detail="Domain not found.")
    if d.kind != "custom":
        raise HTTPException(status_code=400, detail="Only custom domains are managed here.")
    d.status = status
    d.verified_at = datetime.now(timezone.utc) if status == "active" else None
    db.add(PlatformAuditLog(actor_type="super_admin", actor_id=admin.id, actor_label=admin.username, action=f"storefront.domain_{status}",
                            target_client_id=d.client_id, details=d.hostname, ip_address=get_client_ip(request)))
    db.commit()
    return {"success": True, "domain": _row(d, None)}


@router.post("/domains/{did:int}/activate")
def activate(did: int, request: Request, admin: SuperAdmin = Depends(require_superadmin), db: Session = Depends(get_db)):
    return _set(db, request, admin, did, "active")


@router.post("/domains/{did:int}/disable")
def disable(did: int, request: Request, admin: SuperAdmin = Depends(require_superadmin), db: Session = Depends(get_db)):
    return _set(db, request, admin, did, "disabled")
