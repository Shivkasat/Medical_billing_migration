"""
Purchase-bill scan with the Gemini API (Bill Entry -> "Scan Bill").

The browser sends ONE photo of a wholesaler bill to our backend (`POST /api/purchases/scan`, routers/purchase_scan.py).
The backend asks Gemini to read it as JSON (`call_gemini`), cleans the answer (`normalize_scan`) and returns it in the
same field names the Bill Entry grid uses. NOTHING is saved here — the user checks the filled grid and presses Save
(which still goes through the untouched `POST /api/purchases/bulk`).

Why on the server: the API key lives in backend/.env (GEMINI_API_KEY) and is never sent to the browser.

No extra dependency: the HTTPS call uses the standard library (`urllib`). It blocks, so the endpoint is a plain `def`
(runs in FastAPI's threadpool, D2).

Rules the prompt teaches Gemini (found on 4 real sample bills — Jaju Agencies x2, Shree Medical, Sagar Medical):
  * the SUPPLIER is the seller at the top of the bill; "Tushar Medical Stores" is the BUYER (this shop), never the supplier
  * Amount column = Qty x Rate (before %Disc); a bill may have a %Disc column (Jaju) or a bottom "Less Cash Disc" (printouts)
  * "Less Discount" at the bottom of a Jaju bill is only the SUM of the line %Disc — it is NOT a bill-level cash discount
  * pen / marker scribbles are ignored; HSN is NOT read (decision: HSN stays out of OCR); dates are DD/MM/YYYY
  * a page that only says "Amt C.F." (carried forward) has no final total -> printed_total = null
"""
from __future__ import annotations

import base64
import binascii
import json
import re
import urllib.error
import urllib.request
from datetime import date
from typing import Any

from app.config import settings

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

ALLOWED_MIME = {"image/jpeg", "image/png", "image/webp"}
MAX_IMAGE_BYTES = 8 * 1024 * 1024   # decoded image; the browser shrinks photos to ~0.5 MB first
MAX_ITEMS = 200                     # same cap as /api/purchases/bulk


class ScanError(Exception):
    """A scan problem that should reach the user as a plain message. `status` is the HTTP status to answer with."""

    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.message = message
        self.status = status


PROMPT = """You read ONE photo of a pharmacy wholesaler's TAX INVOICE (India) and return the data as JSON.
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


# ── the Gemini call ──────────────────────────────────────────────────────────────

def decode_image(image_base64: str) -> bytes:
    """Base64 string (a `data:` prefix is tolerated) -> bytes. ScanError(400) when empty / not base64 / too big."""
    raw = (image_base64 or "").strip()
    if raw.startswith("data:") and "," in raw:
        raw = raw.split(",", 1)[1]
    if not raw:
        raise ScanError("Bill ki photo nahi mili.", 400)
    try:
        data = base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError):
        raise ScanError("Photo padhi nahi ja saki (base64 galat hai).", 400)
    if not data:
        raise ScanError("Bill ki photo nahi mili.", 400)
    if len(data) > MAX_IMAGE_BYTES:
        raise ScanError("Photo bahut badi hai (max 8 MB). Chhoti photo lo.", 400)
    return data


def _gemini_error_text(body: bytes) -> str:
    try:
        msg = json.loads(body.decode("utf-8", "replace")).get("error", {}).get("message", "")
    except (ValueError, AttributeError):
        msg = ""
    return str(msg)[:200]


def call_gemini(image: bytes, mime_type: str) -> dict:
    """Send the photo + PROMPT to Gemini and return its JSON answer (a dict). Raises ScanError with a readable message.

    The key goes in the `x-goog-api-key` header (not the URL), so it can never end up in an access log or error text.
    """
    if not settings.gemini_api_key:
        raise ScanError("Gemini key set nahi hai. backend/.env mein GEMINI_API_KEY daalo aur server restart karo.", 503)
    payload = {
        "contents": [{
            "parts": [
                {"text": PROMPT},
                {"inline_data": {"mime_type": mime_type, "data": base64.b64encode(image).decode("ascii")}},
            ],
        }],
        "generationConfig": {
            "temperature": 0,
            "responseMimeType": "application/json",
            "responseSchema": RESPONSE_SCHEMA,
        },
    }
    req = urllib.request.Request(
        GEMINI_URL.format(model=settings.gemini_model),
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "x-goog-api-key": settings.gemini_api_key},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=settings.gemini_timeout_seconds) as resp:  # noqa: S310 (fixed https URL)
            body = resp.read()
    except urllib.error.HTTPError as e:
        detail = _gemini_error_text(e.read())
        if e.code in (400, 401, 403):
            raise ScanError(f"Gemini ne request reject ki ({e.code}). Key / API access check karo. {detail}".strip(), 502)
        if e.code == 404:
            raise ScanError(f"Gemini model '{settings.gemini_model}' nahi mila. backend/.env mein GEMINI_MODEL badlo. {detail}".strip(), 502)
        if e.code == 429:
            raise ScanError("Gemini ki limit / quota khatam. Thodi der baad try karo.", 429)
        raise ScanError(f"Gemini error {e.code}. Dobara try karo. {detail}".strip(), 502)
    except (urllib.error.URLError, TimeoutError, OSError):
        raise ScanError("Gemini tak pahunch nahi paye (internet / timeout). Dobara try karo.", 502)

    try:
        outer = json.loads(body.decode("utf-8"))
        cand = (outer.get("candidates") or [None])[0] or {}
        text = "".join(p.get("text", "") for p in (cand.get("content") or {}).get("parts", []))
    except (ValueError, AttributeError, TypeError):
        raise ScanError("Gemini ka jawab samajh nahi aaya. Dobara try karo.", 502)
    if not text.strip():
        raise ScanError("Gemini ne bill se kuch nahi padha (photo saaf nahi ho sakti). Dobara photo lo.", 502)
    return parse_json_text(text)


def parse_json_text(text: str) -> dict:
    """Gemini's text -> dict. Tolerates ```json fences. ScanError(502) when it is not a JSON object."""
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t, flags=re.IGNORECASE)
    try:
        data = json.loads(t)
    except ValueError:
        raise ScanError("Gemini ka jawab JSON nahi tha. Dobara try karo.", 502)
    if not isinstance(data, dict):
        raise ScanError("Gemini ka jawab JSON nahi tha. Dobara try karo.", 502)
    return data


# ── cleaning ─────────────────────────────────────────────────────────────────────

def _to_float(v: Any):
    """number / numeric string -> float, else None (bools, NaN and junk are None)."""
    if isinstance(v, bool) or v is None:
        return None
    if isinstance(v, (int, float)):
        f = float(v)
    else:
        try:
            f = float(str(v).replace(",", "").replace("₹", "").strip())
        except ValueError:
            return None
    return f if f == f and abs(f) != float("inf") else None


def _numstr(f) -> str:
    """12.0 -> '12', 22.2 -> '22.2', 126.37 -> '126.37', None -> ''."""
    if f is None:
        return ""
    return ("%.2f" % f).rstrip("0").rstrip(".")


def _text(v: Any, limit: int) -> str:
    if v is None or isinstance(v, (dict, list)):
        return ""
    return " ".join(str(v).split())[:limit]


def clean_date(v: Any) -> str:
    """-> 'YYYY-MM-DD' or ''. Accepts ISO and DD/MM/YYYY (also - and . separators; 2-digit year = 20xx)."""
    s = _text(v, 20)
    if not s:
        return ""
    try:
        return date.fromisoformat(s).isoformat()
    except ValueError:
        pass
    m = re.fullmatch(r"(\d{1,2})[/\-.](\d{1,2})[/\-.](\d{2}|\d{4})", s)
    if m:
        d, mo, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        y += 2000 if y < 100 else 0
        try:
            return date(y, mo, d).isoformat()
        except ValueError:
            return ""
    return ""


def clean_expiry(v: Any) -> str:
    """-> 'MM/YY' or ''. Accepts 10/27, 10-27, 10/2027, 2027-10, 2027-10-31."""
    s = _text(v, 20)
    if not s:
        return ""
    m = re.fullmatch(r"(\d{1,2})\s*[/\-.]\s*(\d{2}|\d{4})", s)
    if m and 1 <= int(m.group(1)) <= 12:
        return f"{int(m.group(1)):02d}/{m.group(2)[-2:]}"
    m = re.fullmatch(r"(\d{4})-(\d{2})(?:-\d{2})?", s)
    if m and 1 <= int(m.group(2)) <= 12:
        return f"{int(m.group(2)):02d}/{m.group(1)[-2:]}"
    return ""


def normalize_scan(raw: dict) -> dict:
    """Gemini's JSON -> what Bill Entry needs. Pure function (no network), so it is unit-tested.

    Returns {supplier_name, invoice_no, invoice_date, cash_discount_percent, printed_total, items[], warnings[]}.
    Each item: {item_name, mrp, pack, mfg, batch_no, exp, gst, qty, free, rate, disc, warn}; all text, ready for the
    grid's inputs. `warn` is '' or a short reason the row needs a human look (shown red). `warnings` are bill-level.
    """
    warnings: list[str] = []
    raw_items = raw.get("items") if isinstance(raw.get("items"), list) else []
    if len(raw_items) > MAX_ITEMS:
        warnings.append(f"Bill mein {len(raw_items)} rows mili; sirf pehli {MAX_ITEMS} li gayi.")
        raw_items = raw_items[:MAX_ITEMS]

    items: list[dict] = []
    amount_sum = 0.0
    amounts_complete = True
    any_row_disc = False
    for n, r in enumerate(raw_items, start=1):
        if not isinstance(r, dict):
            continue
        name = _text(r.get("item_name"), 200)
        if not name:
            continue
        qty, free, rate = _to_float(r.get("qty")), _to_float(r.get("free_qty")), _to_float(r.get("rate"))
        gst, disc, mrp, amount = _to_float(r.get("gst_percent")), _to_float(r.get("disc_percent")), _to_float(r.get("mrp")), _to_float(r.get("amount"))
        exp_raw = _text(r.get("expiry"), 20)
        exp = clean_expiry(exp_raw)
        why: list[str] = []
        if qty is None or qty <= 0 or qty != int(qty):
            why.append("Qty")
        if rate is None or rate < 0:
            why.append("Rate")
        if exp_raw and not exp:
            why.append("Exp")
        if qty and rate is not None and amount is not None and qty > 0:
            expected = qty * rate
            if abs(expected - amount) > max(0.06, 0.005 * abs(amount)):
                why.append(f"Qty x Rate = {_numstr(round(expected, 2))}, bill Amount = {_numstr(amount)}")
        if amount is None:
            amounts_complete = False
        else:
            amount_sum += amount
        if disc and disc > 0:
            any_row_disc = True
        items.append({
            "item_name": name,
            "mrp": _numstr(mrp) if mrp and mrp > 0 else "",
            "pack": _text(r.get("pack"), 40),
            "mfg": _text(r.get("mfg"), 40).upper(),
            "batch_no": _text(r.get("batch_no"), 60),
            "exp": exp,
            "gst": _numstr(gst) if gst is not None and 0 <= gst <= 100 else "",
            "qty": _numstr(qty) if qty is not None and qty > 0 else "",
            "free": _numstr(free) if free is not None and free > 0 else "",
            "rate": _numstr(rate) if rate is not None and rate >= 0 else "",
            "disc": _numstr(disc) if disc is not None and 0 < disc <= 100 else "",
            "warn": f"Row {len(items) + 1}: " + "; ".join(why) if why else "",
        })
    if not items:
        raise ScanError("Bill mein koi item row nahi mili. Saaf, seedhi photo lekar dobara try karo.", 422)

    items_total = _to_float(raw.get("items_total"))
    printed_total = _to_float(raw.get("printed_total"))
    cash_amt = _to_float(raw.get("cash_discount_amount"))

    cash_pct = ""
    if cash_amt and cash_amt > 0 and items_total and items_total > 0:
        pct = round(cash_amt / items_total * 100, 2)
        if any_row_disc:
            warnings.append("Bill mein rows par %Disc hai, isliye bottom ka discount alag Cash Disc nahi liya (double discount se bachne ke liye).")
        elif 0 < pct <= 50:
            cash_pct = _numstr(pct)
        else:
            warnings.append(f"Cash discount {_numstr(cash_amt)} / total {_numstr(items_total)} ({pct}%) ajeeb lagta hai, isliye nahi bhara.")
    elif cash_amt and cash_amt > 0:
        warnings.append("Bill par 'Less Cash Disc' dikha par bill ka Total nahi mila; Cash Disc % khud bharo.")

    if items_total and amounts_complete and abs(amount_sum - items_total) > max(1.0, 0.002 * items_total):
        warnings.append(f"Rows ke Amount ka jod {_numstr(round(amount_sum, 2))} hai par bill ka Total {_numstr(items_total)} — koi row chhoot / galat ho sakti hai.")

    return {
        "supplier_name": _text(raw.get("supplier_name"), 200),
        "invoice_no": _text(raw.get("invoice_no"), 60),
        "invoice_date": clean_date(raw.get("invoice_date")),
        "cash_discount_percent": cash_pct,
        "printed_total": _numstr(printed_total) if printed_total and printed_total > 0 else "",
        "items": items,
        "warnings": warnings,
    }


def scan_bill(image: bytes, mime_type: str) -> dict:
    """Photo bytes -> cleaned bill dict (see normalize_scan). Raises ScanError."""
    return normalize_scan(call_gemini(image, mime_type))
