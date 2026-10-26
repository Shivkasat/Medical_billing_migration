"""
Billing helpers (Step 4i / 4j) — port of Flask `app/client/routes.py`: `round2` L59, `generate_invoice_no` L191,
`_sale` L1416, `_sitem` L1431, `_spay` L1446.
"""
from datetime import date, datetime, timezone

from app.core.tenancy import TenantScope
from app.models.business import Sale


def _now() -> datetime:
    """Flask `_now()`: timezone-aware UTC (tests monkeypatch nothing here; `sale_date` is just this)."""
    return datetime.now(timezone.utc)


def _today() -> date:
    """Server-local date, exactly like Flask `date.today()` in `generate_invoice_no` (tests monkeypatch this)."""
    return date.today()


def round2(n) -> float:
    return round(float(n or 0), 2)


def sale_paid(sale, payment_rows_total) -> float:
    """What a bill has been paid so far = the larger of its payment rows and `sales.amount_paid`.
    A bill paid in full by ONE mode (Cash / UPI / Card) has amount_paid = grand_total but NO payment rows, so summing the rows alone
    showed it as fully due in the Ledger / invoice (fixed 2026-10-23). Same rule as core/outstanding.py (reminders)."""
    return round2(max(float(payment_rows_total or 0), float(getattr(sale, "amount_paid", 0) or 0)))


def generate_invoice_no(t: TenantScope) -> str:
    """
    `INV-YYYYMMDD-NNNN`, per tenant, sequence restarts every day. Same algorithm as Flask: look at the newest sale
    (highest id) whose invoice_no starts with today's prefix and add one.

    NOTE (K4): this read-then-insert is only safe if bills of one shop are serialised. `POST /api/sales` does that
    by locking the shop's `clients` row before calling this (D25). `GET /api/billing/new-invoice-no` is a preview
    only — nothing is reserved, same as Flask.
    """
    prefix = f"INV-{_today().strftime('%Y%m%d')}-"
    last = (
        t.query(Sale)
        .filter(Sale.invoice_no.like(prefix + "%"))
        .order_by(Sale.id.desc())
        .first()
    )
    seq = (int(last.invoice_no.split("-")[-1]) + 1) if last else 1
    return f"{prefix}{seq:04d}"


def _sale(s: Sale) -> dict:
    return {
        "id": s.id, "invoice_no": s.invoice_no,
        "sale_date": s.sale_date.isoformat() if s.sale_date else None,
        "customer_name": s.customer_name, "customer_phone": s.customer_phone,
        "doctor_name": s.doctor_name, "doctor_reg_no": s.doctor_reg_no,
        "subtotal": s.subtotal, "discount": s.discount,
        "discount_type": s.discount_type, "discount_value": s.discount_value,
        "gst_percent": s.gst_percent, "gst_amount": s.gst_amount,
        "grand_total": s.grand_total, "payment_mode": s.payment_mode,
        "payment_splits": s.payment_splits, "profit": s.profit,
        "status": s.status, "amount_paid": s.amount_paid, "notes": s.notes,
    }


def _sitem(i) -> dict:
    return {
        "id": i.id, "sale_id": i.sale_id, "product_id": i.product_id,
        "product_name": i.product_name, "imei": i.imei, "barcode": i.barcode,
        "item_gst_percent": i.item_gst_percent, "quantity": i.quantity,
        "unit_price": i.unit_price, "purchase_price": i.purchase_price,
        "total_price": i.total_price,
        "batch_no": getattr(i, "batch_no", None),
        "expiry_date": i.expiry_date.isoformat() if getattr(i, "expiry_date", None) else None,
    }


def _spay(p) -> dict:
    return {
        "id": p.id, "sale_id": p.sale_id, "amount": p.amount, "mode": p.mode,
        "note": p.note, "paid_at": p.paid_at.isoformat() if p.paid_at else None,
    }
