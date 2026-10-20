"""
Outstanding balance per customer - the ONE place reminders get their numbers from. Nothing is stored.

Same definition the Ledger / GET /api/sales/{id} already use: only bills with grand_total > 0 count (refunds are separate
negative REF- bills and are not netted, exactly like Ledger "total_due"); balance = grand_total - paid.
`paid` = the larger of sale_payments total and sales.amount_paid (a bill without split rows has amount_paid = grand_total but
no payment rows; POST /payments keeps both equal), so a fully paid bill can never show as due and partial payments count.

Customers are the exact `sales.customer_phone` string (no phone = cannot be reminded = not listed). Bills have no due date
column, so due = bill date + credit_days (a reminder setting; 0 = due on the bill date).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

from sqlalchemy import func

from app.core.tenancy import TenantScope
from app.models.business import Sale, SalePayment

EPS = 0.005


@dataclass
class PendingInvoice:
    sale_id: int
    invoice_no: str
    invoice_date: date
    total: float
    paid: float
    balance: float
    due_date: date
    days_overdue: int          # negative = not yet due


@dataclass
class CustomerOutstanding:
    phone: str
    name: str
    invoices: list[PendingInvoice] = field(default_factory=list)

    @property
    def total(self) -> float:
        return round(sum(i.balance for i in self.invoices), 2)

    @property
    def oldest_date(self) -> date:
        return min(i.invoice_date for i in self.invoices)

    @property
    def max_days_overdue(self) -> int:
        return max(i.days_overdue for i in self.invoices)


def _local_date(dt: datetime | None, tz) -> date:
    dt = dt or datetime.now(timezone.utc)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(tz).date()


def outstanding_by_phone(t: TenantScope, today: date, tz, credit_days: int = 0, phones: set[str] | None = None) -> dict[str, CustomerOutstanding]:
    q = t.query(Sale).filter(Sale.grand_total > 0, Sale.customer_phone.isnot(None), Sale.customer_phone != "")
    if phones is not None:
        if not phones:
            return {}
        q = q.filter(Sale.customer_phone.in_(list(phones)))
    sales = q.order_by(Sale.sale_date.asc(), Sale.id.asc()).all()
    if not sales:
        return {}
    ids = [s.id for s in sales]
    paid_rows = (
        t.db.query(SalePayment.sale_id, func.coalesce(func.sum(SalePayment.amount), 0))
        .filter(SalePayment.client_id == t.client_id, SalePayment.sale_id.in_(ids))
        .group_by(SalePayment.sale_id).all()
    )
    paid_map = {sid: float(total or 0) for sid, total in paid_rows}
    out: dict[str, CustomerOutstanding] = {}
    for s in sales:
        paid = max(paid_map.get(s.id, 0.0), float(s.amount_paid or 0))
        balance = round(float(s.grand_total or 0) - paid, 2)
        if balance <= EPS:
            continue
        inv_date = _local_date(s.sale_date, tz)
        due = inv_date + timedelta(days=max(int(credit_days or 0), 0))
        c = out.get(s.customer_phone)
        if c is None:
            c = out[s.customer_phone] = CustomerOutstanding(phone=s.customer_phone, name=s.customer_name or s.customer_phone)
        c.name = s.customer_name or c.name      # newest bill's name wins (rows are ordered oldest -> newest)
        c.invoices.append(PendingInvoice(s.id, s.invoice_no, inv_date, round(float(s.grand_total or 0), 2), round(paid, 2),
                                         balance, due, (today - due).days))
    return out
