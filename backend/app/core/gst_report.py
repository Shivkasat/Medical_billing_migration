"""
GST report (module 2) - GET /api/reports/gst and /api/reports/gst/export. One place for every definition, so the screen and the
three CSV files can never disagree.

HOW GST IS STORED IN THIS APP (audited, see PROJECT_DOCS changelog #22)
  Sales     Legacy invoices use the saved bill rate and amounts. Item-wise invoices use the saved line HSN, rate, taxable value
            and GST after allocating the invoice discount. A mixed invoice can appear in several rate rows and counts once in the total.
  Refunds   Negative `REF-...` amounts come from the original bill's saved tax. They appear as credit notes and reduce net amounts.
  Purchases one row per line: quantity x purchase_cost, less discount_percent, GST `gst_percent` on the discounted amount
            (the same rule as core/purchase_bills.line_amount). A line without a rate (old rows, single-item form) counts as 0 %.

DEFINITIONS
  Taxable value   sales: subtotal - discount ; purchases: quantity * purchase_cost * (1 - discount_percent / 100)
  GST             sales: sales.gst_amount (stored at billing time) ; purchases: taxable * gst_percent / 100
  Output GST      sales GST - returns GST (what the shop collected, net of credit notes)
  Input GST       GST on the purchase lines of the period
  CGST / SGST     OUTPUT side only: net GST split in two halves. The app has no customer state / place of supply, so every sale is
                  treated as intra-state (B2C retail); IGST is NOT tracked. The purchase side has no split (supplier state unknown).
  Period          sales = the shop's LOCAL days (browser tz_offset, like every sales report); purchases = their plain bill date.
Not tracked: customer GSTIN, purchase-return GST
(purchase_returns hold a value without GST), reverse charge, cess, e-invoice / GSTR JSON. "Net payable" is NOT shown: input
credit depends on the supplier's filing and on returns this app does not carry GST for.
"""
from datetime import date, datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import case, func
from sqlalchemy.orm import Session

from app.core.billing import round2
from app.core.profit_report import _scoped_sales
from app.models.business import Purchase, Sale, SaleItem, Supplier

MAX_EXPORT_ROWS = 50000


def _key(rate) -> float:
    return round(float(rate or 0), 2)


def split_gst(total: float) -> tuple[float, float]:
    """(cgst, sgst): two halves that always add back to the total to the paisa."""
    cgst = round2(total / 2)
    return cgst, round2(total - cgst)


# ── output side: sales by rate ───────────────────────────────────────────────

def sales_by_rate(db: Session, cid: int, start, end, scope=None) -> dict:
    sub = func.coalesce(Sale.subtotal, 0)
    taxable = sub - func.coalesce(Sale.discount, 0)
    gst = func.coalesce(Sale.gst_amount, 0)
    rate = func.coalesce(Sale.gst_percent, 0)
    sales = _scoped_sales(db, cid, start, end, scope)
    rows = (
        sales.filter(Sale.gst_by_item.is_(False))
        .with_entities(
            rate.label("rate"),
            func.sum(case((sub >= 0, 1), else_=0)).label("bills"),
            func.sum(case((sub < 0, 1), else_=0)).label("refunds"),
            func.sum(case((sub >= 0, taxable), else_=0)).label("taxable_sales"),
            func.sum(case((sub < 0, -taxable), else_=0)).label("taxable_returns"),
            func.sum(case((sub >= 0, gst), else_=0)).label("gst_sales"),
            func.sum(case((sub < 0, -gst), else_=0)).label("gst_returns"),
        )
        .group_by(rate).all()
    )
    acc: dict = {}                                   # merge rates that differ only by float noise (5.0 / 5.0000001)
    for r in rows:
        a = acc.setdefault(_key(r.rate), [0, 0, 0.0, 0.0, 0.0, 0.0])
        for i, v in enumerate((r.bills, r.refunds, r.taxable_sales, r.taxable_returns, r.gst_sales, r.gst_returns)):
            a[i] += float(v or 0)
    line_rate = func.coalesce(SaleItem.item_gst_percent, 0)
    for row in (
        _gst_lines(sales, cid)
        .with_entities(
            line_rate.label("rate"),
            func.count(func.distinct(case((sub >= 0, Sale.id)))).label("bills"),
            func.count(func.distinct(case((sub < 0, Sale.id)))).label("refunds"),
            func.sum(case((sub >= 0, SaleItem.taxable_amount), else_=0)).label("taxable_sales"),
            func.sum(case((sub < 0, -SaleItem.taxable_amount), else_=0)).label("taxable_returns"),
            func.sum(case((sub >= 0, SaleItem.tax_amount), else_=0)).label("gst_sales"),
            func.sum(case((sub < 0, -SaleItem.tax_amount), else_=0)).label("gst_returns"),
        )
        .group_by(line_rate)
    ):
        a = acc.setdefault(_key(row.rate), [0, 0, 0.0, 0.0, 0.0, 0.0])
        for i, value in enumerate((row.bills, row.refunds, row.taxable_sales, row.taxable_returns, row.gst_sales, row.gst_returns)):
            a[i] += float(value or 0)
    out = []
    for rt in sorted(acc):
        bills, refunds, ts, tr, gs, gr = acc[rt]
        net_taxable, net_gst = round2(ts - tr), round2(gs - gr)
        cgst, sgst = split_gst(net_gst)
        out.append({
            "rate": rt, "bills": int(bills), "refunds": int(refunds),
            "taxable_sales": round2(ts), "taxable_returns": round2(tr), "net_taxable": net_taxable,
            "gst_sales": round2(gs), "gst_returns": round2(gr), "net_gst": net_gst,
            "cgst": cgst, "sgst": sgst, "net_total": round2(net_taxable + net_gst),
        })
    keys = ("bills", "refunds", "taxable_sales", "taxable_returns", "net_taxable", "gst_sales", "gst_returns", "net_gst", "cgst", "sgst", "net_total")
    totals = {k: (sum(r[k] for r in out) if k in ("bills", "refunds") else round2(sum(r[k] for r in out))) for k in keys}
    totals["bills"], totals["refunds"] = [
        int(value or 0) for value in sales.with_entities(
            func.sum(case((sub >= 0, 1), else_=0)), func.sum(case((sub < 0, 1), else_=0)),
        ).one()
    ]
    return {"rows": out, "totals": totals}


def _gst_lines(sales, cid):
    return sales.join(SaleItem, SaleItem.sale_id == Sale.id).filter(
        Sale.gst_by_item.is_(True), SaleItem.client_id == cid, SaleItem.taxable_amount.is_not(None),
    )


def sales_by_hsn(db: Session, cid: int, start, end, scope=None) -> list[dict]:
    hsn = func.coalesce(SaleItem.hsn_code, "")
    rate = func.coalesce(SaleItem.item_gst_percent, 0)
    rows = (_gst_lines(_scoped_sales(db, cid, start, end, scope), cid)
            .with_entities(hsn, rate, func.sum(SaleItem.taxable_amount), func.sum(SaleItem.tax_amount))
            .group_by(hsn, rate).order_by(hsn, rate))
    return [{"hsn": code, "rate": _key(tax_rate), "taxable": round2(taxable), "gst": round2(gst)}
            for code, tax_rate, taxable, gst in rows]


# ── input side: purchases by rate ────────────────────────────────────────────

def _purchase_amounts():
    taxable = (func.coalesce(Purchase.quantity, 0) * func.coalesce(Purchase.purchase_cost, 0)
               * (1 - func.coalesce(Purchase.discount_percent, 0) / 100.0))
    gst = taxable * func.coalesce(Purchase.gst_percent, 0) / 100.0
    return taxable, gst


def _scoped_purchases(db: Session, cid: int, d_from: Optional[date], d_to: Optional[date], scope=None):
    q = db.query(Purchase).filter(Purchase.client_id == cid)
    if d_from:
        q = q.filter(Purchase.date >= d_from)
    if d_to:
        q = q.filter(Purchase.date <= d_to)
    return scope.apply(q, Purchase.branch_id) if scope is not None else q


def purchases_by_rate(db: Session, cid: int, d_from: Optional[date], d_to: Optional[date], scope=None) -> dict:
    taxable, gst = _purchase_amounts()
    rate = func.coalesce(Purchase.gst_percent, 0)
    rows = (
        _scoped_purchases(db, cid, d_from, d_to, scope)
        .with_entities(rate.label("rate"), func.count(Purchase.id).label("lines"),
                       func.sum(taxable).label("taxable"), func.sum(gst).label("gst"))
        .group_by(rate).all()
    )
    acc: dict = {}
    for r in rows:
        a = acc.setdefault(_key(r.rate), [0, 0.0, 0.0])
        a[0] += int(r.lines or 0)
        a[1] += float(r.taxable or 0)
        a[2] += float(r.gst or 0)
    out = [{"rate": rt, "lines": a[0], "taxable": round2(a[1]), "gst": round2(a[2]), "total": round2(a[1] + a[2])}
           for rt, a in sorted(acc.items())]
    totals = {"lines": sum(r["lines"] for r in out), "taxable": round2(sum(r["taxable"] for r in out)),
              "gst": round2(sum(r["gst"] for r in out)), "total": round2(sum(r["total"] for r in out))}
    return {"rows": out, "totals": totals}


def build(db: Session, cid: int, start, end, d_from: Optional[date], d_to: Optional[date], scope=None) -> dict:
    return {
        "sales": sales_by_rate(db, cid, start, end, scope),
        "sales_hsn": sales_by_hsn(db, cid, start, end, scope),
        "purchases": purchases_by_rate(db, cid, d_from, d_to, scope),
    }


# ── CSV rows ─────────────────────────────────────────────────────────────────

def local_day(dt: Optional[datetime], tz_offset: int) -> str:
    """The shop's local calendar day of a stored UTC timestamp (naive = UTC, as SQLite returns it)."""
    if dt is None:
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return (dt.astimezone(timezone.utc) - timedelta(minutes=tz_offset)).date().isoformat()


def rates_csv_rows(data: dict) -> tuple[list, list]:
    """One consistent table: Output rows are per rate (sales, then credit notes as negative numbers), Input rows per rate."""
    header = ["Section", "GST %", "Documents", "Taxable Value", "CGST", "SGST", "GST Amount", "Invoice Value"]
    rows = []
    for r in data["sales"]["rows"]:
        c1, s1 = split_gst(r["gst_sales"])
        rows.append(["Output - Sales", r["rate"], r["bills"], r["taxable_sales"], c1, s1, r["gst_sales"], round2(r["taxable_sales"] + r["gst_sales"])])
        if r["refunds"]:
            c2, s2 = split_gst(-r["gst_returns"])
            rows.append(["Output - Credit notes (refunds)", r["rate"], r["refunds"], -r["taxable_returns"], c2, s2, -r["gst_returns"],
                         round2(-(r["taxable_returns"] + r["gst_returns"]))])
    st = data["sales"]["totals"]
    rows.append(["Output - NET (sales less credit notes)", "", st["bills"], st["net_taxable"], st["cgst"], st["sgst"], st["net_gst"], st["net_total"]])
    for r in data["purchases"]["rows"]:
        rows.append(["Input - Purchases", r["rate"], r["lines"], r["taxable"], "", "", r["gst"], r["total"]])
    pt = data["purchases"]["totals"]
    rows.append(["Input - TOTAL", "", pt["lines"], pt["taxable"], "", "", pt["gst"], pt["total"]])
    return header, rows


def bill_csv_row(s: Sale, tz_offset: int) -> list:
    sub = float(s.subtotal or 0)
    taxable = round2(sub - float(s.discount or 0))
    gst = round2(s.gst_amount)
    cgst, sgst = split_gst(gst)
    return [s.invoice_no, local_day(s.sale_date, tz_offset), "Credit note (refund)" if sub < 0 else "Sale", s.customer_name or "",
            s.customer_phone or "", "Item-wise" if s.gst_by_item else _key(s.gst_percent), taxable, cgst, sgst, gst, round2(s.grand_total), s.status or ""]


BILL_HEADER = ["Invoice", "Date (local)", "Type", "Customer", "Phone", "GST %", "Taxable Value", "CGST", "SGST", "GST Amount",
               "Invoice Value", "Payment Status"]


def purchase_lines(db: Session, cid: int, d_from, d_to, scope=None):
    """Purchase lines (oldest first) with the supplier name + GSTIN; capped at MAX_EXPORT_ROWS + 1 so the caller can flag a cut."""
    q = (_scoped_purchases(db, cid, d_from, d_to, scope).with_entities(Purchase, Supplier.agency_name, Supplier.gst_number)
         .outerjoin(Supplier, (Supplier.id == Purchase.supplier_id) & (Supplier.client_id == Purchase.client_id))
         .order_by(Purchase.date.asc(), Purchase.id.asc()).limit(MAX_EXPORT_ROWS + 1))
    return q.all()


PURCHASE_HEADER = ["Date", "Supplier Invoice No", "Supplier", "Supplier GSTIN", "Product", "HSN", "Quantity", "Rate", "Discount %",
                   "Taxable Value", "GST %", "GST Amount", "Line Total"]


def purchase_csv_row(p: Purchase, supplier: Optional[str], gstin: Optional[str]) -> list:
    qty, cost, disc, rate = float(p.quantity or 0), float(p.purchase_cost or 0), float(p.discount_percent or 0), float(p.gst_percent or 0)
    taxable = qty * cost * (1 - disc / 100.0)
    gst = taxable * rate / 100.0
    return [p.date.isoformat() if p.date else "", p.supplier_invoice_no or "", supplier or "", gstin or "", p.product_name or "",
            p.hsn_code or "", int(qty), round2(cost), round2(disc), round2(taxable), _key(rate), round2(gst), round2(taxable + gst)]
