"""
Client dashboard — Step 4o (Flask routes.py L391-L466, `api_dashboard`).

  GET /api/dashboard   (login only — Flask has no permission decorator)

Module 1 (Dashboard upgrade) ADDS, never replaces: `period_stats` (today / week / month + previous window + % change), `trend`
(last 30 local days), `top_products` (top 5 of the period) and `udhaar` (all-time money to collect). Definitions: core/dashboard_stats.py.
Query: ?period=today|week|month &local_date=YYYY-MM-DD &tz_offset=<minutes>; a bad value is a 400.

Kept 1:1: "today" = server-local `date.today()` compared with `date(sale_date)` (on Postgres `date()` of a timestamptz uses the
DB session time zone — UNVERIFIED mismatch near midnight, same as Flask); revenue / profit include refund rows (they are
negative); low stock = `stock_qty < coalesce(low_stock_threshold, 5)`; expired / expiring-soon count batches with stock left
(90-day window, inclusive).
"""
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core import dashboard_stats as ds
from app.core.billing import _today, round2
from app.core.deps import ClientContext, get_tenant, require_client
from app.core.shop import LOW_STOCK_THRESHOLD
from app.core import branch_stock as bs
from app.core.branches import Scope, branch_scope
from app.core.tenancy import TenantScope
from app.database import get_db
from app.models.business import Product, ProductBatch, Sale

router = APIRouter(prefix="/api", tags=["dashboard"])


@router.get("/dashboard")
def dashboard(
    expiry_days: str = "",
    period: str = "",        # module 1: today | week | month (blank = today)
    local_date: str = "",    # the browser's local today, YYYY-MM-DD (blank = server date)
    tz_offset: int = 0,      # JS getTimezoneOffset(): India = -330
    ctx: ClientContext = Depends(require_client),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
    scope: Scope = Depends(branch_scope),   # D39: one branch, or (owner only) every branch together
):
    # Checked OUTSIDE the try below: its catch-all would turn a bad value into a 500.
    period = ds.parse_period(period)
    local_today = ds.parse_local_date(local_date, _today())
    tz_offset = ds.check_tz_offset(tz_offset)
    try:
        cid = t.client_id
        today = _today()

        total_products = db.query(func.count(Product.id)).filter(Product.client_id == cid).scalar() or 0
        sc = lambda q, col: scope.apply(q, col)   # no-op for the owner's all-branches view
        if scope.ids is None:
            total_stock = db.query(func.coalesce(func.sum(Product.stock_qty), 0)).filter(Product.client_id == cid).scalar()
            stock_value = db.query(
                func.coalesce(func.sum(Product.selling_price * Product.stock_qty), 0)
            ).filter(Product.client_id == cid).scalar()
            low_count = db.query(func.count(Product.id)).filter(
                Product.client_id == cid,
                Product.stock_qty < func.coalesce(Product.low_stock_threshold, LOW_STOCK_THRESHOLD),
            ).scalar() or 0
            low_products = t.query(Product).filter(
                Product.stock_qty < func.coalesce(Product.low_stock_threshold, LOW_STOCK_THRESHOLD)
            ).order_by(Product.stock_qty.asc()).limit(8).all()
            qty_of = None
        else:   # branch view: units, value and "low" are judged on the chosen branch's own stock
            qty_of = bs.scope_qty(db, cid, scope)
            prods = t.query(Product).all()
            total_stock = sum(qty_of.get(p.id, 0) for p in prods)
            stock_value = sum((p.selling_price or 0) * qty_of.get(p.id, 0) for p in prods)
            lows = [p for p in prods if qty_of.get(p.id, 0) < (p.low_stock_threshold if p.low_stock_threshold is not None else LOW_STOCK_THRESHOLD)]
            low_count = len(lows)
            low_products = sorted(lows, key=lambda p: (qty_of.get(p.id, 0), p.id))[:8]

        today_q = sc(db.query(
            func.count(Sale.id).label("cnt"),
            func.coalesce(func.sum(Sale.grand_total), 0).label("total"),
        ).filter(Sale.client_id == cid, func.date(Sale.sale_date) == today), Sale.branch_id).one()

        rev_row = sc(db.query(func.coalesce(func.sum(Sale.grand_total), 0)).filter(Sale.client_id == cid), Sale.branch_id).scalar()
        profit_row = sc(db.query(func.coalesce(func.sum(Sale.profit), 0)).filter(Sale.client_id == cid), Sale.branch_id).scalar()

        try:   # the "expiring soon" window is the shop's own choice (Reports > Expiry); blank / invalid keeps the original 90
            window = max(1, min(int(expiry_days), 730)) if (expiry_days or "").strip() else 90
        except ValueError:
            window = 90
        soon_cutoff = today + timedelta(days=window)
        expired_count = sc(db.query(func.count(ProductBatch.id)).filter(
            ProductBatch.client_id == cid, ProductBatch.qty_remaining > 0,
            ProductBatch.expiry_date.isnot(None), ProductBatch.expiry_date < today,
        ), ProductBatch.branch_id).scalar() or 0
        expiring_soon_count = sc(db.query(func.count(ProductBatch.id)).filter(
            ProductBatch.client_id == cid, ProductBatch.qty_remaining > 0,
            ProductBatch.expiry_date.isnot(None),
            ProductBatch.expiry_date >= today, ProductBatch.expiry_date <= soon_cutoff,
        ), ProductBatch.branch_id).scalar() or 0

        recent_sales = sc(t.query(Sale), Sale.branch_id).order_by(Sale.id.desc()).limit(6).all()

        def sale_dict(s):
            return {
                "id": s.id, "invoice_no": s.invoice_no,
                "sale_date": s.sale_date.isoformat() if s.sale_date else None,
                "customer_name": s.customer_name, "customer_phone": s.customer_phone,
                "grand_total": s.grand_total, "status": s.status,
            }

        def prod_dict(p):
            return {
                "id": p.id, "name": p.name, "brand": p.brand,
                "stock_qty": p.stock_qty if qty_of is None else qty_of.get(p.id, 0),
                "low_stock_threshold": p.low_stock_threshold,
                "selling_price": p.selling_price,
            }

        return {
            "success": True,
            "total_products": total_products,
            "total_stock": int(total_stock),
            "stock_value": round2(stock_value),
            "today_sales_count": today_q.cnt,
            "today_sales_total": round2(today_q.total),
            "total_revenue": round2(rev_row),
            "total_profit": round2(profit_row),
            "low_stock_count": low_count,
            "expired_batch_count": expired_count,
            "expiring_soon_batch_count": expiring_soon_count,
            "expiry_days": window,
            "recent_sales": [sale_dict(s) for s in recent_sales],
            "low_stock_products": [prod_dict(p) for p in low_products],
            **ds.build(db, cid, period, local_today, tz_offset, scope),   # period_stats, trend, top_products, udhaar
        }
    except Exception:
        raise HTTPException(status_code=500, detail="Something went wrong. Please try again.")
