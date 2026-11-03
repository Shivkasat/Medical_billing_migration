"""
Dead / slow stock + top sellers (module 3) - GET /api/reports/stock-movement and /stock-movement/export.
Plain per-product sums, classified in Python (no database-specific SQL), so the screen, the cards and the CSV cannot disagree.

WINDOW   the last N local days ending `local_date` (the browser's today), N one of 7 / 14 / 30 / 60 / 90 / 180 / 365 (default 90),
         counted like the Dashboard's "7 Days": today + the N-1 days before it.
SOLD     per product (sale_items.product_id; lines of a deleted product have no id and are skipped), net of refunds:
         qty = sum(sign * quantity), sign = -1 on refund rows (subtotal < 0); revenue = the profit report's rule (line total less the
         bill discount share, WITHOUT GST, refund lines negative).
STOCK    units now: the shop total, or the chosen branch's (core/branch_stock.scope_qty - the same numbers as Low Stock / Valuation).
STOCKED  the day a product was last put on the shelf = the later of its creation day and its last purchase line (any branch).
         A product stocked less than N days ago has not had a fair chance to sell, so it is NOT judged (counted as `too_new`).

DEAD     in stock (> 0), stocked at least N days ago, and net sold qty in the window <= 0.
SLOW     in stock, stocked at least N days ago, sold something (net qty > 0) but days of cover >= `cover_days` (30 / 60 / 90 / 180 / 365,
         default 90), where days of cover = stock / (net qty / N) - how long today's stock lasts at the window's own pace.
VALUE    capital tied up = units x purchase_price (selling value shown beside it). Rows are listed biggest value first.
TOP      products with net qty > 0 in the window, ranked by units (default) or revenue, top_n 5-50 (default 10), with stock now,
         days of cover and an "out of stock" flag (a best seller with no stock is the most expensive kind of gap).
Revenue is only returned to a user who also has `reports.daily` (the stock permission alone must not reveal sales money).
"""
from datetime import date, timedelta
from typing import Optional

from fastapi import HTTPException
from sqlalchemy import case, func
from sqlalchemy.orm import Session

from app.core import branch_stock as bs
from app.core.billing import round2
from app.core.date_filter import filter_sales_by_bounds, sale_date_bounds
from app.core.gst_report import local_day
from app.models.business import Product, Purchase, Sale, SaleItem

VIEWS = ("dead", "slow", "top")
WINDOWS = (7, 14, 30, 60, 90, 180, 365)
COVERS = (30, 60, 90, 180, 365)
SORTS = ("qty", "revenue")
DEFAULT_DAYS = 90
DEFAULT_COVER = 90
TOP_DEFAULT = 10
TOP_MIN, TOP_MAX = 5, 50
MAX_EXPORT_ROWS = 50000


# ── input checks (the router calls these BEFORE its try/except) ──────────────

def check_view(v: str) -> str:
    v = (v or "dead").strip().lower()
    if v not in VIEWS:
        raise HTTPException(status_code=400, detail="view must be dead, slow or top.")
    return v


def check_days(d: int) -> int:
    if d not in WINDOWS:
        raise HTTPException(status_code=400, detail="days must be one of " + ", ".join(map(str, WINDOWS)) + ".")
    return d


def check_cover(c: int) -> int:
    if c not in COVERS:
        raise HTTPException(status_code=400, detail="cover_days must be one of " + ", ".join(map(str, COVERS)) + ".")
    return c


def check_sort(s: str) -> str:
    s = (s or "qty").strip().lower()
    if s not in SORTS:
        raise HTTPException(status_code=400, detail="sort must be qty or revenue.")
    return s


def check_top_n(n: int) -> int:
    return max(TOP_MIN, min(TOP_MAX, n))


# ── per-product sums ─────────────────────────────────────────────────────────

def _sold(db: Session, cid: int, start, end, scope) -> dict:
    sign = case((Sale.subtotal < 0, -1), else_=1)
    share = case(
        (func.coalesce(Sale.subtotal, 0) != 0, SaleItem.total_price * (1 - func.coalesce(Sale.discount, 0) / Sale.subtotal)),
        else_=SaleItem.total_price,
    )
    q = (db.query(SaleItem.product_id, func.sum(sign * SaleItem.quantity), func.sum(share))
         .join(Sale, Sale.id == SaleItem.sale_id)
         .filter(SaleItem.client_id == cid, Sale.client_id == cid, SaleItem.product_id.isnot(None)))
    q = filter_sales_by_bounds(q, Sale, start, end)
    if scope is not None:
        q = scope.apply(q, Sale.branch_id)
    return {pid: (int(qty or 0), float(rev or 0)) for pid, qty, rev in q.group_by(SaleItem.product_id).all()}


def _last_sold(db: Session, cid: int, scope) -> dict:
    """Latest real bill (not a refund row) per product, all time."""
    q = (db.query(SaleItem.product_id, func.max(Sale.sale_date))
         .join(Sale, Sale.id == SaleItem.sale_id)
         .filter(SaleItem.client_id == cid, Sale.client_id == cid, SaleItem.product_id.isnot(None), func.coalesce(Sale.subtotal, 0) >= 0))
    if scope is not None:
        q = scope.apply(q, Sale.branch_id)
    return {pid: dt for pid, dt in q.group_by(SaleItem.product_id).all()}


def _last_stocked(db: Session, cid: int) -> dict:
    rows = (db.query(Purchase.product_id, func.max(Purchase.date))
            .filter(Purchase.client_id == cid, Purchase.product_id.isnot(None)).group_by(Purchase.product_id).all())
    return {pid: d for pid, d in rows if d}


# ── classification ───────────────────────────────────────────────────────────

def analyse(db: Session, cid: int, conds: list, *, days: int, cover_days: int, local_today: date, tz_offset: int, scope=None) -> dict:
    d_from = local_today - timedelta(days=days - 1)
    start, end = sale_date_bounds(d_from, local_today, tz_offset)
    prods = (db.query(Product.id, Product.name, Product.brand, Product.category, Product.purchase_price, Product.selling_price,
                      Product.created_at).filter(*conds).all())
    if scope is not None:
        stock = bs.scope_qty(db, cid, scope)                   # the shop total, or the chosen branch(es) - same as Low Stock / Valuation
    else:
        stock = {pid: int(n or 0) for pid, n in db.query(Product.id, Product.stock_qty).filter(Product.client_id == cid).all()}
    sold = _sold(db, cid, start, end, scope)
    last = _last_sold(db, cid, scope)
    stocked = _last_stocked(db, cid)

    dead, slow, sellers = [], [], []
    in_stock = too_new = 0
    for p in prods:
        n = int(stock.get(p.id, 0) or 0)
        qty, revenue = sold.get(p.id, (0, 0.0))
        last_day = local_day(last.get(p.id), tz_offset) or None
        if qty > 0:
            sellers.append({
                "product_id": p.id, "product_name": p.name, "category": p.category, "qty_sold": qty, "revenue": round2(revenue),
                "stock_qty": n, "out_of_stock": n <= 0,
                "days_of_cover": round(n / (qty / days), 1) if n > 0 else 0.0,
            })
        if n <= 0:
            continue
        in_stock += 1
        bought = stocked.get(p.id)
        stocked_day = max(filter(None, (local_day(p.created_at, tz_offset), bought.isoformat() if bought else "")), default="")
        age = (local_today - date.fromisoformat(stocked_day)).days if stocked_day else 10 ** 6
        if age < days:
            too_new += 1
            continue
        cover = round(n / (qty / days), 1) if qty > 0 else None
        if qty > 0 and cover < cover_days:
            continue                                                      # selling at a healthy pace
        row = {
            "product_id": p.id, "product_name": p.name, "brand": p.brand, "category": p.category, "stock_qty": n,
            "purchase_price": round2(p.purchase_price), "stock_value": round2(n * float(p.purchase_price or 0)),
            "selling_value": round2(n * float(p.selling_price or 0)), "qty_sold": qty, "last_sold": last_day,
            "days_since_sale": (local_today - date.fromisoformat(last_day)).days if last_day else None,
            "days_of_cover": cover, "stocked_on": stocked_day or None,
        }
        (slow if qty > 0 else dead).append(row)
    key = lambda r: (-r["stock_value"], r["product_name"].lower(), r["product_id"])
    dead.sort(key=key)
    slow.sort(key=key)
    return {
        "window": {"days": days, "from": d_from.isoformat(), "to": local_today.isoformat()},
        "cover_days": cover_days,
        "summary": {
            "in_stock_products": in_stock, "too_new": too_new,
            "dead_count": len(dead), "dead_value": round2(sum(r["stock_value"] for r in dead)),
            "dead_selling_value": round2(sum(r["selling_value"] for r in dead)),
            "slow_count": len(slow), "slow_value": round2(sum(r["stock_value"] for r in slow)),
            "slow_selling_value": round2(sum(r["selling_value"] for r in slow)),
        },
        "dead": dead, "slow": slow, "sellers": sellers,
    }


def top_sellers(sellers: list, sort: str, top_n: int, include_revenue: bool) -> list:
    if sort == "revenue":
        order = lambda r: (-r["revenue"], -r["qty_sold"], r["product_name"].lower(), r["product_id"])
    else:
        order = lambda r: (-r["qty_sold"], -r["revenue"], r["product_name"].lower(), r["product_id"])
    out = []
    for i, r in enumerate(sorted(sellers, key=order)[:top_n], start=1):
        row = dict(r, rank=i)
        if not include_revenue:
            row["revenue"] = None
        out.append(row)
    return out


# ── CSV ──────────────────────────────────────────────────────────────────────

def csv_table(view: str, data: dict, sort: str, top_n: int, include_revenue: bool):
    """(header, rows) for the chosen view - ALL rows (not just the visible page), capped by the caller."""
    if view == "top":
        header = ["Rank", "Product", "Category", "Units Sold"] + (["Revenue"] if include_revenue else []) + ["Stock Now", "Days of Cover", "Out of Stock"]
        rows = []
        for r in top_sellers(data["sellers"], sort, top_n, include_revenue):
            rows.append([r["rank"], r["product_name"], r["category"] or "", r["qty_sold"]] + ([r["revenue"]] if include_revenue else [])
                        + [r["stock_qty"], r["days_of_cover"], "Yes" if r["out_of_stock"] else ""])
        return header, rows
    header = ["Product", "Brand", "Category", "Stock", "Purchase Price", "Stock Value (cost)", "Selling Value", "Units Sold (window)",
              "Last Sold", "Days Since Last Sale", "Days of Cover", "Stocked On"]
    rows = [[r["product_name"], r["brand"] or "", r["category"] or "", r["stock_qty"], r["purchase_price"], r["stock_value"],
             r["selling_value"], r["qty_sold"], r["last_sold"] or "Never sold", "" if r["days_since_sale"] is None else r["days_since_sale"],
             "" if r["days_of_cover"] is None else r["days_of_cover"], r["stocked_on"] or ""] for r in data[view]]
    return header, rows
