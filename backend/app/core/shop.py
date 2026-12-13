"""
Per-shop settings helpers (port of get_setting / set_setting / get_shop_info + DEFAULT_SHOP_* + LOW_STOCK_THRESHOLD in
app/client/routes.py, billing_app_full lines 47-85). Lives in core/ because later steps reuse it
(sale detail 4j prints `shop`, backup export/import 4q reads/writes all settings).

Flask used `scoped()` / `create_for_tenant()` with `flask.g`; here the tenant is the `TenantScope`.
"""
from __future__ import annotations

from app.core.tenancy import TenantScope
from app.models.business import ShopSetting

DEFAULT_SHOP_NAME = "Mediverese"
DEFAULT_SHOP_ADDRESS = "Your Shop Address, City"
DEFAULT_SHOP_PHONE = "+91-XXXXXXXXXX"
LOW_STOCK_THRESHOLD = 5   # Flask routes.py L50; used by product validation (4d), later dashboard / low-stock report (4o, 4p)

SHOP_SETTING_KEYS = ("shopName", "shopAddress", "shopPhone")


def get_setting(t: TenantScope, key: str, default=None):
    row = t.query(ShopSetting).filter_by(key=key).first()
    return row.value if row else default


def set_setting(t: TenantScope, key: str, value) -> None:
    """Upsert. Value is stored as `str(value)` exactly like Flask (so JSON `null` is saved as the text "None")."""
    row = t.query(ShopSetting).filter_by(key=key).first()
    if row:
        row.value = str(value)
    else:
        t.create(ShopSetting, key=key, value=str(value))


def get_shop_info(t: TenantScope) -> dict:
    name = get_setting(t, "shopName", DEFAULT_SHOP_NAME)
    if not name or name.strip().casefold() in {"", "mobile shop manager", "medivere"}:
        name = DEFAULT_SHOP_NAME
    return {
        "name": name,
        "address": get_setting(t, "shopAddress", DEFAULT_SHOP_ADDRESS),
        "phone": get_setting(t, "shopPhone", DEFAULT_SHOP_PHONE),
    }
