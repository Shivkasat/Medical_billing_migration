"""/api/license/* (S3b, desktop modes only; the cloud app never registers this router).

GET  /api/license/status      no login: state + hints for the launcher (no tenant, device or plan details)
GET  /api/license/details     any logged-in user: full status
POST /api/license/activate    {license_key, shop?}   first install: loopback only, no login, creates the shop from the token's tenant_id
                                                     later (re-activation): the shop OWNER must be logged in
POST /api/license/refresh     owner: "check now"
POST /api/license/deactivate  owner, {confirm: true}: frees the device slot on the server and removes the local licence file

None of these endpoints is blocked by the read-only mode (a read-only shop must be able to renew and re-activate), so they do not use
core.deps.require_client. Answers use the app's usual {"success": ..., "error": ...} shape plus a machine readable "code".
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core import auth
from app.core.deps import DENIED, get_session
from app.core.session import SessionData
from app.database import get_db
from app.licensing import localshop
from app.licensing.manager import LicenceError, LicenceManager
from app.models.tenant import TenantUser

router = APIRouter(prefix="/api/license", tags=["licence (desktop)"])

_LOOPBACK = ("127.0.0.1", "::1", "localhost")
_HTTP = {"network": 503, "server_error": 503, "not_configured": 503, "rate_limited": 429, "device_limit_reached": 409,
         "licence_unknown": 404, "fingerprint_unavailable": 500}


class ShopBody(BaseModel):
    shop_name: str = Field(max_length=200)
    owner_name: str = Field(max_length=120)
    mobile: str = Field(max_length=20)
    username: str = Field(max_length=60)
    password: str = Field(max_length=200, repr=False)
    email: str | None = Field(default=None, max_length=255)
    address: str | None = Field(default=None, max_length=1000)
    gst_number: str | None = Field(default=None, max_length=30)


class ActivateBody(BaseModel):
    license_key: str = Field(max_length=64, repr=False)
    shop: ShopBody | None = None


class DeactivateBody(BaseModel):
    confirm: bool = False


def _manager(request: Request) -> LicenceManager:
    return request.app.state.licence_ensure()


def _err(code: str, message: str, status: int) -> JSONResponse:
    return JSONResponse({"success": False, "error": message, "code": code}, status_code=status)


def _licence_error(exc: LicenceError) -> JSONResponse:
    return _err(exc.code, exc.message, _HTTP.get(exc.code, 403 if exc.code in ("wrong_tenant", "licence_revoked", "licence_expired", "licence_not_started", "device_deactivated") else 400))


def _user(session: SessionData, db: Session) -> TenantUser | None:
    if not auth.session_belongs_to(session, auth.PORTAL_CLIENT):
        return None
    uid = session.get("tenant_user_id")
    user = db.get(TenantUser, uid) if uid is not None else None
    if not user or user.status != "active" or user.client_id != session.get("client_id"):
        return None
    return user


def require_user(session: SessionData = Depends(get_session), db: Session = Depends(get_db)) -> TenantUser:
    user = _user(session, db)
    if user is None:
        from fastapi import HTTPException
        raise HTTPException(status_code=403, detail=DENIED)
    return user


def require_owner(user: TenantUser = Depends(require_user)) -> TenantUser:
    if not user.is_owner:
        from fastapi import HTTPException
        raise HTTPException(status_code=403, detail="Only the shop owner can do this.")
    return user


def is_loopback(request: Request) -> bool:
    return bool(request.client) and request.client.host in _LOOPBACK


@router.get("/status")
def licence_status(request: Request, db: Session = Depends(get_db)):
    m = _manager(request)
    client = localshop.local_client(db)
    st = m.status(local_tenant=client.client_code if client else None)
    return {"success": True, **st.public(), "has_shop": client is not None, "server_configured": m.configured()}


@router.get("/details")
def licence_details(request: Request, user: TenantUser = Depends(require_user), db: Session = Depends(get_db)):
    m = _manager(request)
    return {"success": True, **m.status(local_tenant=user.client.client_code).full()}


@router.post("/activate")
def activate(body: ActivateBody, request: Request, session: SessionData = Depends(get_session), db: Session = Depends(get_db)):
    m = _manager(request)
    client = localshop.local_client(db)
    shop = None
    if client is None:
        if not is_loopback(request):
            return _err("local_only", "The first activation can only be done on the computer itself.", 403)
        if body.shop is None:
            return _err("shop_required", "Shop details are required for the first activation.", 422)
        shop = localshop.ShopInput(**body.shop.model_dump())
        try:
            shop.validate()
        except localshop.ShopInputError as exc:
            return _err("shop_invalid", str(exc), 422)
    else:
        user = _user(session, db)
        if user is None or not user.is_owner:
            return _err("owner_required", "Log in as the shop owner to activate again.", 403)
    try:
        pending = m.prepare_activation(body.license_key, local_tenant=client.client_code if client else None)
    except LicenceError as exc:
        return _licence_error(exc)
    if client is None:
        try:
            if localshop.local_client(db) is not None:      # someone else created the shop meanwhile
                raise RuntimeError("shop exists")
            localshop.provision_first_install(db, pending.payload, shop)
        except Exception:
            db.rollback()
            m.abandon_activation(pending)
            return _err("shop_create_failed", "The shop could not be created. Nothing was activated.", 500)
    m.commit_activation(pending)
    st = m.status(local_tenant=pending.payload["tenant_id"])
    return {"success": True, "activation": pending.status_word, **(st.full() if client is not None else st.public())}


@router.post("/refresh")
def refresh_now(request: Request, user: TenantUser = Depends(require_owner)):
    m = _manager(request)
    tenant = user.client.client_code
    result = m.refresh(local_tenant=tenant)
    return {"success": True, "outcome": result.outcome, "code": result.code, **m.status(local_tenant=tenant).full()}


@router.post("/deactivate")
def deactivate(body: DeactivateBody, request: Request, user: TenantUser = Depends(require_owner)):
    if not body.confirm:
        return _err("confirm_required", "Send confirm=true to deactivate this computer.", 422)
    m = _manager(request)
    try:
        m.deactivate()
    except LicenceError as exc:
        return _licence_error(exc)
    return {"success": True, **m.status(local_tenant=user.client.client_code).full()}
