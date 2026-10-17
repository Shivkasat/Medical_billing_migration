"""
Client portal manufacturers router - Config section, B2 (NEW feature, no Flask original; pattern = routers/suppliers.py).

    GET    /api/manufacturers?q=     (any logged-in user, no permission code - like products / suppliers lists)
    GET    /api/manufacturers/{id}   (any logged-in user)
    POST   /api/manufacturers        (permission `inventory.add`)
    PUT    /api/manufacturers/{id}   (permission `inventory.edit`)
    DELETE /api/manufacturers/{id}   (permission `inventory.delete`)

Response shapes follow suppliers:
    list   -> {"success": true, "manufacturers": [<m>, ...]}   ordered by code (it feeds dropdowns), optional `q`
    get    -> {"success": true, "manufacturer": <m>}           unknown / other shop's id -> 404 "Manufacturer not found."
    create -> {"success": true, "id": <new id>}
    update -> {"success": true, "message": "Manufacturer updated."}
    delete -> {"success": true, "message": "Manufacturer deleted."}   unknown / other shop's id -> 404 (D14 style)
    <m> = {id, code, name, contact_person, mobile, address, gst_number, notes, created_at (ISO or null)}

Rules (Config plan F1 / F2 / Q4):
  * `code` and `name` are required; `code` is stored UPPER-case and is unique per shop (case-insensitive because it is
    always stored upper) -> 400 "Manufacturer code already exists.".
  * Too-long values are a 400 (never a silent cut, never a database 500).
  * Editing the code is allowed. It does NOT rewrite products.mfg_code / purchases.mfg_code (plain strings, no FK):
    old bills keep the old code. The UI warns about it.
  * Delete only removes the lookup row; products / purchases that carry the code are untouched.
  * Audit rows `manufacturer.edit` / `manufacturer.delete` are added BEFORE the single commit (D20 pattern). Create writes
    no audit row (same as suppliers / products).

NOTE: no `from __future__ import annotations` - keeps FastAPI's dependency/annotation resolution simple.
"""
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.audit import log_tenant_action
from app.core.body import lenient_json
from app.core.deps import ClientContext, get_tenant, require_client, require_permission
from app.core.tenancy import TenantScope
from app.database import get_db
from app.models.business import Manufacturer

router = APIRouter(prefix="/api/manufacturers", tags=["manufacturers"])

_DUPLICATE = "Manufacturer code already exists."

# field -> (label for the error message, max length) - must match the column sizes in models/business.py
_LIMITS = {
    "code": ("Code", 40), "name": ("Name", 200), "contact_person": ("Contact person", 120),
    "mobile": ("Mobile", 20), "gst_number": ("GST number", 30),
}
_OPTIONAL = ("contact_person", "mobile", "address", "gst_number", "notes")


def _man(m: Manufacturer) -> dict:
    return {
        "id": m.id, "code": m.code, "name": m.name, "contact_person": m.contact_person,
        "mobile": m.mobile, "address": m.address, "gst_number": m.gst_number,
        "notes": m.notes, "created_at": m.created_at.isoformat() if m.created_at else None,
    }


def _as_dict(data: Any) -> dict:
    return data if isinstance(data, dict) else {}


def _text(data: dict, key: str) -> str:
    v = data.get(key)
    return "" if v is None else str(v).strip()


def _validate(data: dict):
    """Returns (clean_fields, None) or (None, message)."""
    code = _text(data, "code").upper()
    if not code:
        return None, "Manufacturer code is required."
    name = _text(data, "name")
    if not name:
        return None, "Manufacturer name is required."
    clean = {"code": code, "name": name, **{k: _text(data, k) for k in _OPTIONAL}}
    for key, (label, limit) in _LIMITS.items():
        if len(clean[key]) > limit:
            return None, f"{label} is too long (max {limit} characters)."
    return clean, None


def _code_taken(t: TenantScope, code: str, exclude_id: int = None) -> bool:
    q = t.query(Manufacturer).filter(Manufacturer.code == code)
    if exclude_id is not None:
        q = q.filter(Manufacturer.id != exclude_id)
    return q.first() is not None


@router.get("")
def list_manufacturers(
    q: str = "",
    ctx: ClientContext = Depends(require_client),
    t: TenantScope = Depends(get_tenant),
):
    q = q.strip()
    query = t.query(Manufacturer)
    if q:
        like = f"%{q}%"   # LIKE wildcards (% _) in q are NOT escaped - same as suppliers / products
        query = query.filter(or_(
            Manufacturer.code.ilike(like), Manufacturer.name.ilike(like), Manufacturer.contact_person.ilike(like),
        ))
    rows = query.order_by(Manufacturer.code, Manufacturer.id).all()
    return {"success": True, "manufacturers": [_man(m) for m in rows]}


@router.get("/{mid:int}")
def get_manufacturer(mid: int, ctx: ClientContext = Depends(require_client), t: TenantScope = Depends(get_tenant)):
    m = t.query(Manufacturer).filter_by(id=mid).first()
    if not m:
        raise HTTPException(status_code=404, detail="Manufacturer not found.")
    return {"success": True, "manufacturer": _man(m)}


@router.post("")
def add_manufacturer(
    data: Any = Depends(lenient_json),
    ctx: ClientContext = Depends(require_permission("inventory.add")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    clean, err = _validate(_as_dict(data))
    if err:
        raise HTTPException(status_code=400, detail=err)
    if _code_taken(t, clean["code"]):
        raise HTTPException(status_code=400, detail=_DUPLICATE)
    m = t.create(Manufacturer, **clean)
    try:
        db.commit()
    except IntegrityError:   # two requests with the same code at once: the unique constraint is the real guard
        db.rollback()
        raise HTTPException(status_code=400, detail=_DUPLICATE)
    return {"success": True, "id": m.id}


@router.put("/{mid:int}")
def update_manufacturer(
    mid: int,
    request: Request,
    data: Any = Depends(lenient_json),
    ctx: ClientContext = Depends(require_permission("inventory.edit")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    clean, err = _validate(_as_dict(data))   # validation FIRST, then the id lookup (same order as suppliers / products)
    if err:
        raise HTTPException(status_code=400, detail=err)
    m = t.query(Manufacturer).filter_by(id=mid).first()
    if not m:
        raise HTTPException(status_code=404, detail="Manufacturer not found.")
    if _code_taken(t, clean["code"], exclude_id=m.id):
        raise HTTPException(status_code=400, detail=_DUPLICATE)
    old_code = m.code
    for k, v in clean.items():
        setattr(m, k, v)
    detail = f"Updated manufacturer '{m.code}' (id={m.id})"
    if old_code != m.code:
        detail += f", code changed from '{old_code}'"
    log_tenant_action(db, ctx, request, "manufacturer.edit", detail)   # D20 pattern: before commit
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=400, detail=_DUPLICATE)
    return {"success": True, "message": "Manufacturer updated."}


@router.delete("/{mid:int}")
def delete_manufacturer(
    mid: int,
    request: Request,
    ctx: ClientContext = Depends(require_permission("inventory.delete")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    m = t.query(Manufacturer).filter_by(id=mid).first()
    if not m:   # D14 style: another shop's id / no such id -> 404, does not reveal whether it exists elsewhere
        raise HTTPException(status_code=404, detail="Manufacturer not found.")
    code = m.code
    db.delete(m)
    log_tenant_action(db, ctx, request, "manufacturer.delete", f"Deleted manufacturer '{code}' (id={mid})")   # before commit
    db.commit()
    return {"success": True, "message": "Manufacturer deleted."}
