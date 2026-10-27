"""
OWNER / STAFF API of the website builder - client portal session. The shop is ALWAYS taken from the logged-in user
(TenantScope via core/deps.py); no endpoint accepts a client id.

  GET  /api/storefront/admin/config                 draft settings + status + domains + theme list (creates the draft site on first use)
  PUT  /api/storefront/admin/config                 save draft (partial update)                       website.edit
  POST /api/storefront/admin/publish | /unpublish                                                     website.edit
  PUT  /api/storefront/admin/subdomain              claim / change the web address (slug)             website.edit
  POST /api/storefront/admin/custom-domain          request a custom domain (inactive until the platform verifies it)
  DELETE /api/storefront/admin/custom-domain/{id}
  GET  /api/storefront/admin/preview/home | /preview/products      what the DRAFT looks like (live preview data)
  GET/PUT /api/storefront/admin/products[...] + POST /products/bulk                                   which medicines are on the website
  GET/POST/PUT/DELETE /api/storefront/admin/offers
  POST /api/storefront/admin/assets, GET/DELETE /assets/{id}                                          logo / banner images
  GET  /api/storefront/admin/orders, /orders/{id}                                                     website.orders_view
  POST /api/storefront/admin/orders/{id}/status                                                       website.orders_manage
  POST /api/storefront/admin/orders/{id}/convert                                                      website.orders_manage + billing.create
NOTE: no `from __future__ import annotations` (FastAPI / pydantic resolution).
"""
import base64
import binascii
import hashlib
import json
import re
import secrets
from datetime import date
from decimal import Decimal
from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.config import settings as app_cfg
from app.core import storefront_catalog as cat
from app.core import storefront_orders as so
from app.core import storefront_views as views
from app.core.audit import log_tenant_action
from app.core.body import lenient_json
from app.core.deps import ClientContext, get_tenant, require_permission
from app.core.storefront_billing import PAYMENT_MODES, convert_to_bill
from app.core.storefront_host import clean_hostname, public_url, subdomain_hostname, subdomain_label, valid_slug
from app.core.storefront_settings import DEFAULTS, LAYOUTS, THEMES, normalize_whatsapp, parse, publish_problems, validate_patch, with_defaults
from app.core.tenancy import TenantScope
from app.database import get_db
from app.models.business import Product
from app.models.category import ProductCategory
from app.routers.categories import merged as merged_categories
from app.models.storefront import (
    StorefrontAsset, StorefrontConfig, StorefrontDomain, StorefrontOffer, StorefrontOrder, StorefrontProduct,
)

router = APIRouter(prefix="/api/storefront/admin", tags=["storefront-admin"])

VIEW = require_permission("website.view")
EDIT = require_permission("website.edit")
ORDERS_VIEW = require_permission("website.orders_view")
ORDERS_ACT = require_permission("website.orders_manage")
CREATE_BILL = require_permission("billing.create")   # converting an order to a bill creates a sale


# ── config bootstrap ────────────────────────────────────────────────────────

def _slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")[:24].strip("-")
    return s


def _slug_taken(db: Session, slug: str, except_client: int | None = None) -> bool:
    q = db.query(StorefrontConfig.id).filter(StorefrontConfig.slug == slug)
    if except_client is not None:
        q = q.filter(StorefrontConfig.client_id != except_client)
    host = subdomain_hostname(slug)
    taken_host = db.query(StorefrontDomain.id).filter(StorefrontDomain.hostname == host) if host else None
    if except_client is not None and taken_host is not None:
        taken_host = taken_host.filter(StorefrontDomain.client_id != except_client)
    return q.first() is not None or (taken_host is not None and taken_host.first() is not None)


def _apply_slug(db: Session, cfg: StorefrontConfig, slug: str) -> None:
    """Point this shop's single subdomain row at `slug` (creating it, or replacing the old one)."""
    cfg.slug = slug
    host = subdomain_hostname(slug)
    if not host:
        return
    row = db.query(StorefrontDomain).filter_by(client_id=cfg.client_id, kind="subdomain").first()
    if row:
        row.hostname, row.status = host, "active"
    else:
        db.add(StorefrontDomain(client_id=cfg.client_id, hostname=host, kind="subdomain", status="active"))


def get_or_create_config(db: Session, ctx: ClientContext) -> StorefrontConfig:
    cfg = db.query(StorefrontConfig).filter_by(client_id=ctx.client.id).first()
    if cfg:
        return cfg
    c = ctx.client
    slug = _slugify(c.shop_name)
    if not valid_slug(slug) or _slug_taken(db, slug):
        slug = f"shop{c.id}"
        while _slug_taken(db, slug):
            slug = f"shop{c.id}-{secrets.token_hex(2)}"
    draft = with_defaults({
        "store_name": c.shop_name, "phone": c.mobile or "", "address": c.address or "", "email": c.email or "",
        "whatsapp_number": normalize_whatsapp(c.mobile),
    })
    cfg = StorefrontConfig(client_id=c.id, slug=slug, status="draft", draft_settings=json.dumps(draft))
    db.add(cfg)
    db.flush()
    _apply_slug(db, cfg, slug)
    db.commit()
    return cfg


def _domains(db: Session, client_id: int) -> list[dict]:
    rows = db.query(StorefrontDomain).filter_by(client_id=client_id).order_by(StorefrontDomain.id).all()
    return [{
        "id": d.id, "hostname": d.hostname, "kind": d.kind, "status": d.status,
        "url": public_url(d.hostname) if d.status == "active" else None,
        "verification_token": d.verification_token if d.kind == "custom" and d.status == "pending" else None,
        "dns_help": (f"Add a TXT record _billing-verify.{d.hostname} = {d.verification_token}, and a CNAME for {d.hostname} "
                     f"pointing to {d.hostname.split('.')[0]}.{app_cfg.storefront_base_domain or '<platform domain>'}. "
                     "The platform team activates it after checking.") if d.kind == "custom" and d.status == "pending" else None,
    } for d in rows]


def config_view(db: Session, cfg: StorefrontConfig) -> dict:
    draft = with_defaults(parse(cfg.draft_settings))
    published = parse(cfg.published_settings) if cfg.published_settings else None
    return {
        "success": True, "slug": cfg.slug, "status": cfg.status,
        "published_at": cfg.published_at.isoformat() if cfg.published_at else None,
        "settings": draft,
        "has_unpublished_changes": bool(published is None or with_defaults(published) != draft),
        "domains": _domains(db, cfg.client_id),
        "base_domain": app_cfg.storefront_base_domain or None,
        "subdomain_preview": public_url(subdomain_hostname(cfg.slug)) if subdomain_hostname(cfg.slug) else None,
        "themes": {k: v for k, v in THEMES.items()}, "layouts": LAYOUTS,
        "assets": [{"id": a.id, "kind": a.kind, "url": views.asset_url_admin(a.id)}
                   for a in db.query(StorefrontAsset).filter(StorefrontAsset.client_id == cfg.client_id, StorefrontAsset.kind.notin_(("product", "category"))).order_by(StorefrontAsset.id).all()],
    }


@router.get("/config")
def get_config(ctx: ClientContext = Depends(VIEW), db: Session = Depends(get_db)):
    return config_view(db, get_or_create_config(db, ctx))


def _check_assets(db: Session, client_id: int, doc: dict) -> None:
    ids = set(doc.get("banner_asset_ids") or []) | ({doc["logo_asset_id"]} if doc.get("logo_asset_id") else set())
    if ids:
        found = {i for (i,) in db.query(StorefrontAsset.id).filter(StorefrontAsset.client_id == client_id, StorefrontAsset.id.in_(ids)).all()}
        if found != ids:
            raise HTTPException(status_code=400, detail="One of the selected images does not belong to this shop.")


@router.put("/config")
def save_config(request: Request, data=Depends(lenient_json), ctx: ClientContext = Depends(EDIT), db: Session = Depends(get_db)):
    cfg = get_or_create_config(db, ctx)
    new = validate_patch(data if isinstance(data, dict) else {}, parse(cfg.draft_settings))
    _check_assets(db, ctx.client.id, new)
    cfg.draft_settings = json.dumps(new)
    log_tenant_action(db, ctx, request, "website.save", "Saved website draft")
    db.commit()
    return config_view(db, cfg)


@router.post("/publish")
def publish(request: Request, ctx: ClientContext = Depends(EDIT), db: Session = Depends(get_db)):
    cfg = get_or_create_config(db, ctx)
    draft = parse(cfg.draft_settings)
    problems = publish_problems(draft)
    if not db.query(StorefrontDomain.id).filter_by(client_id=ctx.client.id, status="active").first():
        problems.append("No active web address. Choose your store address first.")
    if problems:
        raise HTTPException(status_code=400, detail=" ".join(problems))
    _check_assets(db, ctx.client.id, with_defaults(draft))
    from datetime import datetime, timezone
    cfg.published_settings = json.dumps(with_defaults(draft))
    cfg.status, cfg.published_at = "published", datetime.now(timezone.utc)
    log_tenant_action(db, ctx, request, "website.publish", f"Published website ({cfg.slug})")
    db.commit()
    return config_view(db, cfg)


@router.post("/unpublish")
def unpublish(request: Request, ctx: ClientContext = Depends(EDIT), db: Session = Depends(get_db)):
    cfg = get_or_create_config(db, ctx)
    cfg.status = "unpublished"
    log_tenant_action(db, ctx, request, "website.unpublish", f"Unpublished website ({cfg.slug})")
    db.commit()
    return config_view(db, cfg)


# ── domains ─────────────────────────────────────────────────────────────────

@router.put("/subdomain")
def set_subdomain(request: Request, data=Depends(lenient_json), ctx: ClientContext = Depends(EDIT), db: Session = Depends(get_db)):
    if not app_cfg.storefront_base_domain:
        raise HTTPException(status_code=400, detail="Store addresses are not configured on this server yet (STOREFRONT_BASE_DOMAIN).")
    slug = str((data or {}).get("slug") or "").strip().lower()
    if not valid_slug(slug):
        raise HTTPException(status_code=400, detail="Use 3-30 letters, numbers or single hyphens (not at the start or end). Some names are reserved.")
    cfg = get_or_create_config(db, ctx)
    if slug != cfg.slug:
        if _slug_taken(db, slug, except_client=ctx.client.id):
            raise HTTPException(status_code=409, detail="That address is already taken. Try another.")
        old = cfg.slug
        _apply_slug(db, cfg, slug)
        log_tenant_action(db, ctx, request, "website.address", f"Address changed {old} -> {slug}")
        db.commit()
    return config_view(db, cfg)


@router.post("/custom-domain")
def add_custom_domain(request: Request, data=Depends(lenient_json), ctx: ClientContext = Depends(EDIT), db: Session = Depends(get_db)):
    host = clean_hostname(str((data or {}).get("hostname") or ""))
    base = app_cfg.storefront_base_domain
    if not host or "." not in host or (base and (host == base or host.endswith("." + base))):
        raise HTTPException(status_code=400, detail="Enter a domain you own, e.g. www.mystore.com (not one of the platform's own addresses).")
    if db.query(StorefrontDomain.id).filter_by(client_id=ctx.client.id, kind="custom").count() >= 2:
        raise HTTPException(status_code=400, detail="Remove an existing custom domain first (limit 2).")
    if db.query(StorefrontDomain.id).filter_by(hostname=host).first():
        raise HTTPException(status_code=409, detail="This domain is already registered.")
    db.add(StorefrontDomain(client_id=ctx.client.id, hostname=host, kind="custom", status="pending", verification_token=secrets.token_hex(16)))
    log_tenant_action(db, ctx, request, "website.domain_request", f"Requested custom domain {host}")
    db.commit()
    return config_view(db, get_or_create_config(db, ctx))


@router.delete("/custom-domain/{did:int}")
def remove_custom_domain(did: int, request: Request, ctx: ClientContext = Depends(EDIT), db: Session = Depends(get_db)):
    row = db.query(StorefrontDomain).filter_by(id=did, client_id=ctx.client.id, kind="custom").first()
    if not row:
        raise HTTPException(status_code=404, detail="Domain not found.")
    db.delete(row)
    log_tenant_action(db, ctx, request, "website.domain_remove", f"Removed custom domain {row.hostname}")
    db.commit()
    return config_view(db, get_or_create_config(db, ctx))


# ── preview (draft) ─────────────────────────────────────────────────────────

@router.get("/preview/home")
def preview_home(ctx: ClientContext = Depends(VIEW), t: TenantScope = Depends(get_tenant), db: Session = Depends(get_db)):
    cfg = get_or_create_config(db, ctx)
    return {"success": True, **views.home_payload(t, parse(cfg.draft_settings), views.asset_url_admin, preview=True)}


@router.get("/preview/products")
def preview_products(q: str = "", category: str = "", page: int = 1, ctx: ClientContext = Depends(VIEW),
                     t: TenantScope = Depends(get_tenant), db: Session = Depends(get_db)):
    cfg = get_or_create_config(db, ctx)
    return {"success": True, **cat.search_products(t, with_defaults(parse(cfg.draft_settings)), q, category, page, views.asset_url_admin)}


# ── which products are on the website ───────────────────────────────────────

ADMIN_PAGE = 50


@router.get("/products")
def list_products(q: str = "", category: str = "", listed: str = "all", page: int = 1,
                  ctx: ClientContext = Depends(VIEW), t: TenantScope = Depends(get_tenant), db: Session = Depends(get_db)):
    query = (t.query(Product).outerjoin(StorefrontProduct, (StorefrontProduct.product_id == Product.id) & (StorefrontProduct.client_id == t.client_id))
             .with_entities(Product, StorefrontProduct.is_listed, StorefrontProduct.requires_prescription, StorefrontProduct.image_asset_id))
    q = q.strip()[:80]
    if q:
        pat = cat.like(q)
        query = query.filter(or_(Product.name.ilike(pat, escape="\\"), Product.brand.ilike(pat, escape="\\"), Product.category.ilike(pat, escape="\\")))
    if category.strip():
        query = query.filter(func.lower(Product.category) == category.strip().lower())
    if listed == "yes":
        query = query.filter(StorefrontProduct.is_listed.is_(True))
    elif listed == "no":
        query = query.filter(or_(StorefrontProduct.is_listed.is_(None), StorefrontProduct.is_listed.is_(False)))
    page = max(1, min(page, 1000))
    total = query.count()
    rows = query.order_by(func.lower(Product.name), Product.id).offset((page - 1) * ADMIN_PAGE).limit(ADMIN_PAGE).all()
    cats = [c for (c,) in t.query(Product).with_entities(Product.category).filter(Product.category.isnot(None), Product.category != "").distinct().order_by(Product.category).limit(300).all()]
    return {"success": True, "total": total, "page": page, "page_size": ADMIN_PAGE, "categories": cats, "products": [{
        "id": p.id, "name": p.name, "brand": p.brand or "", "category": p.category or "", "pack_size": p.pack_size or "",
        "selling_price": p.selling_price, "stock_qty": p.stock_qty, "is_listed": bool(lst), "requires_prescription": bool(rx),
        "image_url": views.asset_url_admin(img) if img else None,
    } for p, lst, rx, img in rows]}


def _upsert_listing(db: Session, client_id: int, pid: int, listed: Optional[bool], rx: Optional[bool]) -> None:
    row = db.query(StorefrontProduct).filter_by(client_id=client_id, product_id=pid).first()
    if not row:
        row = StorefrontProduct(client_id=client_id, product_id=pid, is_listed=False, requires_prescription=False)
        db.add(row)
    if listed is not None:
        row.is_listed = listed
    if rx is not None:
        row.requires_prescription = rx


class ListingIn(BaseModel):
    is_listed: Optional[bool] = None
    requires_prescription: Optional[bool] = None


@router.put("/products/{pid:int}")
def set_listing(pid: int, body: ListingIn, request: Request, ctx: ClientContext = Depends(EDIT),
                t: TenantScope = Depends(get_tenant), db: Session = Depends(get_db)):
    p = t.query(Product).filter_by(id=pid).first()
    if not p:
        raise HTTPException(status_code=404, detail="Product not found.")
    _upsert_listing(db, ctx.client.id, pid, body.is_listed, body.requires_prescription)
    log_tenant_action(db, ctx, request, "website.product", f"Product '{p.name}' (id={pid}) listed={body.is_listed} rx={body.requires_prescription}")
    db.commit()
    return {"success": True}


class BulkIn(BaseModel):
    is_listed: bool
    product_ids: Optional[list[int]] = Field(default=None, max_length=500)
    all_matching: bool = False
    q: str = ""
    category: str = ""


@router.post("/products/bulk")
def bulk_listing(body: BulkIn, request: Request, ctx: ClientContext = Depends(EDIT),
                 t: TenantScope = Depends(get_tenant), db: Session = Depends(get_db)):
    query = t.query(Product).with_entities(Product.id)
    if body.all_matching:
        if body.q.strip():
            pat = cat.like(body.q.strip()[:80])
            query = query.filter(or_(Product.name.ilike(pat, escape="\\"), Product.brand.ilike(pat, escape="\\"), Product.category.ilike(pat, escape="\\")))
        if body.category.strip():
            query = query.filter(func.lower(Product.category) == body.category.strip().lower())
        ids = [i for (i,) in query.limit(2000).all()]
    else:
        ids = [i for (i,) in query.filter(Product.id.in_(body.product_ids or [0])).all()]   # ids of other shops simply do not match
    for pid in ids:
        _upsert_listing(db, ctx.client.id, pid, body.is_listed, None)
    log_tenant_action(db, ctx, request, "website.product_bulk", f"{'Listed' if body.is_listed else 'Unlisted'} {len(ids)} products")
    db.commit()
    return {"success": True, "changed": len(ids)}


# ── offers ──────────────────────────────────────────────────────────────────

class OfferIn(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    description: str = Field(default="", max_length=500)
    discount_type: Literal["percent", "amount"]
    discount_value: Decimal = Field(gt=0, le=100000)
    applies_to: Literal["all", "products", "categories"] = "all"
    product_ids: list[int] = Field(default_factory=list, max_length=200)
    categories: list[str] = Field(default_factory=list, max_length=20)
    starts_on: Optional[date] = None
    ends_on: Optional[date] = None
    is_active: bool = True

    @field_validator("categories")
    @classmethod
    def _cats(cls, v):
        return [c.strip()[:120] for c in v if c and c.strip()]


def _offer_view(o: StorefrontOffer) -> dict:
    today = date.today()
    live = o.is_active and (not o.starts_on or o.starts_on <= today) and (not o.ends_on or o.ends_on >= today)
    return {"id": o.id, "title": o.title, "description": o.description or "", "discount_type": o.discount_type,
            "discount_value": str(o.discount_value), "applies_to": o.applies_to,
            "product_ids": json.loads(o.product_ids or "[]"), "categories": json.loads(o.categories or "[]"),
            "starts_on": o.starts_on.isoformat() if o.starts_on else None, "ends_on": o.ends_on.isoformat() if o.ends_on else None,
            "is_active": o.is_active, "is_live_now": bool(live)}


def _fill_offer(o: StorefrontOffer, b: OfferIn, t: TenantScope) -> None:
    if b.discount_type == "percent" and b.discount_value > 100:
        raise HTTPException(status_code=400, detail="A percentage discount cannot be more than 100.")
    if b.starts_on and b.ends_on and b.ends_on < b.starts_on:
        raise HTTPException(status_code=400, detail="End date cannot be before the start date.")
    ids = sorted(set(b.product_ids))
    if b.applies_to == "products":
        if not ids:
            raise HTTPException(status_code=400, detail="Pick at least one product for this offer.")
        found = {i for (i,) in t.query(Product).with_entities(Product.id).filter(Product.id.in_(ids)).all()}
        if found != set(ids):
            raise HTTPException(status_code=400, detail="One of the selected products does not belong to this shop.")
    if b.applies_to == "categories" and not b.categories:
        raise HTTPException(status_code=400, detail="Pick at least one category for this offer.")
    o.title, o.description = b.title.strip(), b.description.strip() or None
    o.discount_type, o.discount_value = b.discount_type, b.discount_value.quantize(Decimal("0.01"))
    o.applies_to = b.applies_to
    o.product_ids = json.dumps(ids if b.applies_to == "products" else [])
    o.categories = json.dumps(b.categories if b.applies_to == "categories" else [])
    o.starts_on, o.ends_on, o.is_active = b.starts_on, b.ends_on, b.is_active


@router.get("/offers")
def list_offers(ctx: ClientContext = Depends(VIEW), t: TenantScope = Depends(get_tenant)):
    return {"success": True, "offers": [_offer_view(o) for o in t.query(StorefrontOffer).order_by(StorefrontOffer.id.desc()).all()]}


@router.post("/offers")
def create_offer(body: OfferIn, request: Request, ctx: ClientContext = Depends(EDIT), t: TenantScope = Depends(get_tenant), db: Session = Depends(get_db)):
    o = StorefrontOffer(client_id=t.client_id, title="", discount_type="percent", discount_value=0)
    _fill_offer(o, body, t)
    db.add(o)
    log_tenant_action(db, ctx, request, "website.offer_create", f"Offer '{o.title}'")
    db.commit()
    return {"success": True, "offer": _offer_view(o)}


@router.put("/offers/{oid:int}")
def update_offer(oid: int, body: OfferIn, request: Request, ctx: ClientContext = Depends(EDIT), t: TenantScope = Depends(get_tenant), db: Session = Depends(get_db)):
    o = t.query(StorefrontOffer).filter_by(id=oid).first()
    if not o:
        raise HTTPException(status_code=404, detail="Offer not found.")
    _fill_offer(o, body, t)
    log_tenant_action(db, ctx, request, "website.offer_update", f"Offer '{o.title}' (id={oid})")
    db.commit()
    return {"success": True, "offer": _offer_view(o)}


@router.delete("/offers/{oid:int}")
def delete_offer(oid: int, request: Request, ctx: ClientContext = Depends(EDIT), t: TenantScope = Depends(get_tenant), db: Session = Depends(get_db)):
    o = t.query(StorefrontOffer).filter_by(id=oid).first()
    if not o:
        raise HTTPException(status_code=404, detail="Offer not found.")
    db.delete(o)
    log_tenant_action(db, ctx, request, "website.offer_delete", f"Offer '{o.title}' (id={oid})")
    db.commit()
    return {"success": True}


# ── images ──────────────────────────────────────────────────────────────────

MAX_IMAGE_BYTES = 600 * 1024
MAX_ASSETS = 12            # logo + banners
MAX_PRODUCT_IMAGES = 2000   # product photos (the browser shrinks them before upload)


def sniff_image(raw: bytes) -> str | None:
    """Content type from the file's OWN bytes (the browser-supplied type is never trusted). SVG is refused (script risk)."""
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if raw.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if len(raw) > 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "image/webp"
    return None


class AssetIn(BaseModel):
    kind: Literal["logo", "banner"]
    data_base64: str = Field(max_length=int(MAX_IMAGE_BYTES * 1.4))


def _decode_image(data_base64: str) -> tuple[bytes, str]:
    payload = data_base64.split(",", 1)[-1]   # tolerate a data: URL prefix
    try:
        raw = base64.b64decode(payload, validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(status_code=400, detail="Could not read the image.")
    if not raw or len(raw) > MAX_IMAGE_BYTES:
        raise HTTPException(status_code=400, detail=f"Image must be under {MAX_IMAGE_BYTES // 1024} KB.")
    ctype = sniff_image(raw)
    if not ctype:
        raise HTTPException(status_code=400, detail="Only PNG, JPEG or WebP images are allowed.")
    return raw, ctype


@router.post("/assets")
def upload_asset(body: AssetIn, request: Request, ctx: ClientContext = Depends(EDIT), db: Session = Depends(get_db)):
    raw, ctype = _decode_image(body.data_base64)
    if db.query(StorefrontAsset.id).filter(StorefrontAsset.client_id == ctx.client.id, StorefrontAsset.kind.notin_(("product", "category"))).count() >= MAX_ASSETS:
        raise HTTPException(status_code=400, detail="Image limit reached. Delete an unused image first.")
    a = StorefrontAsset(client_id=ctx.client.id, kind=body.kind, content_type=ctype, size_bytes=len(raw),
                        sha256=hashlib.sha256(raw).hexdigest(), data=raw)
    db.add(a)
    log_tenant_action(db, ctx, request, "website.asset_upload", f"Uploaded {body.kind} image ({len(raw)} bytes)")
    db.commit()
    return {"success": True, "asset": {"id": a.id, "kind": a.kind, "url": views.asset_url_admin(a.id)}}


class ProductImageIn(BaseModel):
    data_base64: str = Field(max_length=int(MAX_IMAGE_BYTES * 1.4))


@router.post("/products/{pid:int}/image")
def set_product_image(pid: int, body: ProductImageIn, request: Request, ctx: ClientContext = Depends(EDIT),
                      t: TenantScope = Depends(get_tenant), db: Session = Depends(get_db)):
    p = t.query(Product).filter_by(id=pid).first()
    if not p:
        raise HTTPException(status_code=404, detail="Product not found.")
    raw, ctype = _decode_image(body.data_base64)
    if db.query(StorefrontAsset.id).filter_by(client_id=ctx.client.id, kind="product").count() >= MAX_PRODUCT_IMAGES:
        raise HTTPException(status_code=400, detail="Product photo limit reached.")
    a = StorefrontAsset(client_id=ctx.client.id, kind="product", content_type=ctype, size_bytes=len(raw),
                        sha256=hashlib.sha256(raw).hexdigest(), data=raw)
    db.add(a)
    db.flush()
    _upsert_listing(db, ctx.client.id, pid, None, None)
    db.flush()
    row = db.query(StorefrontProduct).filter_by(client_id=ctx.client.id, product_id=pid).first()
    old = row.image_asset_id
    row.image_asset_id = a.id
    if old:
        db.query(StorefrontAsset).filter_by(id=old, client_id=ctx.client.id, kind="product").delete()
    log_tenant_action(db, ctx, request, "website.product_image", f"Photo set for '{p.name}' (id={pid})")
    db.commit()
    return {"success": True, "image_url": views.asset_url_admin(a.id)}


@router.delete("/products/{pid:int}/image")
def remove_product_image(pid: int, request: Request, ctx: ClientContext = Depends(EDIT), db: Session = Depends(get_db)):
    row = db.query(StorefrontProduct).filter_by(client_id=ctx.client.id, product_id=pid).first()
    if row and row.image_asset_id:
        old, row.image_asset_id = row.image_asset_id, None
        db.flush()
        db.query(StorefrontAsset).filter_by(id=old, client_id=ctx.client.id, kind="product").delete()
        log_tenant_action(db, ctx, request, "website.product_image_remove", f"Photo removed (product id={pid})")
        db.commit()
    return {"success": True}


@router.get("/assets/{aid:int}")
def get_asset(aid: int, ctx: ClientContext = Depends(VIEW), db: Session = Depends(get_db)):
    a = db.query(StorefrontAsset).filter_by(id=aid, client_id=ctx.client.id).first()
    if not a:
        raise HTTPException(status_code=404, detail="Not found.")
    return Response(content=bytes(a.data), media_type=a.content_type, headers={"Cache-Control": "private, max-age=300"})


@router.delete("/assets/{aid:int}")
def delete_asset(aid: int, request: Request, ctx: ClientContext = Depends(EDIT), db: Session = Depends(get_db)):
    a = db.query(StorefrontAsset).filter_by(id=aid, client_id=ctx.client.id).first()
    if not a or a.kind in ("product", "category"):
        raise HTTPException(status_code=404, detail="Not found.")
    cfg = get_or_create_config(db, ctx)
    for doc in (parse(cfg.draft_settings), parse(cfg.published_settings)):
        if aid == doc.get("logo_asset_id") or aid in (doc.get("banner_asset_ids") or []):
            raise HTTPException(status_code=409, detail="This image is in use. Remove it from the website first.")
    db.delete(a)
    log_tenant_action(db, ctx, request, "website.asset_delete", f"Deleted image id={aid}")
    db.commit()
    return {"success": True}


# ── category pictures (Website -> Categories) ───────────────────────────────

@router.get("/categories")
def website_categories(ctx: ClientContext = Depends(VIEW), t: TenantScope = Depends(get_tenant)):
    """Every category (saved list + names already used by medicines) with the picture the website uses for its tile."""
    return {"success": True, "categories": [
        {"id": c["id"], "name": c["name"], "count": c["count"], "show_on_website": c["show_on_website"],
         "image_url": views.asset_url_admin(c["image_asset_id"]) if c["image_asset_id"] else None}
        for c in merged_categories(t)]}


class CategoryImageIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    data_base64: Optional[str] = Field(default=None, max_length=int(MAX_IMAGE_BYTES * 1.4))   # null = remove the picture


class CategoryVisibilityIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    show: bool


@router.put("/categories/visibility")
def set_category_visibility(body: CategoryVisibilityIn, request: Request, ctx: ClientContext = Depends(EDIT),
                            t: TenantScope = Depends(get_tenant), db: Session = Depends(get_db)):
    """Show / hide a category on the website (menu bar, round tiles, category shelves). Its medicines stay listed or unlisted as before."""
    match = next((c for c in merged_categories(t) if c["name"].strip().lower() == body.name.strip().lower()), None)
    if not match:
        raise HTTPException(status_code=404, detail="Category not found.")
    row = t.query(ProductCategory).filter_by(id=match["id"]).first() if match["id"] else t.create(ProductCategory, name=match["name"])
    row.show_on_website = body.show
    log_tenant_action(db, ctx, request, "website.category_visibility", f"Category '{row.name}' {'shown on' if body.show else 'hidden from'} website")
    db.commit()
    return {"success": True, "show_on_website": row.show_on_website}


@router.put("/categories/image")
def set_category_image(body: CategoryImageIn, request: Request, ctx: ClientContext = Depends(EDIT),
                       t: TenantScope = Depends(get_tenant), db: Session = Depends(get_db)):
    match = next((c for c in merged_categories(t) if c["name"].strip().lower() == body.name.strip().lower()), None)
    if not match:
        raise HTTPException(status_code=404, detail="Category not found.")
    row = t.query(ProductCategory).filter_by(id=match["id"]).first() if match["id"] else t.create(ProductCategory, name=match["name"])
    db.flush()
    old = row.image_asset_id
    if body.data_base64:
        raw, ctype = _decode_image(body.data_base64)
        a = StorefrontAsset(client_id=ctx.client.id, kind="category", content_type=ctype, size_bytes=len(raw),
                            sha256=hashlib.sha256(raw).hexdigest(), data=raw)
        db.add(a)
        db.flush()
        row.image_asset_id = a.id
    else:
        row.image_asset_id = None
    db.flush()
    if old:
        db.query(StorefrontAsset).filter_by(id=old, client_id=ctx.client.id, kind="category").delete()
    log_tenant_action(db, ctx, request, "website.category_image", f"Picture {'set' if body.data_base64 else 'removed'} for category '{row.name}'")
    db.commit()
    return {"success": True, "image_url": views.asset_url_admin(row.image_asset_id) if row.image_asset_id else None}


# ── orders ──────────────────────────────────────────────────────────────────

@router.get("/orders")
def list_orders(status: str = "", q: str = "", page: int = 1, ctx: ClientContext = Depends(ORDERS_VIEW), t: TenantScope = Depends(get_tenant)):
    query = t.query(StorefrontOrder)
    if status in ("placed", "confirmed", "ready", "completed", "rejected", "cancelled"):
        query = query.filter(StorefrontOrder.status == status)
    elif status == "open":
        query = query.filter(StorefrontOrder.status.in_(("placed", "confirmed", "ready")))
    q = q.strip()[:60]
    if q:
        pat = cat.like(q)
        query = query.filter(or_(StorefrontOrder.order_number.ilike(pat, escape="\\"), StorefrontOrder.customer_name.ilike(pat, escape="\\"),
                                 StorefrontOrder.customer_phone.ilike(pat, escape="\\")))
    page = max(1, min(page, 1000))
    total = query.count()
    rows = query.order_by(StorefrontOrder.id.desc()).offset((page - 1) * ADMIN_PAGE).limit(ADMIN_PAGE).all()
    open_count = t.query(StorefrontOrder).filter(StorefrontOrder.status == "placed").count()
    return {"success": True, "total": total, "page": page, "page_size": ADMIN_PAGE, "new_count": open_count,
            "orders": [so.order_summary(o) for o in rows]}


@router.get("/orders/{oid:int}")
def get_order(oid: int, ctx: ClientContext = Depends(ORDERS_VIEW), t: TenantScope = Depends(get_tenant), db: Session = Depends(get_db)):
    o = t.query(StorefrontOrder).filter_by(id=oid).first()
    if not o:
        raise HTTPException(status_code=404, detail="Order not found.")
    return {"success": True, "order": so.order_detail(db, t, o)}


class StatusIn(BaseModel):
    status: Literal["confirmed", "rejected", "ready", "cancelled"]
    note: str = Field(default="", max_length=300)


@router.post("/orders/{oid:int}/status")
def set_order_status(oid: int, body: StatusIn, request: Request, ctx: ClientContext = Depends(ORDERS_ACT),
                     t: TenantScope = Depends(get_tenant), db: Session = Depends(get_db)):
    if not t.query(StorefrontOrder).filter_by(id=oid).first():
        raise HTTPException(status_code=404, detail="Order not found.")
    order = so.change_status(db, ctx.client.id, oid, body.status, actor_type="staff", actor_label=ctx.user.name, note=body.note.strip() or None)
    log_tenant_action(db, ctx, request, "website.order_status", f"Order {order.order_number} -> {body.status}")
    db.commit()
    from app.core import storefront_whatsapp as swa
    swa.notifier.notify(ctx.client.id, order.order_number, body.status)
    return {"success": True, "order": so.order_detail(db, t, order)}


class ConvertIn(BaseModel):
    payment_mode: str = "Cash"
    is_due: bool = False
    doctor_name: str = Field(default="", max_length=120)
    doctor_reg_no: str = Field(default="", max_length=40)
    prescription_checked: bool = False

    @field_validator("payment_mode")
    @classmethod
    def _mode(cls, v):
        if v not in PAYMENT_MODES:
            raise ValueError("Choose a valid payment mode.")
        return v


@router.post("/orders/{oid:int}/convert")
def convert_order(oid: int, body: ConvertIn, request: Request, ctx: ClientContext = Depends(ORDERS_ACT),
                  _bill: ClientContext = Depends(CREATE_BILL),
                  t: TenantScope = Depends(get_tenant), db: Session = Depends(get_db)):
    if not t.query(StorefrontOrder).filter_by(id=oid).first():
        raise HTTPException(status_code=404, detail="Order not found.")
    sale, created = convert_to_bill(db, ctx.client.id, oid, payment_mode=body.payment_mode, is_due=body.is_due,
                                    doctor_name=body.doctor_name, doctor_reg_no=body.doctor_reg_no,
                                    prescription_checked=body.prescription_checked, actor_label=ctx.user.name)
    if created:
        log_tenant_action(db, ctx, request, "website.order_billed", f"Order {oid} billed as {sale.invoice_no}")
        db.commit()
    order = t.query(StorefrontOrder).filter_by(id=oid).first()
    return {"success": True, "created": created, "sale_id": sale.id, "invoice_no": sale.invoice_no, "order": so.order_detail(db, t, order)}
