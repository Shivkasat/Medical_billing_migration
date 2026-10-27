"""
PUBLIC storefront API - no login. The shop is identified ONLY by the request hostname (core/storefront_host.py); there is no
tenant id anywhere in the URL or body, so a customer cannot ask for another shop's data.

  GET  /api/storefront/public/host-kind        which UI to boot for this host ("storefront" | "app")
  GET  /api/storefront/public/home             store settings (published snapshot), categories, offers, first products
  GET  /api/storefront/public/products         ?q= &category= &page=
  GET  /api/storefront/public/products/{id}
  POST /api/storefront/public/cart/quote       server-side pricing of a cart (browser sends ids + quantities only)
  POST /api/storefront/public/orders           place an order (no payment)  - needs an idempotency key
  POST /api/storefront/public/orders/track     order number + secret token
  POST /api/storefront/public/orders/cancel    customer cancels an order that is still 'placed'
  POST /api/storefront/public/whatsapp-link    server-built wa.me link (enquiry / order request) - sends nothing itself
  GET  /api/storefront/public/asset/{id}       logo / banner image of THIS shop

Unknown host / unpublished / suspended / expired shop = the same generic 404 {"success": false, "error": "Store not found."}.
NOTE: no `from __future__ import annotations` (FastAPI dependency resolution).
"""
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core import storefront_catalog as cat
from app.core import storefront_orders as so
from app.core import storefront_views as views
from app.core import storefront_whatsapp as swa
from app.core.ratelimit import limiter
from app.core.branches import ensure_default_branch
from app.core.storefront_host import ResolvedStore, host_kind, request_host, resolve_store
from app.core.storefront_settings import parse, public_settings, with_defaults
from app.core.tenancy import TenantScope
from app.database import get_db
from app.models.branch import Branch
from app.models.business import Product
from app.models.category import ProductCategory
from app.models.storefront import StorefrontAsset, StorefrontOrder, StorefrontProduct

router = APIRouter(prefix="/api/storefront/public", tags=["storefront-public"])
_NOT_FOUND_ORDER = "Order not found."


def current_store(request: Request, db: Session = Depends(get_db)) -> ResolvedStore:
    return resolve_store(request, db)


def _branch(db: Session, store: ResolvedStore, raw: Optional[int]) -> int:
    """Branch the customer is shopping at: an ACTIVE branch of THIS store, else the default one. A foreign id is a plain 404."""
    default = ensure_default_branch(db, store.client.id)
    if raw is None:
        return default.id
    b = db.query(Branch).filter_by(id=raw, client_id=store.client.id, status="active").first() if 0 < raw < 2**31 else None
    if not b:
        raise HTTPException(status_code=404, detail="Branch not found.")
    return b.id


def _published(store: ResolvedStore) -> dict:
    return with_defaults(parse(store.config.published_settings))


@router.get("/host-kind")
@limiter.exempt
def get_host_kind(request: Request, db: Session = Depends(get_db)):
    return {"success": True, "kind": host_kind(db, request_host(request))}


@router.get("/branches")
@limiter.exempt
def branches(request: Request, store: ResolvedStore = Depends(current_store), db: Session = Depends(get_db)):
    """Branches the customer can choose from (name / address / phone only). One shared website, one list per client."""
    default = ensure_default_branch(db, store.client.id)
    rows = (db.query(Branch).filter_by(client_id=store.client.id, status="active")
            .order_by(Branch.is_default.desc(), Branch.name.asc(), Branch.id.asc()).all())
    return {"success": True, "default_branch_id": default.id,
            "branches": [{"id": b.id, "name": b.name, "address": b.address or "", "phone": b.phone or ""} for b in rows]}


@router.get("/home")
@limiter.exempt
def home(request: Request, branch: Optional[int] = None, store: ResolvedStore = Depends(current_store), db: Session = Depends(get_db)):
    t = TenantScope(db, store.client.id)
    return {"success": True, **views.home_payload(t, _published(store), views.asset_url_public, branch_id=_branch(db, store, branch))}


@router.get("/products")
@limiter.exempt
def products(request: Request, q: str = "", category: str = "", page: int = 1, branch: Optional[int] = None,
             store: ResolvedStore = Depends(current_store), db: Session = Depends(get_db)):
    t = TenantScope(db, store.client.id)
    return {"success": True, **cat.search_products(t, _published(store), q, category, page, branch_id=_branch(db, store, branch))}


@router.get("/products/{pid:int}")
@limiter.exempt
def product(pid: int, request: Request, branch: Optional[int] = None, store: ResolvedStore = Depends(current_store), db: Session = Depends(get_db)):
    t = TenantScope(db, store.client.id)
    s = _published(store)
    p = cat.listed_products_query(t).filter(Product.id == pid).first()
    if not p:
        raise HTTPException(status_code=404, detail="Product not found.")
    offers = cat.active_offers(t) if s["offers_enabled"] else []
    return {"success": True, "product": cat.product_dicts(t, [p], s, offers, branch_id=_branch(db, store, branch))[0]}


@router.post("/cart/quote")
@limiter.limit("120 per minute")
def quote(request: Request, body: so.CartIn, store: ResolvedStore = Depends(current_store), db: Session = Depends(get_db)):
    t = TenantScope(db, store.client.id)
    priced = so.price_cart(t, _published(store), so.merge_lines(body.items), body.fulfilment_type, branch_id=_branch(db, store, body.branch_id))
    return {"success": True, **so.cart_public(priced)}


@router.post("/orders")
@limiter.limit("20 per hour")
def place(request: Request, response: Response, body: so.OrderIn,
          store: ResolvedStore = Depends(current_store), db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    order, created = so.place_order(db, store.client, _published(store), body, _branch(db, store, body.branch_id))
    if created:
        swa.notifier.notify(store.client.id, order.order_number, "placed")
    token = so.track_token(order)
    s = _published(store)
    link = None
    if s["whatsapp_enabled"] and s["whatsapp_number"]:
        link = swa.build_link(s["whatsapp_number"], swa.order_reference_text(s["store_name"], order.order_number, so.PUBLIC_LABELS[order.status]))
    return {"success": True, "created": created, "order_number": order.order_number, "token": token, "status": order.status,
            "grand_total": str(order.grand_total), "whatsapp_url": link}


class TrackIn(BaseModel):
    order_number: str = Field(min_length=6, max_length=30)
    token: str = Field(min_length=20, max_length=64)


def _tracked(db: Session, store: ResolvedStore, body: TrackIn) -> StorefrontOrder:
    t = TenantScope(db, store.client.id)
    order = t.query(StorefrontOrder).filter_by(order_number=body.order_number.strip().upper()).first()
    if not order or not so.token_ok(order, body.token):
        raise HTTPException(status_code=404, detail=_NOT_FOUND_ORDER)   # same answer for "no such order" and "wrong token"
    return order


@router.post("/orders/track")
@limiter.limit("60 per minute")
def track(request: Request, response: Response, body: TrackIn, store: ResolvedStore = Depends(current_store), db: Session = Depends(get_db)):
    response.headers["Cache-Control"] = "no-store"
    order = _tracked(db, store, body)
    s = _published(store)
    link = None
    if s["whatsapp_enabled"] and s["whatsapp_number"]:
        link = swa.build_link(s["whatsapp_number"], swa.order_reference_text(s["store_name"], order.order_number, so.PUBLIC_LABELS[order.status]))
    return {"success": True, "order": so.order_for_customer(db, order), "whatsapp_url": link,
            "store": {"name": s["store_name"], "phone": s["phone"], "address": s["address"], "opening_hours": s["opening_hours"]}}


@router.post("/orders/cancel")
@limiter.limit("10 per hour")
def cancel(request: Request, body: TrackIn, store: ResolvedStore = Depends(current_store), db: Session = Depends(get_db)):
    order = _tracked(db, store, body)
    so.change_status(db, store.client.id, order.id, "cancelled", actor_type="customer", actor_label=None,
                     note="Cancelled by customer", only_from=("placed",))
    db.refresh(order)
    return {"success": True, "order": so.order_for_customer(db, order)}


class WhatsAppIn(BaseModel):
    items: Optional[list[so.CartLine]] = Field(default=None, max_length=so.MAX_LINES)
    product_id: Optional[int] = Field(default=None, gt=0)


@router.post("/whatsapp-link")
@limiter.limit("60 per minute")
def whatsapp_link(request: Request, body: WhatsAppIn, store: ResolvedStore = Depends(current_store), db: Session = Depends(get_db)):
    s = _published(store)
    if not (s["whatsapp_enabled"] and s["whatsapp_number"]):
        raise HTTPException(status_code=404, detail="WhatsApp ordering is not available for this store.")
    t = TenantScope(db, store.client.id)
    lines = totals = pname = None
    if body.items:
        priced = so.price_cart(t, s, so.merge_lines(body.items), "pickup" if s["pickup_enabled"] else "delivery")
        pub = so.cart_public(priced)
        lines, totals = pub["lines"], pub["totals"]
        if not lines:
            raise HTTPException(status_code=409, detail=(priced["issues"][0]["message"] if priced["issues"] else "Your cart is empty."))
    elif body.product_id:
        p = cat.listed_products_query(t).filter(Product.id == body.product_id).first()
        pname = p.name if p else None
    return {"success": True, "url": swa.build_link(s["whatsapp_number"], swa.enquiry_text(s["store_name"], lines, totals, pname))}


@router.get("/asset/{aid:int}")
@limiter.exempt
def asset(aid: int, request: Request, store: ResolvedStore = Depends(current_store), db: Session = Depends(get_db)):
    s = _published(store)
    allowed = set(s["banner_asset_ids"]) | ({s["logo_asset_id"]} if s["logo_asset_id"] else set())
    if aid not in allowed:   # or the photo of a product this shop has listed
        listed_photo = db.query(StorefrontProduct.id).filter_by(client_id=store.client.id, image_asset_id=aid, is_listed=True).first()
        cat_photo = db.query(ProductCategory.id).filter_by(client_id=store.client.id, image_asset_id=aid).first()
        allowed = {aid} if (listed_photo or cat_photo) else allowed
    a = db.query(StorefrontAsset).filter_by(id=aid, client_id=store.client.id).first() if aid in allowed else None
    if not a:
        raise HTTPException(status_code=404, detail="Not found.")
    return Response(content=bytes(a.data), media_type=a.content_type, headers={"Cache-Control": "public, max-age=3600"})
