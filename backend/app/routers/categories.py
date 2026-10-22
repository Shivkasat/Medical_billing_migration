"""
Category master list.  GET /api/categories  (any logged-in user: names only, feeds the searchable dropdown)
                       POST /api/categories {name}          settings.edit OR inventory.add / inventory.edit
                       PUT  /api/categories/{id} {name}     settings.edit  (renames the category on every medicine + website offers too)
                       DELETE /api/categories/{id}          settings.edit  (refused while medicines use it)
`merged()` = saved categories + any category text already used by medicines (so older data shows up without any migration of products).
NOTE: no `from __future__ import annotations` (FastAPI).
"""
import json

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.audit import log_tenant_action
from app.core.deps import ClientContext, get_tenant, require_client, require_permission
from app.core.tenancy import TenantScope
from app.database import get_db
from app.models.business import Product
from app.models.category import ProductCategory
from app.models.storefront import StorefrontAsset, StorefrontOffer

router = APIRouter(prefix="/api/categories", tags=["categories"])


class NameIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)


def merged(t: TenantScope) -> list[dict]:
    """[{id|None, name, count, image_asset_id}] sorted by name. id=None = used by medicines but not yet in the master list."""
    key = func.lower(func.trim(Product.category))
    used = {k: (disp, int(n)) for k, disp, n in
            t.query(Product).with_entities(key, func.min(func.trim(Product.category)), func.count(Product.id))
            .filter(Product.category.isnot(None), func.trim(Product.category) != "").group_by(key).all()}
    out = []
    for c in t.query(ProductCategory).all():
        disp, n = used.pop(c.name.strip().lower(), (None, 0))
        out.append({"id": c.id, "name": c.name, "count": n, "image_asset_id": c.image_asset_id, "show_on_website": bool(c.show_on_website)})
    for k, (disp, n) in used.items():
        out.append({"id": None, "name": disp, "count": n, "image_asset_id": None, "show_on_website": True})
    out.sort(key=lambda x: x["name"].lower())
    return out


def _clean(name: str) -> str:
    n = " ".join((name or "").split())
    if not n:
        raise HTTPException(status_code=400, detail="Category name is required.")
    return n[:120]


def _exists(t: TenantScope, name: str, except_id: int | None = None) -> bool:
    q = t.query(ProductCategory).filter(func.lower(ProductCategory.name) == name.lower())
    if except_id is not None:
        q = q.filter(ProductCategory.id != except_id)
    return q.first() is not None


@router.get("")
def list_categories(ctx: ClientContext = Depends(require_client), t: TenantScope = Depends(get_tenant)):
    return {"success": True, "categories": [{"id": c["id"], "name": c["name"], "count": c["count"]} for c in merged(t)]}


@router.post("")
def create_category(body: NameIn, request: Request, ctx: ClientContext = Depends(require_client),
                    t: TenantScope = Depends(get_tenant), db: Session = Depends(get_db)):
    u = ctx.user
    if not (u.has_permission("settings.edit") or u.has_permission("inventory.add") or u.has_permission("inventory.edit")):
        raise HTTPException(status_code=403, detail="Missing permission: settings.edit")
    name = _clean(body.name)
    existing = t.query(ProductCategory).filter(func.lower(ProductCategory.name) == name.lower()).first()
    if existing:   # picking a name that already exists is not an error for the dropdown: return it
        return {"success": True, "category": {"id": existing.id, "name": existing.name}, "created": False}
    c = t.create(ProductCategory, name=name)
    log_tenant_action(db, ctx, request, "category.create", f"Category '{name}'")
    db.commit()
    return {"success": True, "category": {"id": c.id, "name": c.name}, "created": True}


@router.put("/{cid:int}")
def rename_category(cid: int, body: NameIn, request: Request, ctx: ClientContext = Depends(require_permission("settings.edit")),
                    t: TenantScope = Depends(get_tenant), db: Session = Depends(get_db)):
    c = t.query(ProductCategory).filter_by(id=cid).first()
    if not c:
        raise HTTPException(status_code=404, detail="Category not found.")
    new = _clean(body.name)
    if _exists(t, new, except_id=cid):
        raise HTTPException(status_code=409, detail="A category with this name already exists.")
    old = c.name
    c.name = new
    # keep medicines and website offers pointing at the renamed category
    for p in t.query(Product).filter(func.lower(func.trim(Product.category)) == old.strip().lower()).all():
        p.category = new
    for o in t.query(StorefrontOffer).filter(StorefrontOffer.applies_to == "categories").all():
        try:
            names = json.loads(o.categories or "[]")
        except ValueError:
            continue
        o.categories = json.dumps([new if str(n).strip().lower() == old.strip().lower() else n for n in names])
    log_tenant_action(db, ctx, request, "category.rename", f"Category '{old}' -> '{new}'")
    db.commit()
    return {"success": True, "category": {"id": c.id, "name": c.name}}


@router.delete("/{cid:int}")
def delete_category(cid: int, request: Request, ctx: ClientContext = Depends(require_permission("settings.edit")),
                    t: TenantScope = Depends(get_tenant), db: Session = Depends(get_db)):
    c = t.query(ProductCategory).filter_by(id=cid).first()
    if not c:
        raise HTTPException(status_code=404, detail="Category not found.")
    n = t.query(Product).filter(func.lower(func.trim(Product.category)) == c.name.strip().lower()).count()
    if n:
        raise HTTPException(status_code=409, detail=f"{n} medicine(s) use this category. Change their category first.")
    if c.image_asset_id:
        db.query(StorefrontAsset).filter_by(id=c.image_asset_id, client_id=ctx.client.id, kind="category").delete()
    db.delete(c)
    log_tenant_action(db, ctx, request, "category.delete", f"Category '{c.name}'")
    db.commit()
    return {"success": True}
