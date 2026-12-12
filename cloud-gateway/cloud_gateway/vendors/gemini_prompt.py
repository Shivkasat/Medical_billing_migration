"""Bill-reading prompt, response schema and model price table for the bill-scan endpoint.

COPIED from backend/app/core/gemini_ocr.py (cloud-gateway must not import backend code). The prompt lives ONLY in the cloud from now on for the
desktop product: a shop can no longer send its own prompt through our Gemini key. A backend test (tests/test_gateway_desktop.py::test_prompt_copy_in_sync)
fails when the two copies drift apart.
"""
from __future__ import annotations

from typing import Any

PROMPT = """You read ONE pharmacy wholesaler's TAX INVOICE (India), supplied as a photo or PDF, and return the data as JSON.
The photo may be rotated, slightly blurred, a phone screenshot of a dot-matrix printout, or a printed page with pen marks.

WHO IS WHO
- supplier_name = the SELLER / wholesaler whose name is printed at the TOP of the bill (e.g. "JAJU AGENCIES", "SHREE MEDICAL & GENERAL STORES").
- The shop in the "To:" / "TO," block (e.g. "TUSHAR MEDICAL STORES") is the BUYER. NEVER return the buyer as supplier_name.
- invoice_no = the bill number ("Inv No.", "INVOICE NO", "INV"). invoice_date = the bill date as YYYY-MM-DD. Indian dates are DD/MM/YYYY (02/07/2026 = 2 July 2026 = 2026-07-02).

LINE ITEMS (one object per printed product row, top to bottom, none skipped, none invented)
- item_name: product name exactly as printed (fix only obvious spacing), no pack or batch inside it.
- mrp, pack (e.g. "25ML", "10'S", "100GM", "15GM"), mfg (the short manufacturer code printed in the Mfg column, e.g. "NIVE", "BLU", "HUL"), batch_no, expiry as printed (MM/YY, e.g. "12/28").
- gst_percent: the GST % of that row (5, 12, 18 ...). qty, free_qty (0 when blank), rate (per-unit rate), disc_percent (the row's %Disc, 0 when blank), amount (the printed row Amount).
- The Amount column is Qty x Rate BEFORE the %Disc. If a row's printed Amount does not equal Qty x Rate, re-read the digits; do not "fix" numbers to make them match.
- Do NOT read HSN codes. Ignore handwriting, ticks, circles, scribbles and stamps; read the printed digits underneath.
- Columns can sit in a different order on different bills; use the column headings.

BILL BOTTOM
- items_total: the printed "Total" / "Item Total" before any discount, else null.
- cash_discount_amount: ONLY a bill-level "Less Cash Disc" amount printed at the bottom of a bill whose product rows have NO %Disc column. On a bill where rows have a %Disc column, the bottom "Less Discount" is just the sum of the row discounts: return null for cash_discount_amount.
- printed_total: the FINAL payable amount ("NET PAYABLE", "TOTAL" after GST / rounding). If the page only shows "Amt.C.F." / "Page Total" / carried-forward (the bill continues on another page), return null.

If a value is not visible or unreadable return null (numbers) or "" (text). Never guess. Return JSON only."""


def _num(nullable: bool = True) -> dict:
    d: dict[str, Any] = {"type": "NUMBER"}
    if nullable:
        d["nullable"] = True
    return d


RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "supplier_name": {"type": "STRING"},
        "invoice_no": {"type": "STRING"},
        "invoice_date": {"type": "STRING"},
        "items_total": _num(),
        "cash_discount_amount": _num(),
        "printed_total": _num(),
        "items": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "item_name": {"type": "STRING"},
                    "mrp": _num(),
                    "pack": {"type": "STRING"},
                    "mfg": {"type": "STRING"},
                    "batch_no": {"type": "STRING"},
                    "expiry": {"type": "STRING"},
                    "gst_percent": _num(),
                    "qty": _num(),
                    "free_qty": _num(),
                    "rate": _num(),
                    "disc_percent": _num(),
                    "amount": _num(),
                },
                "required": ["item_name", "qty", "rate"],
            },
        },
    },
    "required": ["supplier_name", "invoice_no", "invoice_date", "items"],
}


# id -> (label, USD per 1M input tokens, USD per 1M output tokens incl. thinking). APPROXIMATE, only used for the cost estimate.
MODEL_INFO: dict[str, tuple[str, float, float]] = {
    "gemini-3.8-flash": ("3.8 Flash (best accuracy so far)", 0.75, 3.75),
    "gemini-3.6-flash": ("3.6 Flash", 0.75, 3.75),
    "gemini-3.5-flash-lite": ("3.5 Flash-Lite (cheaper)", 0.30, 2.50),
    "gemini-3.1-flash-lite": ("3.1 Flash-Lite (cheaper)", 0.25, 1.50),
    "gemini-2.5-flash-lite": ("2.5 Flash-Lite (cheapest)", 0.10, 0.40),
    "gemini-2.5-flash": ("2.5 Flash", 0.30, 2.50),
    "gemini-4-argon": ("4 Argon (flagship, costliest)", 2.00, 10.00),
}
THINKING_CHOICES = ("default", "low", "minimal")   # default = model decides (nothing sent); minimal = cheapest
