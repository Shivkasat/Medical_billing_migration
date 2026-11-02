"""
Custom Website Manager, release 1 - process, publish, roll back and verify an uploaded STATIC site. Super Admin only
(sa_session cookie, 403 before 404), same URL prefix as routers/website_manager.py.

    POST /api/superadmin/clients/{id}/website/versions/{vid}/build      queue processing (the WORKER does it; 202)
    POST /api/superadmin/clients/{id}/website/publish                   {version_id, expected_live_version_id, reason?}
    POST /api/superadmin/clients/{id}/website/rollback                  {expected_live_version_id, to_version_id?, reason?}
    POST /api/superadmin/clients/{id}/website/unpublish                 {expected_live_version_id, reason?}  -> built-in storefront again
    GET  /api/superadmin/clients/{id}/website/publication               live state, build status per version, history, rollback target
    POST /api/superadmin/clients/{id}/website/verify                    probe the real serving path of the live site

`expected_live_version_id` is REQUIRED (null when nothing is live): a stale screen cannot overwrite a newer change (409).
Nothing here runs uploaded code. Nothing is called live until a successful verify (the UI says "published, not verified" before that).
NOTE: no `from __future__ import annotations` (FastAPI dependency resolution / pydantic bodies).
"""
from datetime import datetime, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.config import settings
from app.core import website_build, website_publish as wp, website_verify
from app.core.audit import get_client_ip
from app.core.deps import require_superadmin
from app.core.storefront_host import public_url
from app.database import get_db
from app.models.platform import SuperAdmin
from app.models.storefront import StorefrontDomain
from app.models.website import WebsiteVersion
from app.models.website_publish import WebsiteBuild, WebsitePublication, WebsitePublishEvent
from app.routers.website_manager import _client_or_404, _log, _version_or_404

router = APIRouter(prefix="/api/superadmin/clients/{client_id:int}/website", tags=["website-publish"])


class PublishBody(BaseModel):
    version_id: int
    expected_live_version_id: Optional[int] = None
    reason: str = ""


class RollbackBody(BaseModel):
    to_version_id: Optional[int] = None
    expected_live_version_id: Optional[int] = None
    reason: str = ""


class UnpublishBody(BaseModel):
    expected_live_version_id: Optional[int] = None
    reason: str = ""


def _require_expected(body: BaseModel) -> None:
    if "expected_live_version_id" not in body.model_fields_set:
        raise HTTPException(status_code=400, detail="expected_live_version_id is required (use null when nothing is live).")


def _fail(e: wp.PublishError):
    return JSONResponse(status_code=e.status, content={"success": False, "error": e.message})


def _state(db: Session, client) -> dict:
    rows = db.query(WebsiteVersion).filter_by(client_id=client.id).order_by(WebsiteVersion.version_no.desc()).limit(50).all()
    return wp.overview_extras(db, client.id, rows, settings.website_serving_enabled)


@router.get("/publication")
def publication(client_id: int, admin: SuperAdmin = Depends(require_superadmin), db: Session = Depends(get_db)):
    client = _client_or_404(db, client_id)
    return {"success": True, **_state(db, client)}


@router.post("/versions/{vid:int}/build")
def build_version(client_id: int, vid: int, request: Request, admin: SuperAdmin = Depends(require_superadmin), db: Session = Depends(get_db)):
    client = _client_or_404(db, client_id)
    v = _version_or_404(db, client, vid)
    if v.status != "validated":
        raise HTTPException(status_code=409, detail="Only a validated version can be processed.")
    if v.detected_type in website_build.wz.UNSUPPORTED_TYPES:
        raise HTTPException(status_code=409, detail=website_build.wz.NEXT_MESSAGE)
    if v.detected_type not in website_build.PROCESSABLE_TYPES and not (v.detected_type in website_build.sandbox.SOURCE_TYPES and website_build.sandbox.runner_enabled()):
        raise HTTPException(status_code=409, detail=website_build.SOURCE_NEEDS_BUILD)
    existing = db.query(WebsiteBuild).filter_by(version_id=v.id, client_id=client.id).first()
    if existing is not None and existing.status in ("queued", "building", "ready"):
        return JSONResponse(status_code=200, content={"success": True, "message": f"Version {v.version_no} is already {existing.status}.",
                                                       "build_status": existing.status})
    b = website_build.enqueue(db, v, admin.username)
    _log(db, request, admin, "website.build_queued", client.id, f"v{v.version_no} queued for processing")
    db.commit()
    return JSONResponse(status_code=202, content={"success": True, "build_status": b.status,
                                                   "message": f"Version {v.version_no} is queued. The background worker processes it; refresh in a moment."})


def _audit(db, request, admin, client):
    return lambda action, details: _log(db, request, admin, action, client.id, details)


@router.post("/publish")
def publish(client_id: int, body: PublishBody, request: Request, admin: SuperAdmin = Depends(require_superadmin), db: Session = Depends(get_db)):
    client = _client_or_404(db, client_id)
    _require_expected(body)
    try:
        out = wp.activate(db, client, "publish", body.version_id, body.expected_live_version_id, admin.username, get_client_ip(request),
                          body.reason.strip(), _audit(db, request, admin, client))
    except wp.PublishError as e:
        return _fail(e)
    return {"success": True, "message": "Published. Run Verify to confirm the site is really served before treating it as live.", **out,
            **_state(db, client)}


@router.post("/rollback")
def rollback(client_id: int, body: RollbackBody, request: Request, admin: SuperAdmin = Depends(require_superadmin), db: Session = Depends(get_db)):
    client = _client_or_404(db, client_id)
    _require_expected(body)
    target = body.to_version_id or wp.rollback_target(db, client.id)
    if target is None:
        return _fail(wp.PublishError(409, "There is no earlier published version to roll back to."))
    try:
        out = wp.activate(db, client, "rollback", target, body.expected_live_version_id, admin.username, get_client_ip(request),
                          body.reason.strip(), _audit(db, request, admin, client))
    except wp.PublishError as e:
        return _fail(e)
    return {"success": True, "message": "Rolled back. Run Verify to confirm the earlier version is being served.", **out, **_state(db, client)}


@router.post("/unpublish")
def unpublish(client_id: int, body: UnpublishBody, request: Request, admin: SuperAdmin = Depends(require_superadmin), db: Session = Depends(get_db)):
    client = _client_or_404(db, client_id)
    _require_expected(body)
    try:
        out = wp.unpublish(db, client, body.expected_live_version_id, admin.username, get_client_ip(request), body.reason.strip(),
                           _audit(db, request, admin, client))
    except wp.PublishError as e:
        return _fail(e)
    return {"success": True, "message": "Unpublished. This shop shows the built-in storefront again.", **out, **_state(db, client)}


def _probe_target(hostname: str) -> str:
    """Where the probe connects. WEBSITE_VERIFY_BASE_URL (local testing) wins; otherwise the shop's own public URL, never a private address."""
    if settings.website_verify_base_url:
        return settings.website_verify_base_url
    url = public_url(hostname)
    if not settings.website_verify_allow_private:
        import ipaddress
        import socket
        from urllib.parse import urlsplit
        try:
            infos = socket.getaddrinfo(urlsplit(url).hostname, None)
        except OSError:
            raise HTTPException(status_code=502, detail=f"{hostname} does not resolve in DNS.")
        for info in infos:
            ip = ipaddress.ip_address(info[4][0])
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
                raise HTTPException(status_code=400, detail=f"{hostname} resolves to a private / loopback address; the probe refuses it.")
    return url


@router.post("/verify")
async def verify(client_id: int, request: Request, hostname: str = "", admin: SuperAdmin = Depends(require_superadmin), db: Session = Depends(get_db)):
    client = _client_or_404(db, client_id)
    pub = db.query(WebsitePublication).filter_by(client_id=client.id).first()
    if pub is None:
        raise HTTPException(status_code=409, detail="No custom website is published for this client.")
    v = db.query(WebsiteVersion).filter_by(id=pub.version_id, client_id=client.id).first()
    build = db.query(WebsiteBuild).filter_by(version_id=pub.version_id, client_id=client.id).first()
    hosts = [h for (h,) in db.query(StorefrontDomain.hostname).filter_by(client_id=client.id, status="active").order_by(StorefrontDomain.id).all()]
    if not hosts:
        raise HTTPException(status_code=409, detail="This client has no ACTIVE storefront address, so nothing can be served on a host yet.")
    host = hostname.strip().lower() or hosts[0]
    if host not in hosts:
        raise HTTPException(status_code=400, detail="That host is not an active address of this client.")
    base = _probe_target(host)
    prefix = f"v{v.version_no}-{(build.manifest_sha256 or '')[:12]}"
    result = await run_in_threadpool(website_verify.probe, base, host, prefix, settings.csrf_enabled)
    ok = result.ok
    pub.verified_at, pub.verified_version_id = (datetime.now(timezone.utc), v.id) if ok else (None, None)
    db.add(WebsitePublishEvent(client_id=client.id, action="verify" if ok else "verify_failed", to_version_id=v.id, to_version_no=v.version_no,
                               actor=admin.username[:120], ip_address=get_client_ip(request)[:64],
                               detail=("; ".join(f"{c.name}={'ok' if c.ok else 'FAIL'}" for c in result.checks))[:900]))
    _log(db, request, admin, "website.verify" if ok else "website.verify_failed", client.id, f"v{v.version_no} on {host}")
    db.commit()
    return {"success": True, "verified": ok, "host": host, "version_no": v.version_no, **result.as_dict()}
