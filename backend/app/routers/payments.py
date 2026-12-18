"""
Client due / partial payments on a sale — Step 4l (Flask routes.py L1834-L1888).

  GET  /api/sales/{sid}/payments   (login only — Flask has no permission decorator)
  POST /api/sales/{sid}/payments   (billing.edit)

Kept 1:1: GET balance = grand_total - paid (no `> 0` guard, unlike GET /api/sales/{id}); amount parsed BEFORE the sale lookup
(amount <= 0 -> 400 even for an unknown sale); over-payment is accepted (status `paid`, balance negative); an unparsable
amount = generic 500; status = `paid` if total_paid >= grand_total else `partial`.
Changed vs Flask: **D20** audit row before commit (Flask: after -> lost). The sale row is `FOR UPDATE`-locked so two payments
posted together cannot both write a stale status (Flask had no lock; no-op on SQLite).
"""
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.audit import log_tenant_action
from app.core.branches import can_access_branch
from app.core.billing import _now, _spay, round2, sale_paid
from app.core.body import lenient_json
from app.core.deps import ClientContext, get_tenant, require_client, require_permission
from app.core.tenancy import TenantScope
from app.core.return_settlement import RETURN_CREDIT, credit_total, preserve_payment_rows
from app.database import get_db
from app.models.business import Sale, SalePayment
from app.models.platform import Client

router = APIRouter(prefix="/api", tags=["payments"])

_GENERIC = "Something went wrong. Please try again."


@router.get("/sales/{sid:int}/payments")
def get_sale_payments(
    sid: int,
    ctx: ClientContext = Depends(require_client),
    t: TenantScope = Depends(get_tenant),
):
    try:
        sale = t.query(Sale).filter_by(id=sid).first()
        if not sale or not can_access_branch(t.db, ctx, sale.branch_id):   # D40: a bill of another branch is "not found" for staff
            raise HTTPException(status_code=404, detail="Sale not found.")
        payments = t.query(SalePayment).filter_by(sale_id=sid).order_by(SalePayment.id.asc()).all()
        paid = sale_paid(sale, sum(p.amount for p in payments))
        balance = round2((sale.grand_total or 0) - paid)
        return {"success": True, "payments": [_spay(p) for p in payments], "total_paid": paid, "balance": balance}
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=500, detail=_GENERIC)


@router.post("/sales/{sid:int}/payments")
def add_sale_payment(
    sid: int,
    request: Request,
    data=Depends(lenient_json),
    ctx: ClientContext = Depends(require_permission("billing.edit")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    try:
        amount = round2(float(data.get("amount") or 0))
        if amount <= 0:
            raise HTTPException(status_code=400, detail="Amount must be > 0.")

        db.query(Client).filter_by(id=t.client_id).with_for_update().first()
        sale = t.query(Sale).filter_by(id=sid).with_for_update().first()
        if not sale or not can_access_branch(db, ctx, sale.branch_id):
            raise HTTPException(status_code=404, detail="Sale not found.")

        if sale.invoice_no.startswith("REF-"):
            raise HTTPException(status_code=400, detail="A credit note cannot receive a payment.")
        mode = (data.get("mode") or "Cash").strip()
        if mode.lower() == RETURN_CREDIT.lower():
            raise HTTPException(status_code=400, detail="Return credits are created only by returning goods.")
        payments = t.query(SalePayment).filter_by(sale_id=sid).all()
        settled = sale_paid(sale, sum(payment.amount for payment in payments))
        if credit_total(payments) > 0 and amount > round2(max(0, (sale.grand_total or 0) - settled)):
            raise HTTPException(status_code=400, detail="Payment exceeds the remaining balance after return credits.")
        preserve_payment_rows(t, sale, payments)

        t.create(
            SalePayment,
            sale_id=sid, amount=amount,
            mode=mode,
            note=(data.get("note") or "").strip(),
            paid_at=_now(),
        )
        db.flush()

        total_paid = round2(
            db.query(func.coalesce(func.sum(SalePayment.amount), 0))
            .filter(SalePayment.sale_id == sid, SalePayment.client_id == t.client_id)
            .scalar()
        )
        sale.amount_paid = total_paid
        sale.status = "paid" if total_paid >= (sale.grand_total or 0) else "partial"

        log_tenant_action(
            db, ctx, request, "billing.edit",
            f"Recorded payment of {amount} on sale '{sale.invoice_no}' (new status={sale.status})",
        )
        db.commit()
        return {"success": True, "total_paid": total_paid, "status": sale.status}
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail=_GENERIC)
