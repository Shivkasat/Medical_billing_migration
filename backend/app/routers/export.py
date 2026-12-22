"""Sales CSV export. Unsafe legacy JSON backup contracts are retired."""
import csv
import io
from datetime import date
from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, Response
from app.core.branches import Scope, branch_scope
from app.core.date_filter import filter_sales_by_bounds, sale_date_bounds
from app.core.deps import ClientContext, get_tenant, require_permission, require_client
from app.core.tenancy import TenantScope
from app.models.business import Sale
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


@router.get("/backup/export", deprecated=True)
def retired_backup_export(ctx: ClientContext = Depends(require_client)):
    if not ctx.user.is_owner:
        raise HTTPException(403, "Only the shop owner can review recovery options.")
    raise HTTPException(410, "Legacy JSON export is not a full backup. Use Backup & Recovery on the desktop server.")


@router.post("/backup/import", deprecated=True)
def retired_backup_import(ctx: ClientContext = Depends(require_client)):
    if not ctx.user.is_owner:
        raise HTTPException(403, "Only the shop owner can review recovery options.")
    raise HTTPException(410, "Incomplete JSON restore has been retired. No data was changed. Use verified PostgreSQL recovery.")
