"""
Expenses (module 5) - shared helpers for routers/expenses.py and the Net Profit block of the Profit report.

WHAT AN EXPENSE IS   money the shop spends that is not stock: rent, salary, electricity, transport... Stock purchases are NOT expenses
                     (their cost reaches profit through cost of goods sold when the goods are sold), so entering them here would count
                     them twice. The Add form says so.
DATE                 `expense_date` is a plain calendar day typed by the user (no time zone); a report over local days
                     [date_from, date_to] simply takes the rows whose day lies inside it, ends included.
BRANCH               an entry belongs to the branch it was made in; reads follow the chosen branch like every other report
                     (a NULL branch = legacy = the default branch).
NET PROFIT           gross profit (revenue - cost of goods sold, core/profit_report) - expenses of the same days and branch scope.
                     It is computed, never stored.
"""
from datetime import date
from typing import Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.billing import round2
from app.models.business import Expense

DEFAULT_CATEGORIES = (
    "Rent", "Salary", "Electricity", "Transport", "Internet & Phone", "Repairs & Maintenance",
    "Packaging", "Marketing", "Licence & Taxes", "Miscellaneous",
)
MODES = ("Cash", "UPI", "Card", "Bank Transfer", "Cheque", "Other")
MAX_AMOUNT = 100_000_000.0


def scoped_expenses(db: Session, cid: int, d_from: Optional[date], d_to: Optional[date], scope=None):
    """Query over one shop's expenses for the days d_from..d_to (either end may be None), limited to the branch scope."""
    q = db.query(Expense).filter(Expense.client_id == cid)
    if d_from:
        q = q.filter(Expense.expense_date >= d_from)
    if d_to:
        q = q.filter(Expense.expense_date <= d_to)
    return scope.apply(q, Expense.branch_id) if scope is not None else q


def by_category(query) -> list:
    """[{category, amount, count}] biggest first, for any filtered expense query."""
    rows = (query.with_entities(Expense.category, func.sum(Expense.amount), func.count(Expense.id))
            .group_by(Expense.category).all())
    out = [{"category": c, "amount": round2(a), "count": int(n)} for c, a, n in rows]
    out.sort(key=lambda r: (-r["amount"], r["category"].lower()))
    return out


def totals(db: Session, cid: int, d_from: Optional[date], d_to: Optional[date], scope=None) -> dict:
    q = scoped_expenses(db, cid, d_from, d_to, scope)
    cats = by_category(q)
    return {"total": round2(sum(c["amount"] for c in cats)), "count": sum(c["count"] for c in cats), "by_category": cats}


def net_profit(gross_profit: float, expenses_total: float) -> float:
    return round2(float(gross_profit or 0) - float(expenses_total or 0))
