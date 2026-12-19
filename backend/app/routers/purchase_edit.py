"""
Edit a saved purchase bill (History -> Purchases -> Edit).   PUT /api/purchases/bill   (purchase.create)

Body: {ids: [purchase row ids of the bill], supplier_id, date, invoice_no, items: [...same item fields as POST /api/purchases/bulk]}.
In ONE transaction: the old lines are taken out of stock and out of their batches, then the edited bill is booked exactly the way
POST /api/purchases/bulk books a new one (that function is called as is, so batches / product fields / new-product rules are identical).
Refused (409) when the old stock is no longer there - i.e. part of it was already sold or returned: use Purchase Return for that.
Lock order (D25): clients -> products (ascending id) -> batches.

Payment side (stockist ledger, core/purchase_bills.py): a bill that already has a header (`purchases.bill_id`) keeps it and ALL its
payments - the edit only refreshes supplier / bill no / date / total and recomputes paid + status (payment fields in the body are
ignored; payments are recorded from the Ledger / History). A bill WITHOUT a header (old bill) gets one only when the body carries
`payment_mode` (same fields as POST /api/purchases/bulk), which is how an old bill is brought into the ledger.
"""
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.core.audit import log_tenant_action
from app.core.body import lenient_json
from app.core.deps import ClientContext, get_tenant, require_permission
from app.core.purchase_bills import lines_total, pick_total, refresh_bill, require_supplier
from app.core.tenancy import TenantScope
from app.database import get_db
from app.core.edit_tokens import require_match, token
from app.models.business import Product, ProductBatch, Purchase, PurchaseBill, PurchaseReturn
from app.models.platform import Client
from app.core import branch_stock as bs
from app.core.branches import assert_branch_access, ensure_default_branch
from app.routers.purchases import attach_new_bill, book_bulk_lines

router = APIRouter(prefix="/api/purchases", tags=["purchase-edit"])


@router.put("/bill")
def edit_purchase_bill(
    request: Request,
    data: Any = Depends(lenient_json),
    ctx: ClientContext = Depends(require_permission("purchase.create")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    try:
        if not isinstance(data, dict):
            raise HTTPException(status_code=400, detail="Invalid request.")
        try:
            ids = sorted({int(x) for x in (data.get("ids") or [])})
        except (ValueError, TypeError):
            raise HTTPException(status_code=400, detail="Invalid bill.")
        if not ids or len(ids) > 200:
            raise HTTPException(status_code=400, detail="Invalid bill.")

        db.query(Client).filter_by(id=t.client_id).with_for_update().first()
        rows = t.query(Purchase).filter(Purchase.id.in_(ids)).order_by(Purchase.id.asc()).all()
        if len(rows) != len(ids):
            raise HTTPException(status_code=404, detail="Purchase bill not found.")
        for row in rows:
            assert_branch_access(db, ctx, row.branch_id)
        expected = data.get("edit_tokens") or {}
        if not isinstance(expected, dict):
            raise HTTPException(428, "Reload this purchase bill before editing.")
        for row in rows:
            require_match(expected.get(str(row.id)), token(row))
        default_branch = ensure_default_branch(db, t.client_id).id
        if len({row.branch_id or default_branch for row in rows}) != 1:
            raise HTTPException(400, "Purchase lines must belong to the same branch.")
        sb = rows[0].branch_id or ensure_default_branch(db, t.client_id).id   # D38: the bill's branch (re-booked there too)
        bill_ids = {r.bill_id for r in rows if r.bill_id}
        if len(bill_ids) > 1:
            raise HTTPException(status_code=400, detail="Invalid bill.")   # lines of two different bills sent as one
        bill = t.query(PurchaseBill).filter_by(id=next(iter(bill_ids))).with_for_update().first() if bill_ids else None
        batch_ids = {r.batch_id for r in rows if r.batch_id}
        if batch_ids and t.query(PurchaseReturn).filter(PurchaseReturn.batch_id.in_(batch_ids)).first():
            raise HTTPException(status_code=409, detail="A purchase return exists for this bill's stock, so it cannot be edited.")

        locked = {pid: t.query(Product).filter_by(id=pid).with_for_update().first() for pid in sorted({r.product_id for r in rows if r.product_id})}
        dead_batches = []
        for r in rows:
            total = (r.quantity or 0) + (r.free_qty or 0)
            prod = locked.get(r.product_id) if r.product_id else None
            batch = t.query(ProductBatch).filter_by(id=r.batch_id).with_for_update().first() if r.batch_id else None
            if (prod and bs.available(db, t.client_id, prod, sb) < total) or (batch and (batch.qty_remaining or 0) < total):
                raise HTTPException(status_code=409, detail=(
                    f"'{r.product_name}': some of the {total} units of this bill are already sold, so the bill cannot be edited. "
                    "Use Purchase Return for the sold part."))
            if prod:
                bs.change(db, t.client_id, prod, sb, -total)
            if batch:
                batch.qty_received = max(0, (batch.qty_received or 0) - total)
                batch.qty_remaining = (batch.qty_remaining or 0) - total
                if batch.qty_received <= 0 and batch.qty_remaining <= 0:
                    dead_batches.append(batch)
        label = ", ".join(sorted({r.supplier_invoice_no for r in rows if r.supplier_invoice_no})) or f"ids {ids[:5]}"
        for r in rows:
            db.delete(r)
        db.flush()
        for b in dead_batches:
            db.delete(b)
        db.flush()

        payload = {k: data.get(k) for k in ("supplier_id", "date", "invoice_no", "items", "payment_mode", "payment_splits", "bill_total")}
        payload["source"] = "bill_edit"
        log_tenant_action(db, ctx, request, "purchase.edit", f"Edited purchase bill ({label}), {len(rows)} line(s) re-booked")
        # Books the new lines exactly like POST /api/purchases/bulk (same function), then finishes the money side, then commits once.
        saved, new_rows, supplier_id, purchase_date, invoice_no = book_bulk_lines(payload, t, db, sb)
        if bill is not None:
            total = pick_total(lines_total(new_rows), payload.get("bill_total"))
            require_supplier(t, supplier_id, needed=False)
            bill.supplier_id = supplier_id
            bill.invoice_no = invoice_no or None
            bill.bill_date = purchase_date
            bill.total = total
            for r in new_rows:
                r.bill_id = bill.id
            refresh_bill(t, bill)   # payments stay; paid + status follow the new total
            if bill.status != "paid":
                require_supplier(t, supplier_id, needed=True)   # a bill that still owes money must stay in a stockist's ledger
        else:
            bill = attach_new_bill(payload, t, new_rows, supplier_id, purchase_date, invoice_no, sb)
        db.commit()
        out = {"success": True, "saved": saved, "new_products": sum(1 for s in saved if s["created_new_product"]),
               "message": "Purchase bill updated & stock corrected."}
        if bill is not None:
            out["bill_id"] = bill.id
        return out
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail="Something went wrong. Please try again.")
