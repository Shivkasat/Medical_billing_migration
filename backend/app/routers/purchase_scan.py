"""
Purchase bill scan — Bill Entry "Scan Bill" button (Gemini).

    POST /api/purchases/scan   body {"image_base64": "<jpeg/png/webp, base64>", "mime_type": "image/jpeg", "model": "<optional, from GET /scan/models>",
          "thinking": "<optional default|low|minimal>"}
      -> {"success": true, "model": "<gemini model used>", "scan": {seconds, usage{in,out,thinking}, cost_usd, fallback_used}, "bill": {supplier_name, invoice_no, invoice_date,
          cash_discount_percent, printed_total, items[], warnings[]}}      (see core/gemini_ocr.py:normalize_scan)
      -> 400 no / bad / too big photo or unsupported type, 403 missing `purchase.create`, 422 no item rows found,
         429 Gemini quota, 502 Gemini unreachable / rejected, 503 GEMINI_API_KEY not set

Needs the same permission as saving a bill (`purchase.create`). It READS a photo and returns a suggestion: it writes
nothing to the database and does not touch /api/purchases or /api/purchases/bulk (the user presses Save in the grid).
Rate limit 60 / hour / IP on top of the global default — every call costs Gemini quota.
"""
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request

from app.core.body import lenient_json
from app.core.deps import ClientContext, require_permission
from app.core.gemini_ocr import ALLOWED_MIME, ScanError, decode_image, model_options, scan_bill
from app.core.ratelimit import limiter

router = APIRouter(prefix="/api/purchases", tags=["purchases"])


@router.get("/scan/models")
def scan_models(ctx: ClientContext = Depends(require_permission("purchase.create"))):
    """Models / thinking options for the Bill Entry test dropdown (ids + approx prices; no key)."""
    return {"success": True, **model_options()}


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
        raise HTTPException(status_code=400, detail="Choose a JPG, PNG, WEBP or PDF file.")
    try:
        image = decode_image(str(body.get("image_base64") or ""))
        if mime == "application/pdf" and not image.startswith(b"%PDF-"):
            raise ScanError("Choose a valid PDF file.", 400)
        bill, info = scan_bill(image, mime, body.get("model"), body.get("thinking"))
    except ScanError as e:
        raise HTTPException(status_code=e.status, detail=e.message)
    return {"success": True, "model": info["model"], "scan": info, "bill": bill}
