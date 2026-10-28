"""
Client draft (held) bills — Step 4n (Flask routes.py L1693-L1731 + `_draft` L1726).

  GET    /api/drafts          (login only)
  POST   /api/drafts          (billing.create)
  DELETE /api/drafts/{did}    (billing.delete)

Kept 1:1: `items` is stored as a JSON string and not validated (any JSON value is stored; GET returns `[]` for a blank string);
DELETE of an unknown / other shop's id = silent `{"success": true}` with no audit row; non-string label / customer fields = 500.
Changed vs Flask: **D20** the `billing.delete` audit row is added before the commit (Flask: after -> lost).
"""
import json

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.core.audit import log_tenant_action
from app.core.body import lenient_json
from app.core.branches import Scope, active_branch, branch_scope, can_access_branch
from app.models.branch import Branch
from app.core.deps import ClientContext, get_tenant, require_client, require_permission
from app.core.tenancy import TenantScope
from app.database import get_db
from app.models.business import DraftBill

router = APIRouter(prefix="/api", tags=["drafts"])

_GENERIC = "Something went wrong. Please try again."


def _draft(r: DraftBill) -> dict:
    return {
        "id": r.id, "label": r.label,
        "customer_name": r.customer_name, "customer_phone": r.customer_phone,
        "items": json.loads(r.items_json or "[]"), "notes": r.notes,
        "created_at": r.created_at.isoformat() if r.created_at else None,
    }


@router.get("/drafts")
def list_drafts(
    ctx: ClientContext = Depends(require_client),
    t: TenantScope = Depends(get_tenant),
    scope: Scope = Depends(branch_scope),   # D40: held bills belong to the branch they were saved in
):
    try:
        rows = scope.apply(t.query(DraftBill), DraftBill.branch_id).order_by(DraftBill.id.desc()).all()
        return {"success": True, "drafts": [_draft(r) for r in rows]}
    except Exception:
        raise HTTPException(status_code=500, detail=_GENERIC)


@router.post("/drafts")
def save_draft(
    data=Depends(lenient_json),
    ctx: ClientContext = Depends(require_permission("billing.create")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
    branch: Branch = Depends(active_branch),
):
    try:
        d = t.create(
            DraftBill,
            branch_id=branch.id,
            label=(data.get("label") or "Draft").strip(),
            customer_name=(data.get("customer_name") or "").strip(),
            customer_phone=(data.get("customer_phone") or "").strip(),
            items_json=json.dumps(data.get("items") or []),
            notes=(data.get("notes") or "").strip(),
        )
        db.commit()
        return {"success": True, "id": d.id}
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail=_GENERIC)


@router.delete("/drafts/{did:int}")
def delete_draft(
    did: int,
    request: Request,
    ctx: ClientContext = Depends(require_permission("billing.delete")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    try:
        d = t.query(DraftBill).filter_by(id=did).first()
        if d and can_access_branch(db, ctx, d.branch_id):
            db.delete(d)
            log_tenant_action(db, ctx, request, "billing.delete", f"Deleted draft bill (id={did})")   # D20
            db.commit()
        return {"success": True}
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail=_GENERIC)
