"""
Client portal expenses router - module 5 (NEW feature, so Net Profit = gross profit - expenses). Definitions: core/expenses.py.

    GET    /api/expenses?date_from=&date_to=&category=&q=&page=&page_size=   (expense.view)
           -> {"success", "rows": [<e>], "summary": {"amount", "count", "by_category": [{category, amount, count}]},
               "total", "page", "pages", "page_size"}     newest day first; the summary covers EVERY matching row, not just the page
    GET    /api/expenses/categories    (expense.view)   -> {"categories": [default + used names], "modes": [...]}
    GET    /api/expenses/export?...    (expense.view)   CSV of the same filters, every row (cap 50,000, X-Rows-Truncated when cut)
    POST   /api/expenses               (expense.create) {expense_date, category, amount, payment_mode?, note?} -> {"success", "id"}
    PUT    /api/expenses/{id}          (expense.edit)   same body
    DELETE /api/expenses/{id}          (expense.delete)

    <e> = {id, expense_date (YYYY-MM-DD), category, amount, payment_mode, note, created_by, created_at}

Rules:
  * expense_date is required, 2000-01-01 .. today + 366 days (a typo like 2062 must not silently hide an entry from every report).
  * amount must be a number > 0 and <= 100,000,000, kept to 2 decimals. A refund of an expense is not modelled: edit or delete the entry.
  * category is required (max 60). A name that matches a default or an already used one ignoring case takes THAT spelling, so
    "rent" / "Rent" / "RENT" never become three rows in the category totals.
  * payment_mode: Cash (default) / UPI / Card / Bank Transfer / Cheque / Other. note max 500.
  * A new entry belongs to the caller's ACTIVE branch; reads follow the chosen branch (owner: all or one; staff: theirs);
    editing / deleting an entry of a branch the user is not assigned to is a 403, another shop's id is a 404.
  * Audit rows expense.create / expense.edit / expense.delete are written BEFORE the single commit (D20), with the amounts.
  * Money validation errors are 400s with a message (never a database 500). A bad date range / filter is a 400, never a 500.
"""
import csv
import io
import math
from datetime import date, datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.core import expenses as ex
from app.core.audit import log_tenant_action
from app.core import voiding
from app.core.billing import round2
from app.core.body import lenient_json
from app.core.branches import Scope, active_branch, assert_branch_access, branch_scope
from app.core.deps import ClientContext, get_tenant, require_permission
from app.core.profit_report import parse_day
from app.core.tenancy import TenantScope
from app.database import get_db
from app.models.branch import Branch
from app.models.business import Expense

router = APIRouter(prefix="/api/expenses", tags=["expenses"])

MIN_DATE = date(2000, 1, 1)
MAX_FUTURE_DAYS = 366
PAGE_SIZE = 25
MAX_PAGE_SIZE = 100
MAX_EXPORT_ROWS = 50000


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _row(e: Expense) -> dict:
    return {
        "id": e.id, "expense_date": e.expense_date.isoformat() if e.expense_date else None, "category": e.category,
        "amount": round2(e.amount), "payment_mode": e.payment_mode or "Cash", "note": e.note or "", "created_by": e.created_by or "",
        "created_at": e.created_at.isoformat() if e.created_at else None,
    }


def _as_dict(data: Any) -> dict:
    return data if isinstance(data, dict) else {}


def _canonical_category(t: TenantScope, typed: str) -> str:
    low = typed.lower()
    for c in ex.DEFAULT_CATEGORIES:
        if c.lower() == low:
            return c
    old = t.query(Expense).filter(func.lower(Expense.category) == low).first()
    return old.category if old else typed


def _validate(data: dict, t: TenantScope):
    """(clean_fields, None) or (None, message)."""
    raw_date = data.get("expense_date")
    if not isinstance(raw_date, str) or not raw_date.strip():
        return None, "Expense date is required."
    try:
        day = date.fromisoformat(raw_date.strip())
    except ValueError:
        return None, "Expense date must be a date like 2026-10-26."
    if day < MIN_DATE or day > date.today() + timedelta(days=MAX_FUTURE_DAYS):
        return None, "Expense date is out of range."
    category = " ".join(str(data.get("category") or "").split())
    if not category:
        return None, "Category is required."
    if len(category) > 60:
        return None, "Category is too long (max 60 characters)."
    raw_amount = data.get("amount")
    if isinstance(raw_amount, bool) or raw_amount is None or raw_amount == "":
        return None, "Amount is required."
    try:
        amount = float(raw_amount)
    except (TypeError, ValueError):
        return None, "Amount must be a number."
    if not math.isfinite(amount) or amount <= 0:
        return None, "Amount must be greater than 0."
    if amount > ex.MAX_AMOUNT:
        return None, "Amount is too large."
    mode_raw = " ".join(str(data.get("payment_mode") or "Cash").split())
    mode = next((m for m in ex.MODES if m.lower() == mode_raw.lower()), None)
    if mode is None:
        return None, "Payment mode must be one of: " + ", ".join(ex.MODES) + "."
    note = str(data.get("note") or "").strip()
    if len(note) > 500:
        return None, "Note is too long (max 500 characters)."
    return {"expense_date": day, "category": _canonical_category(t, category), "amount": round2(amount), "payment_mode": mode, "note": note}, None


def _filtered(t: TenantScope, scope: Scope, date_from: str, date_to: str, category: str, q: str):
    d1, d2 = parse_day(date_from, "From"), parse_day(date_to, "To")
    if d1 and d2 and d1 > d2:
        raise HTTPException(status_code=400, detail="From date is after To date.")
    query = ex.scoped_expenses(t.db, t.client_id, d1, d2, scope)
    if category.strip():
        query = query.filter(func.lower(Expense.category) == category.strip().lower())
    if q.strip():
        like = f"%{q.strip()}%"
        query = query.filter(or_(Expense.note.ilike(like), Expense.category.ilike(like), Expense.payment_mode.ilike(like)))
    return query


@router.get("")
def list_expenses(
    date_from: str = "",
    date_to: str = "",
    category: str = "",
    q: str = "",
    page: int = 1,
    page_size: int = PAGE_SIZE,
    ctx: ClientContext = Depends(require_permission("expense.view")),
    t: TenantScope = Depends(get_tenant),
    scope: Scope = Depends(branch_scope),
):
    query = _filtered(t, scope, date_from, date_to, category, q)
    page_size = max(1, min(page_size, MAX_PAGE_SIZE))
    cats = ex.by_category(query)
    total = sum(c["count"] for c in cats)
    pages = max(1, -(-total // page_size))
    page = max(1, min(page, pages))
    rows = query.order_by(Expense.expense_date.desc(), Expense.id.desc()).offset((page - 1) * page_size).limit(page_size).all()
    return {
        "success": True, "rows": [_row(e) for e in rows],
        "summary": {"amount": round2(sum(c["amount"] for c in cats)), "count": total, "by_category": cats},
        "total": total, "page": page, "pages": pages, "page_size": page_size,
    }


@router.get("/categories")
def expense_categories(ctx: ClientContext = Depends(require_permission("expense.view")), t: TenantScope = Depends(get_tenant)):
    seen = {c.lower() for c in ex.DEFAULT_CATEGORIES}
    names = list(ex.DEFAULT_CATEGORIES)
    used = sorted({r[0] for r in t.db.query(Expense.category).filter(Expense.client_id == t.client_id).distinct().all()}, key=str.lower)
    for c in used:
        if c.lower() not in seen:
            seen.add(c.lower())
            names.append(c)
    return {"success": True, "categories": names, "modes": list(ex.MODES)}


def _csv_safe(v):
    """Spreadsheet formula guard: a note starting with = + - @ would run as a formula in Excel."""
    return "'" + v if isinstance(v, str) and v[:1] in ("=", "+", "-", "@") else v


@router.get("/export")
def export_expenses(
    date_from: str = "",
    date_to: str = "",
    category: str = "",
    q: str = "",
    ctx: ClientContext = Depends(require_permission("expense.view")),
    t: TenantScope = Depends(get_tenant),
    scope: Scope = Depends(branch_scope),
):
    query = _filtered(t, scope, date_from, date_to, category, q)
    rows = query.order_by(Expense.expense_date.asc(), Expense.id.asc()).limit(MAX_EXPORT_ROWS + 1).all()
    truncated = len(rows) > MAX_EXPORT_ROWS
    out = io.StringIO()
    out.write("\ufeff")
    w = csv.writer(out)
    w.writerow(["Date", "Category", "Amount", "Payment Mode", "Note", "Added By"])
    for e in rows[:MAX_EXPORT_ROWS]:
        r = _row(e)
        w.writerow([r["expense_date"], _csv_safe(r["category"]), r["amount"], r["payment_mode"], _csv_safe(r["note"]), _csv_safe(r["created_by"])])
    headers = {"Content-Disposition": f"attachment; filename=expenses_{date_from or 'start'}_{date_to or 'today'}.csv"}
    if truncated:
        headers["X-Rows-Truncated"] = "1"
    return Response(out.getvalue(), media_type="text/csv; charset=utf-8", headers=headers)


@router.post("")
def add_expense(
    request: Request,
    data: Any = Depends(lenient_json),
    ctx: ClientContext = Depends(require_permission("expense.create")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
    branch: Branch = Depends(active_branch),
):
    clean, err = _validate(_as_dict(data), t)
    if err:
        raise HTTPException(status_code=400, detail=err)
    e = t.create(Expense, branch_id=branch.id, created_by=ctx.user.name, **clean)
    db.flush()
    log_tenant_action(db, ctx, request, "expense.create",
                      f"Added expense Rs {clean['amount']:.2f} ({clean['category']}) dated {clean['expense_date'].isoformat()} (id={e.id})")
    db.commit()
    return {"success": True, "id": e.id}


@router.put("/{eid:int}")
def update_expense(
    eid: int,
    request: Request,
    data: Any = Depends(lenient_json),
    ctx: ClientContext = Depends(require_permission("expense.edit")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    clean, err = _validate(_as_dict(data), t)          # validation FIRST, then the id lookup (same order as doctors)
    if err:
        raise HTTPException(status_code=400, detail=err)
    e = t.query(Expense).filter_by(id=eid).first()
    if not e:
        raise HTTPException(status_code=404, detail="Expense not found.")
    assert_branch_access(db, ctx, e.branch_id)
    old = f"Rs {round2(e.amount):.2f} ({e.category}) {e.expense_date.isoformat()}"
    for k, v in clean.items():
        setattr(e, k, v)
    e.updated_at = _now()
    log_tenant_action(db, ctx, request, "expense.edit", f"Updated expense id={e.id}: {old} -> Rs {clean['amount']:.2f} ({clean['category']}) {clean['expense_date'].isoformat()}")
    db.commit()
    return {"success": True, "message": "Expense updated."}


@router.delete("/{eid:int}")
def delete_expense(
    eid: int,
    request: Request,
    ctx: ClientContext = Depends(require_permission("expense.delete")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    e = t.query(Expense).filter_by(id=eid).first()
    if not e:
        raise HTTPException(status_code=404, detail="Expense not found.")
    assert_branch_access(db, ctx, e.branch_id)
    desc = f"Rs {round2(e.amount):.2f} ({e.category}) dated {e.expense_date.isoformat()}"
    if not voiding.soft_delete(db, e, "deleted by the owner"):      # mode sync: voided (kept for audit, hidden from lists and reports); other modes delete as before
        db.delete(e)
    log_tenant_action(db, ctx, request, "expense.delete", f"Deleted expense id={eid}: {desc}")
    db.commit()
    return {"success": True, "message": "Expense deleted."}
