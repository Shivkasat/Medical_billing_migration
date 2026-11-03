"""
Dashboard upgrade (module 1) - period selector, comparison, 30-day trend, top products, total udhaar.
One place for every definition so the cards, the chart and the table on the Dashboard cannot disagree.

PERIODS (the shop's LOCAL calendar days; the browser sends `local_date` = its today and `tz_offset` = JS getTimezoneOffset())
  today  -> today                          compared with YESTERDAY
  week   -> last 7 days incl. today        compared with the 7 days before that
  month  -> 1st of this month .. today     compared with the SAME number of days of the previous month
                                           (clamped to that month's last day, e.g. 30 Mar vs 1-28 Feb)

DEFINITIONS (same as the Dashboard cards that already existed)
  sales    = sum(sales.grand_total)  over all sale rows in the window (GST included; refund rows are negative, so they net out)
  profit   = sum(sales.profit)       (stored at billing time; refunds negative)
  bills    = sale rows with subtotal >= 0 ; refunds = rows with subtotal < 0 (REF- rows are not bills)
  change % = (current - previous) / |previous| * 100 ; None (not 0) when the previous window has no data / is zero
  trend    = the last 30 local days ending `local_date`, one point per day, days without a sale = 0
  top products = per product name for the SELECTED period, ranked by revenue (the profit-report product aggregate:
                 qty / revenue net of the bill discount and WITHOUT GST, refund lines signed -1)
  udhaar   = money still to be collected, ALL TIME (not period based): bills with grand_total > 0,
             balance = grand_total - max(sum(sale_payments), amount_paid)  [core/billing.sale_paid rule],
             only balances > 0.005 count. Walk-in bills without a phone ARE included (core/outstanding.py skips them
             because it exists for reminders; a total must not hide money that is owed). Refunds are not netted.
"""
import calendar
from datetime import date, timedelta
from typing import Optional

from fastapi import HTTPException
from sqlalchemy import case, func
from sqlalchemy.orm import Session

from app.core.billing import round2
from app.core.date_filter import MAX_TZ_OFFSET_MIN, sale_date_bounds
from app.core.profit_report import _change_pct, _local_bucket, _scoped_sales, product_page
from app.models.business import Sale, SalePayment

PERIODS = ("today", "week", "month")
TREND_DAYS = 30
TOP_N = 5
EPS = 0.005

# What the previous window is called (the UI prints "vs <label>").
COMPARE_LABEL = {"today": "yesterday", "week": "previous 7 days", "month": "same days last month"}


# ── input checks (called BEFORE the router's try/except, so a bad value is a 400 and not a swallowed 500) ──

def parse_period(raw: str) -> str:
    p = (raw or "").strip().lower() or "today"
    if p not in PERIODS:
        raise HTTPException(status_code=400, detail="period must be today, week or month.")
    return p


def parse_local_date(raw: str, fallback: date) -> date:
    raw = (raw or "").strip()
    if not raw:
        return fallback
    try:
        return date.fromisoformat(raw)
    except ValueError:
        raise HTTPException(status_code=400, detail="local_date must be a date like 2026-10-26.")


def check_tz_offset(tz_offset: int) -> int:
    if abs(tz_offset) > MAX_TZ_OFFSET_MIN:
        raise HTTPException(status_code=400, detail="Invalid time zone offset.")
    return tz_offset


# ── windows ──────────────────────────────────────────────────────────────────

def period_ranges(period: str, today: date):
    """-> (cur_from, cur_to, prev_from, prev_to), all inclusive local days."""
    if period == "today":
        y = today - timedelta(days=1)
        return today, today, y, y
    if period == "week":
        return today - timedelta(days=6), today, today - timedelta(days=13), today - timedelta(days=7)
    first = today.replace(day=1)
    prev_last = first - timedelta(days=1)
    prev_first = prev_last.replace(day=1)
    span = today.day - 1                                        # days elapsed this month, beyond the 1st
    prev_to = min(prev_first + timedelta(days=span), prev_last)
    return first, today, prev_first, prev_to


def _window(db: Session, cid: int, d_from: date, d_to: date, tz_offset: int, scope) -> dict:
    start, end = sale_date_bounds(d_from, d_to, tz_offset)
    sub = func.coalesce(Sale.subtotal, 0)
    row = _scoped_sales(db, cid, start, end, scope).with_entities(
        func.coalesce(func.sum(case((sub >= 0, 1), else_=0)), 0).label("bills"),
        func.coalesce(func.sum(case((sub < 0, 1), else_=0)), 0).label("refunds"),
        func.coalesce(func.sum(func.coalesce(Sale.grand_total, 0)), 0).label("sales"),
        func.coalesce(func.sum(func.coalesce(Sale.profit, 0)), 0).label("profit"),
    ).one()
    return {
        "from": d_from.isoformat(), "to": d_to.isoformat(),
        "sales": round2(row.sales), "profit": round2(row.profit),
        "bills": int(row.bills or 0), "refunds": int(row.refunds or 0),
    }


def period_stats(db: Session, cid: int, period: str, today: date, tz_offset: int, scope=None) -> dict:
    c_from, c_to, p_from, p_to = period_ranges(period, today)
    cur = _window(db, cid, c_from, c_to, tz_offset, scope)
    prev = _window(db, cid, p_from, p_to, tz_offset, scope)
    has_data = bool(prev["bills"] or prev["refunds"])
    return {
        "period": period,
        "local_date": today.isoformat(),
        "compare_label": COMPARE_LABEL[period],
        "current": cur,
        "previous": prev,
        "change": {
            "has_data": has_data,
            "sales_pct": _change_pct(cur["sales"], prev["sales"]) if has_data else None,
            "profit_pct": _change_pct(cur["profit"], prev["profit"]) if has_data else None,
            "bills_pct": _change_pct(cur["bills"], prev["bills"]) if has_data else None,
        },
    }


# ── 30-day trend ─────────────────────────────────────────────────────────────

def trend(db: Session, cid: int, today: date, tz_offset: int, scope=None, days: int = TREND_DAYS) -> dict:
    first = today - timedelta(days=days - 1)
    start, end = sale_date_bounds(first, today, tz_offset)
    expr = _local_bucket(db, -tz_offset, False)                 # local calendar day of sale_date as 'YYYY-MM-DD'
    sub = func.coalesce(Sale.subtotal, 0)
    rows = (
        _scoped_sales(db, cid, start, end, scope)
        .with_entities(
            expr.label("b"),
            func.sum(func.coalesce(Sale.grand_total, 0)).label("sales"),
            func.sum(case((sub >= 0, 1), else_=0)).label("bills"),
        )
        .group_by(expr).all()
    )
    acc = {r.b: (float(r.sales or 0), int(r.bills or 0)) for r in rows if r.b is not None}
    points, total = [], 0.0
    for i in range(days):
        d = (first + timedelta(days=i)).isoformat()
        s, b = acc.get(d, (0.0, 0))
        total += s
        points.append({"date": d, "sales": round2(s), "bills": b})
    return {"days": days, "from": first.isoformat(), "to": today.isoformat(), "total_sales": round2(total), "points": points}


# ── top products ─────────────────────────────────────────────────────────────

def top_products(db: Session, cid: int, period: str, today: date, tz_offset: int, scope=None, limit: int = TOP_N) -> dict:
    c_from, c_to, _, _ = period_ranges(period, today)
    start, end = sale_date_bounds(c_from, c_to, tz_offset)
    page = product_page(db, cid, start, end, q="", sort="revenue_desc", product_filter="all", category="",
                        page=1, page_size=limit, scope=scope)
    rows = [{"product_name": r["product_name"], "total_qty": r["total_qty"], "revenue": r["revenue"], "profit": r["profit"]}
            for r in page["rows"]]
    return {"by": "revenue", "from": c_from.isoformat(), "to": c_to.isoformat(), "rows": rows}


# ── total udhaar ─────────────────────────────────────────────────────────────

def udhaar(db: Session, cid: int, scope=None) -> dict:
    pay = (
        db.query(SalePayment.sale_id.label("sid"), func.coalesce(func.sum(SalePayment.amount), 0).label("paid"))
        .filter(SalePayment.client_id == cid).group_by(SalePayment.sale_id).subquery()
    )
    rows_paid = func.coalesce(pay.c.paid, 0)
    stored_paid = func.coalesce(Sale.amount_paid, 0)
    paid = case((rows_paid > stored_paid, rows_paid), else_=stored_paid)     # core/billing.sale_paid: the larger of the two
    balance = Sale.grand_total - paid
    q = (
        db.query(func.coalesce(func.sum(balance), 0).label("total"), func.count(Sale.id).label("bills"))
        .select_from(Sale).outerjoin(pay, pay.c.sid == Sale.id)
        .filter(Sale.client_id == cid, Sale.grand_total > 0, balance > EPS)
    )
    if scope is not None:
        q = scope.apply(q, Sale.branch_id)
    row = q.one()
    return {"total": round2(row.total), "bills": int(row.bills or 0)}


# ── one call for the router ──────────────────────────────────────────────────

def build(db: Session, cid: int, period: str, today: date, tz_offset: int, scope=None) -> dict:
    return {
        "period_stats": period_stats(db, cid, period, today, tz_offset, scope),
        "trend": trend(db, cid, today, tz_offset, scope),
        "top_products": top_products(db, cid, period, today, tz_offset, scope),
        "udhaar": udhaar(db, cid, scope),
    }
