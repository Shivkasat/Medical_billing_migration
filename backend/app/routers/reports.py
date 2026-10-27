"""
Client reports router — Step 4g (expiring stock, Flask routes.py L1092) + Step 4p (Flask routes.py L1451-L1551):

  GET /api/reports/daily-sales      (reports.daily)
  GET /api/reports/monthly-sales    (reports.monthly)   Flask used Postgres-only `to_char`; SQLite (tests) uses `strftime` — same 'YYYY-MM'
  GET /api/reports/profit           (reports.profit)   date range + KPIs + chart series + paginated product table (core/profit_report.py)
  GET /api/reports/profit/export    (reports.profit)   same product table, all matching rows, CSV
  GET /api/reports/low-stock        (login only)
  GET /api/reports/stock-valuation  (login only)

All sale aggregates include refund rows (negative), exactly like Flask.
"""
import csv
import io
from datetime import date, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core import profit_report
from app.core import branch_stock as bs
from app.core.batches import _batch
from app.core.branches import Scope, branch_scope
from app.core.billing import round2
from app.core.date_filter import sale_date_bounds
from app.core.deps import ClientContext, get_tenant, require_client, require_permission
from app.core.shop import LOW_STOCK_THRESHOLD
from app.core.tenancy import TenantScope
from app.database import get_db
from app.models.business import Product, ProductBatch, Sale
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
    scope: Scope = Depends(branch_scope),   # D39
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
        query = scope.apply(query, ProductBatch.branch_id)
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
    scope: Scope = Depends(branch_scope),
):
    try:
        day = func.date(Sale.sale_date)
        rows = (
            scope.apply(db.query(day.label("day"), *_sales_agg_columns()).filter(Sale.client_id == t.client_id), Sale.branch_id)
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
    scope: Scope = Depends(branch_scope),
):
    try:
        month = _month_expr(db)
        rows = (
            scope.apply(db.query(month.label("month"), *_sales_agg_columns()).filter(Sale.client_id == t.client_id), Sale.branch_id)
            .group_by(month).order_by(month.desc()).all()
        )
        return {"success": True, "report": [_agg_row(r, "month", r.month) for r in rows]}
    except Exception:
        raise HTTPException(status_code=500, detail=_GENERIC)


def _profit_args(date_from: str, date_to: str, compare_from: str, compare_to: str, sort: str,
                 product_filter: str, page: int, page_size: int):
    """Parse + validate the query string BEFORE any try/except, so a bad request is a clean 400 (never a generic 500)."""
    d1, d2 = profit_report.parse_day(date_from, "From date"), profit_report.parse_day(date_to, "To date")
    c1, c2 = profit_report.parse_day(compare_from, "Compare from"), profit_report.parse_day(compare_to, "Compare to")
    page, page_size = profit_report.validate_options(sort, product_filter, page, page_size)
    return d1, d2, c1, c2, page, page_size


@router.get("/profit")
def profit_report_endpoint(
    date_from: str = "",          # local day, inclusive; blank = no lower bound (both blank = All time)
    date_to: str = "",
    tz_offset: int = 0,           # JS getTimezoneOffset() minutes (India = -330), same as Sales History
    compare_from: str = "",       # optional previous period (needs a dated current period)
    compare_to: str = "",
    q: str = "",                  # product table only: search / sort / filter / page never change the KPIs or charts
    sort: str = "profit_desc",
    product_filter: str = "all",  # all | loss | profit
    category: str = "",
    page: int = 1,
    page_size: int = profit_report.DEFAULT_PAGE_SIZE,
    ctx: ClientContext = Depends(require_permission("reports.profit")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
    scope: Scope = Depends(branch_scope),
):
    d1, d2, c1, c2, page, page_size = _profit_args(date_from, date_to, compare_from, compare_to, sort, product_filter, page, page_size)
    try:
        return profit_report.build_report(
            db, t.client_id, date_from=d1, date_to=d2, tz_offset=tz_offset, compare_from=c1, compare_to=c2,
            q=q, sort=sort, product_filter=product_filter, category=category, page=page, page_size=page_size, scope=scope,
        )
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=500, detail=_GENERIC)


def _csv_safe(v):
    """Spreadsheet formula guard: a product name starting with = + - @ would run as a formula in Excel."""
    return "'" + v if isinstance(v, str) and v[:1] in ("=", "+", "-", "@") else v


@router.get("/profit/export")
def profit_export(
    date_from: str = "",
    date_to: str = "",
    tz_offset: int = 0,
    q: str = "",
    sort: str = "profit_desc",
    product_filter: str = "all",
    category: str = "",
    ctx: ClientContext = Depends(require_permission("reports.profit")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
    scope: Scope = Depends(branch_scope),
):
    """The product-wise table for the chosen period + table filters, ALL matching rows (not just the visible page), as CSV."""
    d1, d2, _, _, _, _ = _profit_args(date_from, date_to, "", "", sort, product_filter, 1, 1)
    start, end = sale_date_bounds(d1, d2, tz_offset)
    try:
        data = profit_report.product_page(db, t.client_id, start, end, q=q, sort=sort, product_filter=product_filter,
                                          category=category, page=1, page_size=1, paginate=False, scope=scope)
        out = io.StringIO()
        out.write("\ufeff")        # BOM so Excel reads UTF-8 names correctly
        w = csv.writer(out)
        w.writerow(["Product", "Category", "Quantity Sold", "Net Revenue", "COGS", "Gross Profit", "Gross Margin %", "Profit per Unit"])
        for r in data["rows"]:
            w.writerow([_csv_safe(r["product_name"]), _csv_safe(r["category"] or ""), r["total_qty"], r["revenue"], r["cost"],
                        r["profit"], "" if r["margin_pct"] is None else r["margin_pct"],
                        "" if r["profit_per_unit"] is None else r["profit_per_unit"]])
        tag = f"{d1 or 'start'}_{d2 or 'today'}"
        return Response(out.getvalue(), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f"attachment; filename=profit_by_product_{tag}.csv"})
    except Exception:
        raise HTTPException(status_code=500, detail=_GENERIC)


@router.get("/low-stock")
def low_stock_report(
    ctx: ClientContext = Depends(require_client),
    t: TenantScope = Depends(get_tenant),
    scope: Scope = Depends(branch_scope),
):
    try:
        if scope.ids is None:
            rows = (
                t.query(Product)
                .filter(Product.stock_qty < func.coalesce(Product.low_stock_threshold, LOW_STOCK_THRESHOLD))
                .order_by(Product.stock_qty.asc()).all()
            )
            return {"success": True, "report": [_prod(p) for p in rows]}
        # D39: "low" is judged on the chosen branch's own stock
        qty = bs.scope_qty(t.db, t.client_id, scope)
        low = [p for p in t.query(Product).all()
               if qty.get(p.id, 0) < (p.low_stock_threshold if p.low_stock_threshold is not None else LOW_STOCK_THRESHOLD)]
        low.sort(key=lambda p: (qty.get(p.id, 0), p.id))
        out = []
        for p in low:
            d = _prod(p)
            d["stock_qty"] = qty.get(p.id, 0)
            out.append(d)
        return {"success": True, "report": out}
    except Exception:
        raise HTTPException(status_code=500, detail=_GENERIC)


@router.get("/stock-valuation")
def stock_valuation(
    ctx: ClientContext = Depends(require_client),
    t: TenantScope = Depends(get_tenant),
    scope: Scope = Depends(branch_scope),
):
    try:
        rows = t.query(Product).order_by(Product.name.asc()).all()
        qty = bs.scope_qty(t.db, t.client_id, scope)   # D39: the chosen branch's units (all branches = the shop total)
        report = []
        tp = ts = 0.0
        for p in rows:
            n = qty.get(p.id, 0)
            pv = round2(p.purchase_price * n)
            sv = round2(p.selling_price * n)
            tp += pv
            ts += sv
            d = _prod(p)
            d["stock_qty"] = n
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
