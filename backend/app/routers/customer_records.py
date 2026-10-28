"""
Client portal saved-customers router - Config section, D34 (NEW feature, pattern = routers/manufacturers.py).

The OLD routers/customers.py is untouched: `GET /api/customers` (customers derived from bills) and
`GET /api/customers/{phone}/ledger` behave exactly as before. This router only ADDS:

    GET    /api/customers/merged      (any logged-in user)   saved customers + bill-made customers in ONE list
    GET    /api/customers/{id}        (any logged-in user)
    POST   /api/customers             (permission `customer.create`)
    PUT    /api/customers/{id}        (permission `customer.edit`)
    DELETE /api/customers/{id}        (permission `customer.delete`)

    <c>    = {id, name, mobile, address, notes, created_at (ISO or null)}
    get    -> {"success": true, "customer": <c>}      unknown / other shop's id -> 404 "Customer not found."
    create -> {"success": true, "id": <new id>}
    update -> {"success": true, "message": "Customer updated."}
    delete -> {"success": true, "message": "Customer deleted."}
    merged -> {"success": true, "customers": [<row>, ...]}, <row> = {id (null = bills only), source ("saved" | "bills"),
              customer_name, customer_phone, address, notes, total_bills, total_amount, total_due}   sorted by name

Rules:
  * `name` and `mobile` are required. `mobile` is stored exactly as typed (trimmed only, no reformat): bills and the ledger
    match the phone as an exact string. Unique per shop -> 400 "Customer mobile already exists.". Too long -> 400.
  * Merge key = phone. A saved customer's row folds in EVERY bill with that phone (whatever name the bill carries), so its
    totals equal that phone's ledger. The saved name wins. Bill-made customers whose phone is not saved stay as they were
    (one row per (phone, name)); rows without a phone stay separate. Same sums as GET /api/customers: refunds (negative
    sales) count in bills / amount, `total_due` only counts sales with grand_total > 0.
  * Edit does NOT rewrite sales / drafts: old bills keep the old name / phone (a changed mobile leaves them under the old
    phone, where they show up as a bill-made customer again). Delete only removes the saved row; its bills reappear as
    bill-made customers. Audit rows `customer.edit` / `customer.delete` BEFORE the single commit (D20). Create: no audit row.
"""
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import case, func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.audit import log_tenant_action
from app.core.billing import round2
from app.core.body import lenient_json
from app.core.branches import Scope, branch_scope
from app.core.deps import ClientContext, get_tenant, require_client, require_permission
from app.core.tenancy import TenantScope
from app.database import get_db
from app.models.business import Customer, Sale

router = APIRouter(prefix="/api/customers", tags=["customers"])

_DUPLICATE = "Customer mobile already exists."
_LIMITS = {"name": ("Name", 120), "mobile": ("Mobile", 20)}
_GENERIC = "Something went wrong. Please try again."


def _cust(c: Customer) -> dict:
    return {
        "id": c.id, "name": c.name, "mobile": c.mobile, "address": c.address, "notes": c.notes,
        "created_at": c.created_at.isoformat() if c.created_at else None,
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
        return None, "Customer name is required."
    mobile = _text(data, "mobile")
    if not mobile:
        return None, "Customer mobile is required."
    clean = {"name": name, "mobile": mobile, "address": _text(data, "address"), "notes": _text(data, "notes")}
    for key, (label, limit) in _LIMITS.items():
        if len(clean[key]) > limit:
            return None, f"{label} is too long (max {limit} characters)."
    return clean, None


def _mobile_taken(t: TenantScope, mobile: str, exclude_id: int = None) -> bool:
    q = t.query(Customer).filter(Customer.mobile == mobile)
    if exclude_id is not None:
        q = q.filter(Customer.id != exclude_id)
    return q.first() is not None


def _due_expr():
    return func.coalesce(func.sum(
        case((Sale.grand_total > 0, Sale.grand_total - func.coalesce(Sale.amount_paid, 0)), else_=0)
    ), 0)


@router.get("/merged")
def merged_customers(
    ctx: ClientContext = Depends(require_client),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
    scope: Scope = Depends(branch_scope),   # D40: the customer list is shared; bills / amount / due follow the chosen branch
):
    try:
        saved = t.query(Customer).all()
        saved_phones = {c.mobile for c in saved}

        # per phone, ALL bills with that phone (same sums as the ledger) - used for saved customers
        by_phone = {
            r.customer_phone: r
            for r in scope.apply(db.query(
                Sale.customer_phone,
                func.count(Sale.id).label("total_bills"),
                func.coalesce(func.sum(Sale.grand_total), 0).label("total_amount"),
                _due_expr().label("total_due"),
            )
            .filter(Sale.client_id == t.client_id, Sale.customer_phone.isnot(None), Sale.customer_phone != ""), Sale.branch_id)
            .group_by(Sale.customer_phone)
            .all()
        }
        # bill-made customers: exactly the rows of GET /api/customers
        bill_rows = (
            scope.apply(db.query(
                Sale.customer_name, Sale.customer_phone,
                func.count(Sale.id).label("total_bills"),
                func.coalesce(func.sum(Sale.grand_total), 0).label("total_amount"),
                _due_expr().label("total_due"),
            )
            .filter(Sale.client_id == t.client_id, Sale.customer_name.isnot(None), Sale.customer_name != ""), Sale.branch_id)
            .group_by(Sale.customer_phone, Sale.customer_name)
            .all()
        )

        rows = []
        for c in saved:
            s = by_phone.get(c.mobile)
            rows.append({
                "id": c.id, "source": "saved", "customer_name": c.name, "customer_phone": c.mobile,
                "address": c.address, "notes": c.notes,
                "total_bills": s.total_bills if s else 0,
                "total_amount": round2(s.total_amount) if s else 0,
                "total_due": round2(s.total_due) if s else 0,
            })
        for r in bill_rows:
            if r.customer_phone and r.customer_phone in saved_phones:
                continue   # folded into the saved customer's row
            rows.append({
                "id": None, "source": "bills", "customer_name": r.customer_name, "customer_phone": r.customer_phone,
                "address": None, "notes": None,
                "total_bills": r.total_bills, "total_amount": round2(r.total_amount), "total_due": round2(r.total_due),
            })
        rows.sort(key=lambda x: ((x["customer_name"] or "").casefold(), x["customer_phone"] or ""))
        return {"success": True, "customers": rows}
    except Exception:
        raise HTTPException(status_code=500, detail=_GENERIC)


@router.get("/{cid:int}")
def get_customer(cid: int, ctx: ClientContext = Depends(require_client), t: TenantScope = Depends(get_tenant)):
    c = t.query(Customer).filter_by(id=cid).first()
    if not c:
        raise HTTPException(status_code=404, detail="Customer not found.")
    return {"success": True, "customer": _cust(c)}


@router.post("")
def add_customer(
    data: Any = Depends(lenient_json),
    ctx: ClientContext = Depends(require_permission("customer.create")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    clean, err = _validate(_as_dict(data))
    if err:
        raise HTTPException(status_code=400, detail=err)
    if _mobile_taken(t, clean["mobile"]):
        raise HTTPException(status_code=400, detail=_DUPLICATE)
    c = t.create(Customer, **clean)
    try:
        db.commit()
    except IntegrityError:   # two requests with the same mobile at once: the unique constraint is the real guard
        db.rollback()
        raise HTTPException(status_code=400, detail=_DUPLICATE)
    return {"success": True, "id": c.id}


@router.put("/{cid:int}")
def update_customer(
    cid: int,
    request: Request,
    data: Any = Depends(lenient_json),
    ctx: ClientContext = Depends(require_permission("customer.edit")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    clean, err = _validate(_as_dict(data))   # validation FIRST, then the id lookup (same order as manufacturers)
    if err:
        raise HTTPException(status_code=400, detail=err)
    c = t.query(Customer).filter_by(id=cid).first()
    if not c:
        raise HTTPException(status_code=404, detail="Customer not found.")
    if _mobile_taken(t, clean["mobile"], exclude_id=c.id):
        raise HTTPException(status_code=400, detail=_DUPLICATE)
    old_mobile = c.mobile
    for k, v in clean.items():
        setattr(c, k, v)
    detail = f"Updated customer '{c.name}' (id={c.id})"
    if old_mobile != c.mobile:
        detail += f", mobile changed from '{old_mobile}'"
    log_tenant_action(db, ctx, request, "customer.edit", detail)   # D20 pattern: before commit
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=400, detail=_DUPLICATE)
    return {"success": True, "message": "Customer updated."}


@router.delete("/{cid:int}")
def delete_customer(
    cid: int,
    request: Request,
    ctx: ClientContext = Depends(require_permission("customer.delete")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    c = t.query(Customer).filter_by(id=cid).first()
    if not c:   # D14 style: another shop's id / no such id -> 404
        raise HTTPException(status_code=404, detail="Customer not found.")
    name, mobile = c.name, c.mobile
    db.delete(c)
    log_tenant_action(db, ctx, request, "customer.delete", f"Deleted customer '{name}' / {mobile} (id={cid})")   # before commit
    db.commit()
    return {"success": True, "message": "Customer deleted."}
