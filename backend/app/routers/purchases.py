"""
Client portal purchases router — Step 4e (port of app/client/routes.py in billing_app_full; def lines:
api_get_purchases 741, api_add_purchase 752, api_add_purchase_bulk 832, _purch 1047 — the route decorators sit
one line above each def: 740, 750, 830 — helper get_or_create_batch 88 now lives in core/batches.py).

    GET  /api/purchases        <- Flask GET  /api/purchases        (any logged-in user, no permission code)
    POST /api/purchases        <- Flask POST /api/purchases        (permission `purchase.create`)
    POST /api/purchases/bulk   <- Flask POST /api/purchases/bulk   (permission `purchase.create`)

Response shapes are the Flask ones:
    list   -> {"success": true, "purchases": [<purchase>, ...]}                newest id first (no filters, no paging)
    create -> {"success": true, "id": <purchase id>, "message": "Purchase saved & stock updated."}
              400 "Select a product." / "Quantity must be > 0."   404 "Product not found."
    bulk   -> {"success": true, "saved": [...], "new_products": <n>, "message": "<n> item(s) saved & stock updated."}
              400 "No items to save." / "Too many items in one batch (max 200)." / "Invalid date." /
              "Item <n>: malformed item." / "Item <n>: product name is required." /
              "Item <n> (<name>): quantity/cost must be numbers." / "... quantity must be > 0." /
              "... quantity looks unrealistic." / "... cost cannot be negative."

What a purchase does (Flask, copied): one `purchases` row + one `product_batches` row created or topped up
(`core/batches.py:get_or_create_batch`) + `products.stock_qty` increased (single: by `quantity`; bulk: by
`quantity + free_qty`) + product `latest_batch_no` / `latest_expiry_date` / `hsn_code` (and, bulk only, `pack_size`,
`mfg_code`, `purchase_price`) refreshed. Bulk may also CREATE a product (no `product_id` and no case-insensitive name
match in THIS shop). The bulk request is all-or-nothing: any 400 (or crash) after earlier items were staged saves nothing,
because the session is closed without a commit (database.get_db) — same as Flask's session teardown.

Decided difference from Flask (see MIGRATION_TRACKER):
  * D20: the single purchase's `purchase.create` audit row is added BEFORE the commit. Flask called log_tenant_action()
    after db.session.commit() (L822) and never committed again, so that row was rolled back (never stored).

Kept 1:1 on purpose (D23, default — see tracker): bulk purchase writes NO audit row and neither does the product it may
create (K17 pattern); `supplier_id` is not checked against the shop's own suppliers (K24 pattern); no row lock on the
product / batch, so `stock_qty` is a plain read-modify-write (K26); single purchase has no upper bound on quantity
(bulk caps at 100000); a bad `date` is a 500 on the single route but a 400 "Invalid date." on bulk; single parses the
expiry as ISO only, bulk also accepts `MM/YY`; a non-numeric `product_id` / `quantity` / `purchase_cost` / `gst_percent`
/ `mrp` on the single route is a generic 500 (not a 400); a non-string text field is a 500; negative single
`purchase_cost` is accepted; a non-object body is treated as `{}` (Flask would 500) — the same harmless difference as
settings / suppliers / products.

Payment fields (2026-10-23, stockist ledger, core/purchase_bills.py): the bulk body may also carry `payment_mode` (Cash / UPI / Card /
Bank Transfer / Cheque / Split / Due), `payment_splits` [{mode, amount}] and `bill_total` (the form's Net Payable). Then ONE
`purchase_bills` header + its `purchase_payments` rows are created in the same transaction and every saved line gets `bill_id`
(response adds `bill_id`). Without `payment_mode` nothing changes: lines only, no header. `GET /api/purchases` takes optional
`date_from` / `date_to` (bill date, inclusive) and every row now carries `bill_id`.

NOTE: no `from __future__ import annotations` — keeps FastAPI's dependency/annotation resolution simple.
"""
from calendar import monthrange
from datetime import date
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.stock_lock import lock_shop_for_stock
from app.core.audit import log_tenant_action
from app.core.batches import get_or_create_batch
from app.core.branches import Scope, active_branch, branch_scope, ensure_default_branch
from app.core import branch_stock as bs
from app.models.branch import Branch
from app.core.body import lenient_json
from app.core.deps import ClientContext, get_tenant, require_client, require_permission
from app.core.purchase_bills import create_bill, lines_total, parse_payment, pick_total, require_supplier
from app.core.shop import LOW_STOCK_THRESHOLD
from app.core.tenancy import TenantScope
from app.database import get_db
from app.models.business import Product, Purchase

router = APIRouter(prefix="/api/purchases", tags=["purchases"])


def round2(n) -> float:
    """Flask `round2` (routes.py L59)."""
    return round(float(n or 0), 2)


def _as_dict(data: Any) -> dict:
    # Flask: `request.get_json(force=True, silent=True) or {}`; a non-object body is treated as "no fields" here
    # (Flask would 500 on a list / string via `.get`) — same harmless difference as settings / suppliers / products.
    return data if isinstance(data, dict) else {}


def _purch(r: Purchase) -> dict:
    """Flask `_purch(r)` (routes.py L1047) — the purchase JSON shape (also needed later by backup export, Step 4q)."""
    return {
        "id": r.id, "product_id": r.product_id, "product_name": r.product_name,
        "quantity": r.quantity, "purchase_cost": r.purchase_cost,
        "supplier_id": r.supplier_id,
        "date": r.date.isoformat() if r.date else None,
        "notes": r.notes,
        "created_at": r.created_at.isoformat() if r.created_at else None,
        # Flask used getattr(r, "...", None) for these; the columns exist on the model, so plain attributes are identical.
        "batch_no": r.batch_no,
        "expiry_date": r.expiry_date.isoformat() if r.expiry_date else None,
        "hsn_code": r.hsn_code,
        "pack_size": r.pack_size,
        "mfg_code": r.mfg_code,
        "free_qty": r.free_qty or 0,
        "discount_percent": r.discount_percent or 0,
        "gst_percent": r.gst_percent or 0,
        "mrp": r.mrp,
        "supplier_invoice_no": r.supplier_invoice_no,
        "bill_id": r.bill_id,
    }


def _num(raw: dict, key: str, cast=float, default=0):
    """Flask's inner `_num(key, cast, default)` of api_add_purchase_bulk (L897-L904): missing / "" -> default; unparsable -> default."""
    v = raw.get(key)
    if v is None or v == "":
        return default
    try:
        return cast(v)
    except (ValueError, TypeError):
        return default


def _parse_bulk_expiry(expiry_raw: str):
    """Flask bulk expiry parsing (L914-L932): ISO `YYYY-MM-DD`, or `MM/YY` (last day of that month); unparsable -> None
    (an unparsable expiry never fails the batch)."""
    expiry_date = None
    if expiry_raw:
        try:
            # Accept ISO (YYYY-MM-DD) or MM/YY (common on pharma bills)
            if len(expiry_raw) <= 7 and "/" in expiry_raw:
                mm, yy = expiry_raw.split("/")
                yy = int(yy)
                yy += 2000 if yy < 100 else 0
                mm = int(mm)
                # last day of that month
                last_day = monthrange(yy, mm)[1]
                expiry_date = date(yy, mm, last_day)
            else:
                expiry_date = date.fromisoformat(expiry_raw)
        except (ValueError, TypeError):
            expiry_date = None  # don't fail the whole batch over an unparsable expiry
    return expiry_date


@router.get("")
def list_purchases(
    date_from: Optional[date] = None,   # bill date (`purchases.date`), inclusive; omitted = no lower bound
    date_to: Optional[date] = None,     # bill date, inclusive; omitted = no upper bound
    ctx: ClientContext = Depends(require_client),
    t: TenantScope = Depends(get_tenant),
    scope: Scope = Depends(branch_scope),   # D39: the chosen branch (staff: only theirs; owner: all or one)
):
    if date_from and date_to and date_from > date_to:
        raise HTTPException(status_code=400, detail="'From' date must not be after 'To' date.")
    query = t.query(Purchase)
    query = scope.apply(query, Purchase.branch_id)
    if date_from:
        query = query.filter(Purchase.date >= date_from)
    if date_to:
        query = query.filter(Purchase.date <= date_to)
    rows = query.order_by(Purchase.id.desc()).all()
    return {"success": True, "purchases": [_purch(r) for r in rows]}


@router.post("")
def add_purchase(
    request: Request,
    data: Any = Depends(lenient_json),
    ctx: ClientContext = Depends(require_permission("purchase.create")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
    branch: Branch = Depends(active_branch),   # D38: stock lands in the caller's active branch
):
    data = _as_dict(data)
    # int() / float() below are NOT wrapped: Flask's blanket `except Exception` turned a bad value into a generic 500
    # (here: the app-wide unhandled-exception handler gives the same body) and nothing was saved.
    product_id = int(data.get("product_id") or 0)
    quantity = int(data.get("quantity") or 0)
    if not product_id:
        raise HTTPException(status_code=400, detail="Select a product.")
    if quantity <= 0:
        raise HTTPException(status_code=400, detail="Quantity must be > 0.")

    lock_shop_for_stock(db, t.client_id)   # S4c: desktop modes only, same lock as billing (a purchase racing a sale lost stock updates)
    prod = t.query(Product).filter_by(id=product_id).first()
    if not prod:
        raise HTTPException(status_code=404, detail="Product not found.")

    purchase_cost = float(data.get("purchase_cost") or 0)
    supplier_id = data.get("supplier_id")
    if supplier_id:
        try:
            supplier_id = int(supplier_id)
        except (ValueError, TypeError):
            supplier_id = None

    purchase_date = data.get("date") or date.today().isoformat()

    batch_no = (data.get("batch_no") or "").strip()[:60]
    hsn_code = (data.get("hsn_code") or "").strip()[:20]
    gst_percent = float(data.get("gst_percent") or prod.gst_percent or 0)
    mrp_raw = data.get("mrp")
    mrp = float(mrp_raw) if mrp_raw not in (None, "") else None

    expiry_date = None
    expiry_raw = (data.get("expiry_date") or "").strip()
    if expiry_raw:
        try:
            expiry_date = date.fromisoformat(expiry_raw)
        except (ValueError, TypeError):
            expiry_date = None

    pur = t.create(
        Purchase,
        product_id=product_id,
        product_name=prod.name,
        quantity=quantity,
        purchase_cost=purchase_cost,
        supplier_id=supplier_id,
        date=date.fromisoformat(purchase_date),   # a bad date raises -> 500 here (bulk answers 400 "Invalid date.")
        notes=(data.get("notes") or "").strip(),
        batch_no=batch_no or None,
        expiry_date=expiry_date,
        hsn_code=hsn_code or None,
        gst_percent=gst_percent,
        mrp=mrp,
        branch_id=branch.id,
    )

    batch = get_or_create_batch(
        t, prod,
        batch_no=batch_no, expiry_date=expiry_date, mrp=mrp,
        purchase_price=purchase_cost, gst_percent=gst_percent,
        hsn_code=hsn_code or prod.hsn_code, supplier_id=supplier_id,
        qty=quantity, received_date=date.fromisoformat(purchase_date), branch_id=branch.id,
    )
    pur.batch_id = batch.id

    bs.change(db, t.client_id, prod, branch.id, quantity)
    if batch_no:
        prod.latest_batch_no = batch_no
    if expiry_date:
        prod.latest_expiry_date = expiry_date
    if hsn_code:
        prod.hsn_code = hsn_code

    log_tenant_action(
        db, ctx, request, "purchase.create",
        f"Purchased {quantity} x '{prod.name}'" + (f" (batch {batch_no})" if batch_no else ""),
    )   # D20: before commit (Flask: after, so the row was lost)
    db.commit()
    return {"success": True, "id": pur.id, "message": "Purchase saved & stock updated."}


def book_bulk_lines(data: dict, t: TenantScope, db: Session, branch_id: Optional[int] = None):
    """
    Validates and STAGES everything a Bill Entry save books - purchase rows, batches, stock, new products - and does NOT
    commit (POST /api/purchases/bulk and PUT /api/purchases/bill each finish the transaction). Any 400 here leaves the
    session uncommitted, so nothing is saved. Returns (saved, rows, supplier_id, purchase_date, invoice_no).
    """
    branch_id = branch_id or ensure_default_branch(db, t.client_id).id   # D38
    items = data.get("items") or []
    if not isinstance(items, list) or not items:
        raise HTTPException(status_code=400, detail="No items to save.")
    if len(items) > 200:
        raise HTTPException(status_code=400, detail="Too many items in one batch (max 200).")

    supplier_id = data.get("supplier_id")
    if supplier_id:
        try:
            supplier_id = int(supplier_id)
        except (ValueError, TypeError):
            supplier_id = None

    purchase_date_str = data.get("date") or date.today().isoformat()
    try:
        purchase_date = date.fromisoformat(purchase_date_str)
    except ValueError:   # only ValueError, like Flask: a non-string truthy date (e.g. 5) is a TypeError -> 500
        raise HTTPException(status_code=400, detail="Invalid date.")
    if data.get("payment_mode") and supplier_id:
        require_supplier(t, supplier_id, needed=False)   # before any product is staged: a foreign / unknown id is a clean 400 (K24 stays for requests without payment fields)

    source = (data.get("source") or "").strip()  # e.g. "ocr_invoice_scan"
    # Optional: the wholesaler's own bill number, stored on every line of this bill (Bill Entry screen).
    invoice_no = str(data.get("invoice_no") or "").strip()[:60]
    saved = []
    rows = []   # the staged Purchase objects, in order (the payment header needs them)

    for idx, raw in enumerate(items):
        if not isinstance(raw, dict):
            raise HTTPException(status_code=400, detail=f"Item {idx + 1}: malformed item.")

        name = (raw.get("name") or "").strip()
        if not name:
            raise HTTPException(status_code=400, detail=f"Item {idx + 1}: product name is required.")

        try:
            quantity = int(raw.get("quantity") or 0)
            cost = float(raw.get("purchase_cost") or 0)
        except (ValueError, TypeError):
            raise HTTPException(status_code=400, detail=f"Item {idx + 1} ({name}): quantity/cost must be numbers.")

        if quantity <= 0:
            raise HTTPException(status_code=400, detail=f"Item {idx + 1} ({name}): quantity must be > 0.")
        if quantity > 100000:
            raise HTTPException(status_code=400, detail=f"Item {idx + 1} ({name}): quantity looks unrealistic.")
        if cost < 0:
            raise HTTPException(status_code=400, detail=f"Item {idx + 1} ({name}): cost cannot be negative.")

        # Optional medical/pharma wholesale-invoice fields — every one of these is fine to omit (stays None/0).
        free_qty = _num(raw, "free_qty", int, 0)
        discount_percent = _num(raw, "discount_percent", float, 0)
        item_gst_percent = _num(raw, "gst_percent", float, 0)
        mrp = _num(raw, "mrp", float, None)
        batch_no = (raw.get("batch_no") or "").strip()[:60]
        hsn_code = (raw.get("hsn_code") or "").strip()[:20]
        pack_size = (raw.get("pack_size") or "").strip()[:40]
        mfg_code = (raw.get("mfg_code") or "").strip()[:40]

        expiry_raw = (raw.get("expiry_date") or "").strip()
        expiry_date = _parse_bulk_expiry(expiry_raw)

        if free_qty < 0 or free_qty > 100000:
            free_qty = 0

        prod = None
        product_id = raw.get("product_id")
        if product_id:
            try:
                prod = t.query(Product).filter_by(id=int(product_id)).first()
            except (ValueError, TypeError):
                prod = None

        if not prod:
            # Exact, case-insensitive match within this tenant only — never matches another shop's product with the same name.
            prod = t.query(Product).filter(func.lower(Product.name) == name.lower()).first()

        created_new = False
        if not prod:
            gst_percent = 0.0
            try:
                gst_percent = float(raw.get("gst_percent") or 0)
            except (ValueError, TypeError):
                gst_percent = 0.0
            selling_guess = round2(cost * 1.2) if cost else 0  # editable later in Inventory
            prod = t.create(
                Product,
                name=name,
                brand=(raw.get("brand") or "").strip(),
                category=(raw.get("category") or "").strip(),
                purchase_price=cost,
                selling_price=selling_guess,
                stock_qty=0,
                gst_percent=gst_percent,
                low_stock_threshold=LOW_STOCK_THRESHOLD,
                supplier_id=supplier_id,
                hsn_code=hsn_code or None,
                pack_size=pack_size or None,
                mfg_code=mfg_code or None,
            )
            db.flush()  # assign prod.id before the Purchase row below
            created_new = True

        notes = (raw.get("notes") or "").strip()
        if not notes and source:
            notes = f"Added via {source}"

        pur = t.create(
            Purchase,
            product_id=prod.id,
            product_name=prod.name,
            quantity=quantity,
            purchase_cost=cost,
            supplier_id=supplier_id,
            date=purchase_date,
            notes=notes,
            batch_no=batch_no or None,
            expiry_date=expiry_date,
            hsn_code=hsn_code or None,
            pack_size=pack_size or None,
            mfg_code=mfg_code or None,
            free_qty=free_qty,
            discount_percent=discount_percent,
            gst_percent=item_gst_percent,
            mrp=mrp,
            supplier_invoice_no=invoice_no or None,
            branch_id=branch_id,
        )
        # Billed quantity AND free quantity both add to physical stock (of this branch, and of the shop total).
        bs.change(db, t.client_id, prod, branch_id, quantity + free_qty)
        if cost:
            prod.purchase_price = cost  # keep latest cost as reference price
        if hsn_code:
            prod.hsn_code = hsn_code
        if pack_size:
            prod.pack_size = pack_size
        if mfg_code:
            prod.mfg_code = mfg_code
        if batch_no:
            prod.latest_batch_no = batch_no
        if expiry_date:
            prod.latest_expiry_date = expiry_date

        batch = get_or_create_batch(
            t, prod,
            batch_no=batch_no, expiry_date=expiry_date, mrp=mrp,
            purchase_price=cost, gst_percent=item_gst_percent,
            hsn_code=hsn_code or prod.hsn_code, supplier_id=supplier_id,
            qty=quantity + free_qty, received_date=purchase_date, branch_id=branch_id,
        )
        pur.batch_id = batch.id
        rows.append(pur)

        saved.append({
            "purchase_id": pur.id,
            "product_id": prod.id,
            "product_name": prod.name,
            "quantity": quantity,
            "free_qty": free_qty,
            "purchase_cost": cost,
            "batch_no": batch_no or None,
            "expiry_date": expiry_date.isoformat() if expiry_date else None,
            "created_new_product": created_new,
        })

    return saved, rows, supplier_id, purchase_date, invoice_no


def attach_new_bill(data: dict, t: TenantScope, rows: list, supplier_id, purchase_date, invoice_no: str, branch_id=None):
    """If the request has a `payment_mode`: create the bill header + payments and link `rows` to it. Returns the bill or None."""
    total = pick_total(lines_total(rows), data.get("bill_total"))
    plan = parse_payment(data, total)
    if plan is None:
        return None
    require_supplier(t, supplier_id, needed=plan.paid < total - 0.005)
    bill = create_bill(t, supplier_id=supplier_id, invoice_no=invoice_no, bill_date=purchase_date, total=total, plan=plan, branch_id=branch_id)
    for r in rows:
        r.bill_id = bill.id
    return bill


@router.post("/bulk")
def add_purchase_bulk(
    data: Any = Depends(lenient_json),
    ctx: ClientContext = Depends(require_permission("purchase.create")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
    branch: Branch = Depends(active_branch),   # D38
):
    """
    Save MULTIPLE purchase line items in one shot — powers the camera/OCR invoice-scan flow (Flask docstring).
    Each item may carry an explicit product_id; otherwise an exact case-insensitive name match inside this shop is
    tried; otherwise a new Product is created (selling price guess = cost * 1.2). One transaction: all or nothing.
    No audit row (Flask never logged it — K17; kept 1:1, D23).
    Optional payment fields (see the module docstring) also create the bill header + payments in the same transaction.
    """
    data = _as_dict(data)
    lock_shop_for_stock(db, t.client_id)   # S4c: desktop modes only
    saved, rows, supplier_id, purchase_date, invoice_no = book_bulk_lines(data, t, db, branch.id)
    bill = attach_new_bill(data, t, rows, supplier_id, purchase_date, invoice_no, branch.id)
    db.commit()
    out = {
        "success": True,
        "saved": saved,
        "new_products": sum(1 for s in saved if s["created_new_product"]),
        "message": f"{len(saved)} item(s) saved & stock updated.",
    }
    if bill is not None:
        out["bill_id"] = bill.id
    return out
