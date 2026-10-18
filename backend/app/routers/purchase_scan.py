"""
Purchase bill scan — Bill Entry "Scan Bill" button (Gemini).

    POST /api/purchases/scan   body {"image_base64": "<jpeg/png/webp, base64>", "mime_type": "image/jpeg"}
      -> {"success": true, "model": "<gemini model>", "bill": {supplier_name, invoice_no, invoice_date,
          cash_discount_percent, printed_total, items[], warnings[]}}      (see core/gemini_ocr.py:normalize_scan)
      -> 400 no / bad / too big photo or unsupported type, 403 missing `purchase.create`, 422 no item rows found,
         429 Gemini quota, 502 Gemini unreachable / rejected, 503 GEMINI_API_KEY not set

Needs the same permission as saving a bill (`purchase.create`). It READS a photo and returns a suggestion: it writes
nothing to the database and does not touch /api/purchases or /api/purchases/bulk (the user presses Save in the grid).
Rate limit 60 / hour / IP on top of the global default — every call costs Gemini quota.
"""
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request

from app.config import settings
from app.core.body import lenient_json
from app.core.deps import ClientContext, require_permission
from app.core.gemini_ocr import ALLOWED_MIME, ScanError, decode_image, scan_bill
from app.core.ratelimit import limiter

router = APIRouter(prefix="/api/purchases", tags=["purchases"])


@router.post("/scan")
@limiter.limit("60 per hour")
def scan_purchase_bill(
    request: Request,
    data: Any = Depends(lenient_json),
    ctx: ClientContext = Depends(require_permission("purchase.create")),
):
    body = data if isinstance(data, dict) else {}
    mime = str(body.get("mime_type") or "image/jpeg").strip().lower()
    if mime == "image/jpg":
        mime = "image/jpeg"
    if mime not in ALLOWED_MIME:
        raise HTTPException(status_code=400, detail="Sirf JPG / PNG / WEBP photo chalegi.")
    try:
        image = decode_image(str(body.get("image_base64") or ""))
        bill = scan_bill(image, mime)
    except ScanError as e:
        raise HTTPException(status_code=e.status, detail=e.message)
    return {"success": True, "model": settings.gemini_model, "bill": bill}
