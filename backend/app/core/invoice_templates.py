"""
Invoice template definitions, per-tenant configuration (stored in ShopSetting so it works
identically in local desktop SQLite and cloud PostgreSQL), validation, and Indian-currency
amount-in-words formatting.
"""
from __future__ import annotations

import json
import re
from typing import Any

from app.core.shop import get_setting, set_setting
from app.core.tenancy import TenantScope

SETTING_KEY = "invoiceTemplateConfig"

INVOICE_TEMPLATES: tuple[dict[str, Any], ...] = (
    {
        "id": "classic-medical",
        "name": "Classic Medical & Pharmacy",
        "category": "A4 / Laser",
        "paper_default": "A4",
        "primary_color": "#0f4c81",
        "accent_color": "#0ea5e9",
        "description": "Clean navy medical bill with Drug License, GSTIN, Doctor Reg No, Batch & Expiry.",
        "is_dot_matrix": False,
        "is_thermal": False,
    },
    {
        "id": "modern-emerald",
        "name": "Modern Emerald Clinic",
        "category": "A4 / Laser",
        "paper_default": "A4",
        "primary_color": "#047857",
        "accent_color": "#10b981",
        "description": "Crisp pharmacy & clinic theme with emerald gradient header and payment summary card.",
        "is_dot_matrix": False,
        "is_thermal": False,
    },
    {
        "id": "royal-navy",
        "name": "Royal Navy Corporate",
        "category": "A4 / Laser",
        "paper_default": "A4",
        "primary_color": "#1e293b",
        "accent_color": "#d97706",
        "description": "Executive dark slate & gold invoice for multi-branch pharmacies and retail stores.",
        "is_dot_matrix": False,
        "is_thermal": False,
    },
    {
        "id": "minimal-clean",
        "name": "Minimalist Crisp (Ink-Saver)",
        "category": "A4 / Laser",
        "paper_default": "A4",
        "primary_color": "#111827",
        "accent_color": "#4b5563",
        "description": "Ultra-clean monochrome layout with thin borders, ideal for fast laser/inkjet printing.",
        "is_dot_matrix": False,
        "is_thermal": False,
    },
    {
        "id": "warm-amber",
        "name": "Warm Pharmacy Gold",
        "category": "A4 / Laser",
        "paper_default": "A4",
        "primary_color": "#b45309",
        "accent_color": "#f59e0b",
        "description": "Warm amber-gold retail & medical bill highlighting customer savings and UPI details.",
        "is_dot_matrix": False,
        "is_thermal": False,
    },
    {
        "id": "gst-tax-pro",
        "name": "GST Tax Invoice Pro",
        "category": "A4 / Tax",
        "paper_default": "A4",
        "primary_color": "#1d4ed8",
        "accent_color": "#3b82f6",
        "description": "Full Indian Tax Invoice grid with CGST/SGST split, Amount in Words & Signatory box.",
        "is_dot_matrix": False,
        "is_thermal": False,
    },
    {
        "id": "dot-matrix-80",
        "name": "Dot Matrix 80-Col (Medical)",
        "category": "Dot-Matrix",
        "paper_default": "dot-80",
        "primary_color": "#000000",
        "accent_color": "#333333",
        "description": "Monospace Courier layout with dashed borders for Epson/TVS 9-pin & 24-pin dot-matrix paper.",
        "is_dot_matrix": True,
        "is_thermal": False,
    },
    {
        "id": "dot-matrix-preprinted",
        "name": "Dot Matrix Pre-Printed (Half-Page)",
        "category": "Dot-Matrix",
        "paper_default": "dot-a5",
        "primary_color": "#000000",
        "accent_color": "#333333",
        "description": "Compact monospace layout for pre-printed medical stationery with configurable top margin.",
        "is_dot_matrix": True,
        "is_thermal": False,
    },
    {
        "id": "thermal-80mm",
        "name": "Thermal POS 80mm (3-Inch)",
        "category": "Thermal POS",
        "paper_default": "thermal-80",
        "primary_color": "#000000",
        "accent_color": "#111111",
        "description": "3-inch continuous thermal roll receipt with centered logo, compact items & bold total.",
        "is_dot_matrix": False,
        "is_thermal": True,
    },
    {
        "id": "thermal-58mm",
        "name": "Thermal POS 58mm (2-Inch)",
        "category": "Thermal POS",
        "paper_default": "thermal-58",
        "primary_color": "#000000",
        "accent_color": "#111111",
        "description": "Ultra-compact 2-inch Bluetooth/USB thermal roll receipt for portable & counter printers.",
        "is_dot_matrix": False,
        "is_thermal": True,
    },
)

TEMPLATE_IDS = {t["id"] for t in INVOICE_TEMPLATES}
PAPER_SIZES = {"A4", "A5", "dot-80", "dot-a5", "thermal-80", "thermal-58"}
LOGO_POSITIONS = {"left", "center", "right"}
FONT_SCALES = {"compact", "normal", "large"}

DEFAULT_INVOICE_CONFIG: dict[str, Any] = {
    "template_id": "classic-medical",
    "primary_color": "#0f4c81",
    "accent_color": "#0ea5e9",
    "paper_size": "A4",
    "tagline": "",
    "gstin": "",
    "dl_no": "",
    "fssai_no": "",
    "logo_data_url": "",
    "shop_photo_data_url": "",
    "logo_position": "left",
    "show_logo": True,
    "show_shop_photo": False,
    "show_batch_expiry": True,
    "show_barcode": True,
    "show_gst_col": True,
    "show_doctor": True,
    "show_amount_words": True,
    "show_signature": True,
    "preprinted_mode": False,
    "preprinted_top_mm": 25,
    "font_scale": "normal",
    "upi_id": "",
    "bank_details": "",
    "terms_text": "Goods once sold will not be taken back or exchanged without original bill.",
    "footer_note": "Thank you for your visit! Get well soon.",
    "email_subject_tpl": "Invoice {invoice_no} from {store_name}",
    "email_intro": "Thank you for shopping with us. Please find your invoice details below.",
}

_HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_DATA_URL_RE = re.compile(r"^data:image/(png|jpeg|jpg|webp);base64,[A-Za-z0-9+/=]+$")
_MAX_DATA_URL_LEN = 450_000  # ~330 KB decoded image


def _clean_str(val: Any, max_len: int) -> str:
    return ("" if val is None else str(val)).strip()[:max_len]


def _clean_color(val: Any, fallback: str) -> str:
    s = str(val or "").strip()
    return s if _HEX_RE.match(s) else fallback


def _clean_data_url(val: Any) -> str:
    s = str(val or "").strip()
    if not s:
        return ""
    if len(s) > _MAX_DATA_URL_LEN:
        raise ValueError("Image is too large. Please upload a smaller image (under 300 KB).")
    if not _DATA_URL_RE.match(s):
        raise ValueError("Invalid image format. Only PNG, JPEG, or WebP data URLs are allowed.")
    return s


def sanitize_invoice_config(raw: dict[str, Any] | None, current: dict[str, Any] | None = None) -> dict[str, Any]:
    base = dict(DEFAULT_INVOICE_CONFIG)
    if current:
        base.update(current)
    if not isinstance(raw, dict):
        return base

    out = dict(base)
    if "template_id" in raw and raw["template_id"] in TEMPLATE_IDS:
        out["template_id"] = raw["template_id"]
    if "paper_size" in raw and raw["paper_size"] in PAPER_SIZES:
        out["paper_size"] = raw["paper_size"]
    if "logo_position" in raw and raw["logo_position"] in LOGO_POSITIONS:
        out["logo_position"] = raw["logo_position"]
    if "font_scale" in raw and raw["font_scale"] in FONT_SCALES:
        out["font_scale"] = raw["font_scale"]

    if "primary_color" in raw:
        out["primary_color"] = _clean_color(raw["primary_color"], out["primary_color"])
    if "accent_color" in raw:
        out["accent_color"] = _clean_color(raw["accent_color"], out["accent_color"])

    for k, mx in (
        ("tagline", 120),
        ("gstin", 30),
        ("dl_no", 80),
        ("fssai_no", 40),
        ("upi_id", 80),
        ("bank_details", 240),
        ("terms_text", 500),
        ("footer_note", 240),
        ("email_subject_tpl", 180),
        ("email_intro", 400),
    ):
        if k in raw:
            out[k] = _clean_str(raw[k], mx)

    for k in ("logo_data_url", "shop_photo_data_url"):
        if k in raw:
            out[k] = _clean_data_url(raw[k])

    for k in (
        "show_logo",
        "show_shop_photo",
        "show_batch_expiry",
        "show_barcode",
        "show_gst_col",
        "show_doctor",
        "show_amount_words",
        "show_signature",
        "preprinted_mode",
    ):
        if k in raw:
            out[k] = bool(raw[k])

    if "preprinted_top_mm" in raw:
        try:
            mm_val = int(raw["preprinted_top_mm"])
        except (TypeError, ValueError):
            mm_val = 25
        out["preprinted_top_mm"] = max(0, min(120, mm_val))

    return out


def get_invoice_config(t: TenantScope) -> dict[str, Any]:
    raw = get_setting(t, SETTING_KEY, "")
    if not raw:
        return dict(DEFAULT_INVOICE_CONFIG)
    try:
        parsed = json.loads(raw)
        if not isinstance(parsed, dict):
            return dict(DEFAULT_INVOICE_CONFIG)
        merged = dict(DEFAULT_INVOICE_CONFIG)
        for k, v in parsed.items():
            if k in merged:
                merged[k] = v
        return merged
    except (ValueError, TypeError):
        return dict(DEFAULT_INVOICE_CONFIG)


def save_invoice_config(t: TenantScope, data: dict[str, Any]) -> dict[str, Any]:
    current = get_invoice_config(t)
    cleaned = sanitize_invoice_config(data, current)
    set_setting(t, SETTING_KEY, json.dumps(cleaned, ensure_ascii=False))
    return cleaned


_ONES = (
    "", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine",
    "Ten", "Eleven", "Twelve", "Thirteen", "Fourteen", "Fifteen", "Sixteen",
    "Seventeen", "Eighteen", "Nineteen",
)
_TENS = ("", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety")


def _two_digits(n: int) -> str:
    if n < 20:
        return _ONES[n]
    return (_TENS[n // 10] + (" " + _ONES[n % 10] if n % 10 else "")).strip()


def _three_digits(n: int) -> str:
    if n < 100:
        return _two_digits(n)
    rem = n % 100
    return (_ONES[n // 100] + " Hundred" + (" " + _two_digits(rem) if rem else "")).strip()


def amount_in_words(amount: float) -> str:
    """Indian numbering system: Rupees & Paise in words."""
    val = round(max(0.0, float(amount or 0)), 2)
    rupees = int(val)
    paise = round((val - rupees) * 100)
    if rupees == 0 and paise == 0:
        return "Rupees Zero Only"

    parts: list[str] = []
    crore = rupees // 10_000_000
    rupees %= 10_000_000
    lakh = rupees // 100_000
    rupees %= 100_000
    thousand = rupees // 1_000
    rupees %= 1_000

    if crore:
        parts.append(f"{_three_digits(crore)} Crore")
    if lakh:
        parts.append(f"{_two_digits(lakh)} Lakh")
    if thousand:
        parts.append(f"{_two_digits(thousand)} Thousand")
    if rupees:
        parts.append(_three_digits(rupees))

    res = "Rupees " + (" ".join(parts) if parts else "Zero")
    if paise:
        res += f" and {_two_digits(paise)} Paise"
    return res + " Only"
