"""
Purchase bill header + payments = the money side of a wholesaler bill (stockist ledger, migration 0012).

The stock side is unchanged: Bill Entry still books one `purchases` row per line (POST /api/purchases/bulk). When the request also
carries a `payment_mode`, ONE `purchase_bills` row is created next to those lines (`purchases.bill_id` points at it) plus the
`purchase_payments` rows - the purchase twin of `sales` / `sale_payments`:

    Cash / UPI / Card / Bank Transfer / Cheque   whole bill paid now in that mode       -> status paid
    Split                                        [{mode, amount}, ...]; may be less     -> status paid | partial
    Due                                          nothing paid now                       -> status due
    (no payment_mode at all)                     old behaviour: lines only, no header (outside the stockist ledger)

`total` is the bill's Net Payable in whole rupees. The server adds up the lines it just saved; the browser's own "Net Payable"
is stored instead when it is the same figure within rounding noise (so the form, History and the Ledger always show one number).
`amount_paid` / `status` are always recomputed from the payment rows (`refresh_bill`).
"""
import math
from dataclasses import dataclass, field
from typing import Any, Iterable, Optional

from fastapi import HTTPException
from sqlalchemy import case, func

from app.core.billing import _now, round2
from app.core.tenancy import TenantScope
from app.models.business import PurchaseBill, PurchasePayment, Supplier

EPS = 0.005
FULL_MODES = ("Cash", "UPI", "Card", "Bank Transfer", "Cheque")   # one payment, any of these
BILL_MODES = FULL_MODES + ("Split", "Due")                          # what the Payment Mode box offers
_BAD_MODE = "Invalid payment mode."


def rupee_round(x) -> float:
    """Whole rupees, half rounds UP (same as the browser's Math.round; Python's round() would round 0.5 to even)."""
    return float(math.floor(float(x or 0) + 0.5))


def line_amount(qty, cost, discount_percent, gst_percent) -> float:
    """One line as the printed bill does it: Qty x Rate, less %Disc, GST on the discounted amount."""
    return float(qty or 0) * float(cost or 0) * (1 - float(discount_percent or 0) / 100.0) * (1 + float(gst_percent or 0) / 100.0)


def lines_total(rows: Iterable[Any]) -> float:
    """Net Payable of the saved Purchase lines, whole rupees."""
    return rupee_round(sum(line_amount(r.quantity, r.purchase_cost, r.discount_percent, r.gst_percent) for r in rows))


def pick_total(calc_total: float, sent: Any) -> float:
    """The total to store: the browser's Net Payable when it agrees with the server's sum within rounding noise
    (the form rounds each line's effective discount to 2 decimals, so big bills can differ by a few rupees), else the server's."""
    if isinstance(sent, bool) or sent in (None, ""):
        return calc_total
    try:
        s = float(sent)
    except (TypeError, ValueError):
        return calc_total
    if not math.isfinite(s) or s < 0:
        return calc_total
    return round2(s) if abs(s - calc_total) <= 1 + 0.0001 * calc_total else calc_total


def status_for(total: float, paid: float) -> str:
    if (total or 0) <= EPS or paid >= total - EPS:
        return "paid"
    return "partial" if paid > EPS else "due"


@dataclass
class PaymentPlan:
    mode: str
    rows: list = field(default_factory=list)   # [(mode, amount, note), ...]

    @property
    def paid(self) -> float:
        return round2(sum(a for _m, a, _n in self.rows))


def parse_payment(data: dict, total: float) -> Optional[PaymentPlan]:
    """The payment part of a Bill Entry request. None = the request has no `payment_mode` (old behaviour, no header)."""
    mode = data.get("payment_mode")
    if mode is None or (isinstance(mode, str) and not mode.strip()):
        return None
    if not isinstance(mode, str) or mode.strip() not in BILL_MODES:
        raise HTTPException(status_code=400, detail=_BAD_MODE)
    mode = mode.strip()
    if mode == "Due":
        return PaymentPlan(mode)
    if mode != "Split":
        return PaymentPlan(mode, [(mode, round2(total), "Paid at billing")] if total > EPS else [])
    splits = data.get("payment_splits") or []
    if not isinstance(splits, list):
        raise HTTPException(status_code=400, detail="Invalid split payments.")
    rows = []
    for sp in splits:
        if not isinstance(sp, dict):
            raise HTTPException(status_code=400, detail="Invalid split payments.")
        try:
            amount = round2(float(sp.get("amount") or 0))
        except (TypeError, ValueError):
            raise HTTPException(status_code=400, detail="Split amounts must be numbers.")
        if not math.isfinite(amount):
            raise HTTPException(status_code=400, detail="Split amounts must be numbers.")
        if amount <= 0:
            continue   # an empty split row is ignored, like in billing
        m = str(sp.get("mode") or "Cash").strip()
        if m not in FULL_MODES:
            raise HTTPException(status_code=400, detail=_BAD_MODE)
        rows.append((m, amount, "Split payment"))
    if not rows:
        raise HTTPException(status_code=400, detail="Add at least one split payment amount.")
    plan = PaymentPlan(mode, rows)
    if plan.paid > total + 0.01:
        raise HTTPException(status_code=400, detail=f"Split payments (Rs. {plan.paid}) are more than the bill total (Rs. {round2(total)}).")
    return plan


def require_supplier(t: TenantScope, supplier_id: Optional[int], needed: bool) -> None:
    """A supplier id must be one of THIS shop's stockists; `needed` (= the bill is not fully paid) means it must be given."""
    if not supplier_id:
        if needed:
            raise HTTPException(status_code=400, detail="Select a stockist - a bill that is not fully paid has to stay in that stockist's ledger.")
        return
    if not t.query(Supplier).filter_by(id=supplier_id).first():
        raise HTTPException(status_code=400, detail="Stockist not found.")


def refresh_bill(t: TenantScope, bill: PurchaseBill) -> None:
    """amount_paid + status from the payment rows (flushes first so a payment just added is counted)."""
    t.db.flush()
    paid = t.db.query(func.coalesce(func.sum(PurchasePayment.amount), 0)).filter(
        PurchasePayment.bill_id == bill.id, PurchasePayment.client_id == t.client_id).scalar()
    bill.amount_paid = round2(paid)
    bill.status = status_for(bill.total or 0, bill.amount_paid)


def create_bill(t: TenantScope, *, supplier_id, invoice_no, bill_date, total: float, plan: PaymentPlan, branch_id=None) -> PurchaseBill:
    """Header + its payment rows. The caller commits."""
    bill = t.create(PurchaseBill, supplier_id=supplier_id, invoice_no=invoice_no or None, bill_date=bill_date,
                    total=round2(total), payment_mode=plan.mode, amount_paid=0.0, status="due", branch_id=branch_id)
    t.db.flush()
    for mode, amount, note in plan.rows:
        t.create(PurchasePayment, bill_id=bill.id, amount=amount, mode=mode, note=note, paid_at=_now())
    refresh_bill(t, bill)
    return bill


def balance_of(b: PurchaseBill) -> float:
    """What is still owed on the bill (never negative: an over-paid bill owes nothing, it does not offset other bills)."""
    return max(round2((b.total or 0) - (b.amount_paid or 0)), 0.0)


def bill_json(b: PurchaseBill, supplier_name: Optional[str] = None) -> dict:
    return {
        "id": b.id, "supplier_id": b.supplier_id, "supplier_name": supplier_name, "invoice_no": b.invoice_no,
        "bill_date": b.bill_date.isoformat() if b.bill_date else None,
        "total": b.total or 0, "payment_mode": b.payment_mode, "amount_paid": b.amount_paid or 0,
        "balance": balance_of(b), "status": b.status, "notes": b.notes,
        "created_at": b.created_at.isoformat() if b.created_at else None,
    }


def payment_json(p: PurchasePayment) -> dict:
    return {"id": p.id, "bill_id": p.bill_id, "amount": p.amount, "mode": p.mode, "note": p.note,
            "paid_at": p.paid_at.isoformat() if p.paid_at else None}


def supplier_due(t: TenantScope, supplier_id: int) -> float:
    """Total still owed to one stockist over all their bills (used to refuse deleting a stockist that is still owed money)."""
    owed = case((PurchaseBill.total > PurchaseBill.amount_paid, PurchaseBill.total - PurchaseBill.amount_paid), else_=0)
    v = t.db.query(func.coalesce(func.sum(owed), 0)).filter(
        PurchaseBill.client_id == t.client_id, PurchaseBill.supplier_id == supplier_id).scalar()
    return round2(v)
