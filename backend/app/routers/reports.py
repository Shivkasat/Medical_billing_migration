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


def _bounded_days(raw: str, default: int, low: int, high: int, label: str) -> int:
    """Optional window setting from the query string: blank = default, out of range = clamped, not a number = 400."""
    if not (raw or "").strip():
        return default
    try:
        return max(low, min(int(raw), high))
    except ValueError:
        raise HTTPException(status_code=400, detail=f"{label} must be a whole number of days.")


@router.get("/expiring-stock")
def expiring_stock_report(
    days: str = "",
    critical_days: str = "",
    warning_days: str = "",
    supplier_id: str = "",
    include_expired: str = "1",
    ctx: ClientContext = Depends(require_permission("reports.expiry")),
    t: TenantScope = Depends(get_tenant),
):
    """
    Batches with stock left that expire within `days` (default 90, 1..730; the shop picks it, nothing is fixed).
    Optional, all additive (defaults reproduce the original report exactly):
      critical_days / warning_days  colour bands: <= critical = "critical", <= warning = "warning", else "notice" (default 30 / 60)
      supplier_id                   one supplier's batches ("none" = batches with no supplier)
      include_expired               "0" hides batches that are already past expiry
    """
    try:
        day_count = max(1, min(int(days or 90), 730))
        crit = _bounded_days(critical_days, 30, 0, 730, "Critical days")
        warn = max(crit, _bounded_days(warning_days, 60, 0, 730, "Warning days"))
        sup = (supplier_id or "").strip().lower()
        sup_id = None
        if sup and sup != "none":
            try:
                sup_id = int(sup)
            except ValueError:
                raise HTTPException(status_code=400, detail="Supplier id must be a number.")
        today = date.today()
        cutoff = today + timedelta(days=day_count)
        query = (
            t.query(ProductBatch)
            .filter(ProductBatch.qty_remaining > 0, ProductBatch.expiry_date.isnot(None))
            .filter(ProductBatch.expiry_date <= cutoff)
        )
        if include_expired == "0":
            query = query.filter(ProductBatch.expiry_date >= today)
        if sup == "none":
            query = query.filter(ProductBatch.supplier_id.is_(None))
        elif sup_id is not None:
            query = query.filter(ProductBatch.supplier_id == sup_id)
        rows = query.order_by(ProductBatch.expiry_date.asc()).all()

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
                    "critical" if days_left <= crit else "warning" if days_left <= warn else "notice"
                ),
            })
            report.append(item)

        return {
            "success": True, "report": report, "days": day_count,
            "critical_days": crit, "warning_days": warn,
            "expired_count": expired_count, "total_value": round(total_value, 2),
        }
    except HTTPException:
        raise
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
