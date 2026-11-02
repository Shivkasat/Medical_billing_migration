"""
Custom Website Manager (Super Admin) - FRONTEND PACKAGES ONLY. Cookie `sa_session` (path prefix /api/superadmin).

    GET    /api/superadmin/clients/{id}/website                         overview: versions, current selection, existing storefront status
    POST   /api/superadmin/clients/{id}/website/versions?filename=&label=   body = the raw .zip bytes (Content-Type: application/zip)
    GET    /api/superadmin/clients/{id}/website/versions/{vid}          one version with its full inspection report
    GET    /api/superadmin/clients/{id}/website/versions/{vid}/download the original ZIP (validated versions only)
    GET    /api/superadmin/clients/{id}/website/versions/{vid}/build-log  the install / build output of that version's build
    GET    /api/superadmin/clients/{id}/website/env                      the client's VITE_* build variables (PUBLIC once built)
    PUT    /api/superadmin/clients/{id}/website/env                      replace them: {"variables": {"VITE_X": "value"}} (a rebuild is needed)
    POST   /api/superadmin/clients/{id}/website/versions/{vid}/select   record this version as the client's CURRENT design version
    DELETE /api/superadmin/clients/{id}/website/versions/{vid}          delete a version that is not the current one

Rules this router enforces (see CUSTOM_WEBSITE_MANAGER.md):
  * It manages uploaded frontend code only. It has no product / price / stock / offer / order / customer endpoints and no tables for them;
    all of that stays in the existing admin panel and is read by a custom frontend through /api/storefront/public/*.
  * Nothing is extracted or executed: the ZIP is inspected in memory (core/website_zip.py) and stored as bytes.
  * Nothing is deployed. `deployment_status` is always 'not_deployed' and the API says so: selecting a version RECORDS intent only.
  * A refused upload is kept as a 'rejected' row (report only) and NEVER touches the current version.
  * Every query filters on the client id from the URL AND the version id, so a version of another client is a plain 404.
  * Auth (403) is decided before the id (404). Every action writes a PlatformAuditLog row BEFORE the commit.
NOTE: no `from __future__ import annotations` (FastAPI dependency resolution).
"""
import hashlib
import json
import re
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.core import website_env
from app.core import website_publish as wp
from app.core import website_zip as wz
from app.config import settings
from app.core.audit import get_client_ip
from app.core.deps import require_superadmin
from app.database import get_db
from app.models.platform import Client, PlatformAuditLog, SuperAdmin
from app.models.storefront import StorefrontConfig, StorefrontDomain
from app.models.website import DEPLOYMENT_NOT_DEPLOYED, WebsitePackage, WebsiteVersion
from app.models.website_publish import WebsiteBuild, WebsiteBuildEnv, WebsiteFile

router = APIRouter(prefix="/api/superadmin/clients/{client_id:int}/website", tags=["website-manager"])

MAX_STORED_VERSIONS = 30        # validated versions kept per client (delete an old one to upload more)
MAX_KEPT_REJECTED = 20          # refused uploads kept for the report; older ones are pruned
DEPLOY_NOTE = ("An uploaded static site goes live only after it is built (worker), PUBLISHED and verified. Until then customers see the built-in Website Builder storefront.")
DEPLOY_OFF_NOTE = ("Serving of uploaded sites is switched off on this server (WEBSITE_SERVING_ENABLED is not true). Publishing is recorded but customers still "
                   "see the built-in Website Builder storefront.")


def _client_or_404(db: Session, client_id: int) -> Client:
    c = db.get(Client, client_id) if 0 < client_id < 2**31 else None
    if c is None:
        raise HTTPException(status_code=404, detail="Client not found.")
    return c


def _version_or_404(db: Session, client: Client, vid: int) -> WebsiteVersion:
    v = db.query(WebsiteVersion).filter_by(id=vid, client_id=client.id).first() if 0 < vid < 2**31 else None
    if v is None:
        raise HTTPException(status_code=404, detail="Website version not found.")
    return v


def _log(db: Session, request: Request, admin: SuperAdmin, action: str, client_id: int, details: str) -> None:
    db.add(PlatformAuditLog(actor_type="super_admin", actor_id=admin.id, actor_label=admin.username, action=action,
                            target_client_id=client_id, details=details[:900], ip_address=get_client_ip(request)))


def _report(v: WebsiteVersion) -> dict:
    try:
        data = json.loads(v.report or "{}")
    except ValueError:
        data = {}
    return data if isinstance(data, dict) else {}


def _vdict(v: WebsiteVersion, full: bool = False) -> dict:
    rep = _report(v)
    out = {
        "id": v.id, "version_no": v.version_no, "label": v.label or "", "original_filename": v.original_filename,
        "size_bytes": v.size_bytes, "sha256": v.sha256, "detected_type": v.detected_type, "status": v.status,
        "deployment_status": v.deployment_status, "is_current": bool(v.is_current), "uploaded_by": v.uploaded_by,
        "created_at": v.created_at.isoformat() if v.created_at else None,
        "error_count": len(rep.get("errors") or []), "warning_count": len(rep.get("warnings") or []),
        "file_count": rep.get("file_count", 0),
    }
    info = wz.describe(v.detected_type, rep.get("manifest"))
    out.update({"framework": info.get("framework"), "framework_label": info.get("framework_label"),
                "deployment_type": info.get("deployment_type"), "deployment_label": info.get("deployment_label"),
                "supported": bool(info.get("supported")), "manifest": info})
    if v.detected_type in wz.UNSUPPORTED_TYPES:
        out["unsupported_reason"] = wz.NEXT_MESSAGE
    if full:
        out["report"] = rep
    return out


def _clean_filename(raw: Optional[str]) -> str:
    name = (raw or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
    name = re.sub(r"[^A-Za-z0-9._ -]", "_", name)[:200]
    if not name.lower().endswith(".zip"):
        raise HTTPException(status_code=400, detail="Choose a .zip file.")
    return name


async def _read_body(request: Request, cap: int) -> bytes:
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > cap:
        raise HTTPException(status_code=413, detail=f"The ZIP is larger than {cap // (1024 * 1024)} MB.")
    buf = bytearray()
    async for chunk in request.stream():
        buf += chunk
        if len(buf) > cap:
            raise HTTPException(status_code=413, detail=f"The ZIP is larger than {cap // (1024 * 1024)} MB.")
    return bytes(buf)


def _storefront_context(db: Session, client: Client) -> dict:
    cfg = db.query(StorefrontConfig).filter_by(client_id=client.id).first()
    hosts = [h for (h,) in db.query(StorefrontDomain.hostname).filter_by(client_id=client.id, status="active").all()]
    return {"exists": bool(cfg), "status": cfg.status if cfg else None, "slug": cfg.slug if cfg else None, "active_hostnames": hosts}


def _overview(db: Session, client: Client) -> dict:
    rows = (db.query(WebsiteVersion).filter_by(client_id=client.id)
            .order_by(WebsiteVersion.version_no.desc()).limit(MAX_STORED_VERSIONS + MAX_KEPT_REJECTED).all())
    current = next((v for v in rows if v.is_current), None)
    extras = wp.overview_extras(db, client.id, rows, settings.website_serving_enabled)
    out = {
        "success": True,
        "client": {"id": client.id, "shop_name": client.shop_name, "status": client.status},
        "versions": [{**_vdict(v), **extras["versions"][v.id]} for v in rows],
        "current_version_id": current.id if current else None,
        "deployment": {"available": bool(settings.website_serving_enabled), "note": DEPLOY_NOTE if settings.website_serving_enabled else DEPLOY_OFF_NOTE},
        "publication": extras["publication"], "history": extras["history"],
        "storefront": _storefront_context(db, client),
        "limits": {"max_zip_mb": wz.MAX_ZIP_BYTES // (1024 * 1024), "max_files": wz.MAX_FILES,
                   "max_unpacked_mb": wz.MAX_TOTAL_UNCOMPRESSED // (1024 * 1024), "max_stored_versions": MAX_STORED_VERSIONS},
        "supported_formats": ["React + Vite (source project: built on the server, the output folder is published as a static React application)",
                              "Plain HTML / CSS / JavaScript (published as a static website)",
                              "Built static output (index.html + assets, e.g. a Vite dist/ folder)"],
        "unsupported_formats": ["Next.js (SSR, static export, App Router or Pages Router)"],
        "unsupported_message": wz.NEXT_MESSAGE,
        "last_successful_build": extras["last_successful_build"],
        "env": _env_state(db, client),
    }
    return out


def _env_state(db: Session, client: Client) -> dict:
    rows = db.query(WebsiteBuildEnv).filter_by(client_id=client.id).order_by(WebsiteBuildEnv.name).all()
    return {"variables": {r.name: r.value for r in rows}, "max_variables": website_env.MAX_VARS, "note": website_env.PUBLIC_NOTE}


@router.get("/env")
def get_env(client_id: int, admin: SuperAdmin = Depends(require_superadmin), db: Session = Depends(get_db)):
    return {"success": True, **_env_state(db, _client_or_404(db, client_id))}


class EnvBody(BaseModel):
    variables: dict[str, str]


@router.put("/env")
def put_env(client_id: int, body: EnvBody, request: Request, admin: SuperAdmin = Depends(require_superadmin), db: Session = Depends(get_db)):
    client = _client_or_404(db, client_id)
    try:
        if len(body.variables) > website_env.MAX_VARS:
            raise website_env.EnvError(f"At most {website_env.MAX_VARS} variables.")
        new = dict(website_env.check_pair(k, v) for k, v in body.variables.items())
    except website_env.EnvError as e:
        raise HTTPException(status_code=422, detail=str(e))
    old = {r.name: r for r in db.query(WebsiteBuildEnv).filter_by(client_id=client.id).all()}
    for name, row in old.items():
        if name not in new:
            db.delete(row)
    for name, value in new.items():
        if name in old:
            if old[name].value != value:
                old[name].value, old[name].updated_by = value, admin.username
        else:
            db.add(WebsiteBuildEnv(client_id=client.id, name=name, value=value, updated_by=admin.username))
    _log(db, request, admin, "website.build_env_update", client.id, "VITE_* variables now: " + (", ".join(sorted(new)) or "none") + " (values not logged)")
    db.commit()
    return {"success": True, "message": "Saved. Rebuild a version to apply the new values: a published site keeps the values it was built with.",
            **_env_state(db, client)}


@router.get("/versions/{vid:int}/build-log")
def build_log(client_id: int, vid: int, admin: SuperAdmin = Depends(require_superadmin), db: Session = Depends(get_db)):
    client = _client_or_404(db, client_id)
    v = _version_or_404(db, client, vid)
    b = db.query(WebsiteBuild).filter_by(version_id=v.id, client_id=client.id).first()
    if b is None:
        raise HTTPException(status_code=404, detail="This version has not been built yet.")
    return {"success": True, "version_no": v.version_no, "status": b.status, "error": b.error, "log": b.log or "",
            "finished_at": b.finished_at.isoformat() if b.finished_at else None}


@router.get("")
def overview(client_id: int, admin: SuperAdmin = Depends(require_superadmin), db: Session = Depends(get_db)):
    return _overview(db, _client_or_404(db, client_id))


def _store_upload(db: Session, request: Request, admin: SuperAdmin, client: Client, raw: bytes, filename: str, label: str) -> dict:
    """Inspect + persist. Runs in a worker thread (inspection can take a moment). Returns {"version": dict, "accepted": bool}."""
    insp = wz.inspect_zip(raw)
    sha = hashlib.sha256(raw).hexdigest()
    stored = db.query(func.count(WebsiteVersion.id)).filter_by(client_id=client.id, status="validated").scalar() or 0
    if insp.ok and stored >= MAX_STORED_VERSIONS:
        insp.ok = False
        insp.err(f"This client already has {MAX_STORED_VERSIONS} stored versions. Delete an old version first.")
    status = "validated" if insp.ok else "rejected"
    for attempt in (0, 1):
        next_no = (db.query(func.max(WebsiteVersion.version_no)).filter_by(client_id=client.id).scalar() or 0) + 1
        v = WebsiteVersion(client_id=client.id, version_no=next_no, label=label or None, original_filename=filename, size_bytes=len(raw),
                           sha256=sha, detected_type=insp.detected_type if insp.ok else (insp.detected_type or "unknown"),
                           status=status, deployment_status=DEPLOYMENT_NOT_DEPLOYED, is_current=False,
                           report=json.dumps(insp.to_report()), uploaded_by=admin.username)
        db.add(v)
        try:
            db.flush()
            break
        except IntegrityError:
            db.rollback()
            if attempt:
                raise HTTPException(status_code=409, detail="Another upload is in progress. Try again.")
    if insp.ok:
        db.add(WebsitePackage(client_id=client.id, version_id=v.id, data=raw))
    _log(db, request, admin, "website.version_upload" if insp.ok else "website.version_rejected", client.id,
         f"v{v.version_no} {filename} ({len(raw)} bytes, {insp.detected_type}): " + ("accepted" if insp.ok else "; ".join(insp.errors[:3])))
    old = (db.query(WebsiteVersion.id).filter_by(client_id=client.id, status="rejected")
           .order_by(WebsiteVersion.version_no.desc()).offset(MAX_KEPT_REJECTED).all())
    if old:
        db.query(WebsiteVersion).filter(WebsiteVersion.client_id == client.id, WebsiteVersion.id.in_([i for (i,) in old])).delete(synchronize_session=False)
    db.commit()
    db.refresh(v)
    return {"version": _vdict(v, full=True), "accepted": insp.ok, "errors": insp.errors}


@router.post("/versions")
async def upload_version(client_id: int, request: Request, filename: str = "", label: str = "",
                         admin: SuperAdmin = Depends(require_superadmin), db: Session = Depends(get_db)):
    client = _client_or_404(db, client_id)
    name = _clean_filename(filename)
    note = label.strip()[:120]
    raw = await _read_body(request, wz.MAX_ZIP_BYTES)
    if not raw:
        raise HTTPException(status_code=400, detail="The file is empty.")
    out = await run_in_threadpool(_store_upload, db, request, admin, client, raw, name, note)
    if not out["accepted"]:
        # 422 + the stored report: the previous (current) version is untouched.
        return JSONResponse(status_code=422, content={"success": False, "error": "The ZIP was not accepted: " + " ".join(out["errors"][:3]),
                                                       "version": out["version"], "current_version_unchanged": True})
    return {"success": True, "message": f"Version {out['version']['version_no']} uploaded and validated. It is stored only - not deployed.",
            "version": out["version"]}


@router.get("/versions/{vid:int}")
def get_version(client_id: int, vid: int, admin: SuperAdmin = Depends(require_superadmin), db: Session = Depends(get_db)):
    client = _client_or_404(db, client_id)
    return {"success": True, "version": _vdict(_version_or_404(db, client, vid), full=True)}


@router.get("/versions/{vid:int}/download")
def download_version(client_id: int, vid: int, request: Request, admin: SuperAdmin = Depends(require_superadmin), db: Session = Depends(get_db)):
    client = _client_or_404(db, client_id)
    v = _version_or_404(db, client, vid)
    pkg = db.query(WebsitePackage).filter_by(version_id=v.id, client_id=client.id).first() if v.status == "validated" else None
    if pkg is None:
        raise HTTPException(status_code=404, detail="No stored ZIP for this version.")
    _log(db, request, admin, "website.version_download", client.id, f"v{v.version_no} {v.original_filename}")
    db.commit()
    fname = f"client{client.id}-v{v.version_no}.zip"
    return Response(content=bytes(pkg.data), media_type="application/zip",
                    headers={"Content-Disposition": f'attachment; filename="{fname}"', "Cache-Control": "no-store"})


@router.post("/versions/{vid:int}/select")
def select_version(client_id: int, vid: int, request: Request, admin: SuperAdmin = Depends(require_superadmin), db: Session = Depends(get_db)):
    client = _client_or_404(db, client_id)
    v = _version_or_404(db, client, vid)
    if v.status != "validated":
        raise HTTPException(status_code=409, detail="Only a validated version can be selected.")
    db.query(WebsiteVersion).filter(WebsiteVersion.client_id == client.id, WebsiteVersion.id != v.id).update({"is_current": False}, synchronize_session=False)
    v.is_current = True
    _log(db, request, admin, "website.version_select", client.id, f"v{v.version_no} selected (not deployed)")
    db.commit()
    live = wp.live_version_id(db, client.id) == v.id
    return {"success": True, "message": f"Version {v.version_no} recorded as the current design version. " + ("It is the published version." if live else "It is NOT deployed - publishing is a separate step."),
            "version": _vdict(v)}


@router.delete("/versions/{vid:int}")
def delete_version(client_id: int, vid: int, request: Request, admin: SuperAdmin = Depends(require_superadmin), db: Session = Depends(get_db)):
    client = _client_or_404(db, client_id)
    v = _version_or_404(db, client, vid)
    if v.is_current:
        raise HTTPException(status_code=409, detail="This is the current version. Select another version first.")
    if wp.live_version_id(db, client.id) == v.id:
        raise HTTPException(status_code=409, detail="This version is LIVE. Publish another version or unpublish first.")
    no = v.version_no
    db.query(WebsiteFile).filter_by(version_id=v.id, client_id=client.id).delete(synchronize_session=False)
    db.query(WebsiteBuild).filter_by(version_id=v.id, client_id=client.id).delete(synchronize_session=False)
    db.query(WebsitePackage).filter_by(version_id=v.id, client_id=client.id).delete(synchronize_session=False)
    db.delete(v)
    _log(db, request, admin, "website.version_delete", client.id, f"v{no} deleted")
    db.commit()
    return {"success": True, "message": f"Version {no} deleted."}
