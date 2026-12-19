"""
Client CSV export + backup — Step 4q (Flask routes.py L1579-L1658).

  GET  /api/export/sales-csv   (export.use)      attachment sales_history.csv  (optional ?date_from=&date_to=&tz_offset= = same filter as Sales History)
  GET  /api/backup/export      (backup.export)   attachment mobileshop-backup-<date>.json (version 3)
  POST /api/backup/import      (backup.import)

Kept 1:1 (including the sharp edges):
  * import WIPES this shop's sale items / payments / sales / purchases / drafts / products / suppliers / settings and then
    re-creates only settings, suppliers and products (sales are NOT re-imported). `product_batches`, `purchase_returns`
    are not touched by the wipe or the restore: on Postgres deleting products cascades their batches away (K30, UNVERIFIED);
    restored products get `stock_qty` from the file but no batch rows;
  * export has no `product_batches` / `purchase_returns` / `hsn_code` (Flask `_prod` omits the medical fields, same here);
  * a missing key in an import row = generic 500 (rollback); a non-object body = 500.
Changed vs Flask: **D20** the `backup.import` audit row is added before the commit (Flask: after -> lost).
Added 2026-10-23: the import wipe also clears `purchase_payments` + `purchase_bills` (the stockist ledger) - their purchase lines are wiped
too, and bills must not be left behind without lines. They are not part of the export file and are not restored.
"""
import csv
import io
import json
from datetime import date
from typing import Optional

from app.core import branch_stock as bs
from app.core.branches import Scope, branch_scope, sees_every_branch
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy.orm import Session

from app.core.audit import log_tenant_action
from app.core.batches import _now
from app.core.billing import _sale, _sitem, _spay
from app.core.billing import _today
from app.core.body import lenient_json
from app.core.date_filter import filter_sales_by_bounds, sale_date_bounds
from app.core.deps import ClientContext, get_tenant, require_permission
from app.core.tenancy import TenantScope
from app.database import get_db
from app.models.business import DraftBill, Product, Purchase, PurchaseBill, PurchasePayment, Sale, SaleItem, SalePayment, ShopSetting, Supplier
from app.routers.drafts import _draft
from app.routers.products import _prod
from app.routers.purchases import _purch
from app.routers.suppliers import _sup

router = APIRouter(prefix="/api", tags=["export"])

_GENERIC = "Something went wrong. Please try again."


@router.get("/export/sales-csv")
def export_sales_csv(
    date_from: Optional[date] = None,
    date_to: Optional[date] = None,
    tz_offset: int = 0,
    ctx: ClientContext = Depends(require_permission("export.use")),
    t: TenantScope = Depends(get_tenant),
    scope: Scope = Depends(branch_scope),   # D40: the CSV follows the branch selector (staff: only their branches)
):
    start, end = sale_date_bounds(date_from, date_to, tz_offset)   # bad range = clean 400 (before the try)
    try:
        rows = scope.apply(filter_sales_by_bounds(t.query(Sale), Sale, start, end), Sale.branch_id).order_by(Sale.id.asc()).all()
        out = io.StringIO()
        w = csv.writer(out)
        w.writerow(["Invoice No", "Date", "Customer", "Phone", "Subtotal", "Discount",
                    "Discount Type", "GST %", "GST Amount", "Grand Total", "Payment", "Profit"])
        for s in rows:
            from app.core.csv_export import safe_cell
            w.writerow([safe_cell(s.invoice_no),
                        s.sale_date.isoformat() if s.sale_date else "",
                        safe_cell(s.customer_name), safe_cell(s.customer_phone),
                        s.subtotal, s.discount, safe_cell(s.discount_type), s.gst_percent,
                        s.gst_amount, s.grand_total, safe_cell(s.payment_mode), s.profit])
        return Response(out.getvalue(), media_type="text/csv",
                        headers={"Content-Disposition": "attachment; filename=sales_history.csv"})
    except Exception:
        raise HTTPException(status_code=500, detail=_GENERIC)


@router.get("/backup/export")
def backup_export(
    ctx: ClientContext = Depends(require_permission("backup.export")),
    t: TenantScope = Depends(get_tenant),
):
    if not sees_every_branch(t.db, ctx):   # D40: a full backup holds every branch's data
        raise HTTPException(status_code=403, detail="A full backup covers every branch. Ask the shop owner.")
    try:
        data = {
            "version": 3,
            "exported": _now().isoformat(),
            "settings": [{"key": r.key, "value": r.value} for r in t.query(ShopSetting).all()],
            "suppliers": [_sup(r) for r in t.query(Supplier).all()],
            "products": [_prod(r) for r in t.query(Product).all()],
            "purchases": [_purch(r) for r in t.query(Purchase).all()],
            "sales": [_sale(r) for r in t.query(Sale).all()],
            "sale_items": [_sitem(r) for r in t.query(SaleItem).all()],
            "sale_payments": [_spay(r) for r in t.query(SalePayment).all()],
            "draft_bills": [_draft(r) for r in t.query(DraftBill).all()],
        }
        return Response(
            json.dumps(data, indent=2, default=str), media_type="application/json",
            headers={"Content-Disposition": f"attachment; filename=mobileshop-backup-{_today()}.json"},
        )
    except Exception:
        raise HTTPException(status_code=500, detail=_GENERIC)


@router.post("/backup/import")
def backup_import(
    request: Request,
    data=Depends(lenient_json),
    ctx: ClientContext = Depends(require_permission("backup.import")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    if not sees_every_branch(db, ctx):   # D40: a restore replaces every branch's data
        raise HTTPException(status_code=403, detail="A restore replaces every branch. Ask the shop owner.")
    try:
        if not data.get("sales") and not data.get("products"):
            raise HTTPException(status_code=400, detail="Invalid backup file.")

        cid = t.client_id
        for model in (SaleItem, SalePayment, Sale, PurchasePayment, Purchase, PurchaseBill, DraftBill, Product, Supplier, ShopSetting):
            t.query(model).delete()
        bs.drop_product_rows(db, cid)   # D38: branch_stock rows of the wiped products
        db.flush()

        for r in (data.get("settings", []) or []):
            db.add(ShopSetting(client_id=cid, key=r["key"], value=r.get("value")))
        for r in (data.get("suppliers", []) or []):
            db.add(Supplier(
                client_id=cid, agency_name=r.get("agency_name", ""),
                contact_person=r.get("contact_person"), mobile=r.get("mobile"),
                address=r.get("address"), gst_number=r.get("gst_number"),
                notes=r.get("notes"),
            ))
        for r in (data.get("products", []) or []):
            db.add(Product(
                client_id=cid, name=r.get("name", ""), brand=r.get("brand"),
                category=r.get("category"), imei=r.get("imei"), barcode=r.get("barcode"),
                warranty_months=r.get("warranty_months", 0),
                purchase_price=r.get("purchase_price", 0),
                selling_price=r.get("selling_price", 0),
                stock_qty=r.get("stock_qty", 0),
                gst_percent=r.get("gst_percent", 0),
                low_stock_threshold=r.get("low_stock_threshold", 5),
                shelf_location=r.get("shelf_location"),
                tablets_per_strip=r.get("tablets_per_strip"),
            ))
        # Sales / sale_items / payments are not re-imported (product ids shift) — same as Flask.
        log_tenant_action(db, ctx, request, "backup.import",
                          "Restored backup — existing products/suppliers/settings were wiped and replaced.")   # D20
        db.commit()
        return {"success": True, "message": "Backup restored (products & settings)."}
    except HTTPException:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail=_GENERIC)
