"""
Client reports router — Step 4g (expiring stock, Flask routes.py L1092) + Step 4p (Flask routes.py L1451-L1551):

  GET /api/reports/daily-sales      (reports.daily)
  GET /api/reports/monthly-sales    (reports.monthly)   Flask used Postgres-only `to_char`; SQLite (tests) uses `strftime` — same 'YYYY-MM'
  GET /api/reports/profit           (reports.profit)   date range + KPIs + chart series + paginated product table (core/profit_report.py)
  GET /api/reports/profit/export    (reports.profit)   same product table, all matching rows, CSV
  GET /api/reports/sales-summary    (reports.daily for day/week, reports.monthly for month)  ONE report, grouped day | week | month, date range + pagination
  GET /api/reports/billwise         (reports.daily)   one row per bill, filters + pagination, totals over ALL matching bills
  GET /api/reports/billwise/export  (reports.daily)   same filters, CSV
  GET /api/reports/gst              (reports.daily)   GST by rate: output (sales less credit notes) + input (purchases), core/gst_report.py
  GET /api/reports/gst/export       (reports.daily)   CSV: section=rates | bills | purchases
  GET /api/reports/stock-movement   (inventory.view) dead / slow stock + top sellers, core/stock_movement.py
  GET /api/reports/stock-movement/export (inventory.view) CSV of the same view
  GET /api/reports/ageing           (reports.daily)   outstanding (udhaar) ageing by customer, core/outstanding_ageing.py
  GET /api/reports/ageing/export    (reports.daily)   CSV: section=customers | bills
  GET /api/reports/low-stock        (login only)      q / category filters + pagination
  GET /api/reports/stock-valuation  (login only)      q / category / stock filters, product-wise or category-wise, pagination
  GET /api/reports/stock-categories (login only)      category names for the filter dropdown

All sale aggregates include refund rows (negative), exactly like Flask.
"""
import csv
import io
from datetime import date, datetime, timedelta, timezone
from math import ceil
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import DateTime, Numeric, and_, case, cast, func, or_
from sqlalchemy.orm import Session

from app.core import gst_report, profit_report, stock_movement as sm
from app.core import outstanding_ageing as oa
from app.core import branch_stock as bs
from app.core.batches import _batch
from app.core.branches import Scope, branch_scope
from app.core.billing import round2
from app.core.return_settlement import RETURN_CREDIT, recorded_cash_refund
from app.core.audit import log_tenant_action
from app.core.branches import active_branch
from app.core.date_filter import MAX_TZ_OFFSET_MIN, filter_sales_by_bounds, sale_date_bounds
from app.core.deps import ClientContext, get_tenant, require_client, require_permission
from app.core.shop import LOW_STOCK_THRESHOLD
from app.core.tenancy import TenantScope
from app.database import get_db
from app.models.branch import Branch
from app.models.business import CashClosing, Expense, Product, ProductBatch, Sale, SaleItem, SalePayment
from app.models.platform import Client
from app.routers.products import _prod

router = APIRouter(prefix="/api/reports", tags=["reports"])


def _cash_activity(t: TenantScope, scope: Scope, day: date, tz_offset: int) -> dict:
    start, end = sale_date_bounds(day, day, tz_offset)
    sales = filter_sales_by_bounds(scope.apply(t.query(Sale), Sale.branch_id), Sale, start, end)
    has_payments = t.query(SalePayment).filter(SalePayment.sale_id == Sale.id).exists()
    receipts = (
        t.query(SalePayment).join(Sale, Sale.id == SalePayment.sale_id)
        .filter(Sale.client_id == t.client_id, SalePayment.paid_at >= start, SalePayment.paid_at < end)
        .filter(SalePayment.mode != RETURN_CREDIT)
    )
    amounts = {"cash": 0.0, "upi": 0.0, "card": 0.0, "other": 0.0}
    modes = scope.apply(receipts, Sale.branch_id).with_entities(SalePayment.mode, func.sum(SalePayment.amount)).group_by(SalePayment.mode)
    paid = func.coalesce(Sale.amount_paid, Sale.grand_total)
    direct = sales.filter(Sale.grand_total > 0, ~has_payments, paid > 0, Sale.payment_mode != "Due")
    for rows in (modes, direct.with_entities(Sale.payment_mode, func.sum(paid)).group_by(Sale.payment_mode)):
        for mode, amount in rows:
            key = (mode or "").strip().lower()
            amounts[key if key in amounts else "other"] += amount or 0
    expenses = scope.apply(t.query(Expense), Expense.branch_id).filter(Expense.expense_date == day)
    cash_expenses = expenses.filter(func.lower(Expense.payment_mode) == "cash").with_entities(func.sum(Expense.amount)).scalar()
    total_refunds = sales.filter(Sale.grand_total < 0).with_entities(func.sum(Sale.grand_total)).scalar()
    recorded = round2(sum(recorded_cash_refund(sale) for sale in sales.filter(Sale.grand_total < 0).all()))
    return {**{key: round2(value) for key, value in amounts.items()},
            "cash_expenses": round2(cash_expenses or 0), "total_refunds": round2(-(total_refunds or 0)),
            "cash_refunds_recorded": recorded}


class CashClosingInput(BaseModel):
    opening: float = Field(ge=0, le=100_000_000, allow_inf_nan=False)
    counted: float = Field(ge=0, le=100_000_000, allow_inf_nan=False)
    cash_refunds: float = Field(ge=0, le=100_000_000, allow_inf_nan=False)


@router.get("/cash-closing")
def read_cash_closing(
    day: date,
    tz_offset: int = 0,
    ctx: ClientContext = Depends(require_permission("reports.daily")),
    t: TenantScope = Depends(get_tenant),
    branch: Branch = Depends(active_branch),
    scope: Scope = Depends(branch_scope),
):
    activity = _cash_activity(t, Scope((branch.id,), scope.default_id), day, tz_offset)
    closing = t.query(CashClosing).filter_by(day=day, branch_id=branch.id).first()
    return {"activity": activity, "closing": closing.snapshot if closing else None}


@router.put("/cash-closing")
def save_cash_closing(
    request: Request,
    day: date,
    data: CashClosingInput,
    tz_offset: int = 0,
    ctx: ClientContext = Depends(require_permission("reports.daily")),
    t: TenantScope = Depends(get_tenant),
    branch: Branch = Depends(active_branch),
    scope: Scope = Depends(branch_scope),
):
    t.db.query(Client.id).filter(Client.id == t.client_id).with_for_update().one()
    activity = _cash_activity(t, Scope((branch.id,), scope.default_id), day, tz_offset)
    opening, counted, refunds = round2(data.opening), round2(data.counted), round2(data.cash_refunds)
    if refunds < activity["cash_refunds_recorded"]:
        raise HTTPException(status_code=400, detail="Cash refunds cannot be less than the recorded cash payouts.")
    expected = round2(opening + activity["cash"] - activity["cash_expenses"] - refunds)
    closed_at = datetime.now(timezone.utc)
    snapshot = {**activity, "opening": opening, "counted": counted, "cash_refunds": refunds,
                "expected": expected, "difference": round2(counted - expected), "closed_at": closed_at.isoformat()}
    closing = t.query(CashClosing).filter_by(day=day, branch_id=branch.id).first()
    if closing is None:
        closing = t.create(CashClosing, day=day, branch_id=branch.id)
    closing.snapshot, closing.closed_by, closing.closed_at = snapshot, ctx.user.id, closed_at
    log_tenant_action(t.db, ctx, request, "reports.cash_closing", f"Branch {branch.id}, {day}: difference {snapshot['difference']}")
    t.db.commit()
    return {"activity": activity, "closing": snapshot}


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


# ── shared list helpers (paging, product filters) ────────────────────────────

LIST_PAGE_SIZE = 25
UNCATEGORIZED = "Uncategorized"     # label of products with no category (NULL or blank)
NO_CATEGORY = "__none__"            # `category=__none__` filters to exactly those products
MAX_EXPORT_ROWS = 50000


def _paging(page: int, page_size: int):
    """Clamp the paging inputs (never a 500 for page=0 / page_size=100000)."""
    return max(1, page), max(1, min(page_size, profit_report.MAX_PAGE_SIZE))


def _page_meta(total: int, page: int, page_size: int) -> dict:
    return {"total": total, "page": page, "page_size": page_size, "pages": max(1, ceil(total / page_size))}


def _like(q: str) -> str:
    """LIKE pattern for a typed search: % and _ typed by the user are literal characters, not wildcards."""
    return "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _product_conds(client_id: int, q: str, category: str, in_stock_only: bool = False) -> list:
    conds = [Product.client_id == client_id]
    q = (q or "").strip()
    if q:
        like = _like(q)
        conds.append(or_(Product.name.ilike(like, escape="\\"), Product.brand.ilike(like, escape="\\"),
                         Product.barcode.ilike(like, escape="\\")))
    cat = (category or "").strip()
    if cat == NO_CATEGORY:
        conds.append(or_(Product.category.is_(None), func.trim(Product.category) == ""))
    elif cat:
        conds.append(func.lower(Product.category) == cat.lower())
    if in_stock_only:
        conds.append(Product.stock_qty > 0)
    return conds


@router.get("/stock-categories")
def stock_categories(
    ctx: ClientContext = Depends(require_client),
    t: TenantScope = Depends(get_tenant),
):
    """Distinct product categories of this shop (filter dropdown of Low Stock / Valuation)."""
    try:
        rows = (t.db.query(Product.category).filter(Product.client_id == t.client_id)
                .filter(Product.category.isnot(None), func.trim(Product.category) != "")
                .distinct().order_by(Product.category.asc()).all())
        has_blank = t.db.query(Product.id).filter(*_product_conds(t.client_id, "", NO_CATEGORY)).first() is not None
        seen, names = set(), []
        for (name,) in rows:                      # "Tablets" and "tablets" are one category (the filter ignores case)
            if name.strip().lower() not in seen:
                seen.add(name.strip().lower())
                names.append(name.strip())
        return {"success": True, "categories": names, "has_uncategorized": has_blank}
    except Exception:
        raise HTTPException(status_code=500, detail=_GENERIC)


# ── low stock (filters + pagination) ─────────────────────────────────────────

@router.get("/low-stock")
def low_stock_report(
    q: str = "",
    category: str = "",
    page: int = 1,
    page_size: int = LIST_PAGE_SIZE,
    ctx: ClientContext = Depends(require_client),
    t: TenantScope = Depends(get_tenant),
    scope: Scope = Depends(branch_scope),
):
    """
    Products under their minimum. `q` searches name / brand / barcode, `category` one category (`__none__` = uncategorised).
    ONE page per request (default 25, max 100), stock ascending then id so the pages never overlap or skip a row.
    """
    page, page_size = _paging(page, page_size)
    try:
        conds = _product_conds(t.client_id, q, category)
        threshold = func.coalesce(Product.low_stock_threshold, LOW_STOCK_THRESHOLD)
        if scope.ids is None:
            base = t.db.query(Product).filter(*conds).filter(Product.stock_qty < threshold)
            total = base.count()
            page = min(page, _page_meta(total, 1, page_size)["pages"])
            rows = base.order_by(Product.stock_qty.asc(), Product.id.asc()).offset((page - 1) * page_size).limit(page_size).all()
            return {"success": True, "report": [_prod(p) for p in rows], **_page_meta(total, page, page_size)}
        # D39: "low" is judged on the chosen branch's own stock, so it is filtered in Python (still only the q/category-matching products)
        qty = bs.scope_qty(t.db, t.client_id, scope)
        low = [p for p in t.db.query(Product).filter(*conds).all()
               if qty.get(p.id, 0) < (p.low_stock_threshold if p.low_stock_threshold is not None else LOW_STOCK_THRESHOLD)]
        low.sort(key=lambda p: (qty.get(p.id, 0), p.id))
        total = len(low)
        page = min(page, _page_meta(total, 1, page_size)["pages"])
        out = []
        for p in low[(page - 1) * page_size: page * page_size]:
            d = _prod(p)
            d["stock_qty"] = qty.get(p.id, 0)
            out.append(d)
        return {"success": True, "report": out, **_page_meta(total, page, page_size)}
    except Exception:
        raise HTTPException(status_code=500, detail=_GENERIC)


# ── stock valuation (filters, product-wise / category-wise, pagination) ──────

_VAL_GROUPS = {"product", "category"}


def _val_row(p: Product, n: int) -> dict:
    pv = round2((p.purchase_price or 0) * n)
    sv = round2((p.selling_price or 0) * n)
    d = _prod(p)
    d["stock_qty"] = n
    d.update({"purchase_value": pv, "selling_value": sv, "potential_profit": round2(sv - pv)})
    return d


def _cat_row(name: str, count: int, units: int, pv: float, sv: float) -> dict:
    return {"category": name, "product_count": int(count or 0), "stock_qty": int(units or 0),
            "purchase_value": round2(pv), "selling_value": round2(sv), "potential_profit": round2(round2(sv) - round2(pv))}


@router.get("/stock-valuation")
def stock_valuation(
    q: str = "",
    category: str = "",
    group: str = "product",       # product | category
    in_stock_only: str = "0",     # "1" hides products with no stock
    page: int = 1,
    page_size: int = LIST_PAGE_SIZE,
    ctx: ClientContext = Depends(require_client),
    t: TenantScope = Depends(get_tenant),
    scope: Scope = Depends(branch_scope),
):
    """
    Stock value (buy / sell / potential profit). The three totals ALWAYS cover every product that matches the filters, not just
    the visible page. group=product lists products (name ascending, one page); group=category lists one row per category.
    """
    if group not in _VAL_GROUPS:
        raise HTTPException(status_code=400, detail="Unknown group.")
    page, page_size = _paging(page, page_size)
    only_stock = in_stock_only == "1"
    try:
        if scope.ids is None:
            return _valuation_sql(t, q, category, group, only_stock, page, page_size)
        return _valuation_branch(t, scope, q, category, group, only_stock, page, page_size)
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=500, detail=_GENERIC)


def _valuation_sql(t: TenantScope, q, category, group, only_stock, page, page_size) -> dict:
    """All-branches / single-shop view: totals, grouping and paging are done by the database (no full product list in memory)."""
    db = t.db
    conds = _product_conds(t.client_id, q, category, in_stock_only=only_stock)
    qty = func.coalesce(Product.stock_qty, 0)
    # round each row to paise IN SQL, so the total is the sum of the rows you see (same as the old per-row round2)
    pv = func.round(cast(func.coalesce(Product.purchase_price, 0) * qty, Numeric(18, 4)), 2)
    sv = func.round(cast(func.coalesce(Product.selling_price, 0) * qty, Numeric(18, 4)), 2)
    n_products, units, tp, ts = db.query(func.count(Product.id), func.coalesce(func.sum(qty), 0),
                                         func.coalesce(func.sum(pv), 0), func.coalesce(func.sum(sv), 0)).filter(*conds).one()
    tp, ts = round2(tp), round2(ts)
    out = {"success": True, "group": group, "total_purchase_value": tp, "total_selling_value": ts,
           "total_potential_profit": round2(ts - tp), "product_count": int(n_products or 0), "total_units": int(units or 0)}
    if group == "product":
        total = int(n_products or 0)
        page = min(page, _page_meta(total, 1, page_size)["pages"])
        rows = (db.query(Product).filter(*conds).order_by(Product.name.asc(), Product.id.asc())
                .offset((page - 1) * page_size).limit(page_size).all())
        out["report"] = [_val_row(p, int(p.stock_qty or 0)) for p in rows]
    else:
        label = func.coalesce(func.nullif(func.trim(Product.category), ""), UNCATEGORIZED)
        key = func.lower(label)       # "Tablets" and "tablets" are ONE category here, as in the category filter
        grouped = (db.query(func.min(label).label("cat"), func.count(Product.id).label("n"), func.coalesce(func.sum(qty), 0).label("units"),
                            func.coalesce(func.sum(pv), 0).label("pv"), func.coalesce(func.sum(sv), 0).label("sv"))
                   .filter(*conds).group_by(key))
        total = db.query(func.count()).select_from(grouped.subquery()).scalar() or 0
        page = min(page, _page_meta(total, 1, page_size)["pages"])
        rows = grouped.order_by(key.asc()).offset((page - 1) * page_size).limit(page_size).all()
        out["report"] = [_cat_row(r.cat, r.n, r.units, r.pv, r.sv) for r in rows]
    out.update(_page_meta(total, page, page_size))
    return out


def _valuation_branch(t: TenantScope, scope: Scope, q, category, group, only_stock, page, page_size) -> dict:
    """D39: a branch's own units come from the branch stock table, so the sums are made in Python (only q/category-matching products)."""
    conds = _product_conds(t.client_id, q, category)
    qty = bs.scope_qty(t.db, t.client_id, scope)
    prods = [p for p in t.db.query(Product).filter(*conds).order_by(Product.name.asc(), Product.id.asc()).all()
             if not only_stock or qty.get(p.id, 0) > 0]
    rows = [_val_row(p, qty.get(p.id, 0)) for p in prods]
    tp = round2(sum(r["purchase_value"] for r in rows))
    ts = round2(sum(r["selling_value"] for r in rows))
    out = {"success": True, "group": group, "total_purchase_value": tp, "total_selling_value": ts,
           "total_potential_profit": round2(ts - tp), "product_count": len(rows), "total_units": sum(r["stock_qty"] for r in rows)}
    if group == "category":
        acc: dict[str, list] = {}       # lower-cased category -> [display name, products, units, buy value, sell value]
        for r in rows:
            c = (r["category"] or "").strip() or UNCATEGORIZED
            a = acc.setdefault(c.lower(), [c, 0, 0, 0.0, 0.0])
            a[1] += 1; a[2] += r["stock_qty"]; a[3] += r["purchase_value"]; a[4] += r["selling_value"]
        rows = [_cat_row(*a) for _, a in sorted(acc.items())]
    total = len(rows)
    page = min(page, _page_meta(total, 1, page_size)["pages"])
    out["report"] = rows[(page - 1) * page_size: page * page_size]
    out.update(_page_meta(total, page, page_size))
    return out


# ── sales summary: ONE report, grouped day | week | month ────────────────────

_SALE_GROUPS = {"day": "reports.daily", "week": "reports.daily", "month": "reports.monthly"}


def _need(ctx: ClientContext, code: str) -> None:
    if not ctx.user.has_permission(code):
        raise HTTPException(status_code=403, detail=f"Missing permission: {code}")


def _period_expr(db: Session, group: str, tz_offset: int):
    """
    The shop's LOCAL period of sale_date as text: day 'YYYY-MM-DD', week = its Monday 'YYYY-MM-DD', month 'YYYY-MM'.
    sale_date is UTC; `tz_offset` is JS getTimezoneOffset() (India = -330), so local = UTC - tz_offset minutes. Postgres goes through
    a naive UTC timestamp first, so the database session time zone can never move a bill to another day.
    """
    if db.get_bind().dialect.name == "sqlite":       # tests only
        local = func.datetime(Sale.sale_date, f"{-tz_offset:+d} minutes")
        if group == "day":
            return func.strftime("%Y-%m-%d", local)
        if group == "month":
            return func.strftime("%Y-%m", local)
        return func.date(local, "-6 days", "weekday 1")      # Monday of that week
    local = func.timezone("UTC", Sale.sale_date, type_=DateTime()) - timedelta(minutes=tz_offset)
    if group == "day":
        return func.to_char(local, "YYYY-MM-DD")
    if group == "month":
        return func.to_char(local, "YYYY-MM")
    return func.to_char(func.date_trunc("week", local), "YYYY-MM-DD")    # ISO week = Monday start


def _bill_columns():
    """Per-period numbers. Bills = completed bills (subtotal >= 0); refund rows (negative) are counted apart and still reduce the money."""
    return (
        func.coalesce(func.sum(case((Sale.subtotal >= 0, 1), else_=0)), 0).label("bill_count"),
        func.coalesce(func.sum(case((Sale.subtotal < 0, 1), else_=0)), 0).label("refund_count"),
        func.coalesce(func.sum(Sale.subtotal), 0).label("subtotal"),
        func.coalesce(func.sum(Sale.discount), 0).label("discount"),
        func.coalesce(func.sum(Sale.gst_amount), 0).label("gst_amount"),
        func.coalesce(func.sum(Sale.grand_total), 0).label("total"),
        func.coalesce(func.sum(Sale.profit), 0).label("profit"),
    )


def _bill_numbers(r) -> dict:
    return {"bill_count": int(r.bill_count or 0), "refund_count": int(r.refund_count or 0),
            "subtotal": round2(r.subtotal), "discount": round2(r.discount), "gst_amount": round2(r.gst_amount),
            "total": round2(r.total), "profit": round2(r.profit)}


@router.get("/sales-summary")
def sales_summary(
    group: str = "day",           # day | week | month
    date_from: str = "",          # local day, inclusive; blank = no lower bound
    date_to: str = "",
    tz_offset: int = 0,
    page: int = 1,
    page_size: int = LIST_PAGE_SIZE,
    ctx: ClientContext = Depends(require_client),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
    scope: Scope = Depends(branch_scope),
):
    """
    Sales per day, per week (Mon-Sun) or per month for a date range, newest first, one page per request. `totals` cover the whole
    range (every page). Needs reports.daily for day / week and reports.monthly for month.
    """
    if group not in _SALE_GROUPS:
        raise HTTPException(status_code=400, detail="Unknown group.")
    _need(ctx, _SALE_GROUPS[group])
    d1, d2 = profit_report.parse_day(date_from, "From date"), profit_report.parse_day(date_to, "To date")
    start, end = sale_date_bounds(d1, d2, tz_offset)       # 400 on a bad range / offset
    page, page_size = _paging(page, page_size)
    try:
        period = _period_expr(db, group, tz_offset)

        def scoped(query):
            query = filter_sales_by_bounds(query.filter(Sale.client_id == t.client_id), Sale, start, end)
            return scope.apply(query, Sale.branch_id)

        grouped = scoped(db.query(period.label("period"), *_bill_columns())).group_by(period)
        total = db.query(func.count()).select_from(grouped.subquery()).scalar() or 0
        page = min(page, _page_meta(total, 1, page_size)["pages"])
        rows = grouped.order_by(period.desc()).offset((page - 1) * page_size).limit(page_size).all()
        totals = _bill_numbers(scoped(db.query(*_bill_columns())).one())
        report = []
        for r in rows:
            item = {"period": r.period, **_bill_numbers(r)}
            if group == "week":
                item["period_end"] = (date.fromisoformat(r.period) + timedelta(days=6)).isoformat()
            report.append(item)
        return {"success": True, "group": group, "report": report, "totals": totals, **_page_meta(total, page, page_size)}
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=500, detail=_GENERIC)


# ── bill-wise report ─────────────────────────────────────────────────────────

_BILL_SORTS = {"date_desc", "date_asc", "amount_desc", "amount_asc"}
_BILL_STATUS = {"all", "paid", "partial", "due"}
_BILL_KIND = {"all", "sales", "refunds"}


def _billwise_args(date_from, date_to, tz_offset, status, kind, sort):
    """Validate BEFORE any try/except, so a bad request is a clean 400."""
    d1, d2 = profit_report.parse_day(date_from, "From date"), profit_report.parse_day(date_to, "To date")
    start, end = sale_date_bounds(d1, d2, tz_offset)
    if status not in _BILL_STATUS:
        raise HTTPException(status_code=400, detail="Unknown status.")
    if kind not in _BILL_KIND:
        raise HTTPException(status_code=400, detail="Unknown bill type.")
    if sort not in _BILL_SORTS:
        raise HTTPException(status_code=400, detail="Unknown sort.")
    return d1, d2, start, end


def _billwise_base(db: Session, t: TenantScope, scope: Scope, start, end, q, status, payment_mode, kind):
    """-> (pay subquery, paid expr, due expr, filter list). Paid = the larger of the payment rows and sales.amount_paid (core/billing.sale_paid)."""
    pay = (db.query(SalePayment.sale_id.label("sid"), func.sum(SalePayment.amount).label("amt"))
           .filter(SalePayment.client_id == t.client_id).group_by(SalePayment.sale_id).subquery())
    rows_paid = func.coalesce(pay.c.amt, 0)
    stored_paid = func.coalesce(Sale.amount_paid, 0)
    paid = case((rows_paid > stored_paid, rows_paid), else_=stored_paid)
    due = case((and_(Sale.subtotal >= 0, func.coalesce(Sale.grand_total, 0) > paid), func.coalesce(Sale.grand_total, 0) - paid), else_=0)
    conds = [Sale.client_id == t.client_id]
    if start is not None:
        conds.append(Sale.sale_date >= start)
    if end is not None:
        conds.append(Sale.sale_date < end)
    q = (q or "").strip()
    if q:
        like = _like(q)
        conds.append(or_(Sale.invoice_no.ilike(like, escape="\\"), Sale.customer_name.ilike(like, escape="\\"),
                         Sale.customer_phone.ilike(like, escape="\\")))
    if status != "all":
        conds.append(Sale.status == status)
    mode = (payment_mode or "").strip()
    if mode:
        conds.append(func.lower(Sale.payment_mode) == mode.lower())
    if kind == "sales":
        conds.append(Sale.subtotal >= 0)
    elif kind == "refunds":
        conds.append(Sale.subtotal < 0)
    return pay, paid, due, conds


def _bill_order(sort: str):
    return {"date_desc": (Sale.sale_date.desc(), Sale.id.desc()), "date_asc": (Sale.sale_date.asc(), Sale.id.asc()),
            "amount_desc": (Sale.grand_total.desc(), Sale.id.desc()), "amount_asc": (Sale.grand_total.asc(), Sale.id.asc())}[sort]


def _bill_row(s: Sale, paid: float, due: float, items: int) -> dict:
    return {"id": s.id, "invoice_no": s.invoice_no, "sale_date": s.sale_date.isoformat() if s.sale_date else None,
            "customer_name": s.customer_name, "customer_phone": s.customer_phone, "payment_mode": s.payment_mode,
            "status": s.status, "is_refund": (s.subtotal or 0) < 0, "item_count": items,
            "subtotal": round2(s.subtotal), "discount": round2(s.discount), "gst_amount": round2(s.gst_amount),
            "grand_total": round2(s.grand_total), "profit": round2(s.profit), "amount_paid": round2(paid), "due": round2(due)}


@router.get("/billwise")
def billwise_report(
    date_from: str = "",
    date_to: str = "",
    tz_offset: int = 0,
    q: str = "",                  # invoice no / customer name / phone
    status: str = "all",          # all | paid | partial | due
    payment_mode: str = "",
    kind: str = "all",            # all | sales | refunds
    sort: str = "date_desc",
    page: int = 1,
    page_size: int = LIST_PAGE_SIZE,
    ctx: ClientContext = Depends(require_permission("reports.daily")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
    scope: Scope = Depends(branch_scope),
):
    """One row per bill (refund rows included, flagged), one page per request. `totals` cover every matching bill, not just the page."""
    d1, d2, start, end = _billwise_args(date_from, date_to, tz_offset, status, kind, sort)
    page, page_size = _paging(page, page_size)
    try:
        pay, paid, due, conds = _billwise_base(db, t, scope, start, end, q, status, payment_mode, kind)

        def scoped(query):
            return scope.apply(query.outerjoin(pay, pay.c.sid == Sale.id).filter(*conds), Sale.branch_id)

        agg = scoped(db.query(
            func.coalesce(func.sum(case((Sale.subtotal >= 0, 1), else_=0)), 0), func.coalesce(func.sum(case((Sale.subtotal < 0, 1), else_=0)), 0),
            func.coalesce(func.sum(Sale.subtotal), 0), func.coalesce(func.sum(Sale.discount), 0), func.coalesce(func.sum(Sale.gst_amount), 0),
            func.coalesce(func.sum(Sale.grand_total), 0), func.coalesce(func.sum(Sale.profit), 0), func.coalesce(func.sum(due), 0),
        ).select_from(Sale)).one()
        bills, refunds, sub, disc, gst, grand, profit, due_total = agg
        total = int(bills or 0) + int(refunds or 0)
        page = min(page, _page_meta(total, 1, page_size)["pages"])
        rows = (scoped(db.query(Sale, paid.label("paid"), due.label("due")).select_from(Sale))
                .order_by(*_bill_order(sort)).offset((page - 1) * page_size).limit(page_size).all())
        counts = {}
        if rows:
            counts = dict(db.query(SaleItem.sale_id, func.count(SaleItem.id))
                          .filter(SaleItem.client_id == t.client_id, SaleItem.sale_id.in_([r[0].id for r in rows]))
                          .group_by(SaleItem.sale_id).all())
        return {
            "success": True,
            "report": [_bill_row(s, pd, du, counts.get(s.id, 0)) for s, pd, du in rows],
            "totals": {"bill_count": int(bills or 0), "refund_count": int(refunds or 0), "subtotal": round2(sub), "discount": round2(disc),
                       "gst_amount": round2(gst), "grand_total": round2(grand), "profit": round2(profit), "due": round2(due_total)},
            **_page_meta(total, page, page_size),
        }
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=500, detail=_GENERIC)


@router.get("/billwise/export")
def billwise_export(
    date_from: str = "",
    date_to: str = "",
    tz_offset: int = 0,
    q: str = "",
    status: str = "all",
    payment_mode: str = "",
    kind: str = "all",
    sort: str = "date_desc",
    ctx: ClientContext = Depends(require_permission("reports.daily")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
    scope: Scope = Depends(branch_scope),
):
    """The bill-wise table for the chosen filters, ALL matching bills (capped at 50,000; `X-Rows-Truncated: 1` when cut), as CSV."""
    d1, d2, start, end = _billwise_args(date_from, date_to, tz_offset, status, kind, sort)
    try:
        pay, paid, due, conds = _billwise_base(db, t, scope, start, end, q, status, payment_mode, kind)
        query = scope.apply(db.query(Sale, paid.label("paid"), due.label("due")).select_from(Sale)
                            .outerjoin(pay, pay.c.sid == Sale.id).filter(*conds), Sale.branch_id)
        rows = query.order_by(*_bill_order(sort)).limit(MAX_EXPORT_ROWS + 1).all()
        truncated = len(rows) > MAX_EXPORT_ROWS
        out = io.StringIO()
        out.write("\ufeff")
        w = csv.writer(out)
        w.writerow(["Invoice", "Date (UTC)", "Customer", "Phone", "Type", "Payment Mode", "Status", "Subtotal", "Discount", "GST",
                    "Grand Total", "Paid", "Due", "Profit"])
        for s, pd, du in rows[:MAX_EXPORT_ROWS]:
            w.writerow([_csv_safe(s.invoice_no), s.sale_date.isoformat() if s.sale_date else "", _csv_safe(s.customer_name or ""),
                        _csv_safe(s.customer_phone or ""), "Refund" if (s.subtotal or 0) < 0 else "Sale", _csv_safe(s.payment_mode or ""),
                        s.status or "", round2(s.subtotal), round2(s.discount), round2(s.gst_amount), round2(s.grand_total),
                        round2(pd), round2(du), round2(s.profit)])
        headers = {"Content-Disposition": f"attachment; filename=billwise_{d1 or 'start'}_{d2 or 'today'}.csv"}
        if truncated:
            headers["X-Rows-Truncated"] = "1"
        return Response(out.getvalue(), media_type="text/csv; charset=utf-8", headers=headers)
    except Exception:
        raise HTTPException(status_code=500, detail=_GENERIC)


# ── GST report (module 2) ────────────────────────────────────────────────────

GST_SECTIONS = ("rates", "bills", "purchases", "hsn")


def _gst_args(date_from: str, date_to: str, tz_offset: int):
    """Validated OUTSIDE the try blocks (their catch-all would turn a 400 into a 500)."""
    d1 = profit_report.parse_day(date_from, "From")
    d2 = profit_report.parse_day(date_to, "To")
    start, end = sale_date_bounds(d1, d2, tz_offset)      # 400 for a reversed range / impossible offset
    return d1, d2, start, end


@router.get("/gst")
def gst_report_endpoint(
    date_from: str = "",
    date_to: str = "",
    tz_offset: int = 0,
    ctx: ClientContext = Depends(require_permission("reports.daily")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
    scope: Scope = Depends(branch_scope),
):
    """GST by rate for the chosen local days: output = sales less credit notes (CGST / SGST halves), input = purchase lines."""
    d1, d2, start, end = _gst_args(date_from, date_to, tz_offset)
    try:
        data = gst_report.build(db, t.client_id, start, end, d1, d2, scope)
        return {"success": True, "period": {"from": d1.isoformat() if d1 else None, "to": d2.isoformat() if d2 else None,
                                            "all_time": not (d1 or d2)}, **data}
    except Exception:
        raise HTTPException(status_code=500, detail=_GENERIC)


@router.get("/gst/export")
def gst_export(
    section: str = "rates",
    date_from: str = "",
    date_to: str = "",
    tz_offset: int = 0,
    ctx: ClientContext = Depends(require_permission("reports.daily")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
    scope: Scope = Depends(branch_scope),
):
    """CSV of the GST report. section=rates (summary by rate) | bills (one row per sale / credit note) | purchases (one row per line)."""
    if section not in GST_SECTIONS:
        raise HTTPException(status_code=400, detail="section must be rates, bills, purchases or hsn.")
    d1, d2, start, end = _gst_args(date_from, date_to, tz_offset)
    try:
        out = io.StringIO()
        out.write("\ufeff")        # BOM so Excel reads UTF-8 names correctly
        w = csv.writer(out)
        truncated = False
        if section == "rates":
            header, rows = gst_report.rates_csv_rows(gst_report.build(db, t.client_id, start, end, d1, d2, scope))
            w.writerow(header)
            w.writerows(rows)
        elif section == "hsn":
            w.writerow(["HSN", "GST %", "Net Taxable Value", "Net GST Amount"])
            for row in gst_report.sales_by_hsn(db, t.client_id, start, end, scope):
                w.writerow([_csv_safe(row["hsn"]), row["rate"], row["taxable"], row["gst"]])
        elif section == "bills":
            q = profit_report._scoped_sales(db, t.client_id, start, end, scope).order_by(Sale.sale_date.asc(), Sale.id.asc())
            rows = q.limit(MAX_EXPORT_ROWS + 1).all()
            truncated = len(rows) > MAX_EXPORT_ROWS
            w.writerow(gst_report.BILL_HEADER)
            for s in rows[:MAX_EXPORT_ROWS]:
                r = gst_report.bill_csv_row(s, tz_offset)
                w.writerow([_csv_safe(v) for v in r])
        else:
            rows = gst_report.purchase_lines(db, t.client_id, d1, d2, scope)
            truncated = len(rows) > MAX_EXPORT_ROWS
            w.writerow(gst_report.PURCHASE_HEADER)
            for p, supplier, gstin in rows[:MAX_EXPORT_ROWS]:
                w.writerow([_csv_safe(v) for v in gst_report.purchase_csv_row(p, supplier, gstin)])
        headers = {"Content-Disposition": f"attachment; filename=gst_{section}_{d1 or 'start'}_{d2 or 'today'}.csv"}
        if truncated:
            headers["X-Rows-Truncated"] = "1"
        return Response(out.getvalue(), media_type="text/csv; charset=utf-8", headers=headers)
    except Exception:
        raise HTTPException(status_code=500, detail=_GENERIC)


# ── dead / slow stock + top sellers (module 3) ───────────────────────────────

def _movement_args(view, days, cover_days, sort, top_n, tz_offset, local_date, ctx):
    """Validated OUTSIDE the try blocks (their catch-all would turn a 400 / 403 into a 500)."""
    view, days, cover_days = sm.check_view(view), sm.check_days(days), sm.check_cover(cover_days)
    sort, top_n = sm.check_sort(sort), sm.check_top_n(top_n)
    if abs(tz_offset) > MAX_TZ_OFFSET_MIN:
        raise HTTPException(status_code=400, detail="Invalid time zone offset.")
    today = profit_report.parse_day(local_date, "local_date") or date.today()
    include_revenue = ctx.user.has_permission("reports.daily")
    if sort == "revenue" and not include_revenue:
        raise HTTPException(status_code=403, detail="Missing permission: reports.daily")      # revenue = sales money
    return view, days, cover_days, sort, top_n, today, include_revenue


@router.get("/stock-movement")
def stock_movement_report(
    view: str = "dead",            # dead | slow | top
    days: int = sm.DEFAULT_DAYS,
    cover_days: int = sm.DEFAULT_COVER,
    sort: str = "qty",             # top sellers: qty | revenue
    top_n: int = sm.TOP_DEFAULT,
    q: str = "",
    category: str = "",
    page: int = 1,
    page_size: int = LIST_PAGE_SIZE,
    tz_offset: int = 0,
    local_date: str = "",
    ctx: ClientContext = Depends(require_permission("inventory.view")),
    t: TenantScope = Depends(get_tenant),
    scope: Scope = Depends(branch_scope),
):
    """The three cards (dead / slow / too-new) always cover every matching product; `rows` is the chosen view, one page for dead / slow."""
    view, days, cover_days, sort, top_n, today, include_revenue = _movement_args(view, days, cover_days, sort, top_n, tz_offset, local_date, ctx)
    page, page_size = _paging(page, page_size)
    try:
        data = sm.analyse(t.db, t.client_id, _product_conds(t.client_id, q, category), days=days, cover_days=cover_days,
                          local_today=today, tz_offset=tz_offset, scope=scope)
        out = {"success": True, "view": view, "window": data["window"], "cover_days": cover_days, "summary": data["summary"],
               "can_see_revenue": include_revenue}
        if view == "top":
            rows = sm.top_sellers(data["sellers"], sort, top_n, include_revenue)
            return {**out, "sort": sort, "top_n": top_n, "rows": rows, **_page_meta(len(rows), 1, max(len(rows), 1))}
        allrows = data[view]
        page = min(page, _page_meta(len(allrows), 1, page_size)["pages"])
        return {**out, "rows": allrows[(page - 1) * page_size: page * page_size], **_page_meta(len(allrows), page, page_size)}
    except Exception:
        raise HTTPException(status_code=500, detail=_GENERIC)


@router.get("/stock-movement/export")
def stock_movement_export(
    view: str = "dead",
    days: int = sm.DEFAULT_DAYS,
    cover_days: int = sm.DEFAULT_COVER,
    sort: str = "qty",
    top_n: int = sm.TOP_DEFAULT,
    q: str = "",
    category: str = "",
    tz_offset: int = 0,
    local_date: str = "",
    ctx: ClientContext = Depends(require_permission("inventory.view")),
    t: TenantScope = Depends(get_tenant),
    scope: Scope = Depends(branch_scope),
):
    """CSV of the chosen view with the same filters: every row (not just the visible page), capped at 50,000."""
    view, days, cover_days, sort, top_n, today, include_revenue = _movement_args(view, days, cover_days, sort, top_n, tz_offset, local_date, ctx)
    try:
        data = sm.analyse(t.db, t.client_id, _product_conds(t.client_id, q, category), days=days, cover_days=cover_days,
                          local_today=today, tz_offset=tz_offset, scope=scope)
        header, rows = sm.csv_table(view, data, sort, top_n, include_revenue)
        truncated = len(rows) > sm.MAX_EXPORT_ROWS
        out = io.StringIO()
        out.write("\ufeff")
        w = csv.writer(out)
        w.writerow(header)
        for r in rows[:sm.MAX_EXPORT_ROWS]:
            w.writerow([_csv_safe(v) for v in r])
        headers = {"Content-Disposition": f"attachment; filename=stock_{view}_{days}d_{today}.csv"}
        if truncated:
            headers["X-Rows-Truncated"] = "1"
        return Response(out.getvalue(), media_type="text/csv; charset=utf-8", headers=headers)
    except Exception:
        raise HTTPException(status_code=500, detail=_GENERIC)


# ── outstanding ageing (module 4) ────────────────────────────────────────────

def _ageing_args(sort, bucket, tz_offset, local_date):
    """Validated OUTSIDE the try blocks (their catch-all would turn a 400 into a 500)."""
    sort, bucket = oa.check_sort(sort), oa.check_bucket(bucket)
    if abs(tz_offset) > MAX_TZ_OFFSET_MIN:
        raise HTTPException(status_code=400, detail="Invalid time zone offset.")
    return sort, bucket, profit_report.parse_day(local_date, "local_date") or date.today()


@router.get("/ageing")
def ageing_report(
    q: str = "",                 # customer name / phone
    sort: str = "total",         # total | oldest | name
    bucket: str = "",            # b0 | b31 | b61 | b90 = only customers owing in that age bucket
    page: int = 1,
    page_size: int = LIST_PAGE_SIZE,
    tz_offset: int = 0,
    local_date: str = "",
    ctx: ClientContext = Depends(require_permission("reports.daily")),
    t: TenantScope = Depends(get_tenant),
    scope: Scope = Depends(branch_scope),
):
    """Who owes how much, by how old the bills are. The summary covers every customer matching `q`; `customers` is one page."""
    sort, bucket, today = _ageing_args(sort, bucket, tz_offset, local_date)
    page, page_size = _paging(page, page_size)
    try:
        data = oa.build(t.db, t.client_id, local_today=today, tz_offset=tz_offset, q=q, sort=sort, bucket=bucket, scope=scope)
        rows = data["customers"]
        page = min(page, _page_meta(len(rows), 1, page_size)["pages"])
        return {"success": True, "as_of": today.isoformat(), "summary": data["summary"],
                "customers": rows[(page - 1) * page_size: page * page_size], **_page_meta(len(rows), page, page_size)}
    except Exception:
        raise HTTPException(status_code=500, detail=_GENERIC)


@router.get("/ageing/export")
def ageing_export(
    section: str = "customers",  # customers | bills
    q: str = "",
    sort: str = "total",
    bucket: str = "",
    tz_offset: int = 0,
    local_date: str = "",
    ctx: ClientContext = Depends(require_permission("reports.daily")),
    t: TenantScope = Depends(get_tenant),
    scope: Scope = Depends(branch_scope),
):
    """CSV with the same filters: one row per customer, or one row per unpaid bill. Every row (not just a page), capped at 50,000."""
    if section not in ("customers", "bills"):
        raise HTTPException(status_code=400, detail="section must be customers or bills.")
    sort, bucket, today = _ageing_args(sort, bucket, tz_offset, local_date)
    try:
        data = oa.build(t.db, t.client_id, local_today=today, tz_offset=tz_offset, q=q, sort=sort, bucket=bucket, scope=scope)
        header, rows = oa.csv_table(section, data["customers"])
        truncated = len(rows) > oa.MAX_EXPORT_ROWS
        out = io.StringIO()
        out.write("\ufeff")
        w = csv.writer(out)
        w.writerow(header)
        for r in rows[:oa.MAX_EXPORT_ROWS]:
            w.writerow([_csv_safe(v) for v in r])
        headers = {"Content-Disposition": f"attachment; filename=ageing_{section}_{today}.csv"}
        if truncated:
            headers["X-Rows-Truncated"] = "1"
        return Response(out.getvalue(), media_type="text/csv; charset=utf-8", headers=headers)
    except Exception:
        raise HTTPException(status_code=500, detail=_GENERIC)
