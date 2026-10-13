"""
Client reports router — Step 4g (expiring stock, Flask routes.py L1092) + Step 4p (Flask routes.py L1451-L1551):

  GET /api/reports/daily-sales      (reports.daily)
  GET /api/reports/monthly-sales    (reports.monthly)   Flask used Postgres-only `to_char`; SQLite (tests) uses `strftime` — same 'YYYY-MM'
  GET /api/reports/profit           (reports.profit)
  GET /api/reports/low-stock        (login only)
  GET /api/reports/stock-valuation  (login only)

All sale aggregates include refund rows (negative), exactly like Flask.
"""
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.batches import _batch
from app.core.billing import round2
from app.core.deps import ClientContext, get_tenant, require_client, require_permission
from app.core.shop import LOW_STOCK_THRESHOLD
from app.core.tenancy import TenantScope
from app.database import get_db
from app.models.business import Product, ProductBatch, Sale, SaleItem
from app.routers.products import _prod

router = APIRouter(prefix="/api/reports", tags=["reports"])


@router.get("/expiring-stock")
def expiring_stock_report(
    days: str = "",
    ctx: ClientContext = Depends(require_permission("reports.expiry")),
    t: TenantScope = Depends(get_tenant),
):
    try:
        day_count = max(1, min(int(days or 90), 730))
        today = date.today()
        cutoff = today + timedelta(days=day_count)
        rows = (
            t.query(ProductBatch)
            .filter(ProductBatch.qty_remaining > 0, ProductBatch.expiry_date.isnot(None))
            .filter(ProductBatch.expiry_date <= cutoff)
            .order_by(ProductBatch.expiry_date.asc())
            .all()
        )

        report = []
        total_value = 0.0
        expired_count = 0
        for batch in rows:
            product = batch.product
            days_left = (batch.expiry_date - today).days
            value = round((batch.purchase_price or 0) * batch.qty_remaining, 2)
            total_value += value
            if days_left < 0:
                expired_count += 1
            item = _batch(batch)
            item.update({
                "product_name": product.name if product else None,
                "days_left": days_left,
                "value": value,
                "status": "expired" if days_left < 0 else (
                    "critical" if days_left <= 30 else "warning" if days_left <= 60 else "notice"
                ),
            })
            report.append(item)

        return {
            "success": True, "report": report, "days": day_count,
            "expired_count": expired_count, "total_value": round(total_value, 2),
        }
    except Exception:
        raise HTTPException(status_code=500, detail="Something went wrong. Please try again.")


_GENERIC = "Something went wrong. Please try again."


def _month_expr(db: Session):
    """'YYYY-MM' of sale_date. Postgres: to_char (as Flask). SQLite (tests only): strftime."""
    if db.get_bind().dialect.name == "sqlite":
        return func.strftime("%Y-%m", Sale.sale_date)
    return func.to_char(Sale.sale_date, "YYYY-MM")


def _sales_agg_columns():
    return (
        func.count(Sale.id).label("bill_count"),
        func.coalesce(func.sum(Sale.subtotal), 0).label("subtotal"),
        func.coalesce(func.sum(Sale.discount), 0).label("discount"),
        func.coalesce(func.sum(Sale.gst_amount), 0).label("gst_amount"),
        func.coalesce(func.sum(Sale.grand_total), 0).label("total"),
        func.coalesce(func.sum(Sale.profit), 0).label("profit"),
    )


def _agg_row(r, key: str, value) -> dict:
    return {key: value, "bill_count": r.bill_count,
            "subtotal": round2(r.subtotal), "discount": round2(r.discount),
            "gst_amount": round2(r.gst_amount), "total": round2(r.total), "profit": round2(r.profit)}


@router.get("/daily-sales")
def daily_sales(
    ctx: ClientContext = Depends(require_permission("reports.daily")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    try:
        day = func.date(Sale.sale_date)
        rows = (
            db.query(day.label("day"), *_sales_agg_columns())
            .filter(Sale.client_id == t.client_id)
            .group_by(day).order_by(day.desc()).all()
        )
        return {"success": True, "report": [_agg_row(r, "day", str(r.day)) for r in rows]}
    except Exception:
        raise HTTPException(status_code=500, detail=_GENERIC)


@router.get("/monthly-sales")
def monthly_sales(
    ctx: ClientContext = Depends(require_permission("reports.monthly")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    try:
        month = _month_expr(db)
        rows = (
            db.query(month.label("month"), *_sales_agg_columns())
            .filter(Sale.client_id == t.client_id)
            .group_by(month).order_by(month.desc()).all()
        )
        return {"success": True, "report": [_agg_row(r, "month", r.month) for r in rows]}
    except Exception:
        raise HTTPException(status_code=500, detail=_GENERIC)


@router.get("/profit")
def profit_report(
    ctx: ClientContext = Depends(require_permission("reports.profit")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    try:
        cid = t.client_id
        agg = db.query(
            func.coalesce(func.sum(Sale.subtotal - Sale.discount), 0).label("revenue"),
            func.coalesce(func.sum(Sale.profit), 0).label("profit"),
        ).filter(Sale.client_id == cid).one()

        rows = (
            db.query(
                SaleItem.product_name,
                func.sum(SaleItem.quantity).label("total_qty"),
                func.sum(SaleItem.total_price).label("revenue"),
                func.sum(SaleItem.purchase_price * SaleItem.quantity).label("cost"),
            )
            .filter(SaleItem.client_id == cid)
            .group_by(SaleItem.product_name)
            .order_by(func.sum(SaleItem.total_price).desc()).all()
        )
        report = [{"product_name": r.product_name, "total_qty": r.total_qty,
                   "revenue": round2(r.revenue), "cost": round2(r.cost),
                   "profit": round2(r.revenue - r.cost)} for r in rows]
        return {
            "success": True,
            "total_revenue": round2(agg.revenue),
            "total_cost": round2(agg.revenue - agg.profit),
            "total_profit": round2(agg.profit),
            "report": report,
        }
    except Exception:
        raise HTTPException(status_code=500, detail=_GENERIC)


@router.get("/low-stock")
def low_stock_report(
    ctx: ClientContext = Depends(require_client),
    t: TenantScope = Depends(get_tenant),
):
    try:
        rows = (
            t.query(Product)
            .filter(Product.stock_qty < func.coalesce(Product.low_stock_threshold, LOW_STOCK_THRESHOLD))
            .order_by(Product.stock_qty.asc()).all()
        )
        return {"success": True, "report": [_prod(p) for p in rows]}
    except Exception:
        raise HTTPException(status_code=500, detail=_GENERIC)


@router.get("/stock-valuation")
def stock_valuation(
    ctx: ClientContext = Depends(require_client),
    t: TenantScope = Depends(get_tenant),
):
    try:
        rows = t.query(Product).order_by(Product.name.asc()).all()
        report = []
        tp = ts = 0.0
        for p in rows:
            pv = round2(p.purchase_price * p.stock_qty)
            sv = round2(p.selling_price * p.stock_qty)
            tp += pv
            ts += sv
            d = _prod(p)
            d.update({"purchase_value": pv, "selling_value": sv, "potential_profit": round2(sv - pv)})
            report.append(d)
        return {
            "success": True, "report": report,
            "total_purchase_value": round2(tp),
            "total_selling_value": round2(ts),
            "total_potential_profit": round2(ts - tp),
        }
    except Exception:
        raise HTTPException(status_code=500, detail=_GENERIC)
