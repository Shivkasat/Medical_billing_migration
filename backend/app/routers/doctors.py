"""
Client portal doctors router - Config section, D34 (NEW feature, pattern = routers/manufacturers.py).

    GET    /api/doctors?q=     (any logged-in user - Billing type-ahead needs it)
    GET    /api/doctors/{id}   (any logged-in user)
    POST   /api/doctors        (permission `doctor.create`)
    PUT    /api/doctors/{id}   (permission `doctor.edit`)
    DELETE /api/doctors/{id}   (permission `doctor.delete`)

    <d>    = {id, name, registration_no, mobile, address, notes, created_at (ISO or null)}
    list   -> {"success": true, "doctors": [<d>, ...]}   ordered by name, optional `q` (name / registration no / mobile)
    get    -> {"success": true, "doctor": <d>}           unknown / other shop's id -> 404 "Doctor not found."
    create -> {"success": true, "id": <new id>}
    update -> {"success": true, "message": "Doctor updated."}
    delete -> {"success": true, "message": "Doctor deleted."}

Rules:
  * `name` is required. `registration_no` is optional, stored UPPER-case; blank is stored as NULL, so the unique
    constraint (per shop) only applies when it is filled -> 400 "Doctor registration number already exists.".
    Names are NOT unique (doctors share names). Too-long values are a 400 (never a silent cut, never a database 500).
  * sales.doctor_name / doctor_reg_no are plain strings (no FK): edit / delete here never touch old bills.
  * Audit rows `doctor.edit` / `doctor.delete` BEFORE the single commit (D20). Create writes no audit row.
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
from app.models.business import Doctor

router = APIRouter(prefix="/api/doctors", tags=["doctors"])

_DUPLICATE = "Doctor registration number already exists."
_LIMITS = {"name": ("Name", 200), "registration_no": ("Registration number", 40), "mobile": ("Mobile", 20)}


def _doc(d: Doctor) -> dict:
    return {
        "id": d.id, "name": d.name, "registration_no": d.registration_no, "mobile": d.mobile,
        "address": d.address, "notes": d.notes, "created_at": d.created_at.isoformat() if d.created_at else None,
    }


def _as_dict(data: Any) -> dict:
    return data if isinstance(data, dict) else {}


def _text(data: dict, key: str) -> str:
    v = data.get(key)
    return "" if v is None else str(v).strip()


def _validate(data: dict):
    """Returns (clean_fields, None) or (None, message)."""
    name = _text(data, "name")
    if not name:
        return None, "Doctor name is required."
    clean = {
        "name": name, "registration_no": _text(data, "registration_no").upper() or None,
        "mobile": _text(data, "mobile"), "address": _text(data, "address"), "notes": _text(data, "notes"),
    }
    for key, (label, limit) in _LIMITS.items():
        if clean[key] and len(clean[key]) > limit:
            return None, f"{label} is too long (max {limit} characters)."
    return clean, None


def _reg_taken(t: TenantScope, reg: str, exclude_id: int = None) -> bool:
    if not reg:
        return False
    q = t.query(Doctor).filter(Doctor.registration_no == reg)
    if exclude_id is not None:
        q = q.filter(Doctor.id != exclude_id)
    return q.first() is not None


@router.get("")
def list_doctors(
    q: str = "",
    ctx: ClientContext = Depends(require_client),
    t: TenantScope = Depends(get_tenant),
):
    q = q.strip()
    query = t.query(Doctor)
    if q:
        like = f"%{q}%"   # LIKE wildcards (% _) in q are NOT escaped - same as manufacturers / suppliers
        query = query.filter(or_(Doctor.name.ilike(like), Doctor.registration_no.ilike(like), Doctor.mobile.ilike(like)))
    rows = query.order_by(Doctor.name, Doctor.id).all()
    return {"success": True, "doctors": [_doc(d) for d in rows]}


@router.get("/{did:int}")
def get_doctor(did: int, ctx: ClientContext = Depends(require_client), t: TenantScope = Depends(get_tenant)):
    d = t.query(Doctor).filter_by(id=did).first()
    if not d:
        raise HTTPException(status_code=404, detail="Doctor not found.")
    return {"success": True, "doctor": _doc(d)}


@router.post("")
def add_doctor(
    data: Any = Depends(lenient_json),
    ctx: ClientContext = Depends(require_permission("doctor.create")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    clean, err = _validate(_as_dict(data))
    if err:
        raise HTTPException(status_code=400, detail=err)
    if _reg_taken(t, clean["registration_no"]):
        raise HTTPException(status_code=400, detail=_DUPLICATE)
    d = t.create(Doctor, **clean)
    try:
        db.commit()
    except IntegrityError:   # two requests with the same registration no at once: the unique constraint is the real guard
        db.rollback()
        raise HTTPException(status_code=400, detail=_DUPLICATE)
    return {"success": True, "id": d.id}


@router.put("/{did:int}")
def update_doctor(
    did: int,
    request: Request,
    data: Any = Depends(lenient_json),
    ctx: ClientContext = Depends(require_permission("doctor.edit")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    clean, err = _validate(_as_dict(data))   # validation FIRST, then the id lookup (same order as manufacturers)
    if err:
        raise HTTPException(status_code=400, detail=err)
    d = t.query(Doctor).filter_by(id=did).first()
    if not d:
        raise HTTPException(status_code=404, detail="Doctor not found.")
    if _reg_taken(t, clean["registration_no"], exclude_id=d.id):
        raise HTTPException(status_code=400, detail=_DUPLICATE)
    for k, v in clean.items():
        setattr(d, k, v)
    log_tenant_action(db, ctx, request, "doctor.edit", f"Updated doctor '{d.name}' (id={d.id})")   # D20 pattern: before commit
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=400, detail=_DUPLICATE)
    return {"success": True, "message": "Doctor updated."}


@router.delete("/{did:int}")
def delete_doctor(
    did: int,
    request: Request,
    ctx: ClientContext = Depends(require_permission("doctor.delete")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    d = t.query(Doctor).filter_by(id=did).first()
    if not d:   # D14 style: another shop's id / no such id -> 404
        raise HTTPException(status_code=404, detail="Doctor not found.")
    name = d.name
    db.delete(d)
    log_tenant_action(db, ctx, request, "doctor.delete", f"Deleted doctor '{name}' (id={did})")   # before commit
    db.commit()
    return {"success": True, "message": "Doctor deleted."}
