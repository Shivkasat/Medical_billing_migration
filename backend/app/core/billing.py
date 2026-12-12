"""
Billing helpers (Step 4i / 4j) — port of Flask `app/client/routes.py`: `round2` L59, `generate_invoice_no` L191,
`_sale` L1416, `_sitem` L1431, `_spay` L1446.
"""
from datetime import date, datetime, timezone

from app.core import numbering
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


def _seq_of(invoice_no: str, prefix: str) -> int:
    """Numeric sequence of `PREFIX-NNNN`. An invoice that arrived from another device and was renamed on a clash (`INV-20261122-0001~B`, S5c) has no plain number:
    it counts as its base number, so local numbering never crashes on it."""
    tail = (invoice_no or "")[len(prefix):].split("~")[0]
    return int(tail) if tail.isdigit() else 0


def generate_invoice_no(t: TenantScope, *, reserve: bool = True) -> str:
    """
    `INV-YYYYMMDD-NNNN`, per tenant, sequence restarts every day. Same algorithm as Flask: look at the newest sale
    (highest id) whose invoice_no starts with today's prefix and add one.

    NOTE (K4): this read-then-insert is only safe if bills of one shop are serialised. `POST /api/sales` does that
    by locking the shop's `clients` row before calling this (D25). `GET /api/billing/new-invoice-no` is a preview
    only — nothing is reserved, same as Flask.
    """
    if numbering.enabled():                      # S5d: device-prefixed number in mode `sync` once the device has its code (core/numbering.py)
        n = numbering.next_number(t.db, t.client_id, "INV", _today(), reserve=reserve)
        if n:
            return n
    prefix = f"INV-{_today().strftime('%Y%m%d')}-"
    last = (
        t.query(Sale)
        .filter(Sale.invoice_no.like(prefix + "%"))
        .order_by(Sale.id.desc())
        .first()
    )
    seq = (_seq_of(last.invoice_no, prefix) + 1) if last else 1
    return f"{prefix}{seq:04d}"


def generate_refund_no(t: TenantScope) -> str:
    """
    `REF-YYYYMMDD-NNNN` for a refund bill (K29 fix, Local-First S0).

    Before: `"REF-" + <next INV number>`. Refunds never feed the INV sequence, so two refunds on one day with no INV sale
    in between got the SAME number and the 2nd hit UNIQUE(client_id, invoice_no) -> generic 500.
    Now: next number = (highest sequence among today's INV- AND REF- rows) + 1. Normal cases keep the old numbers
    (INV-0001, refund -> REF-0002, INV-0002, refund -> REF-0003); only the collision case changes.
    The caller must hold the shop's `clients` row lock (D25), exactly like `generate_invoice_no`.
    """
    if numbering.enabled():
        n = numbering.next_number(t.db, t.client_id, "REF", _today())
        if n:
            return n
    day = _today().strftime("%Y%m%d")
    top = 0
    for kind in ("INV", "REF"):
        last = (
            t.query(Sale)
            .filter(Sale.invoice_no.like(f"{kind}-{day}-%"))
            .order_by(Sale.id.desc())
            .first()
        )
        if last:
            top = max(top, _seq_of(last.invoice_no, f"{kind}-{day}-"))
    return f"REF-{day}-{top + 1:04d}"


def printed_no(sale) -> str:
    """The number that was printed for the customer (S5d): `display_invoice_no`; `invoice_no` is the internal unique key (it may carry the S5c `~xxxx` marker)."""
    from app.models.sync import display_of
    return getattr(sale, "display_invoice_no", None) or display_of(sale.invoice_no)


def _sale(s: Sale) -> dict:
    return {
        "id": s.id, "invoice_no": printed_no(s),
        "sale_date": s.sale_date.isoformat() if s.sale_date else None,
        "customer_name": s.customer_name, "customer_phone": s.customer_phone,
        "doctor_name": s.doctor_name, "doctor_reg_no": s.doctor_reg_no,
        "subtotal": s.subtotal, "discount": s.discount,
        "discount_type": s.discount_type, "discount_value": s.discount_value,
        "gst_percent": s.gst_percent, "gst_amount": s.gst_amount, "gst_by_item": s.gst_by_item,
        "grand_total": s.grand_total, "payment_mode": s.payment_mode,
        "payment_splits": s.payment_splits, "profit": s.profit,
        "status": s.status, "amount_paid": s.amount_paid, "notes": s.notes,
    }


def _sitem(i) -> dict:
    return {
        "id": i.id, "sale_id": i.sale_id, "product_id": i.product_id,
        "product_name": i.product_name, "imei": i.imei, "barcode": i.barcode,
        "item_gst_percent": i.item_gst_percent, "quantity": i.quantity,
        "taxable_amount": i.taxable_amount, "tax_amount": i.tax_amount, "hsn_code": i.hsn_code,
        "tablets_per_strip": i.tablets_per_strip,
        "unit_price": i.unit_price, "purchase_price": i.purchase_price,
        "total_price": i.total_price,
        "batch_no": getattr(i, "batch_no", None),
        "expiry_date": i.expiry_date.isoformat() if getattr(i, "expiry_date", None) else None,
    }


def display_quantity(item) -> str:
    size = getattr(item, "tablets_per_strip", None)
    quantity = item.quantity
    if not size:
        return str(quantity)
    strips, loose = divmod(quantity, size)
    parts = []
    if strips:
        parts.append(f"{strips} {'strip' if strips == 1 else 'strips'}")
    if loose or not strips:
        parts.append(f"{loose} loose")
    return " + ".join(parts)


def _spay(p) -> dict:
    return {
        "id": p.id, "sale_id": p.sale_id, "amount": p.amount, "mode": p.mode,
        "note": p.note, "paid_at": p.paid_at.isoformat() if p.paid_at else None,
    }
