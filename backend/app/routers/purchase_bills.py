"""
Purchase bills = the money side of wholesaler bills, and the Stockist ledger (Ledger tab -> Stockist; History -> Purchase history).

    GET  /api/purchase-bills?date_from=&date_to=          (purchase.view)    bill headers (History -> Purchase history joins them to the lines)
    GET  /api/purchase-bills/stockists                    (supplier.view)    every stockist with bills / billed / paid / due   (Customer ledger list twin)
    GET  /api/purchase-bills/stockists/{id}/ledger        (supplier.view)    one stockist's bills + payments + lines          (Customer ledger modal twin)
    POST /api/purchase-bills/{id}/payments                (purchase.create)  record a payment made to the stockist           (Sales "Record Payment" twin)

Headers are created by Bill Entry (POST /api/purchases/bulk, PUT /api/purchases/bill - see core/purchase_bills.py). Old bills
(no header) are not in the ledger. Rules: amount > 0; mode Cash / UPI / Card / Bank Transfer / Cheque; the amount may not be more than
the balance (unlike sales, which accept an over-payment); the bill row is locked FOR UPDATE so two payments posted together cannot
both write a stale status; the `purchase.payment` audit row is added BEFORE the commit (D20). Purchase returns / credit notes are NOT
netted against the ledger.

NOTE: no `from __future__ import annotations` - keeps FastAPI's dependency/annotation resolution simple.
"""
from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import case, func
from sqlalchemy.orm import Session

from app.core.audit import log_tenant_action
from app.core.billing import _now, round2
from app.core.body import lenient_json
from app.core.branches import Scope, active_branch, branch_scope, can_access_branch
from app.core.deps import ClientContext, get_tenant, require_client, require_permission
from app.core.purchase_bills import EPS, FULL_MODES, balance_of, bill_json, payment_json, refresh_bill
from app.core.tenancy import TenantScope
from app.database import get_db
from app.models.branch import Branch
from app.models.business import Product, Purchase, PurchaseBill, PurchasePayment, Supplier, SupplierOrder
from app.routers.suppliers import _sup

router = APIRouter(prefix="/api/purchase-bills", tags=["purchase-bills"])

_GENERIC = "Something went wrong. Please try again."


class OrderLineInput(BaseModel):
    product_id: int = Field(gt=0)
    quantity: int = Field(gt=0, le=1_000_000)


class SupplierOrderInput(BaseModel):
    supplier_id: int = Field(gt=0)
    lines: list[OrderLineInput] = Field(min_length=1, max_length=200)


class SupplierReceiptInput(BaseModel):
    received: dict[int, int]
    previous: dict[int, int]


def _order_json(order: SupplierOrder) -> dict:
    received = sum(line["received"] for line in order.lines)
    ordered = sum(line["quantity"] for line in order.lines)
    status = "Received" if received == ordered else "Part received" if received else "Ordered"
    return {"id": order.id, "branch_id": order.branch_id, "supplier_name": order.supplier_name,
            "ordered_at": order.ordered_at.isoformat(), "lines": order.lines, "status": status}


@router.get("/supplier-orders")
def list_supplier_orders(
    ctx: ClientContext = Depends(require_permission("purchase.view")),
    t: TenantScope = Depends(get_tenant),
    scope: Scope = Depends(branch_scope),
):
    orders = scope.apply(t.query(SupplierOrder), SupplierOrder.branch_id).order_by(SupplierOrder.id.desc()).all()
    return {"orders": [_order_json(order) for order in orders]}


@router.post("/supplier-orders")
def create_supplier_order(
    request: Request,
    data: SupplierOrderInput,
    ctx: ClientContext = Depends(require_permission("purchase.create")),
    t: TenantScope = Depends(get_tenant),
    branch: Branch = Depends(active_branch),
):
    supplier = t.query(Supplier).filter_by(id=data.supplier_id).first()
    if supplier is None:
        raise HTTPException(status_code=404, detail="Stockist not found.")
    ids = {line.product_id for line in data.lines}
    if len(ids) != len(data.lines):
        raise HTTPException(status_code=400, detail="Select each medicine only once.")
    products = {p.id: p.name for p in t.query(Product).filter(Product.id.in_(ids))}
    if len(products) != len(ids):
        raise HTTPException(status_code=404, detail="A medicine in this order was not found.")
    lines = [{"product_id": line.product_id, "name": products[line.product_id], "quantity": line.quantity, "received": 0}
             for line in data.lines]
    order = t.create(SupplierOrder, branch_id=branch.id, supplier_id=supplier.id,
                     supplier_name=supplier.agency_name, lines=lines)
    t.db.flush()
    log_tenant_action(t.db, ctx, request, "purchase.order_created", f"PO-{order.id}, {supplier.agency_name}")
    t.db.commit()
    return _order_json(order)


@router.put("/supplier-orders/{oid:int}/receipt")
def update_supplier_order_receipt(
    oid: int,
    request: Request,
    data: SupplierReceiptInput,
    ctx: ClientContext = Depends(require_permission("purchase.create")),
    t: TenantScope = Depends(get_tenant),
    branch: Branch = Depends(active_branch),
):
    order = t.query(SupplierOrder).filter_by(id=oid, branch_id=branch.id).with_for_update().first()
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found in this branch.")
    previous = {line["product_id"]: line["received"] for line in order.lines}
    if data.previous != previous:
        raise HTTPException(status_code=409, detail="This order changed. Reload it before updating receipts.")
    if set(data.received) != set(previous) or any(
        not 0 <= data.received[line["product_id"]] <= line["quantity"] for line in order.lines
    ):
        raise HTTPException(status_code=400, detail="Received quantities must be between zero and the ordered quantities.")
    order.lines = [{**line, "received": data.received[line["product_id"]]} for line in order.lines]
    log_tenant_action(t.db, ctx, request, "purchase.order_receipt", f"PO-{order.id}: {sum(data.received.values())} units received")
    t.db.commit()
    return _order_json(order)


def _names(t: TenantScope) -> dict:
    return {s.id: s.agency_name for s in t.query(Supplier).all()}


@router.get("")
def list_bills(
    date_from: Optional[date] = None,   # bill date, inclusive
    date_to: Optional[date] = None,
    ctx: ClientContext = Depends(require_permission("purchase.view")),
    t: TenantScope = Depends(get_tenant),
    scope: Scope = Depends(branch_scope),   # D39
):
    if date_from and date_to and date_from > date_to:
        raise HTTPException(status_code=400, detail="'From' date must not be after 'To' date.")
    q = scope.apply(t.query(PurchaseBill), PurchaseBill.branch_id)
    if date_from:
        q = q.filter(PurchaseBill.bill_date >= date_from)
    if date_to:
        q = q.filter(PurchaseBill.bill_date <= date_to)
    names = _names(t)
    return {"success": True, "bills": [bill_json(b, names.get(b.supplier_id)) for b in q.order_by(PurchaseBill.id.desc()).all()]}


@router.get("/stockists")
def stockists(
    ctx: ClientContext = Depends(require_permission("supplier.view")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
    scope: Scope = Depends(branch_scope),   # D39: what THIS branch owes each stockist (all branches = the whole shop)
):
    owed = case((PurchaseBill.total > PurchaseBill.amount_paid, PurchaseBill.total - PurchaseBill.amount_paid), else_=0)
    _c = scope.cond(PurchaseBill.branch_id)
    branch_cond = [] if _c is None else [_c]
    agg = {
        r.supplier_id: r
        for r in db.query(
            PurchaseBill.supplier_id,
            func.count(PurchaseBill.id).label("bills"),
            func.coalesce(func.sum(PurchaseBill.total), 0).label("billed"),
            func.coalesce(func.sum(PurchaseBill.amount_paid), 0).label("paid"),
            func.coalesce(func.sum(owed), 0).label("due"),
        )
        .filter(PurchaseBill.client_id == t.client_id, PurchaseBill.supplier_id.isnot(None),
                *branch_cond)
        .group_by(PurchaseBill.supplier_id)
        .all()
    }
    rows = []
    for s in t.query(Supplier).all():
        a = agg.get(s.id)
        rows.append({
            "id": s.id, "agency_name": s.agency_name, "contact_person": s.contact_person, "mobile": s.mobile,
            "total_bills": a.bills if a else 0,
            "total_amount": round2(a.billed) if a else 0,
            "total_paid": round2(a.paid) if a else 0,
            "total_due": round2(a.due) if a else 0,
        })
    rows.sort(key=lambda r: ((r["agency_name"] or "").casefold(), r["id"]))
    return {"success": True, "stockists": rows}


@router.get("/stockists/{sid:int}/ledger")
def stockist_ledger(
    sid: int,
    ctx: ClientContext = Depends(require_permission("supplier.view")),
    t: TenantScope = Depends(get_tenant),
    scope: Scope = Depends(branch_scope),   # D39
):
    s = t.query(Supplier).filter_by(id=sid).first()
    if not s:
        raise HTTPException(status_code=404, detail="Supplier not found.")
    bills = scope.apply(t.query(PurchaseBill).filter_by(supplier_id=sid), PurchaseBill.branch_id).order_by(PurchaseBill.id.desc()).all()
    ids = [b.id for b in bills]
    pays, lines = {}, {}
    if ids:
        for p in t.query(PurchasePayment).filter(PurchasePayment.bill_id.in_(ids)).order_by(PurchasePayment.id.asc()).all():
            pays.setdefault(p.bill_id, []).append(payment_json(p))
        for r in t.query(Purchase).filter(Purchase.bill_id.in_(ids)).order_by(Purchase.id.asc()).all():
            lines.setdefault(r.bill_id, []).append({
                "id": r.id, "product_name": r.product_name, "batch_no": r.batch_no,
                "expiry_date": r.expiry_date.isoformat() if r.expiry_date else None,
                "quantity": r.quantity, "free_qty": r.free_qty or 0, "purchase_cost": r.purchase_cost,
                "discount_percent": r.discount_percent or 0, "gst_percent": r.gst_percent or 0,
            })
    ledger = []
    for b in bills:
        d = bill_json(b, s.agency_name)
        d["payments"] = pays.get(b.id, [])
        d["items"] = lines.get(b.id, [])
        ledger.append(d)
    return {
        "success": True,
        "supplier": _sup(s),
        "ledger": ledger,
        "total_billed": round2(sum(b.total or 0 for b in bills)),
        "total_paid": round2(sum(b.amount_paid or 0 for b in bills)),
        "total_due": round2(sum(balance_of(b) for b in bills)),
    }


@router.post("/{bid:int}/payments")
def add_payment(
    bid: int,
    request: Request,
    data=Depends(lenient_json),
    ctx: ClientContext = Depends(require_permission("purchase.create")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    try:
        data = data if isinstance(data, dict) else {}
        try:
            amount = round2(float(data.get("amount") or 0))
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail="Amount must be a number.")
        if not amount > 0 or amount == float("inf"):
            raise HTTPException(status_code=400, detail="Amount must be > 0.")
        mode = str(data.get("mode") or "Cash").strip()
        if mode not in FULL_MODES:
            raise HTTPException(status_code=400, detail="Invalid payment mode.")

        bill = t.query(PurchaseBill).filter_by(id=bid).with_for_update().first()
        if not bill or not can_access_branch(db, ctx, bill.branch_id):   # D40
            raise HTTPException(status_code=404, detail="Purchase bill not found.")
        balance = balance_of(bill)
        if balance <= EPS:
            raise HTTPException(status_code=400, detail="This bill is already fully paid.")
        if amount > balance + 0.01:
            raise HTTPException(status_code=400, detail=f"Amount is more than the balance (Rs. {balance}).")

        t.create(PurchasePayment, bill_id=bill.id, amount=amount, mode=mode, note=str(data.get("note") or "").strip(), paid_at=_now())
        refresh_bill(t, bill)
        log_tenant_action(
            db, ctx, request, "purchase.payment",
            f"Recorded payment of {amount} on purchase bill '{bill.invoice_no or bill.id}' (new status={bill.status})",
        )
        db.commit()
        return {"success": True, "total_paid": bill.amount_paid, "balance": balance_of(bill), "status": bill.status}
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail=_GENERIC)
