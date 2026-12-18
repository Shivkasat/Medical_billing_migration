"""Return credits settle debt; only the remaining amount is a money payout.

Credits use explicitly labelled non-cash payment rows so every existing balance
projection (ledger, reminders, ageing, dashboard and sync) uses the same journal.
"""
import json

from app.core.billing import _now, round2, sale_paid
from app.models.business import SalePayment

RETURN_CREDIT = "Return credit"


def preserve_payment_rows(t, sale, payments):
    """Materialize a legacy paid-at-sale balance before adding journal rows."""
    rows_total = round2(sum(p.amount for p in payments))
    settled = sale_paid(sale, rows_total)
    missing = round2(settled - rows_total)
    if missing > 0:
        mode = sale.payment_mode if sale.payment_mode not in ("Due", "Refund", RETURN_CREDIT) else "Other"
        payment = t.create(SalePayment, sale_id=sale.id, amount=missing,
                           mode=mode or "Other", note="Preserved existing payment balance",
                           paid_at=sale.sale_date or _now())
        payments.append(payment)
    return settled


def credit_total(payments):
    return round2(sum(p.amount for p in payments if p.mode == RETURN_CREDIT))


def settlement_parts(sale):
    parts = sale.payment_splits or []
    if isinstance(parts, str):
        try:
            parts = json.loads(parts)
        except ValueError:
            parts = []
    return [part for part in parts if isinstance(part, dict)] if isinstance(parts, list) else []


def refund_breakdown(sale):
    return [("Due adjusted" if part.get("kind") == "return_credit" else f"{part.get('mode', 'Cash')} refunded",
             round2(part.get("amount", 0))) for part in settlement_parts(sale)
            if part.get("kind") in ("return_credit", "refund_payout")]


def recorded_cash_refund(sale):
    return round2(sum(float(part.get("amount", 0)) for part in settlement_parts(sale)
                      if isinstance(part, dict) and part.get("kind") == "refund_payout"
                      and part.get("mode") == "Cash"))
