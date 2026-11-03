"""
Outstanding ageing (module 4) - GET /api/reports/ageing and /ageing/export. Nothing is stored; every number is recomputed.

WHAT IS OWED   exactly the Dashboard "Total Due (Udhaar)" and the Ledger rule (so the three screens always agree):
               bills with grand_total > 0, balance = grand_total - max(sum(sale_payments), amount_paid), only balances > 0.005.
               Refund (REF-) rows are separate negative bills and are NOT netted (same as the Ledger).
AGE            days from the BILL's local date to `local_date` (the browser's today), never negative. The app has no due-date column
               on a bill, so ageing is by bill date (the usual "debtors ageing"); the reminders module's credit_days is not used here.
BUCKETS        0-30, 31-60, 61-90, 90+ days (a bill 30 days old is still in the first bucket, 31 in the second).
CUSTOMER       the exact phone when the bill has one; otherwise the typed name (case-insensitive); a bill with neither goes to one
               "Walk-in (no name)" row. Unlike core/outstanding.py (reminders need a phone) NO unpaid bill is hidden: a total must
               not leave out money that is owed.
BRANCH         the chosen branch's bills (Sale.branch_id), like every other report; the owner's all-branches view sees the shop.
"""
from datetime import date
from typing import Optional

from fastapi import HTTPException
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.billing import round2
from app.core.gst_report import local_day
from app.models.business import Sale, SalePayment

EPS = 0.005
BUCKETS = (("b0", "0-30 days", 0, 30), ("b31", "31-60 days", 31, 60), ("b61", "61-90 days", 61, 90), ("b90", "90+ days", 91, None))
BUCKET_KEYS = tuple(b[0] for b in BUCKETS)
SORTS = ("total", "oldest", "name")
WALK_IN = "Walk-in (no name)"
MAX_EXPORT_ROWS = 50000


def check_sort(s: str) -> str:
    s = (s or "total").strip().lower()
    if s not in SORTS:
        raise HTTPException(status_code=400, detail="sort must be total, oldest or name.")
    return s


def check_bucket(b: str) -> str:
    b = (b or "").strip().lower()
    if b and b not in BUCKET_KEYS:
        raise HTTPException(status_code=400, detail="bucket must be b0, b31, b61 or b90.")
    return b


def bucket_of(age: int) -> str:
    for key, _label, lo, hi in BUCKETS:
        if age >= lo and (hi is None or age <= hi):
            return key
    return "b90"


def _customer_key(phone: Optional[str], name: Optional[str]) -> str:
    phone = (phone or "").strip()
    if phone:
        return "p:" + phone
    name = (name or "").strip()
    return "n:" + name.lower() if name else "w:"


def unpaid_bills(db: Session, cid: int, local_today: date, tz_offset: int, scope=None) -> list:
    """Every bill that still has a balance, oldest first, with its age in days."""
    pay = (db.query(SalePayment.sale_id.label("sid"), func.coalesce(func.sum(SalePayment.amount), 0).label("paid"))
           .filter(SalePayment.client_id == cid).group_by(SalePayment.sale_id).subquery())
    q = (db.query(Sale.id, Sale.invoice_no, Sale.sale_date, Sale.customer_name, Sale.customer_phone, Sale.grand_total, Sale.amount_paid,
                  func.coalesce(pay.c.paid, 0))
         .outerjoin(pay, pay.c.sid == Sale.id)
         .filter(Sale.client_id == cid, Sale.grand_total > 0))
    if scope is not None:
        q = scope.apply(q, Sale.branch_id)
    out = []
    for sid, inv, when, name, phone, total, amount_paid, rows_paid in q.order_by(Sale.sale_date.asc(), Sale.id.asc()).all():
        paid = max(float(rows_paid or 0), float(amount_paid or 0))
        balance = round2(float(total or 0) - paid)
        if balance <= EPS:
            continue
        day = local_day(when, tz_offset)
        age = max((local_today - date.fromisoformat(day)).days, 0) if day else 0
        out.append({"sale_id": sid, "invoice_no": inv, "bill_date": day or None, "customer_name": name or "", "customer_phone": phone or "",
                    "total": round2(total), "paid": round2(paid), "balance": balance, "age_days": age, "bucket": bucket_of(age)})
    return out


def build(db: Session, cid: int, *, local_today: date, tz_offset: int, q: str = "", sort: str = "total", bucket: str = "", scope=None) -> dict:
    """-> {"summary", "customers"} ; `summary` covers every customer matching `q` (not the bucket filter, so the cards stay clickable)."""
    needle = (q or "").strip().lower()
    groups: dict = {}
    for b in unpaid_bills(db, cid, local_today, tz_offset, scope):
        g = groups.get(_customer_key(b["customer_phone"], b["customer_name"]))
        if g is None:
            g = groups[_customer_key(b["customer_phone"], b["customer_name"])] = {
                "name": b["customer_name"] or b["customer_phone"] or WALK_IN, "phone": b["customer_phone"], "bills": []}
        g["name"] = b["customer_name"] or g["name"]            # newest bill's name wins (bills are oldest -> newest)
        g["bills"].append(b)
    customers = []
    for g in groups.values():
        if needle and needle not in g["name"].lower() and needle not in g["phone"].lower():
            continue
        amounts = {k: 0.0 for k in BUCKET_KEYS}
        for b in g["bills"]:
            amounts[b["bucket"]] += b["balance"]
        oldest = g["bills"][0]
        customers.append({
            "name": g["name"], "phone": g["phone"], "bill_count": len(g["bills"]),
            "total": round2(sum(b["balance"] for b in g["bills"])),
            **{k: round2(v) for k, v in amounts.items()},
            "oldest_date": oldest["bill_date"], "oldest_days": max(b["age_days"] for b in g["bills"]), "bills": g["bills"],
        })
    summary = {
        "customers": len(customers), "bills": sum(c["bill_count"] for c in customers),
        "total": round2(sum(c["total"] for c in customers)),
        "buckets": [{"key": k, "label": label, "amount": round2(sum(c[k] for c in customers)),
                     "customers": sum(1 for c in customers if c[k] > EPS),
                     "bills": sum(1 for c in customers for b in c["bills"] if b["bucket"] == k)} for k, label, _lo, _hi in BUCKETS],
    }
    if bucket:
        customers = [c for c in customers if c[bucket] > EPS]
    if sort == "oldest":
        customers.sort(key=lambda c: (-c["oldest_days"], -c["total"], c["name"].lower()))
    elif sort == "name":
        customers.sort(key=lambda c: (c["name"].lower(), c["phone"]))
    else:
        customers.sort(key=lambda c: (-c["total"], c["name"].lower(), c["phone"]))
    return {"summary": summary, "customers": customers}


# ── CSV ──────────────────────────────────────────────────────────────────────

CUSTOMER_HEADER = ["Customer", "Phone", "Unpaid Bills", "0-30 days", "31-60 days", "61-90 days", "90+ days", "Total Due", "Oldest Bill Date",
                   "Oldest Bill Age (days)"]
BILL_HEADER = ["Customer", "Phone", "Invoice", "Bill Date", "Bill Total", "Paid", "Balance", "Age (days)", "Bucket"]
_LABEL = {k: label for k, label, _lo, _hi in BUCKETS}


def csv_table(section: str, customers: list):
    if section == "bills":
        rows = [[c["name"], c["phone"], b["invoice_no"], b["bill_date"] or "", b["total"], b["paid"], b["balance"], b["age_days"], _LABEL[b["bucket"]]]
                for c in customers for b in c["bills"]]
        return BILL_HEADER, rows
    rows = [[c["name"], c["phone"], c["bill_count"], c["b0"], c["b31"], c["b61"], c["b90"], c["total"], c["oldest_date"] or "", c["oldest_days"]]
            for c in customers]
    return CUSTOMER_HEADER, rows
