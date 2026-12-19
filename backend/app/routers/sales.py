"""
Client billing core + sales read — Steps 4i / 4j (Flask routes.py L1229-L1413).

  GET  /api/billing/new-invoice-no   (login only — Flask has no permission decorator)
  POST /api/sales                    (billing.create)   row locks, FEFO draw-down, discount / GST / profit, split payments
  GET  /api/sales?q=&date_from=&date_to=&tz_offset=   (login only; dates = local YYYY-MM-DD, inclusive — core/date_filter.py)
  GET  /api/sales/{sid}              (login only)

Kept 1:1 with Flask (D25, default): no audit row for a sale (Flask never logged one — K17); duplicate product lines are checked against cumulative requested stock; any unparsable number / non-object item = generic 500.
Changed (D25, K4 fix): the shop's `clients` row is locked before the invoice number is read, so concurrent bills
of one shop queue up instead of colliding on UNIQUE(client_id, invoice_no).
"""
import json
from datetime import date
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core.batches import consume_batches_fefo
from app.core.billing import _now, _sale, _sitem, _spay, generate_invoice_no, round2, sale_paid
from app.core.sale_tax import calculate_lines, refunded_quantities
from app.core.body import lenient_json
from app.core.edit_tokens import token as edit_token
from app.core.financial_input import finite_totals, sale_inputs
from app.core.date_filter import filter_sales_by_bounds, sale_date_bounds
from app.core.deps import ClientContext, get_tenant, require_client, require_permission
from app.core.gmail_invoices import queue_automatic_invoice
from app.core.shop import get_shop_info
from app.core.tenancy import TenantScope
from app.database import get_db
from app.models.business import Product, Sale, SaleItem, SalePayment
from app.models.platform import Client
from app.core.branches import Scope, allowed_branch_ids, branch_scope, resolve_active_branch
from app.core import branch_stock as bs

router = APIRouter(prefix="/api", tags=["billing"])

_GENERIC = "Something went wrong. Please try again."


@router.get("/billing/new-invoice-no")
def new_invoice_no(
    ctx: ClientContext = Depends(require_client),
    t: TenantScope = Depends(get_tenant),
):
    try:
        return {"success": True, "invoice_no": generate_invoice_no(t, reserve=False)}
    except Exception:
        raise HTTPException(status_code=500, detail=_GENERIC)


@router.post("/sales")
def create_sale(
    request: Request,
    background_tasks: BackgroundTasks,
    data=Depends(lenient_json),
    ctx: ClientContext = Depends(require_permission("billing.create")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    try:
        items = data.get("items") or []
        if not items:
            raise HTTPException(status_code=400, detail="Add at least one product.")

        try:
            discount_value = float(data.get("discount_value") or data.get("discount") or 0)
            gst_percent = float(data.get("gst_percent") or 0)
        except (ValueError, TypeError):
            raise HTTPException(status_code=400, detail="Discount and GST must be numbers.")

        discount_type = (data.get("discount_type") or "amount").strip()
        customer_name = (data.get("customer_name") or "").strip()
        customer_phone = (data.get("customer_phone") or "").strip()
        # D34: optional doctor on the bill (plain strings, no FK). Blank = NULL; too long = 400, never a database 500.
        doctor_name = (data.get("doctor_name") or "").strip() or None
        doctor_reg_no = (data.get("doctor_reg_no") or "").strip().upper() or None
        if doctor_name and len(doctor_name) > 120:
            raise HTTPException(status_code=400, detail="Doctor name is too long (max 120 characters).")
        if doctor_reg_no and len(doctor_reg_no) > 40:
            raise HTTPException(status_code=400, detail="Doctor registration number is too long (max 40 characters).")
        payment_mode = (data.get("payment_mode") or "Cash").strip()
        payment_splits = data.get("payment_splits") or []
        sale_inputs(discount_value, gst_percent, discount_type, payment_splits)
        is_due = bool(data.get("is_due"))
        sale_status = "due" if is_due else "paid"

        # D37: the bill is recorded against the caller's active branch (X-Branch-Id header, must be allowed + active).
        branch = resolve_active_branch(db, ctx, request)

        # D25 / K4: serialise this shop's bills (no-op on SQLite). Lock order for billing code: clients row → products → batches.
        db.query(Client).filter_by(id=t.client_id).with_for_update().first()

        line_items = []
        subtotal = 0.0
        total_purchase_cost = 0.0
        requested_quantities = {}

        for item in items:
            pid = int(item.get("product_id"))
            quantity = int(item.get("quantity"))
            if quantity <= 0:
                raise HTTPException(status_code=400, detail="Quantity must be > 0.")

            prod = t.query(Product).filter_by(id=pid).with_for_update().first()
            if not prod:
                raise HTTPException(status_code=404, detail=f"Product id={pid} not found.")
            avail = bs.available(db, t.client_id, prod, branch.id)   # D38: this branch's stock only
            requested_quantities[pid] = requested_quantities.get(pid, 0) + quantity
            if avail < requested_quantities[pid]:
                raise HTTPException(
                    status_code=400,
                    detail=f"Insufficient stock for '{prod.name}'. Available: {avail}",
                )

            line_total = round2(prod.selling_price * quantity)
            subtotal += line_total
            total_purchase_cost += prod.purchase_price * quantity
            line_items.append({
                "product": prod,
                "product_name": prod.name,
                "imei": prod.imei or "",
                "barcode": prod.barcode or "",
                "item_gst_percent": prod.gst_percent or 0,
                "quantity": quantity,
                "unit_price": prod.selling_price,
                "purchase_price": prod.purchase_price,
                "total_price": line_total,
            })

        subtotal = round2(subtotal)
        if discount_type == "percent":
            discount = round2(min(subtotal * discount_value / 100, subtotal))
        else:
            discount = round2(min(discount_value, subtotal))

        taxable = round2(max(subtotal - discount, 0))
        gst_by_item = data.get("gst_by_item") is True
        if gst_by_item:
            discount = max(0, discount)
            taxable = round2(max(subtotal - discount, 0))
            gst_percent = 0
            breakdown = calculate_lines([(li["total_price"], li["item_gst_percent"]) for li in line_items], discount)
            for li, (line_taxable, line_tax) in zip(line_items, breakdown):
                li.update(taxable_amount=line_taxable, tax_amount=line_tax)
            gst_amount = round2(sum(tax for _, tax in breakdown))
        else:
            gst_amount = round2(taxable * gst_percent / 100)
        grand_total = round2(taxable + gst_amount)
        profit = round2(subtotal - total_purchase_cost - discount)
        finite_totals(subtotal, discount, gst_amount, grand_total, profit)

        splits_json = json.dumps(payment_splits)
        amount_paid = (
            0.0 if is_due
            else round2(sum(float(s.get("amount") or 0) for s in payment_splits))
            if payment_splits else grand_total
        )
        if not is_due and amount_paid < grand_total - 0.005:
            raise HTTPException(400, "Split payments do not cover the bill. Use Due for an unpaid bill.")

        sale = t.create(
            Sale,
            invoice_no=generate_invoice_no(t),
            sale_date=_now(),
            customer_name=customer_name,
            customer_phone=customer_phone,
            doctor_name=doctor_name,
            doctor_reg_no=doctor_reg_no,
            branch_id=branch.id,
            subtotal=subtotal,
            discount=discount,
            discount_type=discount_type,
            discount_value=discount_value,
            gst_percent=gst_percent,
            gst_amount=gst_amount,
            gst_by_item=gst_by_item,
            grand_total=grand_total,
            payment_mode=payment_mode,
            payment_splits=splits_json,
            profit=profit,
            status=sale_status,
            amount_paid=amount_paid,
        )
        db.flush()   # get sale.id without committing

        if payment_splits and not is_due:
            for sp in payment_splits:
                sp_amount = round2(float(sp.get("amount") or 0))
                if sp_amount > 0:
                    t.create(
                        SalePayment,
                        sale_id=sale.id, amount=sp_amount,
                        mode=(sp.get("mode") or "Cash").strip(),
                        note="Split payment", paid_at=_now(),
                    )

        for li in line_items:
            # FEFO: soonest-expiring batch goes first; untracked / legacy stock falls back to a None batch.
            consumed = consume_batches_fefo(t, li["product"], li["quantity"], branch.id)
            first_tracked = next((b for b, _ in consumed if b is not None), None)

            t.create(
                SaleItem,
                sale_id=sale.id,
                product_id=li["product"].id,
                product_name=li["product_name"],
                imei=li["imei"],
                barcode=li["barcode"],
                item_gst_percent=li["item_gst_percent"],
                taxable_amount=li.get("taxable_amount"),
                tax_amount=li.get("tax_amount"),
                hsn_code=li["product"].hsn_code,
                tablets_per_strip=li["product"].tablets_per_strip,
                quantity=li["quantity"],
                unit_price=li["unit_price"],
                purchase_price=li["purchase_price"],
                total_price=li["total_price"],
                batch_no=first_tracked.batch_no if first_tracked else None,
                expiry_date=first_tracked.expiry_date if first_tracked else None,
            )
            bs.change(db, t.client_id, li["product"], branch.id, -li["quantity"])

        db.commit()
        background_tasks.add_task(queue_automatic_invoice, t.client_id, sale.id)
        return {"success": True, "sale_id": sale.id, "invoice_no": sale.invoice_no}
    except HTTPException:
        db.rollback()   # Flask rolled back only in its blanket except; here the K4 lock must be released on 4xx too
        raise
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail=_GENERIC)


@router.get("/sales")
def list_sales(
    q: str = "",
    date_from: Optional[date] = None,   # local day, inclusive; omitted = no lower bound
    date_to: Optional[date] = None,     # local day, inclusive; omitted = no upper bound
    tz_offset: int = 0,                 # JS getTimezoneOffset() minutes (India = -330)
    branch_id: Optional[int] = None,    # D37: only this branch (must be one the caller may use)
    ctx: ClientContext = Depends(require_client),
    t: TenantScope = Depends(get_tenant),
    scope: Scope = Depends(branch_scope),   # D39: X-Branch-Id (a branch, or the owner's "all")
):
    # Validated before the try block so a bad range is a clean 400, not the generic 500.
    start, end = sale_date_bounds(date_from, date_to, tz_offset)
    allowed = allowed_branch_ids(t.db, ctx.user)
    if branch_id is not None and branch_id not in allowed:
        raise HTTPException(status_code=403, detail="Access Denied")
    try:
        q = q.strip()
        query = filter_sales_by_bounds(t.query(Sale), Sale, start, end)
        if branch_id is not None:
            query = query.filter(Sale.branch_id == branch_id)
        else:   # the chosen branch; staff are always limited to their own branches (+ legacy bills with no branch)
            query = scope.apply(query, Sale.branch_id)
        if q:
            like = f"%{q}%"
            query = query.filter(or_(
                Sale.invoice_no.ilike(like),
                Sale.customer_name.ilike(like),
                Sale.customer_phone.ilike(like),
            ))
        rows = query.order_by(Sale.id.desc()).all()
        return {"success": True, "sales": [_sale(s) for s in rows]}
    except Exception:
        raise HTTPException(status_code=500, detail=_GENERIC)


@router.get("/sales/{sid:int}")
def get_sale(
    sid: int,
    ctx: ClientContext = Depends(require_client),
    t: TenantScope = Depends(get_tenant),
):
    try:
        sale = t.query(Sale).filter_by(id=sid).first()
        if not sale:
            raise HTTPException(status_code=404, detail="Invoice not found.")
        if (not ctx.user.is_owner and sale.branch_id is not None
                and sale.branch_id not in allowed_branch_ids(t.db, ctx.user)):
            raise HTTPException(status_code=404, detail="Invoice not found.")
        payments = t.query(SalePayment).filter_by(sale_id=sid).order_by(SalePayment.id.asc()).all()
        items = [_sitem(item) for item in sale.items]
        if sale.invoice_no.startswith("REF-"):
            for item in items:
                item["refundable_quantity"] = 0
        elif sale.items:
            returned = refunded_quantities(t, sale.items)
            for item, original in zip(items, sale.items):
                item["refundable_quantity"] = max(0, original.quantity - returned.get(original.sync_uuid, 0))
        paid_total = sale_paid(sale, sum(p.amount for p in payments))
        balance = round2((sale.grand_total or 0) - paid_total) if (sale.grand_total or 0) > 0 else 0
        return {
            "success": True,
            "sale": {**_sale(sale), "edit_token": edit_token(sale, [*sale.items, *payments])},
            "items": items,
            "shop": get_shop_info(t),
            "payments": [_spay(p) for p in payments],
            "total_paid": paid_total,
            "balance": balance,
        }
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=500, detail=_GENERIC)
