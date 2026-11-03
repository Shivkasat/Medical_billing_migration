"""
Profit analytics service (Reports -> Profit). One place for every definition, so KPI cards, charts, comparison, insights and
the product table can never disagree.

DATA SOURCES (audited, see PROJECT_DOCS changelog #20)
  sales.sale_date      UTC timestamp. The shop's local day comes from the browser `tz_offset` (core/date_filter.py).
  sales.subtotal       sum of line totals BEFORE bill discount, BEFORE GST.
  sales.discount       bill-level discount (amount).
  sales.profit         stored at billing time = subtotal - cost - discount (cost = product.purchase_price at that moment).
  sale_items.purchase_price  the cost frozen on the line at billing time -> history does NOT move when product prices change.
  Refund = a NEW sale row (REF-...) with NEGATIVE subtotal / discount / profit; its items have POSITIVE quantity / purchase_price
  but NEGATIVE total_price. So a refund row must be read with sign -1 (the legacy report added refund quantity and cost, a bug).

DEFINITIONS
  Net revenue   = sum(subtotal - discount)   over all sale rows in the period (refunds are negative rows). GST is NOT revenue.
  Gross profit  = sum(sales.profit)          (stored value; same as Net revenue - COGS)
  COGS          = Net revenue - Gross profit
  Gross margin  = Gross profit / Net revenue * 100   (None when revenue <= 0)
  Bills         = completed bills = sale rows with subtotal >= 0 (REF- rows are NOT bills; counted separately as `refunds`).
                  Due / partial bills count: this is sales (accrual) profit, not cash profit.
  Avg bill      = Net revenue / Bills   (None when no bills)
  Product row   = per product_name: qty = sum(sign * qty), cost = sum(sign * purchase_price * qty),
                  revenue = sum(line total less the line's pro-rata share of the bill discount) - the same split refunds use.
  Net profit    = Gross profit - Expenses (module 5: the `expenses` table, rows whose day lies in [date_from, date_to]; no dates = all
                  time; same branch scope). Returned in the separate `expenses` block, `kpis` keeps the gross figures. Stock purchases are
                  not expenses (their cost is already in COGS), so nothing is counted twice.
NOT TRACKED in this app (so not invented): cancelled bills (no such status), branches. The KPI cards stay "Gross Profit"; only
the `expenses.net_profit` figure is called Net Profit.
"""
from datetime import date, timedelta
from typing import Optional

from fastapi import HTTPException
from sqlalchemy import case, func, literal_column, or_
from sqlalchemy.orm import Session

from app.core import expenses as expense_core
from app.core.billing import round2
from app.core.date_filter import filter_sales_by_bounds, sale_date_bounds
from app.models.business import Product, Sale, SaleItem

LOW_MARGIN_PCT = 10.0     # "unusually low margin" insight: profitable, but below this %
DEFAULT_PAGE_SIZE = 25
MAX_PAGE_SIZE = 100
INSIGHT_LIST = 5

SORTS = {"profit_desc", "profit_asc", "revenue_desc", "qty_desc", "margin_asc", "name_asc"}
PRODUCT_FILTERS = {"all", "loss", "profit"}


# ── validation ──────────────────────────────────────────────────────────────

def parse_day(raw: Optional[str], label: str) -> Optional[date]:
    raw = (raw or "").strip()
    if not raw:
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"{label} must be a date like 2026-10-26.")


def validate_options(sort: str, product_filter: str, page: int, page_size: int):
    if sort not in SORTS:
        raise HTTPException(status_code=400, detail="Unknown sort.")
    if product_filter not in PRODUCT_FILTERS:
        raise HTTPException(status_code=400, detail="Unknown product filter.")
    return max(1, page), max(1, min(page_size, MAX_PAGE_SIZE))


def _pct(num: float, den: float) -> Optional[float]:
    return round2(num / den * 100) if den and den > 0 else None


def _change_pct(cur: float, prev: float) -> Optional[float]:
    """% change vs the previous period; None (not 0) when the previous period is zero - growth is undefined, not flat."""
    return round2((cur - prev) / abs(prev) * 100) if prev else None


# ── KPIs ────────────────────────────────────────────────────────────────────

def _scoped_sales(db: Session, cid: int, start, end, scope=None):
    q = filter_sales_by_bounds(db.query(Sale).filter(Sale.client_id == cid), Sale, start, end)
    return scope.apply(q, Sale.branch_id) if scope is not None else q   # D39: one branch / the owner's all-branches view


def kpis(db: Session, cid: int, start, end, scope=None) -> dict:
    sub = func.coalesce(Sale.subtotal, 0)
    row = _scoped_sales(db, cid, start, end, scope).with_entities(
        func.coalesce(func.sum(case((sub >= 0, 1), else_=0)), 0).label("bills"),
        func.coalesce(func.sum(case((sub < 0, 1), else_=0)), 0).label("refunds"),
        func.coalesce(func.sum(sub - func.coalesce(Sale.discount, 0)), 0).label("revenue"),
        func.coalesce(func.sum(case((sub < 0, sub - func.coalesce(Sale.discount, 0)), else_=0)), 0).label("returns"),
        func.coalesce(func.sum(func.coalesce(Sale.profit, 0)), 0).label("profit"),
    ).one()
    revenue, profit = round2(row.revenue), round2(row.profit)
    bills = int(row.bills or 0)
    return {
        "revenue": revenue,
        "cogs": round2(revenue - profit),
        "gross_profit": profit,
        "gross_margin_pct": _pct(profit, revenue),
        "bills": bills,
        "refunds": int(row.refunds or 0),
        "returns_value": round2(-row.returns),     # positive number = money returned in the period (already inside revenue)
        "avg_bill": round2(revenue / bills) if bills else None,
    }


def net_block(db: Session, cid: int, date_from: Optional[date], date_to: Optional[date], k: dict, scope=None) -> dict:
    """Expenses of the same calendar days (plain dates, ends included; no dates = all time) and Net Profit = gross profit - expenses.
    Stock purchases are not expenses (their cost is already in cost of goods sold), so nothing is counted twice."""
    exp = expense_core.totals(db, cid, date_from, date_to, scope)
    net = expense_core.net_profit(k["gross_profit"], exp["total"])
    return {"total": exp["total"], "count": exp["count"], "top_categories": exp["by_category"][:5],
            "net_profit": net, "net_margin_pct": _pct(net, k["revenue"])}


def comparison(cur: dict, prev: dict) -> dict:
    has_data = bool(prev["bills"] or prev["refunds"])
    mp = None
    if cur["gross_margin_pct"] is not None and prev["gross_margin_pct"] is not None:
        mp = round2(cur["gross_margin_pct"] - prev["gross_margin_pct"])
    return {
        "has_data": has_data,
        "kpis": prev,
        "revenue_change_pct": _change_pct(cur["revenue"], prev["revenue"]) if has_data else None,
        "gross_profit_change_pct": _change_pct(cur["gross_profit"], prev["gross_profit"]) if has_data else None,
        "margin_change_pp": mp if has_data else None,
    }


# ── time series ─────────────────────────────────────────────────────────────

def granularity(date_from: Optional[date], date_to: Optional[date]) -> str:
    """hour (one day) / day (<= 31 days) / week (<= 92 days) / month (longer or open ranges)."""
    if not (date_from and date_to):
        return "month"
    days = (date_to - date_from).days + 1
    return "hour" if days == 1 else "day" if days <= 31 else "week" if days <= 92 else "month"


def _local_bucket(db: Session, shift_min: int, hourly: bool):
    """Local calendar day (or hour) of sale_date as text. `shift_min` = -tz_offset, an int validated by sale_date_bounds."""
    shift_min = int(shift_min)
    if db.get_bind().dialect.name == "sqlite":
        return func.strftime("%Y-%m-%d %H" if hourly else "%Y-%m-%d", Sale.sale_date, f"{shift_min:+d} minutes")
    zero = literal_column("0")
    local = func.timezone("UTC", Sale.sale_date) + func.make_interval(zero, zero, zero, zero, zero, literal_column(str(shift_min)))
    return func.to_char(local, "YYYY-MM-DD HH24" if hourly else "YYYY-MM-DD")


def _bucket_key(day: date, gran: str) -> str:
    if gran == "week":
        return (day - timedelta(days=day.weekday())).isoformat()     # Monday of that week
    if gran == "month":
        return day.strftime("%Y-%m")
    return day.isoformat()


def _expected_keys(date_from: date, date_to: date, gran: str):
    if gran == "hour":
        return [f"{date_from.isoformat()} {h:02d}" for h in range(24)]
    keys, d = [], date_from
    while d <= date_to:
        k = _bucket_key(d, gran)
        if not keys or keys[-1] != k:
            keys.append(k)
        d += timedelta(days=1)
    return keys


def timeseries(db: Session, cid: int, start, end, tz_offset: int, date_from, date_to, scope=None) -> dict:
    gran = granularity(date_from, date_to)
    expr = _local_bucket(db, -tz_offset, gran == "hour")
    sub = func.coalesce(Sale.subtotal, 0)
    rows = (
        _scoped_sales(db, cid, start, end, scope)
        .with_entities(
            expr.label("b"),
            func.sum(sub - func.coalesce(Sale.discount, 0)).label("revenue"),
            func.sum(func.coalesce(Sale.profit, 0)).label("profit"),
        )
        .group_by(expr).all()
    )
    acc: dict = {}
    for r in rows:
        if r.b is None:
            continue
        key = r.b if gran in ("hour", "day") else _bucket_key(date.fromisoformat(r.b[:10]), gran)
        slot = acc.setdefault(key, [0.0, 0.0])
        slot[0] += float(r.revenue or 0)
        slot[1] += float(r.profit or 0)
    if date_from and date_to:
        keys = _expected_keys(date_from, date_to, gran)
    else:                                       # All time: first..last month that has data, empty months in between = 0
        keys = sorted(acc)
        if keys:
            y, m = map(int, keys[0].split("-"))
            ly, lm = map(int, keys[-1].split("-"))
            keys = []
            while (y, m) <= (ly, lm):
                keys.append(f"{y:04d}-{m:02d}")
                y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    points = []
    for k in keys:
        rev, prof = acc.get(k, [0.0, 0.0])
        points.append({"bucket": k, "revenue": round2(rev), "cogs": round2(rev - prof), "gross_profit": round2(prof)})
    return {"granularity": gran, "points": points}


# ── products ────────────────────────────────────────────────────────────────

def _product_agg(db: Session, cid: int, start, end, scope=None):
    """Per-product aggregate subquery for the period (refund rows signed -1, bill discount shared pro-rata)."""
    sign = case((Sale.subtotal < 0, -1), else_=1)
    share = case(
        (func.coalesce(Sale.subtotal, 0) != 0,
         SaleItem.total_price * (1 - func.coalesce(Sale.discount, 0) / Sale.subtotal)),
        else_=SaleItem.total_price,
    )
    q = (
        db.query(
            SaleItem.product_name.label("product_name"),
            func.max(Product.category).label("category"),
            func.sum(sign * SaleItem.quantity).label("qty"),
            func.sum(share).label("revenue"),
            func.sum(sign * func.coalesce(SaleItem.purchase_price, 0) * SaleItem.quantity).label("cost"),
        )
        .join(Sale, Sale.id == SaleItem.sale_id)
        .outerjoin(Product, Product.id == SaleItem.product_id)
        .filter(SaleItem.client_id == cid, Sale.client_id == cid)
    )
    q = filter_sales_by_bounds(q, Sale, start, end)
    if scope is not None:
        q = scope.apply(q, Sale.branch_id)
    q = q.group_by(SaleItem.product_name)
    return q.subquery()


def _escape_like(s: str) -> str:
    return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _row(r) -> dict:
    revenue, cost, qty = round2(r.revenue or 0), round2(r.cost or 0), int(r.qty or 0)
    profit = round2(revenue - cost)
    return {
        "product_name": r.product_name, "category": r.category, "total_qty": qty,
        "revenue": revenue, "cost": cost, "profit": profit,
        "margin_pct": _pct(profit, revenue),
        "profit_per_unit": round2(profit / qty) if qty > 0 else None,
    }


def product_page(db: Session, cid: int, start, end, *, q: str, sort: str, product_filter: str,
                 category: str, page: int, page_size: int, paginate: bool = True, scope=None) -> dict:
    agg = _product_agg(db, cid, start, end, scope)
    profit = agg.c.revenue - agg.c.cost
    margin = case((agg.c.revenue > 0, profit / agg.c.revenue), else_=None)
    query = db.query(agg).filter(or_(agg.c.qty != 0, agg.c.revenue != 0, agg.c.cost != 0))
    if q.strip():
        query = query.filter(agg.c.product_name.ilike(f"%{_escape_like(q.strip())}%", escape="\\"))
    if category.strip():
        query = query.filter(agg.c.category == category.strip())
    if product_filter == "loss":
        query = query.filter(profit < 0)
    elif product_filter == "profit":
        query = query.filter(profit > 0)
    total = query.count()
    order = {
        "profit_desc": [profit.desc()], "profit_asc": [profit.asc()], "revenue_desc": [agg.c.revenue.desc()],
        "qty_desc": [agg.c.qty.desc()],
        "margin_asc": [case((agg.c.revenue > 0, 0), else_=1), margin.asc()],     # zero-revenue rows last
        "name_asc": [],
    }[sort]
    query = query.order_by(*order, agg.c.product_name.asc())
    if paginate:
        query = query.offset((page - 1) * page_size).limit(page_size)
    return {"total": total, "rows": [_row(r) for r in query.all()]}


def insights(db: Session, cid: int, start, end, scope=None) -> dict:
    """From the whole period (never the search / filter / page), top-1 and short lists straight from the same aggregate."""
    agg = _product_agg(db, cid, start, end, scope)
    profit = agg.c.revenue - agg.c.cost
    live = or_(agg.c.qty != 0, agg.c.revenue != 0, agg.c.cost != 0)

    def top(order):
        r = db.query(agg).filter(live).order_by(order, agg.c.product_name.asc()).first()
        return _row(r) if r else None

    loss_q = db.query(agg).filter(live, profit < 0)
    low_q = db.query(agg).filter(live, agg.c.revenue > 0, profit >= 0, profit / agg.c.revenue * 100 < LOW_MARGIN_PCT)
    return {
        "most_profitable": top(profit.desc()),
        "highest_revenue": top(agg.c.revenue.desc()),
        "top_selling": top(agg.c.qty.desc()),
        "loss_count": loss_q.count(),
        "loss_making": [_row(r) for r in loss_q.order_by(profit.asc(), agg.c.product_name.asc()).limit(INSIGHT_LIST)],
        "low_margin_count": low_q.count(),
        "low_margin": [_row(r) for r in low_q.order_by((profit / agg.c.revenue).asc(), agg.c.product_name.asc()).limit(INSIGHT_LIST)],
        "low_margin_below_pct": LOW_MARGIN_PCT,
    }


def categories(db: Session, cid: int) -> list:
    rows = (db.query(Product.category).filter(Product.client_id == cid, Product.category.isnot(None), Product.category != "")
            .distinct().order_by(Product.category.asc()).all())
    return [r[0] for r in rows]


# ── one call for the router ─────────────────────────────────────────────────

def build_report(db: Session, cid: int, *, date_from: Optional[date], date_to: Optional[date], tz_offset: int,
                 compare_from: Optional[date], compare_to: Optional[date], q: str, sort: str, product_filter: str,
                 category: str, page: int, page_size: int, scope=None) -> dict:
    start, end = sale_date_bounds(date_from, date_to, tz_offset)
    cmp_bounds = None
    if compare_from or compare_to:
        if not (compare_from and compare_to):
            raise HTTPException(status_code=400, detail="Comparison needs both dates.")
        if not (date_from and date_to):
            raise HTTPException(status_code=400, detail="Comparison needs a dated period (not All time).")
        cmp_bounds = sale_date_bounds(compare_from, compare_to, tz_offset)

    cur = kpis(db, cid, start, end, scope)
    prods = product_page(db, cid, start, end, q=q, sort=sort, product_filter=product_filter, category=category,
                         page=page, page_size=page_size, scope=scope)
    out = {
        "success": True,
        "period": {"from": date_from.isoformat() if date_from else None, "to": date_to.isoformat() if date_to else None,
                   "all_time": not (date_from or date_to)},
        "kpis": cur,
        "series": timeseries(db, cid, start, end, tz_offset, date_from, date_to, scope),
        "products": {"total": prods["total"], "page": page, "page_size": page_size,
                     "pages": max(1, -(-prods["total"] // page_size)), "rows": prods["rows"]},
        "insights": insights(db, cid, start, end, scope),
        "categories": categories(db, cid),
        "expenses": net_block(db, cid, date_from, date_to, cur, scope),     # module 5: expenses of the same days + Net Profit
        "comparison": None,
        # legacy keys (the old endpoint's shape) so nothing that read them breaks
        "total_revenue": cur["revenue"], "total_cost": cur["cogs"], "total_profit": cur["gross_profit"],
        "report": prods["rows"],
    }
    if cmp_bounds:
        prev = kpis(db, cid, cmp_bounds[0], cmp_bounds[1], scope)
        out["comparison"] = comparison(cur, prev)
        out["comparison"]["period"] = {"from": compare_from.isoformat(), "to": compare_to.isoformat()}
        prev_net = net_block(db, cid, compare_from, compare_to, prev, scope)
        out["comparison"]["expenses"] = prev_net
        out["comparison"]["net_profit_change_pct"] = (_change_pct(out["expenses"]["net_profit"], prev_net["net_profit"])
                                                       if out["comparison"]["has_data"] else None)
    return out
