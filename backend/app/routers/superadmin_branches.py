"""
Super Admin view / administration of a client's branches — NEW (D37). Cookie `sa_session` (path prefix /api/superadmin).

    GET  /api/superadmin/clients/{id}/branches                       branches + limit + counts (read-only overview)
    PUT  /api/superadmin/clients/{id}/branch-limit                   {"max_branches": 5 | null}  null = follow the plan
    POST /api/superadmin/clients/{id}/branches/{bid}/activate        (limit enforced)
    POST /api/superadmin/clients/{id}/branches/{bid}/deactivate      (not the default branch)

The Super Admin does NOT create branches or touch branch stock / bills here: the owner creates branches (within the limit
the Super Admin sets), the Super Admin inspects and can switch a branch on / off. Every action writes a PlatformAuditLog
row BEFORE the commit. Auth (403) is decided before the id (404).
"""
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.audit import get_client_ip
from app.core.body import lenient_json
from app.core.branches import active_branch_count, branch_dict, branch_limit
from app.core.deps import require_superadmin
from app.database import get_db
from app.models.branch import Branch, UserBranch
from app.models.business import Sale
from app.models.platform import Client, PlatformAuditLog, SuperAdmin

router = APIRouter(prefix="/api/superadmin", tags=["superadmin"])

MAX_BRANCH_LIMIT = 1000


def _client_or_404(db: Session, client_id: int) -> Client:
    c = db.get(Client, client_id) if 0 < client_id < 2**31 else None
    if c is None:
        raise HTTPException(status_code=404, detail="Client not found.")
    return c


def _branch_or_404(db: Session, client: Client, bid: int) -> Branch:
    b = db.query(Branch).filter_by(id=bid, client_id=client.id).first() if 0 < bid < 2**31 else None
    if b is None:
        raise HTTPException(status_code=404, detail="Branch not found.")
    return b


def _log(db: Session, request: Request, admin: SuperAdmin, action: str, client_id: int, details: str) -> None:
    db.add(PlatformAuditLog(actor_type="super_admin", actor_id=admin.id, actor_label=admin.username, action=action,
                            target_client_id=client_id, details=details, ip_address=get_client_ip(request)))


def _overview(db: Session, client: Client) -> dict:
    users = dict(db.query(UserBranch.branch_id, func.count(UserBranch.id)).filter_by(client_id=client.id)
                 .group_by(UserBranch.branch_id).all())
    bills = dict(db.query(Sale.branch_id, func.count(Sale.id)).filter(Sale.client_id == client.id, Sale.branch_id.isnot(None))
                 .group_by(Sale.branch_id).all())
    rows = db.query(Branch).filter_by(client_id=client.id).order_by(Branch.is_default.desc(), Branch.name.asc(), Branch.id.asc()).all()
    out = []
    for b in rows:
        d = branch_dict(b, user_count=int(users.get(b.id, 0)))
        d["bill_count"] = int(bills.get(b.id, 0))
        out.append(d)
    return {
        "success": True,
        "client": {"id": client.id, "shop_name": client.shop_name, "status": client.status},
        "branches": out,
        "limit": {"used": active_branch_count(db, client.id), "max": branch_limit(client),
                  "override": client.max_branches, "plan_max": client.plan.max_branches if client.plan else 1},
        "total_branches": len(out),
        "active_branches": sum(1 for b in out if b["status"] == "active"),
    }


@router.get("/clients/{client_id:int}/branches")
def client_branches(client_id: int, admin: SuperAdmin = Depends(require_superadmin), db: Session = Depends(get_db)):
    return _overview(db, _client_or_404(db, client_id))


@router.put("/clients/{client_id:int}/branch-limit")
def set_branch_limit(client_id: int, request: Request, data: Any = Depends(lenient_json),
                     admin: SuperAdmin = Depends(require_superadmin), db: Session = Depends(get_db)):
    client = _client_or_404(db, client_id)
    data = data if isinstance(data, dict) else {}
    if "max_branches" not in data:
        raise HTTPException(status_code=400, detail="max_branches is required (a number, or null to follow the plan).")
    raw = data["max_branches"]
    if raw is None:
        new = None
    elif isinstance(raw, bool) or not isinstance(raw, int) or not (1 <= raw <= MAX_BRANCH_LIMIT):
        raise HTTPException(status_code=400, detail=f"max_branches must be a whole number from 1 to {MAX_BRANCH_LIMIT}, or null.")
    else:
        new = raw
    active = active_branch_count(db, client.id)
    effective = new if new is not None else max(int(client.plan.max_branches or 1), 1)
    if effective < active:
        raise HTTPException(status_code=400, detail=f"The client already has {active} active branches. Deactivate some first.")
    old = client.max_branches
    client.max_branches = new
    _log(db, request, admin, "client.branch_limit", client.id,
         f"Branch limit for {client.shop_name}: {old if old is not None else 'plan'} -> {new if new is not None else 'plan'}")
    db.commit()
    return {"success": True, "message": "Branch limit updated.", **_overview(db, client)}


@router.post("/clients/{client_id:int}/branches/{bid:int}/activate")
def activate(client_id: int, bid: int, request: Request, admin: SuperAdmin = Depends(require_superadmin),
             db: Session = Depends(get_db)):
    client = _client_or_404(db, client_id)
    b = _branch_or_404(db, client, bid)
    if b.status != "active":
        db.query(Client).filter_by(id=client.id).with_for_update().first()
        if active_branch_count(db, client.id) >= branch_limit(client):
            db.rollback()
            raise HTTPException(status_code=403, detail=f"Branch limit ({branch_limit(client)}) reached. Raise the limit first.")
        b.status = "active"
        _log(db, request, admin, "branch.activate", client.id, f"Activated branch '{b.name}' ({b.code}) of {client.shop_name}")
        db.commit()
    return {"success": True, "message": f"Branch '{b.name}' is active.", **_overview(db, client)}


@router.post("/clients/{client_id:int}/branches/{bid:int}/deactivate")
def deactivate(client_id: int, bid: int, request: Request, admin: SuperAdmin = Depends(require_superadmin),
               db: Session = Depends(get_db)):
    client = _client_or_404(db, client_id)
    b = _branch_or_404(db, client, bid)
    if b.is_default:
        raise HTTPException(status_code=400, detail="The default branch cannot be deactivated.")
    if b.status != "inactive":
        b.status = "inactive"
        _log(db, request, admin, "branch.deactivate", client.id, f"Deactivated branch '{b.name}' ({b.code}) of {client.shop_name}")
        db.commit()
    return {"success": True, "message": f"Branch '{b.name}' deactivated. Its history is kept.", **_overview(db, client)}
