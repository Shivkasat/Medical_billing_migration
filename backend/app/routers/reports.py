"""Client reports router — Step 4g (Flask `api_expiring_stock_report`, routes.py L1092)."""
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException

from app.core.batches import _batch
from app.core.deps import ClientContext, get_tenant, require_permission
from app.core.tenancy import TenantScope
from app.models.business import ProductBatch

router = APIRouter(prefix="/api/reports", tags=["reports"])


@router.get("/expiring-stock")
def expiring_stock_report(
    days: str = "",
    ctx: ClientContext = Depends(require_permission("reports.expiry")),
    t: TenantScope = Depends(get_tenant),
):
    try:
        day_count = max(1, min(int(days or 90), 730))
        today = date.today()
        cutoff = today + timedelta(days=day_count)
        rows = (
            t.query(ProductBatch)
            .filter(ProductBatch.qty_remaining > 0, ProductBatch.expiry_date.isnot(None))
            .filter(ProductBatch.expiry_date <= cutoff)
            .order_by(ProductBatch.expiry_date.asc())
            .all()
        )

        report = []
        total_value = 0.0
        expired_count = 0
        for batch in rows:
            product = batch.product
            days_left = (batch.expiry_date - today).days
            value = round((batch.purchase_price or 0) * batch.qty_remaining, 2)
            total_value += value
            if days_left < 0:
                expired_count += 1
            item = _batch(batch)
            item.update({
                "product_name": product.name if product else None,
                "days_left": days_left,
                "value": value,
                "status": "expired" if days_left < 0 else (
                    "critical" if days_left <= 30 else "warning" if days_left <= 60 else "notice"
                ),
            })
            report.append(item)

        return {
            "success": True, "report": report, "days": day_count,
            "expired_count": expired_count, "total_value": round(total_value, 2),
        }
    except Exception:
        raise HTTPException(status_code=500, detail="Something went wrong. Please try again.")