"""
Client portal products router — Step 4d (port of app/client/routes.py in billing_app_full; def lines:
_validate_product 581, _prod 618, api_get_products 635, api_get_product 654, api_get_product_by_barcode 666,
api_generate_barcode 678, api_add_product 684, api_update_product 701, api_delete_product 723, helper
generate_barcode 63 — the route decorators sit one line above each def, 634 ... 721).

    GET    /api/products?q=               <- Flask GET    /api/products                  (any logged-in user, no permission code)
    GET    /api/products/{id}             <- Flask GET    /api/products/<int:pid>        (any logged-in user)
    GET    /api/products/barcode/{code}   <- Flask GET    /api/products/barcode/<barcode> (any logged-in user)
    GET    /api/products/generate-barcode <- Flask GET    /api/products/generate-barcode (any logged-in user)
    POST   /api/products                  <- Flask POST   /api/products                  (permission `inventory.add`)
    PUT    /api/products/{id}             <- Flask PUT    /api/products/<int:pid>        (permission `inventory.edit`)
    DELETE /api/products/{id}             <- Flask DELETE /api/products/<int:pid>        (permission `inventory.delete`)

Response shapes are the Flask ones:
    list     -> {"success": true, "products": [<product>, ...]}     newest id first, optional `q` search
    get      -> {"success": true, "product": <product>}             unknown / other shop's id -> 404 "Product not found."
    barcode  -> {"success": true, "product": <product>}             no match in THIS shop -> 404 "No product with that barcode."
    generate -> {"success": true, "barcode": "BC" + 10 digits}      random, NOT checked for uniqueness (same as Flask)
    create   -> {"success": true, "id": <new id>}                   validation error -> 400 {"error": <message>}
    update   -> {"success": true, "message": "Product updated."}    same 400 / 404 as above (validation FIRST, then the id lookup)
    delete   -> {"success": true, "message": "Product deleted."}    unknown / other shop's id -> 404 (see D14 below)

Decided differences from Flask (see MIGRATION_TRACKER):
  * D14 (decided 2026-10-10): DELETE of an id that is not in THIS shop (another shop's id, or no such id) answers
    404 {"error": "Product not found."}. Flask answered 200 {"message": "Product deleted."} and deleted nothing
    (`if p:` guard) — the legacy test test_b_cannot_edit_or_delete_a_product_by_guessing_its_id expects 404.
  * D20: the `inventory.edit` / `inventory.delete` audit rows are added BEFORE the single commit. Flask called
    log_tenant_action() after db.session.commit() and never committed again, so those rows were rolled back at
    request teardown (never stored).

Kept 1:1 on purpose (D22, default — see tracker): product CREATE writes no audit row (Flask never logged it, K17);
`stock_qty` is saved straight on the product WITHOUT creating a `product_batches` row; `supplier_id` must belong to the shop; `low_stock_threshold` 0 / blank becomes 5 (`int(x or 5)`); PUT does not touch
latest_batch_no / latest_expiry_date, and hsn_code / pack_size / mfg_code only when the body carries them (B3 below); non-finite prices and negative/out-of-range GST are rejected;
`{pid:int}` in the path (Flask `<int:pid>`) so a non-numeric id is a plain 404, not a 400.

Config section B3 (NEW, not in Flask - see MIGRATION_TRACKER / config_plan):
  * POST / PUT now also ACCEPT `pack_size` / `mfg_code` / `hsn_code` (a medicine's defaults). They are applied only when the
    key is PRESENT in the body (blank string / null clears the column) and never go through `_validate_product`, so the
    legacy PUT that does not send them (Inventory page) still leaves them alone and POST without them still stores NULL.
    Lengths are cut to 40 / 40 / 20 like purchases/bulk. `mfg_code` is stored as typed (stripped), NOT upper-cased.
  * Medicine name unique per shop, case-insensitive after trimming -> 400 "Medicine already exists." Checked on CREATE
    and on a RENAME that changes the name (ignoring case); a PUT that keeps the name never fails because of an old duplicate.
    There is NO database constraint (old duplicate rows stay) and purchases/bulk is untouched (it matches by name).
  * POST /api/products/import-codes (permission `inventory.add`): turns the distinct non-blank `mfg_code` values of this
    shop's products + purchases into `manufacturers` rows (code UPPER, name = code); codes that already exist are skipped.

NOTE: no `from __future__ import annotations` — keeps FastAPI's dependency/annotation resolution simple.
"""
import random
import math
import string
from typing import Any, Optional

from app.core import branch_stock as bs
from app.core.stock_lock import lock_shop_for_stock
from app.core.branches import Scope, active_branch, branch_scope
from app.models.branch import Branch
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.core.audit import log_tenant_action
from app.core.body import lenient_json
from app.core.purchase_bills import require_supplier
from app.core.deps import ClientContext, get_tenant, require_client, require_permission
from app.core.shop import LOW_STOCK_THRESHOLD
from app.core.tenancy import TenantScope
from app.database import get_db
from app.models.business import Manufacturer, Product, Purchase

router = APIRouter(prefix="/api/products", tags=["products"])


def generate_barcode() -> str:
    """Flask `generate_barcode()` (routes.py L63): "BC" + 10 random digits. No uniqueness check (same as Flask)."""
    return "BC" + "".join(random.choices(string.digits, k=10))


def _as_dict(data: Any) -> dict:
    # Flask: `request.get_json(force=True, silent=True) or {}`; a non-object body is treated as "no fields"
    # here (Flask would 500 on a list / string via `.get`) — same harmless difference as settings / suppliers.
    return data if isinstance(data, dict) else {}


def _validate_product(data: dict):
    """Flask `_validate_product` (routes.py L581) — copied statement by statement. Returns (clean_fields, None) or (None, message)."""
    name = (data.get("name") or "").strip()   # a non-string truthy value raises AttributeError -> generic 500, like Flask
    if not name:
        return None, "Product name is required."
    try:
        purchase_price      = float(data.get("purchase_price") or 0)
        selling_price       = float(data.get("selling_price") or 0)
        stock_qty           = int(data.get("stock_qty") or 0)
        warranty_months     = int(data.get("warranty_months") or 0)
        gst_percent         = float(data.get("gst_percent") or 0)
        low_stock_threshold = int(data.get("low_stock_threshold") or LOW_STOCK_THRESHOLD)
    except (ValueError, TypeError):
        return None, "Numeric fields must be valid numbers."
    if purchase_price < 0 or selling_price < 0 or stock_qty < 0:
        return None, "Price and stock cannot be negative."
    if not all(math.isfinite(x) for x in (purchase_price, selling_price, gst_percent)) or not 0 <= gst_percent <= 100:
        return None, "Prices and GST must be finite, non-negative numbers; GST cannot exceed 100%."
    supplier_id = data.get("supplier_id")
    if supplier_id:
        try:
            supplier_id = int(supplier_id)
        except (ValueError, TypeError):
            supplier_id = None
    return {
        "name": name,
        "brand": (data.get("brand") or "").strip(),
        "category": (data.get("category") or "").strip(),
        "imei": (data.get("imei") or "").strip(),
        "barcode": (data.get("barcode") or "").strip(),
        "warranty_months": warranty_months,
        "purchase_price": purchase_price,
        "selling_price": selling_price,
        "stock_qty": stock_qty,
        "gst_percent": gst_percent,
        "low_stock_threshold": low_stock_threshold,
        "supplier_id": supplier_id,
    }, None


# Config B3: a medicine's default pack / manufacturer / HSN. field -> max length (same cuts as purchases/bulk).
_MEDICAL_FIELDS = {"pack_size": 40, "mfg_code": 40, "hsn_code": 20, "shelf_location": 80}
_EXISTS = "Medicine already exists."


def _medical_fields(data: dict) -> dict:
    """Only the keys that are present in the body (see module docstring). Blank / null -> None (clears the column)."""
    out = {}
    for key, limit in _MEDICAL_FIELDS.items():
        if key in data:
            v = data.get(key)
            v = "" if v is None else str(v).strip()[:limit]
            out[key] = v or None
    if "tablets_per_strip" in data:
        raw = str(data["tablets_per_strip"] or "").strip()
        if raw and (len(raw) > 3 or not raw.isdecimal() or not 1 <= int(raw) <= 999):
            raise HTTPException(status_code=400, detail="Tablets per strip must be a whole number between 1 and 999.")
        out["tablets_per_strip"] = int(raw) if raw else None
    return out


def _norm_name(name: str) -> str:
    return (name or "").strip().lower()


def _name_taken(t: TenantScope, name: str) -> bool:
    """Another row of THIS shop with the same name (trimmed, case-insensitive)."""
    return t.query(Product).filter(func.lower(func.trim(Product.name)) == _norm_name(name)).first() is not None


def _prod(p: Product) -> dict:
    """Flask `_prod(p)` (routes.py L618) — the product JSON shape (also needed by later steps: sales, backup export)."""
    return {
        "id": p.id, "name": p.name, "brand": p.brand, "category": p.category,
        "imei": p.imei, "barcode": p.barcode, "warranty_months": p.warranty_months,
        "purchase_price": p.purchase_price, "selling_price": p.selling_price,
        "stock_qty": p.stock_qty, "gst_percent": p.gst_percent,
        "low_stock_threshold": p.low_stock_threshold, "supplier_id": p.supplier_id,
        "created_at": p.created_at.isoformat() if p.created_at else None,
        # Flask used getattr(p, "...", None) here; the five medical columns exist on the model, so plain attributes are identical.
        "hsn_code": p.hsn_code,
        "pack_size": p.pack_size,
        "shelf_location": p.shelf_location,
        "tablets_per_strip": p.tablets_per_strip,
        "mfg_code": p.mfg_code,
        "latest_batch_no": p.latest_batch_no,
        "latest_expiry_date": p.latest_expiry_date.isoformat() if p.latest_expiry_date else None,
    }


@router.get("")
def list_products(
    q: str = "",
    ctx: ClientContext = Depends(require_client),
    t: TenantScope = Depends(get_tenant),
    scope: Scope = Depends(branch_scope),   # D39: stock_qty = the chosen branch's (all branches only for the owner)
):
    q = q.strip()
    query = t.query(Product)
    if q:
        like = f"%{q}%"   # LIKE wildcards (% _) in q are NOT escaped — same as Flask
        query = query.filter(or_(
            Product.name.ilike(like), Product.brand.ilike(like),
            Product.category.ilike(like), Product.imei.ilike(like), Product.shelf_location.ilike(like),
            Product.barcode.ilike(like),
        ))
    rows = query.order_by(Product.id.desc()).all()
    out = [_prod(p) for p in rows]
    if scope.ids is not None:
        m = bs.scope_qty(t.db, t.client_id, scope, [p.id for p in rows])
        for p, d in zip(rows, out):
            d["stock_qty"] = m.get(p.id, 0)
    return {"success": True, "products": out}


# Static paths are declared before `/{pid:int}`; they cannot clash anyway because `:int` only matches digits.
@router.get("/generate-barcode")
def api_generate_barcode(ctx: ClientContext = Depends(require_client)):
    return {"success": True, "barcode": generate_barcode()}


@router.get("/barcode/{barcode}")
def get_product_by_barcode(barcode: str, ctx: ClientContext = Depends(require_client), t: TenantScope = Depends(get_tenant)):
    # Two shops may reuse the same barcode value, so the lookup is tenant-scoped (model comment in business.py).
    p = t.query(Product).filter_by(barcode=barcode).first()
    if not p:
        raise HTTPException(status_code=404, detail="No product with that barcode.")
    return {"success": True, "product": _prod(p)}


@router.get("/{pid:int}")
def get_product(pid: int, ctx: ClientContext = Depends(require_client), t: TenantScope = Depends(get_tenant),
                scope: Scope = Depends(branch_scope)):
    p = t.query(Product).filter_by(id=pid).first()
    if not p:
        raise HTTPException(status_code=404, detail="Product not found.")
    d = _prod(p)
    if scope.ids is not None:
        d["stock_qty"] = bs.scope_qty(t.db, t.client_id, scope, [p.id]).get(p.id, 0)
    return {"success": True, "product": d}


@router.post("/import-codes")
def import_manufacturer_codes(
    ctx: ClientContext = Depends(require_permission("inventory.add")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    """Config F7: seed the manufacturers list from the codes already used on this shop's products / purchases."""
    seen = {}
    for model in (Product, Purchase):
        for (raw,) in t.query(model).with_entities(model.mfg_code).filter(model.mfg_code.isnot(None)).distinct().all():
            code = (raw or "").strip().upper()[:40]
            if code:
                seen.setdefault(code, None)
    existing = {c for (c,) in t.query(Manufacturer).with_entities(Manufacturer.code).all()}
    created = sorted(c for c in seen if c not in existing)
    for code in created:
        t.create(Manufacturer, code=code, name=code)
    db.commit()
    return {"success": True, "created": len(created), "skipped": len(seen) - len(created), "codes": created}


@router.post("")
def add_product(
    data: Any = Depends(lenient_json),
    ctx: ClientContext = Depends(require_permission("inventory.add")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
    branch: Branch = Depends(active_branch),   # D38: opening stock goes to the caller's branch
):
    data = _as_dict(data)
    clean, err = _validate_product(data)
    if err:
        raise HTTPException(status_code=400, detail=err)
    require_supplier(t, clean["supplier_id"], needed=False)
    if _name_taken(t, clean["name"]):   # Config B3: new medicine names are unique per shop (old duplicates are left alone)
        raise HTTPException(status_code=400, detail=_EXISTS)
    opening = clean.pop("stock_qty", 0)
    p = t.create(Product, **clean, stock_qty=0, **_medical_fields(data))
    if opening:
        db.flush()
        bs.change(db, t.client_id, p, branch.id, opening)
    db.commit()   # no audit row: Flask never logged product creation (K17) — kept 1:1 (D22)
    return {"success": True, "id": p.id}


@router.put("/{pid:int}")
def update_product(
    pid: int,
    request: Request,
    data: Any = Depends(lenient_json),
    ctx: ClientContext = Depends(require_permission("inventory.edit")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
    scope: Scope = Depends(branch_scope),   # D39: the stock_qty sent is THIS branch's stock
):
    data = _as_dict(data)
    clean, err = _validate_product(data)   # Flask validates BEFORE the id lookup: invalid body + unknown id -> 400, not 404
    if err:
        raise HTTPException(status_code=400, detail=err)
    require_supplier(t, clean["supplier_id"], needed=False)
    lock_shop_for_stock(db, t.client_id)   # All modes: stock is applied as a difference under the shop lock
    p = t.query(Product).filter_by(id=pid).first()
    if not p:
        raise HTTPException(status_code=404, detail="Product not found.")
    # Config B3: only a RENAME is checked (a different name once trimmed + lower-cased), so an old duplicate row can still be edited.
    if _norm_name(clean["name"]) != _norm_name(p.name) and _name_taken(t, clean["name"]):
        raise HTTPException(status_code=400, detail=_EXISTS)
    new_qty = clean.pop("stock_qty")
    for k, v in clean.items():
        setattr(p, k, v)
    branch_id = scope.write_id
    if branch_id is None:   # "All branches" view: the sent number is the shop total, which has no single branch to land in
        if new_qty != (p.stock_qty or 0):
            raise HTTPException(status_code=400, detail="Choose a specific branch to change stock.")
    else:
        cur = bs.available(db, t.client_id, p, branch_id)
        if new_qty != cur:
            bs.change(db, t.client_id, p, branch_id, new_qty - cur)
    for k, v in _medical_fields(data).items():   # only keys present in the body; Inventory's PUT sends none -> untouched
        setattr(p, k, v)
    log_tenant_action(db, ctx, request, "inventory.edit", f"Updated product '{p.name}' (id={p.id})")   # D20: before commit
    db.commit()
    return {"success": True, "message": "Product updated."}


@router.delete("/{pid:int}")
def delete_product(
    pid: int,
    request: Request,
    ctx: ClientContext = Depends(require_permission("inventory.delete")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    p = t.query(Product).filter_by(id=pid).first()
    if not p:   # D14: Flask answered a silent 200 here; an id outside this shop is now 404 (does not reveal whether it exists elsewhere)
        raise HTTPException(status_code=404, detail="Product not found.")
    name = p.name
    bs.drop_product_rows(db, t.client_id, [p.id])
    db.delete(p)
    log_tenant_action(db, ctx, request, "inventory.delete", f"Deleted product '{name}' (id={pid})")   # D20: before commit
    db.commit()
    return {"success": True, "message": "Product deleted."}
