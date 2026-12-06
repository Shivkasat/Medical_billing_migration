"""
Invoice Templates & Print/PDF Configuration API.
Works identically in both local desktop (SQLite) and cloud (PostgreSQL) modes.
"""
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.core import email_render as er, reminders as rem
from app.core.audit import log_tenant_action
from app.core.billing import printed_no
from app.core.body import lenient_json
from app.core.deps import ClientContext, get_tenant, require_client, require_permission
from app.core.gmail_invoices import paid_total
from app.core.invoice_templates import (
    INVOICE_TEMPLATES,
    PAPER_SIZES,
    TEMPLATE_IDS,
    get_invoice_config,
    save_invoice_config,
)
from app.core.tenancy import TenantScope
from app.database import get_db
from app.models.business import Sale

router = APIRouter(prefix="/api/invoice-templates", tags=["invoice_templates"])


@router.get("/config")
def get_config(
    ctx: ClientContext = Depends(require_client),
    t: TenantScope = Depends(get_tenant),
):
    return {
        "success": True,
        "config": get_invoice_config(t),
        "templates": list(INVOICE_TEMPLATES),
    }


@router.put("/config")
def update_config(
    request: Request,
    data: Any = Depends(lenient_json),
    ctx: ClientContext = Depends(require_permission("settings.edit")),
    t: TenantScope = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    if not isinstance(data, dict):
        raise HTTPException(status_code=400, detail="Invalid JSON payload.")
    try:
        saved = save_invoice_config(t, data)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    log_tenant_action(db, ctx, request, "invoice_templates.edit", f"Updated invoice template ({saved['template_id']})")
    db.commit()
    return {
        "success": True,
        "message": "Invoice template settings saved.",
        "config": saved,
        "templates": list(INVOICE_TEMPLATES),
    }


@router.get("/pdf/{sale_id:int}")
def download_invoice_pdf(
    sale_id: int,
    template_id: str | None = Query(default=None),
    paper_size: str | None = Query(default=None),
    ctx: ClientContext = Depends(require_permission("billing.view")),
    t: TenantScope = Depends(get_tenant),
):
    sale = t.query(Sale).filter_by(id=sale_id).first()
    if sale is None:
        raise HTTPException(status_code=404, detail="Sale not found.")
    shop = rem.shop_for_email(t)
    cfg = dict(shop.get("invoice_config") or {})
    if template_id and template_id in TEMPLATE_IDS:
        cfg["template_id"] = template_id
    if paper_size and paper_size in PAPER_SIZES:
        cfg["paper_size"] = paper_size
    shop["invoice_config"] = cfg

    paid = paid_total(t, sale)
    items = list(sale.items)
    pdf_bytes = er.build_invoice_pdf(shop, sale, items, paid)
    inv_no = printed_no(sale) or f"INV-{sale.id}"
    safe_name = "".join(c if c.isalnum() or c in "-_" else "_" for c in str(inv_no))
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}.pdf"'},
    )
