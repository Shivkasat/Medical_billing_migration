"""
Client portal suppliers router — Step 4c (port of app/client/routes.py in billing_app_full; def lines:
api_get_suppliers 474, api_get_supplier 493, api_add_supplier 506, api_update_supplier 530,
api_delete_supplier 556, helper _sup 571 — the decorators start at 473).

    GET    /api/suppliers?q=     <- Flask GET    /api/suppliers        (any logged-in user, no permission code)
    GET    /api/suppliers/{id}   <- Flask GET    /api/suppliers/<id>   (any logged-in user)
    POST   /api/suppliers        <- Flask POST   /api/suppliers        (permission `supplier.create`)
    PUT    /api/suppliers/{id}   <- Flask PUT    /api/suppliers/<id>   (permission `supplier.edit`)
    DELETE /api/suppliers/{id}   <- Flask DELETE /api/suppliers/<id>   (permission `supplier.delete`)

Response shapes are the Flask ones:
    list   -> {"success": true, "suppliers": [<supplier>, ...]}      newest id first, optional `q` search
    get    -> {"success": true, "supplier": <supplier>}              unknown / other shop's id -> 404 "Supplier not found."
    create -> {"success": true, "id": <new id>}                      empty agency_name -> 400 "Agency name is required."
    update -> {"success": true, "message": "Supplier updated."}      same 400 / 404 as above
    delete -> {"success": true, "message": "Supplier deleted."}      ALWAYS 200, even for an unknown id (Flask: `if s:` guard)
    <supplier> = {id, agency_name, contact_person, mobile, address, gst_number, notes, created_at (ISO or null)}

Decided difference from Flask (D20, see MIGRATION_TRACKER): the audit rows `supplier.edit` / `supplier.delete`
are added BEFORE the single commit. Flask called log_tenant_action() after db.session.commit() and never
committed again, so those rows were rolled back at request teardown (never stored). Flask never logged
supplier *creation*, so none is added here either (1:1) — see the tracker's open note.

Kept 1:1 on purpose: `{id:int}` in the path (Flask `<int:sid>`) so a non-numeric id is a plain 404, not a 400.

Added with the stockist ledger (2026-10-23): DELETE of a stockist that is still owed money on purchase bills (balance > 0) is refused with
400 - deleting it would drop those bills out of the ledger. A stockist with no purchase bills / no dues deletes exactly as before.

NOTE: no `from __future__ import annotations` — keeps FastAPI's dependency/annotation resolution simple.
"""
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core.audit import log_tenant_action
from app.core.body import lenient_json
from app.core.deps import ClientContext, get_tenant, require_client, require_permission
from app.core.purchase_bills import supplier_due
from app.core.tenancy import TenantScope
from app.database import get_db
from app.models.business import Supplier

router = APIRouter(prefix="/api/suppliers", tags=["suppliers"])

_SUPPLIER_FIELDS = ("contact_person", "mobile", "address", "gst_number", "notes")


def _sup(s: Supplier) -> dict:
    """Flask `_sup(s)` (routes.py L571) — the supplier JSON shape. Flask also uses it in the backup export (L1617, Step 4q)."""
    return {
        "id": s.id, "agency_name": s.agency_name, "contact_person": s.contact_person,
        "mobile": s.mobile, "address": s.address, "gst_number": s.gst_number,
        "notes": s.notes, "created_at": s.created_at.isoformat() if s.created_at else None,
    }


def _clean(data: dict, key: str) -> str:
    """Flask `(data.get(key) or "").strip()` — a non-string truthy value raises AttributeError (-> 500) like Flask."""
    return (data.get(key) or "").strip()


def _as_dict(data: Any) -> dict:
    # Flask: `request.get_json(force=True, silent=True) or {}`; a non-object body is treated as "no fields"
    # here (Flask would 500 on a list / string via `.get`) — same harmless difference as the settings router.
    return data if isinstance(data, dict) else {}


@router.get("")
def list_suppliers(
    q: str = "",
    ctx: ClientContext = Depends(require_client),
    t: TenantScope = Depends(get_tenant),
):
    q = q.strip()
    query = t.query(Supplier)
    if q:
        like = f"%{q}%"   # LIKE wildcards (% _) in q are NOT escaped — same as Flask
        query = query.filter(or_(
            Supplier.agency_name.ilike(like),
            Supplier.contact_person.ilike(like),
            Supplier.mobile.ilike(like),
        ))
    rows = query.order_by(Supplier.id.desc()).all()
    return {"success": True, "suppliers": [_sup(s) for s in rows]}


@router.get("/{sid:int}")
def get_supplier(sid: int, ctx: ClientContext = Depends(require_client), t: TenantScope = Depends(get_tenant)):
    s = t.query(Supplier).filter_by(id=sid).first()
    if not s:
        raise HTTPException(status_code=404, detail="Supplier not found.")
    return {"success": True, "supplier": _sup(s)}


@router.post("")
def add_supplier(
    data: Any = Depends(lenient_json),
    ctx: ClientContext = Depends(require_permission("supplier.create")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    data = _as_dict(data)
    name = _clean(data, "agency_name")
    if not name:
        raise HTTPException(status_code=400, detail="Agency name is required.")
    s = t.create(Supplier, agency_name=name, **{k: _clean(data, k) for k in _SUPPLIER_FIELDS})
    db.commit()
    return {"success": True, "id": s.id}


@router.put("/{sid:int}")
def update_supplier(
    sid: int,
    request: Request,
    data: Any = Depends(lenient_json),
    ctx: ClientContext = Depends(require_permission("supplier.edit")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    data = _as_dict(data)
    name = _clean(data, "agency_name")
    if not name:   # Flask checks the name BEFORE looking the supplier up: empty name + unknown id -> 400, not 404
        raise HTTPException(status_code=400, detail="Agency name is required.")
    s = t.query(Supplier).filter_by(id=sid).first()
    if not s:
        raise HTTPException(status_code=404, detail="Supplier not found.")
    s.agency_name = name
    for k in _SUPPLIER_FIELDS:
        setattr(s, k, _clean(data, k))
    log_tenant_action(db, ctx, request, "supplier.edit", f"Updated supplier '{s.agency_name}' (id={s.id})")   # D20: before commit
    db.commit()
    return {"success": True, "message": "Supplier updated."}


@router.delete("/{sid:int}")
def delete_supplier(
    sid: int,
    request: Request,
    ctx: ClientContext = Depends(require_permission("supplier.delete")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    s = t.query(Supplier).filter_by(id=sid).first()
    if s:   # Flask: an unknown / other shop's id is a silent no-op that still answers 200 (no audit row)
        due = supplier_due(t, s.id)
        if due > 0:
            raise HTTPException(status_code=400, detail=f"This stockist still has Rs. {due} unpaid on purchase bills. Record the payments in Ledger first.")
        name = s.agency_name
        db.delete(s)
        log_tenant_action(db, ctx, request, "supplier.delete", f"Deleted supplier '{name}' (id={sid})")   # D20: before commit
        db.commit()
    return {"success": True, "message": "Supplier deleted."}
