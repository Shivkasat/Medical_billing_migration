"""
Client-side branch management — `/api/branches` (NEW; D37, branches phase 1).

    GET  /api/branches                      login        branches the caller may use (+ limit info for the owner)
    GET  /api/branches/{id}                 login        one branch (403 if not allowed to the caller)
    POST /api/branches                      OWNER only   create (plan / Super Admin limit enforced)
    PUT  /api/branches/{id}                 OWNER only   edit name / address / phone (code never changes)
    POST /api/branches/{id}/activate        OWNER only   (limit enforced again)
    POST /api/branches/{id}/deactivate      OWNER only   (not the default branch)
    POST /api/branches/{id}/make-default    OWNER only   (branch must be active)
    GET  /api/branches/{id}/users           OWNER only   assigned user ids + all non-owner users of the shop
    PUT  /api/branches/{id}/users           OWNER only   replace the assignment list  {"user_ids": [..]}
    GET  /api/branches/{id}/summary         login        sales count / total (today, this month, all time) of the branch

Owner = `TenantUser.is_owner` (not a permission code), so a Manager or Cashier can never create a branch, and creating a
branch never changes anyone's role. Every query is tenant-scoped; a branch of another shop is a 403 / 404 like any other
foreign id. Branches are never deleted. Audit rows are written BEFORE the commit (D20).
"""
import re
from datetime import date, datetime, time, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.audit import log_tenant_action
from app.core.body import lenient_json
from app.core.branches import (
    allowed_branch_ids, allowed_branches, branch_dict, branch_limit, active_branch_count, ensure_default_branch,
)
from app.core.deps import DENIED, ClientContext, get_tenant, require_client
from app.core.tenancy import TenantScope
from app.database import get_db
from app.models.branch import Branch, UserBranch
from app.models.business import Sale
from app.models.tenant import TenantUser

router = APIRouter(prefix="/api/branches", tags=["branches"])

_CODE_RE = re.compile(r"^[A-Z0-9][A-Z0-9_-]{0,19}$")
_TOO_MANY = "Your branch limit ({max}) is reached. Ask ShivBilling support to raise it."


def require_owner(ctx: ClientContext = Depends(require_client)) -> ClientContext:
    if not ctx.user.is_owner:
        raise HTTPException(status_code=403, detail="Only the shop owner can manage branches.")
    return ctx


def _dict(data: Any) -> dict:
    return data if isinstance(data, dict) else {}


def _text(data: dict, key: str, maxlen: int, label: str, *, required: bool = False) -> str | None:
    v = data.get(key)
    if v is None or v == "":
        if required:
            raise HTTPException(status_code=400, detail=f"{label} is required.")
        return None
    if not isinstance(v, str):
        raise HTTPException(status_code=400, detail=f"{label} must be text.")
    v = v.strip()
    if required and not v:
        raise HTTPException(status_code=400, detail=f"{label} is required.")
    if len(v) > maxlen:
        raise HTTPException(status_code=400, detail=f"{label} is too long (max {maxlen} characters).")
    return v or None


def _get_or_404(t: TenantScope, bid: int) -> Branch:
    b = t.query(Branch).filter_by(id=bid).first() if 0 < bid < 2**31 else None
    if not b:
        raise HTTPException(status_code=404, detail="Branch not found.")
    return b


def _require_visible(db: Session, ctx: ClientContext, b: Branch) -> None:
    if b.id not in allowed_branch_ids(db, ctx.user):
        raise HTTPException(status_code=403, detail=DENIED)


def _user_counts(db: Session, client_id: int) -> dict[int, int]:
    rows = (db.query(UserBranch.branch_id, func.count(UserBranch.id))
            .filter(UserBranch.client_id == client_id).group_by(UserBranch.branch_id).all())
    return {bid: n for bid, n in rows}


@router.get("")
def list_branches(ctx: ClientContext = Depends(require_client), db: Session = Depends(get_db)):
    before = db.query(Branch.id).filter_by(client_id=ctx.client.id).count()
    visible = allowed_branches(db, ctx.user, include_inactive=ctx.user.is_owner)
    if before == 0:
        db.commit()   # persists the lazily created default branch of a shop that predates migration 0014
    counts = _user_counts(db, ctx.client.id) if ctx.user.is_owner else {}
    out = {
        "success": True,
        "branches": [branch_dict(b, user_count=counts.get(b.id, 0) if ctx.user.is_owner else None) for b in visible],
        "default_branch_id": next((b.id for b in visible if b.is_default), None),
    }
    if ctx.user.is_owner:
        out["limit"] = {"used": active_branch_count(db, ctx.client.id), "max": branch_limit(ctx.client)}
    return out


@router.post("")
def create_branch(
    request: Request,
    data: Any = Depends(lenient_json),
    ctx: ClientContext = Depends(require_owner),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    data = _dict(data)
    name = _text(data, "name", 120, "Branch name", required=True)
    code = (_text(data, "code", 20, "Branch code", required=True) or "").upper()
    if not _CODE_RE.match(code):
        raise HTTPException(status_code=400, detail="Branch code may only use letters, digits, '-' and '_'.")
    address = _text(data, "address", 2000, "Address")
    phone = _text(data, "phone", 20, "Phone")

    ensure_default_branch(db, ctx.client.id)
    # Serialise concurrent creates for this shop (no-op on SQLite) so two requests cannot both pass the limit check.
    from app.models.platform import Client
    db.query(Client).filter_by(id=ctx.client.id).with_for_update().first()
    if active_branch_count(db, ctx.client.id) >= branch_limit(ctx.client):
        db.rollback()
        raise HTTPException(status_code=403, detail=_TOO_MANY.format(max=branch_limit(ctx.client)))
    if t.query(Branch).filter(func.lower(Branch.name) == name.lower()).first():
        db.rollback()
        raise HTTPException(status_code=409, detail="A branch with that name already exists.")
    if t.query(Branch).filter_by(code=code).first():
        db.rollback()
        raise HTTPException(status_code=409, detail="A branch with that code already exists.")

    b = t.create(Branch, name=name, code=code, address=address, phone=phone, status="active", is_default=False)
    db.flush()
    log_tenant_action(db, ctx, request, "branch.create", f"Created branch '{name}' ({code})")
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="A branch with that name or code already exists.")
    return {"success": True, "id": b.id, "message": f"Branch '{name}' created.", "branch": branch_dict(b)}


@router.get("/stock-check")
def stock_check(ctx: ClientContext = Depends(require_owner), db: Session = Depends(get_db)):
    """Products whose branch quantities do not add up to the shop total. Should always be an empty list."""
    from app.core import branch_stock as bs
    return {"success": True, "mismatches": bs.mismatches(db, ctx.client.id)}


@router.get("/{bid:int}")
def get_branch(bid: int, ctx: ClientContext = Depends(require_client), t: TenantScope = Depends(get_tenant),
               db: Session = Depends(get_db)):
    b = _get_or_404(t, bid)
    _require_visible(db, ctx, b)
    return {"success": True, "branch": branch_dict(b)}


@router.put("/{bid:int}")
def update_branch(
    bid: int,
    request: Request,
    data: Any = Depends(lenient_json),
    ctx: ClientContext = Depends(require_owner),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    data = _dict(data)
    b = _get_or_404(t, bid)
    name = _text(data, "name", 120, "Branch name", required=True)
    other = t.query(Branch).filter(func.lower(Branch.name) == name.lower(), Branch.id != b.id).first()
    if other:
        raise HTTPException(status_code=409, detail="A branch with that name already exists.")
    b.name = name
    b.address = _text(data, "address", 2000, "Address")
    b.phone = _text(data, "phone", 20, "Phone")
    log_tenant_action(db, ctx, request, "branch.edit", f"Edited branch '{b.name}' ({b.code})")
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="A branch with that name already exists.")
    return {"success": True, "message": "Branch updated.", "branch": branch_dict(b)}


@router.post("/{bid:int}/activate")
def activate_branch(bid: int, request: Request, ctx: ClientContext = Depends(require_owner),
                    t: TenantScope = Depends(get_tenant), db: Session = Depends(get_db)):
    b = _get_or_404(t, bid)
    if b.status != "active":
        from app.models.platform import Client
        db.query(Client).filter_by(id=ctx.client.id).with_for_update().first()
        if active_branch_count(db, ctx.client.id) >= branch_limit(ctx.client):
            db.rollback()
            raise HTTPException(status_code=403, detail=_TOO_MANY.format(max=branch_limit(ctx.client)))
        b.status = "active"
        log_tenant_action(db, ctx, request, "branch.activate", f"Activated branch '{b.name}' ({b.code})")
        db.commit()
    return {"success": True, "message": f"Branch '{b.name}' is active.", "branch": branch_dict(b)}


@router.post("/{bid:int}/deactivate")
def deactivate_branch(bid: int, request: Request, ctx: ClientContext = Depends(require_owner),
                      t: TenantScope = Depends(get_tenant), db: Session = Depends(get_db)):
    b = _get_or_404(t, bid)
    if b.is_default:
        raise HTTPException(status_code=400, detail="The default branch cannot be deactivated. Make another branch the default first.")
    if b.status != "inactive":
        b.status = "inactive"
        log_tenant_action(db, ctx, request, "branch.deactivate", f"Deactivated branch '{b.name}' ({b.code}); history is kept")
        db.commit()
    return {"success": True, "message": f"Branch '{b.name}' deactivated. Its history is kept.", "branch": branch_dict(b)}


@router.post("/{bid:int}/make-default")
def make_default(bid: int, request: Request, ctx: ClientContext = Depends(require_owner),
                 t: TenantScope = Depends(get_tenant), db: Session = Depends(get_db)):
    b = _get_or_404(t, bid)
    if b.status != "active":
        raise HTTPException(status_code=400, detail="Only an active branch can be the default.")
    if not b.is_default:
        t.query(Branch).filter(Branch.is_default.is_(True)).update({Branch.is_default: False}, synchronize_session=False)
        b.is_default = True
        log_tenant_action(db, ctx, request, "branch.make_default", f"Default branch is now '{b.name}' ({b.code})")
        db.commit()
    return {"success": True, "message": f"'{b.name}' is now the default branch.", "branch": branch_dict(b)}


@router.get("/{bid:int}/users")
def branch_users(bid: int, ctx: ClientContext = Depends(require_owner), t: TenantScope = Depends(get_tenant)):
    b = _get_or_404(t, bid)
    assigned = {r.user_id for r in t.query(UserBranch).filter_by(branch_id=b.id).all()}
    users = t.query(TenantUser).filter_by(is_owner=False).order_by(TenantUser.name.asc(), TenantUser.id.asc()).all()
    return {
        "success": True,
        "assigned_user_ids": sorted(assigned),
        "users": [{"id": u.id, "name": u.name, "username": u.username, "status": u.status, "assigned": u.id in assigned}
                  for u in users],
    }


@router.put("/{bid:int}/users")
def set_branch_users(
    bid: int,
    request: Request,
    data: Any = Depends(lenient_json),
    ctx: ClientContext = Depends(require_owner),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    data = _dict(data)
    b = _get_or_404(t, bid)
    raw = data.get("user_ids")
    if not isinstance(raw, list) or any(isinstance(x, bool) or not isinstance(x, int) for x in raw):
        raise HTTPException(status_code=400, detail="user_ids must be a list of user ids.")
    wanted = set(raw)
    valid = {u.id for u in t.query(TenantUser).filter(TenantUser.id.in_(wanted or [0]), TenantUser.is_owner.is_(False)).all()}
    if wanted - valid:   # also catches another shop's user ids
        raise HTTPException(status_code=400, detail="One or more users are invalid.")
    current = {r.user_id: r for r in t.query(UserBranch).filter_by(branch_id=b.id).all()}
    for uid, row in current.items():
        if uid not in wanted:
            db.delete(row)
    for uid in wanted - set(current):
        t.create(UserBranch, user_id=uid, branch_id=b.id)
    log_tenant_action(db, ctx, request, "branch.assign_users", f"Branch '{b.name}': {len(wanted)} user(s) assigned")
    db.commit()
    return {"success": True, "message": "Branch users updated.", "assigned_user_ids": sorted(wanted)}


@router.get("/{bid:int}/summary")
def branch_summary(bid: int, ctx: ClientContext = Depends(require_client), t: TenantScope = Depends(get_tenant),
                   db: Session = Depends(get_db)):
    b = _get_or_404(t, bid)
    _require_visible(db, ctx, b)
    today = date.today()
    day_start = datetime.combine(today, time.min, tzinfo=timezone.utc)
    month_start = datetime.combine(today.replace(day=1), time.min, tzinfo=timezone.utc)

    def agg(since=None):
        q = t.query(Sale).filter(Sale.branch_id == b.id)
        if since is not None:
            q = q.filter(Sale.sale_date >= since)
        n, total = q.with_entities(func.count(Sale.id), func.coalesce(func.sum(Sale.grand_total), 0)).one()
        return {"bills": int(n or 0), "total": round(float(total or 0), 2)}

    return {"success": True, "branch": branch_dict(b), "today": agg(day_start), "month": agg(month_start), "all_time": agg()}
