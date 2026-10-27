"""
Storefront catalogue, availability and offers - all computed on the BACKEND from real inventory.

AVAILABILITY (what a website customer may order right now), per product:
    sellable = max(0, products.stock_qty - qty in EXPIRED batches - qty reserved by active website orders)
  * products.stock_qty is the number billing itself trusts (routers/sales.py).
  * Expired batch stock is never offered online (same rule as the WhatsApp enquiry bot).
  * Active website orders (placed / confirmed / ready) hold a reservation; completed orders were already deducted by billing.
Prices: products.selling_price (the price a bill would use; treated as tax-inclusive like the default billing screen).
Never exposed: purchase price, supplier, barcode, exact stock numbers.
"""
from __future__ import annotations

import json
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy import func, or_

from app.core import branch_stock as bs
from app.core.batches import _in_branch
from app.core.branches import ensure_default_branch
from app.core.tenancy import TenantScope
from app.models.business import Product, ProductBatch
from app.models.category import ProductCategory
from app.models.storefront import ACTIVE_ORDER_STATUSES, StorefrontOffer, StorefrontOrder, StorefrontOrderItem, StorefrontProduct

MAX_QTY_PER_LINE = 50
PAGE_SIZE = 24
_CENT = Decimal("0.01")


def D(x) -> Decimal:
    """Float / str / None -> Decimal, rounded to paise (float prices are routed through str to avoid 0.1+0.2 noise)."""
    return Decimal(str(x if x is not None else 0)).quantize(_CENT, rounding=ROUND_HALF_UP)


def like(value: str) -> str:
    return "%" + value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


# ── availability ────────────────────────────────────────────────────────────

def sellable_map(t: TenantScope, product_ids: list[int], branch_id: int | None = None) -> dict[int, int]:
    """`branch_id` given (D38) = availability of THAT branch only (its stock, its expired batches, its reservations);
    None = whole shop (the old behaviour, still used by the owner's preview)."""
    if not product_ids:
        return {}
    if branch_id is None:
        stock = dict(t.query(Product).with_entities(Product.id, Product.stock_qty).filter(Product.id.in_(product_ids)).all())
    else:
        stock = bs.qty_map(t.db, t.client_id, product_ids, branch_id)
    exp_q = (
        t.query(ProductBatch).with_entities(ProductBatch.product_id, func.sum(ProductBatch.qty_remaining))
        .filter(ProductBatch.product_id.in_(product_ids), ProductBatch.qty_remaining > 0,
                ProductBatch.expiry_date.isnot(None), ProductBatch.expiry_date < date.today())
    )
    if branch_id is not None:
        exp_q = exp_q.filter(_in_branch(t, branch_id))
    expired = dict(exp_q.group_by(ProductBatch.product_id).all())
    res_q = (
        t.db.query(StorefrontOrderItem.product_id, func.sum(StorefrontOrderItem.quantity))
        .join(StorefrontOrder, StorefrontOrder.id == StorefrontOrderItem.order_id)
        .filter(StorefrontOrderItem.client_id == t.client_id, StorefrontOrder.client_id == t.client_id,
                StorefrontOrder.status.in_(ACTIVE_ORDER_STATUSES), StorefrontOrderItem.product_id.in_(product_ids))
    )
    if branch_id is not None:
        cond = StorefrontOrder.branch_id == branch_id
        if ensure_default_branch(t.db, t.client_id).id == branch_id:
            cond = or_(cond, StorefrontOrder.branch_id.is_(None))
        res_q = res_q.filter(cond)
    reserved = dict(res_q.group_by(StorefrontOrderItem.product_id).all())
    return {pid: max(0, int(stock.get(pid) or 0) - int(expired.get(pid) or 0) - int(reserved.get(pid) or 0)) for pid in product_ids}


def availability_label(sellable: int, threshold: int) -> str:
    if sellable <= 0:
        return "out_of_stock"
    return "low_stock" if sellable <= max(int(threshold or 5), 1) else "in_stock"


# ── offers ──────────────────────────────────────────────────────────────────

def _json_list(raw: str | None) -> list:
    try:
        v = json.loads(raw or "[]")
    except ValueError:
        return []
    return v if isinstance(v, list) else []


def active_offers(t: TenantScope, today: date | None = None) -> list[StorefrontOffer]:
    today = today or date.today()
    return (
        t.query(StorefrontOffer)
        .filter(StorefrontOffer.is_active.is_(True),
                or_(StorefrontOffer.starts_on.is_(None), StorefrontOffer.starts_on <= today),
                or_(StorefrontOffer.ends_on.is_(None), StorefrontOffer.ends_on >= today))
        .order_by(StorefrontOffer.id.asc()).all()
    )


def offer_applies(offer: StorefrontOffer, product: Product) -> bool:
    if offer.applies_to == "all":
        return True
    if offer.applies_to == "products":
        return product.id in {int(x) for x in _json_list(offer.product_ids) if str(x).isdigit()}
    if offer.applies_to == "categories":
        cat = (product.category or "").strip().lower()
        return bool(cat) and cat in {str(c).strip().lower() for c in _json_list(offer.categories)}
    return False


def line_discount(offer: StorefrontOffer, unit_price: Decimal, qty: int) -> Decimal:
    line = unit_price * qty
    value = Decimal(str(offer.discount_value))
    if offer.discount_type == "percent":
        d = (line * value / 100).quantize(_CENT, rounding=ROUND_HALF_UP)
    else:   # amount = Rs off per unit, never more than the unit price
        d = (min(value, unit_price) * qty).quantize(_CENT, rounding=ROUND_HALF_UP)
    return max(Decimal("0"), min(d, line))


def best_offer(offers: list[StorefrontOffer], product: Product, unit_price: Decimal, qty: int = 1):
    """(offer, discount) with the biggest discount for this line; offers never stack. (None, 0) when nothing applies."""
    best, best_d = None, Decimal("0")
    for o in offers:
        if offer_applies(o, product):
            d = line_discount(o, unit_price, qty)
            if d > best_d:
                best, best_d = o, d
    return best, best_d


def offer_public(o: StorefrontOffer) -> dict:
    return {
        "id": o.id, "title": o.title, "description": o.description or "",
        "discount_type": o.discount_type, "discount_value": str(D(o.discount_value)),
        "applies_to": o.applies_to, "categories": _json_list(o.categories) if o.applies_to == "categories" else [],
        "ends_on": o.ends_on.isoformat() if o.ends_on else None,
    }


# ── catalogue ───────────────────────────────────────────────────────────────

def listed_products_query(t: TenantScope):
    """Products this shop explicitly put on the website (and that have a usable price)."""
    return (
        t.query(Product)
        .join(StorefrontProduct, (StorefrontProduct.product_id == Product.id) & (StorefrontProduct.client_id == t.client_id))
        .filter(StorefrontProduct.is_listed.is_(True), Product.selling_price > 0)
    )


def default_asset_url(asset_id: int) -> str:
    return f"/api/storefront/public/asset/{asset_id}"


def product_dicts(t: TenantScope, products: list[Product], settings: dict, offers: list[StorefrontOffer], asset_url=default_asset_url, branch_id: int | None = None) -> list[dict]:
    if not products:
        return []
    ids = [p.id for p in products]
    sell = sellable_map(t, ids, branch_id)
    meta = {pid: (rx_, img) for pid, rx_, img in t.query(StorefrontProduct).with_entities(
        StorefrontProduct.product_id, StorefrontProduct.requires_prescription, StorefrontProduct.image_asset_id)
        .filter(StorefrontProduct.product_id.in_(ids)).all()}
    out = []
    for p in products:
        price = D(p.selling_price)
        offer, disc = best_offer(offers, p, price, 1) if settings.get("offers_enabled", True) else (None, Decimal("0"))
        avail = sell.get(p.id, 0)
        needs_rx = bool(meta.get(p.id, (False, None))[0])
        img = meta.get(p.id, (False, None))[1]
        rx_blocked = needs_rx and not settings.get("allow_rx_orders", False)
        out.append({
            "id": p.id, "name": p.name, "brand": p.brand or "", "category": p.category or "", "pack_size": p.pack_size or "",
            "price": str(price), "offer_price": str(price - disc) if offer else None,
            "offer_title": offer.title if offer else None,
            "availability": availability_label(avail, p.low_stock_threshold),
            "max_qty": min(avail, MAX_QTY_PER_LINE),
            "requires_prescription": needs_rx, "enquiry_only": rx_blocked,
            "image_url": asset_url(img) if img else None,
            "discount_pct": int((disc * 100 / price).to_integral_value()) if offer and price > 0 else 0,
        })
    return out


def search_products(t: TenantScope, settings: dict, q: str = "", category: str = "", page: int = 1, asset_url=default_asset_url, branch_id: int | None = None) -> dict:
    query = listed_products_query(t)
    q = (q or "").strip()[:80]
    if q:
        pat = like(q)
        query = query.filter(or_(Product.name.ilike(pat, escape="\\"), Product.brand.ilike(pat, escape="\\"),
                                 Product.category.ilike(pat, escape="\\")))
    category = (category or "").strip()[:120]
    if category:
        query = query.filter(func.lower(Product.category) == category.lower())
    page = max(1, min(int(page or 1), 500))
    total = query.count()
    rows = query.order_by(func.lower(Product.name).asc(), Product.id.asc()).offset((page - 1) * PAGE_SIZE).limit(PAGE_SIZE).all()
    offers = active_offers(t) if settings.get("offers_enabled", True) else []
    return {"products": product_dicts(t, rows, settings, offers, asset_url, branch_id), "page": page, "page_size": PAGE_SIZE, "total": total}


def categories(t: TenantScope, asset_url=default_asset_url) -> list[dict]:
    rows = (
        listed_products_query(t).with_entities(func.lower(func.trim(Product.category)), func.min(Product.category), func.count(Product.id))
        .filter(Product.category.isnot(None), func.trim(Product.category) != "")
        .group_by(func.lower(func.trim(Product.category))).order_by(func.lower(func.trim(Product.category))).all()
    )
    # thumbnail for each category tile = the first listed product of that category that has a photo
    thumbs: dict[str, int] = {}
    for cat_name, img in (t.query(Product).join(StorefrontProduct, (StorefrontProduct.product_id == Product.id) & (StorefrontProduct.client_id == t.client_id))
                          .with_entities(Product.category, StorefrontProduct.image_asset_id)
                          .filter(StorefrontProduct.is_listed.is_(True), StorefrontProduct.image_asset_id.isnot(None), Product.category.isnot(None))
                          .order_by(Product.id).all()):
        thumbs.setdefault((cat_name or "").strip().lower(), img)
    # picture chosen for the category itself (Website -> Categories) wins over the first product photo
    for c in t.query(ProductCategory).filter(ProductCategory.image_asset_id.isnot(None)).all():
        thumbs[c.name.strip().lower()] = c.image_asset_id
    hidden = {c.name.strip().lower() for c in t.query(ProductCategory).filter(ProductCategory.show_on_website.is_(False)).all()}   # owner switched "show on website" off
    return [{"name": (name or "").strip(), "count": int(n), "image_url": asset_url(thumbs[k]) if k in thumbs else None}
            for k, name, n in rows if k not in hidden]


def home_sections(t: TenantScope, settings: dict, asset_url=default_asset_url, branch_id: int | None = None) -> dict:
    """Rows of the home page: trending (most ordered, topped up with newest), deals (products with a live offer), category rows."""
    offers = active_offers(t) if settings.get("offers_enabled", True) else []
    base = listed_products_query(t)
    sold = dict(
        t.db.query(StorefrontOrderItem.product_id, func.sum(StorefrontOrderItem.quantity))
        .join(StorefrontOrder, StorefrontOrder.id == StorefrontOrderItem.order_id)
        .filter(StorefrontOrderItem.client_id == t.client_id, StorefrontOrder.status.notin_(("rejected", "cancelled")), StorefrontOrderItem.product_id.isnot(None))
        .group_by(StorefrontOrderItem.product_id).all()
    )
    pool = base.order_by(Product.id.desc()).limit(300).all()
    pool.sort(key=lambda p: -int(sold.get(p.id, 0)))      # stable: ties keep newest-first
    trending = pool[:12]
    deals = [p for p in pool if offers and best_offer(offers, p, D(p.selling_price), 1)[1] > 0][:12]
    cat_rows = []
    for c in categories(t, asset_url)[:6]:
        rows = base.filter(func.lower(Product.category) == c["name"].lower()).order_by(func.lower(Product.name)).limit(10).all()
        cat_rows.append({"name": c["name"], "count": c["count"], "products": product_dicts(t, rows, settings, offers, asset_url, branch_id)})
    return {"trending": product_dicts(t, trending, settings, offers, asset_url, branch_id), "deals": product_dicts(t, deals, settings, offers, asset_url, branch_id), "category_rows": cat_rows}
