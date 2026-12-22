"""Owner backup controls: installed desktop supervisor only, never cloud tenants."""
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.auth import verify_password
from app.database import get_db
from app.desktop.backup import BackupError
from app.desktop.backup_jobs import current, belongs_to_shop
from app.licensing.router import require_owner
from app.models.platform import Client, SuperAdmin, SalesExecutive
from app.core.ratelimit import limiter

router = APIRouter(prefix="/api/desktop-backups", tags=["Backup & Recovery"])


def managed(user=Depends(require_owner), db: Session = Depends(get_db)):
    # A tenant owner must never obtain the full database of a shared installation.
    if db.query(Client.id).count() != 1 or db.query(SuperAdmin.id).first() or db.query(SalesExecutive.id).first():
        raise HTTPException(403, "Full recovery requires a dedicated shop installation. Contact installation administration.")
    runner = current()
    if runner is None:
        raise HTTPException(503, "Backup controls require the installed desktop service. Start Mediverse from its desktop shortcut.")
    return runner


class JobRequest(BaseModel):
    type: str = Field(pattern="^(backup|drill)$")
    backup_id: str | None = Field(default=None, max_length=200)


class PasswordRequest(BaseModel):
    password: str = Field(min_length=1, max_length=1024)


class RestoreRequest(PasswordRequest):
    backup_id: str = Field(max_length=200)
    confirmation: str = Field(max_length=240)


class DestinationRequest(PasswordRequest):
    destination_id: str = Field(max_length=80)


def reauthenticate(password, user):
    if not verify_password(password, user.password_hash):
        raise HTTPException(403, "Incorrect owner password.")


def invoke(function, *args):
    try:
        return function(*args)
    except BackupError as exc:
        raise HTTPException(409, str(exc)) from None


def own_point(runner, backup_id, user):
    info = invoke(runner.resolve, backup_id)
    if not belongs_to_shop(info, user.client.client_code):
        raise HTTPException(403, "This recovery point is empty, shared, legacy-unclassified or belongs to another shop. Installation administration must review it.")
    return info


@router.get("/status")
def status(user=Depends(require_owner), runner=Depends(managed)):
    return runner.status(user.client.client_code)


@router.get("")
def history(user=Depends(require_owner), runner=Depends(managed)):
    return {"backups": runner.history(user.client.client_code)}


@router.post("/jobs", status_code=202)
def submit(body: JobRequest, user=Depends(require_owner), runner=Depends(managed)):
    if body.type == "drill":
        own_point(runner, body.backup_id, user)
    return invoke(runner.submit, body.type, body.backup_id)


@router.get("/jobs/{job_id}")
def job(job_id: str, runner=Depends(managed)):
    for value in runner.jobs():
        if value.get("id") == job_id:
            return value
    raise HTTPException(404, "Job not found.")


@router.get("/destinations")
def destinations(runner=Depends(managed)):
    from app.desktop.backup_jobs import removable_destinations
    return {"destinations": [{"id": d["id"], "label": d["label"]} for d in removable_destinations()]}


@router.post("/destination")
@limiter.limit("3/minute")
def destination(request: Request, body: DestinationRequest, user=Depends(require_owner), runner=Depends(managed)):
    reauthenticate(body.password, user)
    invoke(runner.select_destination, body.destination_id)
    return {"success": True}


@router.post("/recovery-key")
@limiter.limit("3/minute")
def recovery_key(request: Request, body: PasswordRequest, user=Depends(require_owner), runner=Depends(managed)):
    reauthenticate(body.password, user)
    from fastapi.responses import JSONResponse
    return JSONResponse({"key": invoke(runner.initialize_key), "instruction": "Save this key outside this PC. It is required to open portable backups and will not be displayed again."}, headers={"Cache-Control": "no-store"})


@router.get("/{backup_id}/portable")
def portable_download(backup_id: str, user=Depends(require_owner), runner=Depends(managed)):
    from fastapi.responses import FileResponse
    info = own_point(runner, backup_id, user)
    bundle = info.file.with_suffix(".mvrecovery")
    if not bundle.is_file() or bundle.is_symlink():
        raise HTTPException(404, "Portable bundle is not available for this recovery point.")
    return FileResponse(bundle, filename=bundle.name, media_type="application/octet-stream", headers={"Cache-Control": "no-store"})


@router.post("/restore-preview")
def restore_preview(body: RestoreRequest, user=Depends(require_owner), runner=Depends(managed)):
    reauthenticate(body.password, user)
    info = own_point(runner, body.backup_id, user)
    invoke(runner.check_compatibility, info)
    problems = runner.service.verify_backup(info.file)
    if problems or not info.inventory:
        raise HTTPException(409, "A fully inventoried verified backup is required; legacy recovery needs support.")
    return {"backup_id": body.backup_id, "created_utc": info.created_utc, "revision": info.alembic_revision, "app_version": info.app_version, "shop_name": info.shops[0].get("name"),
            "tables": len(info.inventory["tables"]), "confirmation": "RESTORE " + body.backup_id,
            "warning": "All current shop data will be replaced by this recovery point. Work after this time will be lost. All LAN counters disconnect during recovery; previous database is retained."}


@router.post("/restore", status_code=202)
@limiter.limit("3/minute")
def restore(request: Request, body: RestoreRequest, user=Depends(require_owner), runner=Depends(managed)):
    reauthenticate(body.password, user)
    if body.confirmation != "RESTORE " + body.backup_id:
        raise HTTPException(400, "Type the exact restore confirmation from the preview.")
    own_point(runner, body.backup_id, user)
    return invoke(runner.submit, "restore", body.backup_id)


class MaintenanceMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        runner = current()
        if scope["type"] == "http" and runner and runner.maintenance and scope.get("method") in ("POST", "PUT", "PATCH", "DELETE") and scope.get("path") not in ("/api/auth/login", "/api/auth/logout"):
            from starlette.responses import JSONResponse
            await JSONResponse({"success": False, "error": "Recovery maintenance: billing is paused. Check Backup & Recovery or contact support."}, status_code=503)(scope, receive, send)
            return
        await self.app(scope, receive, send)
