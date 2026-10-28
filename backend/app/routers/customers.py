"""
Client customers + ledger — Step 4m (Flask routes.py L1891-L1936).

  GET /api/customers                       (login only — Flask has no permission decorator)
  GET /api/customers/{phone:path}/ledger   (login only)

Kept 1:1: customers are the distinct (phone, name) pairs of sales with a non-empty customer_name; refunds (negative sales)
are included in `total_bills` / `total_amount`; `total_due` only counts sales with grand_total > 0. The ledger is looked up by
exact phone (an empty / unknown phone simply gives an empty ledger). `{phone:path}` accepts slashes, like Flask `<path:phone>`.
"""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import case, func
from sqlalchemy.orm import Session

from app.core.billing import _sale, _spay, round2, sale_paid
from app.core.branches import Scope, branch_scope
from app.core.deps import ClientContext, get_tenant, require_client
from app.core.tenancy import TenantScope
from app.database import get_db
from app.models.business import Sale, SalePayment

router = APIRouter(prefix="/api", tags=["customers"])

_GENERIC = "Something went wrong. Please try again."


@router.get("/customers")
def list_customers(
    ctx: ClientContext = Depends(require_client),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
    scope: Scope = Depends(branch_scope),   # D40: bills / amounts / dues of the chosen branch only
):
    try:
        rows = (
            scope.apply(db.query(
                Sale.customer_name, Sale.customer_phone,
                func.count(Sale.id).label("total_bills"),
                func.coalesce(func.sum(Sale.grand_total), 0).label("total_amount"),
                func.coalesce(func.sum(
                    case((Sale.grand_total > 0, Sale.grand_total - func.coalesce(Sale.amount_paid, 0)), else_=0)
                ), 0).label("total_due"),
            )
            .filter(Sale.client_id == t.client_id, Sale.customer_name.isnot(None), Sale.customer_name != ""), Sale.branch_id)
            .group_by(Sale.customer_phone, Sale.customer_name)
            .order_by(Sale.customer_name.asc())
            .all()
        )
        return {"success": True, "customers": [
            {"customer_name": r.customer_name, "customer_phone": r.customer_phone,
             "total_bills": r.total_bills, "total_amount": round2(r.total_amount),
             "total_due": round2(r.total_due)} for r in rows
        ]}
    except Exception:
        raise HTTPException(status_code=500, detail=_GENERIC)


@router.get("/customers/{phone:path}/ledger")
def customer_ledger(
    phone: str,
    ctx: ClientContext = Depends(require_client),
    t: TenantScope = Depends(get_tenant),
    scope: Scope = Depends(branch_scope),   # D40
):
    try:
        sales = scope.apply(t.query(Sale).filter_by(customer_phone=phone), Sale.branch_id).order_by(Sale.id.desc()).all()
        result = []
        for s in sales:
            pmts = t.query(SalePayment).filter_by(sale_id=s.id).order_by(SalePayment.id.asc()).all()
            paid = sale_paid(s, sum(p.amount for p in pmts))
            balance = round2((s.grand_total or 0) - paid) if (s.grand_total or 0) > 0 else 0
            d = _sale(s)
            d.update({"payments": [_spay(p) for p in pmts], "total_paid": paid, "balance": balance})
            result.append(d)
        total_due = round2(sum(r["balance"] for r in result))
        return {"success": True, "ledger": result, "total_due": total_due}
    except Exception:
        raise HTTPException(status_code=500, detail=_GENERIC)
