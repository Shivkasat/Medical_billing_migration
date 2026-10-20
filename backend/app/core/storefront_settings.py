"""
Website settings: themes, layouts, defaults, strict validation, publish checks and the PUBLIC subset of settings.
Settings are a JSON document (draft / published snapshot on StorefrontConfig). Unknown keys are dropped.
"""
from __future__ import annotations

import json
import re
from decimal import Decimal, InvalidOperation

from fastapi import HTTPException

THEMES = {
    "modern_green":      {"label": "Modern Green",      "primary": "#198754", "accent": "#ffc107"},
    "professional_blue": {"label": "Professional Blue", "primary": "#0d6efd", "accent": "#20c997"},
    "minimal_white":     {"label": "Minimal White",     "primary": "#212529", "accent": "#6c757d"},
}
LAYOUTS = {"product_grid": "Product Grid", "category_first": "Category First", "offers_first": "Offers First"}
_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")

DEFAULTS: dict = {
    "theme": "modern_green", "layout": "product_grid",
    "store_name": "", "tagline": "", "description": "",
    "logo_asset_id": None, "banner_asset_ids": [], "banner_autoplay": True, "show_banner": True, "show_about": True,
    "primary_color": THEMES["modern_green"]["primary"], "accent_color": THEMES["modern_green"]["accent"],
    "phone": "", "whatsapp_number": "", "email": "", "address": "", "opening_hours": "",
    "delivery_enabled": True, "pickup_enabled": True, "whatsapp_enabled": True, "offers_enabled": True,
    "delivery_fee": "0.00", "free_delivery_above": None, "min_order_amount": "0.00",
    "delivery_note": "", "pickup_note": "", "show_availability": True, "allow_rx_orders": False,
    "meta_title": "", "meta_description": "",
}
_TEXT_LIMITS = {"store_name": 120, "tagline": 160, "description": 2000, "phone": 20, "email": 120, "address": 500,
                "opening_hours": 600, "delivery_note": 300, "pickup_note": 300, "meta_title": 70, "meta_description": 170}
_BOOLS = ("banner_autoplay", "show_banner", "show_about", "delivery_enabled", "pickup_enabled", "whatsapp_enabled", "offers_enabled", "show_availability", "allow_rx_orders")
_MONEY = ("delivery_fee", "free_delivery_above", "min_order_amount")


def _bad(msg: str):
    raise HTTPException(status_code=400, detail=msg)


def _money(key: str, v, nullable=False) -> str | None:
    if v in (None, "") and nullable:
        return None
    try:
        d = Decimal(str(v if v not in (None, "") else "0"))
    except InvalidOperation:
        _bad(f"{key.replace('_', ' ').capitalize()} must be a number.")
    if not d.is_finite() or d < 0 or d > Decimal("100000"):
        _bad(f"{key.replace('_', ' ').capitalize()} must be between 0 and 100000.")
    return str(d.quantize(Decimal("0.01")))


def normalize_whatsapp(raw: str | None) -> str:
    """Digits only incl. country code ('9876543210' -> '919876543210' with the platform default). '' when unusable."""
    from app.core.whatsapp_invoice import normalize_phone   # lazy: keeps this module import-light
    return normalize_phone(raw) or ""


def parse(doc: str | None) -> dict:
    try:
        data = json.loads(doc or "{}")
    except ValueError:
        data = {}
    return data if isinstance(data, dict) else {}


def with_defaults(doc: dict | None) -> dict:
    out = json.loads(json.dumps(DEFAULTS))
    out.update({k: v for k, v in (doc or {}).items() if k in DEFAULTS})
    return out


def validate_patch(patch: dict, current: dict) -> dict:
    """Merge a partial update into the current settings. Returns the NEW full document or raises 400. Asset ownership is checked by the caller."""
    if not isinstance(patch, dict):
        _bad("Invalid settings.")
    out = with_defaults(current)
    for key, value in patch.items():
        if key not in DEFAULTS:
            continue
        if key == "theme":
            if value not in THEMES:
                _bad("Unknown theme.")
        elif key == "layout":
            if value not in LAYOUTS:
                _bad("Unknown homepage layout.")
        elif key in ("primary_color", "accent_color"):
            if not isinstance(value, str) or not _COLOR.match(value):
                _bad("Colours must look like #1a2b3c.")
            value = value.lower()
        elif key in _BOOLS:
            if not isinstance(value, bool):
                _bad(f"{key} must be true or false.")
        elif key in _MONEY:
            value = _money(key, value, nullable=(key == "free_delivery_above"))
        elif key == "logo_asset_id":
            if value is not None and (not isinstance(value, int) or isinstance(value, bool)):
                _bad("Invalid logo.")
        elif key == "banner_asset_ids":
            if (not isinstance(value, list) or len(value) > 5
                    or any((not isinstance(x, int) or isinstance(x, bool)) for x in value)):
                _bad("Up to 5 banner images are allowed.")
        elif key == "whatsapp_number":
            raw = str(value or "").strip()
            value = normalize_whatsapp(raw) if raw else ""
            if raw and not value:
                _bad("Enter a valid WhatsApp number (10 digits, or with country code).")
        elif key in _TEXT_LIMITS:
            value = "" if value is None else str(value).strip()
            if len(value) > _TEXT_LIMITS[key]:
                _bad(f"{key.replace('_', ' ').capitalize()} is too long (max {_TEXT_LIMITS[key]} characters).")
            if key == "email" and value and not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", value):
                _bad("Enter a valid email address.")
        out[key] = value
    return out


def publish_problems(s: dict) -> list[str]:
    s = with_defaults(s)
    problems = []
    if not s["store_name"].strip():
        problems.append("Store name is required.")
    if not (s["delivery_enabled"] or s["pickup_enabled"]):
        problems.append("Enable at least one of Home delivery or Store pickup.")
    if s["whatsapp_enabled"] and not s["whatsapp_number"]:
        problems.append("Add a WhatsApp number or switch WhatsApp ordering off.")
    if not (s["phone"].strip() or s["whatsapp_number"] or s["address"].strip()):
        problems.append("Add at least one way for customers to contact the store (phone, WhatsApp or address).")
    return problems


def public_settings(s: dict, asset_url) -> dict:
    """What the browser may see. `asset_url(id)` builds the image URL (public host vs owner preview)."""
    s = with_defaults(s)
    return {
        "theme": s["theme"], "layout": s["layout"], "store_name": s["store_name"], "tagline": s["tagline"],
        "description": s["description"], "primary_color": s["primary_color"], "accent_color": s["accent_color"],
        "logo_url": asset_url(s["logo_asset_id"]) if s["logo_asset_id"] else None,
        "banner_urls": [asset_url(i) for i in s["banner_asset_ids"]], "banner_autoplay": s["banner_autoplay"], "show_banner": s["show_banner"], "show_about": s["show_about"],
        "phone": s["phone"], "email": s["email"], "address": s["address"], "opening_hours": s["opening_hours"],
        "whatsapp_enabled": bool(s["whatsapp_enabled"] and s["whatsapp_number"]),
        "delivery_enabled": s["delivery_enabled"], "pickup_enabled": s["pickup_enabled"],
        "delivery_fee": s["delivery_fee"], "free_delivery_above": s["free_delivery_above"],
        "min_order_amount": s["min_order_amount"], "delivery_note": s["delivery_note"], "pickup_note": s["pickup_note"],
        "offers_enabled": s["offers_enabled"], "show_availability": s["show_availability"], "allow_rx_orders": s["allow_rx_orders"],
        "meta_title": s["meta_title"] or s["store_name"], "meta_description": s["meta_description"] or s["tagline"],
    }
