"""Throw-away endpoints used ONLY by the tests to exercise core/deps.py, sessions and tenancy."""
from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session
from app.database import get_db
from app.models.tenant import TenantUser
from app.core import device_sessions

from app.core import auth
from app.core.deps import (
    ClientContext, get_session, get_tenant, require_client, require_permission,
    require_sales_exec, require_superadmin,
)
from app.core.session import SessionData
from app.core.tenancy import TenantScope
from app.models.business import Product, Supplier

probe_router = APIRouter()


# client portal (cookie: client_session)
@probe_router.post("/api/_t/login")
def client_login(body: dict, request: Request, session: SessionData = Depends(get_session), db: Session = Depends(get_db)):
    auth.start_client_session(session, body["user_id"], body["client_id"])
    user = db.get(TenantUser, body["user_id"])
    if user is not None:
        device_sessions.register(db, request, session, user)
    db.commit()
    return {"success": True}


@probe_router.get("/api/_t/whoami")
def client_whoami(ctx: ClientContext = Depends(require_client)):
    return {"success": True, "username": ctx.user.username, "client_id": ctx.client.id}


@probe_router.post("/api/_t/write")
def client_write(ctx: ClientContext = Depends(require_client)):
    return {"success": True}


@probe_router.get("/api/_t/inventory")
def needs_inventory_view(ctx: ClientContext = Depends(require_permission("inventory.view"))):
    return {"success": True}


@probe_router.post("/api/_t/products")
def add_product(body: dict, t: TenantScope = Depends(get_tenant)):
    p = t.create(Product, name=body["name"])
    t.db.commit()
    return {"success": True, "id": p.id}


@probe_router.get("/api/_t/products")
def list_products(t: TenantScope = Depends(get_tenant)):
    return {"success": True, "names": sorted(p.name for p in t.query(Product).all())}


# super admin portal (cookie: sa_session)
@probe_router.post("/api/superadmin/_t/login")
def sa_login(body: dict, session: SessionData = Depends(get_session)):
    auth.start_superadmin_session(session, body["id"])
    return {"success": True}


@probe_router.get("/api/superadmin/_t/whoami")
def sa_whoami(admin=Depends(require_superadmin)):
    return {"success": True, "username": admin.username}


# sales executive portal (cookie: sales_session)
@probe_router.post("/api/sales-exec/_t/login")
def sales_login(body: dict, session: SessionData = Depends(get_session)):
    auth.start_sales_session(session, body["id"])
    return {"success": True}


@probe_router.get("/api/sales-exec/_t/whoami")
def sales_whoami(exec_=Depends(require_sales_exec)):
    return {"success": True, "username": exec_.username}
