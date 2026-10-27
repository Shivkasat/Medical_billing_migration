"""Payload builders shared by the PUBLIC storefront API (published settings) and the owner's PREVIEW API (draft settings)."""
from __future__ import annotations

from app.core import storefront_catalog as cat
from app.core.storefront_settings import public_settings, with_defaults
from app.core.tenancy import TenantScope

PUBLIC_ASSET = "/api/storefront/public/asset/{id}"
ADMIN_ASSET = "/api/storefront/admin/assets/{id}"


def asset_url_public(asset_id: int) -> str:
    return PUBLIC_ASSET.format(id=asset_id)


def asset_url_admin(asset_id: int) -> str:
    return ADMIN_ASSET.format(id=asset_id)


def home_payload(t: TenantScope, settings_doc: dict, asset_url, *, preview: bool = False, branch_id: int | None = None) -> dict:
    s = with_defaults(settings_doc)
    pub = public_settings(s, asset_url)
    offers = cat.active_offers(t) if s["offers_enabled"] else []
    first = cat.search_products(t, s, "", "", 1, asset_url, branch_id)
    return {
        "store": pub, "preview": preview,
        "categories": cat.categories(t, asset_url), **cat.home_sections(t, s, asset_url, branch_id),
        "offers": [cat.offer_public(o) for o in offers],
        "products": first["products"], "total_products": first["total"], "page_size": first["page_size"],
    }
