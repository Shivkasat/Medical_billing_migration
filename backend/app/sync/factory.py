"""Installs the sync agent into the app. Called by create_app in mode `sync` ONLY (cloud, single, lan_server and lan_client never import this package)."""
from __future__ import annotations

import logging
import asyncio
import os
from contextlib import asynccontextmanager

from pathlib import Path

from pydantic import BaseModel, Field

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.database import get_db
from app.licensing.router import require_owner, require_user
from app.sync import capture
from app.sync.agent import Intervals, SyncAgent, TokenCache
from app.sync.status import status as build_status
from app.sync.transport import HttpTransport, TransportError
from app.version import app_version

log = logging.getLogger("medverse.sync")
router = APIRouter(prefix="/api/sync", tags=["sync (desktop, sync mode)"])


@router.get("/status")
def sync_status(request: Request, user=Depends(require_user), db: Session = Depends(get_db)):
    agent = getattr(request.app.state, "sync_agent", None)
    thread = getattr(request.app.state, "sync_thread", None)
    return build_status(db, agent_running=bool(thread and thread.is_alive()))


# ───────────────────────── S5d: owner API (the screens come in S5e). Every route here needs the shop OWNER; nothing changes data without an explicit call ─────────────────────────
def _agent(request: Request):
    return request.app.state.sync_ensure()


def _pairing_file():
    from app import runtime
    return runtime.resolve_paths().config / "sync_pairing.code"


def _backup_service(request: Request):
    """Mandatory prejoin safety: the installed desktop reuses managed BackupService.
    SQLite protocol/development fixtures retain their sqlite3 backup adapter.
    Without a managed PostgreSQL service the join fails before publishing work.
    """
    from app.config import settings
    from app.database import engine
    from app.sync import onboarding as OB
    folder = Path(os.environ.get("MEDVERSE_HOME") or ".") / "backups" / "prejoin"
    url = str(settings.database_url or "")
    if url.startswith("sqlite"):
        return OB.SqliteBackup(engine, folder)
    from app.desktop.backup_jobs import current
    managed = current()
    if managed is None:
        return None  # No unmanaged second PostgreSQL backup engine on desktop.
    class ManagedBackup:
        def backup(self, label="prejoin"):
            try:
                info = managed.service.create_backup("prejoin")
                return {"path": str(info.file), "sha256": info.sha256, "bytes": info.size_bytes,
                        "counts": info.row_counts, "kind": "managed-postgresql"}
            except Exception as exc:
                log.exception("Managed prejoin backup failed")
                raise OB.OnboardingError("Managed prejoin backup failed; join was not started.") from exc
        def restore(self, info):
            raise OB.OnboardingError("Use Settings > Backup & Recovery to preview and restore the prejoin backup with owner reauthentication.")
    return ManagedBackup()


def _onboarding(request: Request):
    from app.sync import onboarding as OB
    key = "sync_onboarding"
    if not hasattr(request.app.state, key):
        setattr(request.app.state, key, OB.Onboarding(request.app.state.sync_agent.sf if hasattr(request.app.state, "sync_agent") else _agent(request).sf, _agent(request),
                                                       pairing_file=_pairing_file(), backup=_backup_service(request)))
    return getattr(request.app.state, key)


def _err(exc: Exception, code: int = 409):
    raise HTTPException(status_code=code, detail=str(exc))


@router.get("/onboarding")
def onboarding_info(request: Request, user=Depends(require_owner)):
    return _onboarding(request).info()


class PairingBody(BaseModel):
    code: str = Field(min_length=6, max_length=64, repr=False)


@router.post("/pairing")
def save_pairing(body: PairingBody, request: Request, user=Depends(require_owner)):
    from app import runtime
    from app.desktop.installer_tool import _atomic_write
    if any(c.isspace() for c in body.code):
        raise HTTPException(status_code=422, detail="Pairing code must not contain spaces.")
    agent = _agent(request)
    with agent.lock:
        if _onboarding(request).state() not in (None, "unpaired", "paired"):
            raise HTTPException(status_code=409, detail="This PC has already registered. Use recovery for an existing device.")
        path = runtime.resolve_paths().config / "sync_pairing.code"
        try:
            _atomic_write(path, body.code + "\n", 0o600)
        except OSError:
            raise HTTPException(status_code=503, detail="Pairing code could not be saved. Check folder permissions and retry.") from None
        return {"success": True}


@router.post("/onboarding/start")
def onboarding_start(request: Request, user=Depends(require_owner)):
    from app.sync import onboarding as OB
    try:
        return {"state": _onboarding(request).start()}
    except OB.OnboardingError as exc:
        _err(exc)


@router.post("/onboarding/run")
def onboarding_run(request: Request, user=Depends(require_owner)):
    from app.sync import onboarding as OB
    ob = _onboarding(request)
    try:
        st = ob.run()
    except OB.OnboardingError as exc:
        _err(exc)
    return {"state": st, "reason": ob.reason, **ob.info()}


@router.post("/onboarding/rollback")
def onboarding_rollback(request: Request, user=Depends(require_owner)):
    from app.sync import onboarding as OB
    try:
        return _onboarding(request).rollback()
    except OB.OnboardingError as exc:
        _err(exc)


@router.get("/merge")
def merge_report(request: Request, user=Depends(require_owner), db: Session = Depends(get_db)):
    from app.sync import merge
    return merge.describe(merge.current(db)) or {"state": None}


@router.post("/merge/{merge_id}/approve")
def merge_approve(merge_id: int, request: Request, user=Depends(require_owner), db: Session = Depends(get_db)):
    from app.sync import merge
    try:
        row = merge.approve(db, merge_id, user.name or "owner")
        db.commit()
    except merge.MergeError as exc:
        _err(exc)
    return {"id": row.id, "state": row.state, "approved_by": row.approved_by}


@router.post("/merge/{merge_id}/cancel")
def merge_cancel(merge_id: int, request: Request, user=Depends(require_owner), db: Session = Depends(get_db)):
    from app.sync import merge
    try:
        row = merge.cancel(db, merge_id, user.name or "owner")
        db.commit()
    except merge.MergeError as exc:
        _err(exc)
    return {"id": row.id, "state": row.state}


@router.post("/recovery/assess")
def recovery_assess(request: Request, user=Depends(require_owner), db: Session = Depends(get_db)):
    from app.sync import recovery
    out = recovery.assess(db)
    db.commit()
    return out


@router.post("/recovery/verify")
def recovery_verify(request: Request, user=Depends(require_owner)):
    from app.sync import recovery
    a = _agent(request)
    try:
        return recovery.verify_exact(a, a.sf)
    except recovery.RecoveryError as exc:
        _err(exc)


@router.post("/recovery/confirm")
def recovery_confirm(request: Request, user=Depends(require_owner)):
    from app.sync import recovery
    a = _agent(request)
    try:
        return recovery.confirm(a, a.sf, user.name or "owner")
    except recovery.RecoveryError as exc:
        _err(exc)


@router.post("/recovery/identity")
def recovery_identity(request: Request, body: dict = Body(...), user=Depends(require_owner)):
    from app.sync import recovery
    a = _agent(request)
    try:
        return recovery.recover_identity(a, a.sf, str(body.get("device_id") or ""), user.name or "owner")
    except recovery.RecoveryError as exc:
        _err(exc)


@router.post("/recovery/server-restore")
def recovery_server_restore(request: Request, user=Depends(require_owner)):
    from app.sync import recovery
    a = _agent(request)
    try:
        return recovery.rewind_after_server_restore(a, a.sf, user.name or "owner")
    except recovery.RecoveryError as exc:
        _err(exc)


@router.post("/consistency/sweep")
def consistency_sweep(request: Request, user=Depends(require_owner), db: Session = Depends(get_db)):
    from app.sync import consistency
    out = consistency.sweep(db, _agent(request)._client_id(db))
    db.commit()
    return out


@router.post("/consistency/ledger-check")
def consistency_ledger(request: Request, fix: bool = False, user=Depends(require_owner), db: Session = Depends(get_db)):
    from app.sync import consistency
    out = consistency.ledger_check(db, _agent(request)._client_id(db), fix=fix)
    db.commit()
    return out


@router.post("/consistency/repair")
def consistency_repair(request: Request, user=Depends(require_owner), db: Session = Depends(get_db)):
    from app.sync import consistency
    out = consistency.repair_parked(db, _agent(request)._client_id(db))
    db.commit()
    return out


@router.get("/consistency/duplicates")
def consistency_duplicates(request: Request, user=Depends(require_owner), db: Session = Depends(get_db)):
    from app.sync import consistency
    return consistency.find_duplicates(db)


# ───────────────────────── S5e: the Sync page ─────────────────────────
@router.get("/conflicts")
def conflicts_list(open_only: bool = True, limit: int = 200, offset: int = 0, user=Depends(require_owner), db: Session = Depends(get_db)):
    from app.sync import ops
    return ops.list_conflicts(db, open_only=open_only, limit=limit, offset=offset)


@router.post("/conflicts/{conflict_id}/acknowledge")
def conflicts_ack(conflict_id: int, user=Depends(require_owner), db: Session = Depends(get_db)):
    from app.sync import ops
    try:
        out = ops.acknowledge_conflict(db, conflict_id, user.name or "owner")
    except ops.OpsError as exc:
        _err(exc, 404)
    db.commit()
    return out


@router.get('/conflicts/{conflict_id}/document')
def conflict_document(conflict_id: int, user=Depends(require_owner), db: Session = Depends(get_db)):
    from app.sync import ops
    try:
        return ops.review_document(db, conflict_id, user.client_id)
    except ops.OpsError as exc:
        _err(exc, 404)


@router.get("/failed")
def failed_list(user=Depends(require_owner), db: Session = Depends(get_db)):
    from app.sync import ops
    return ops.failed_events(db)


@router.post("/retry-failed")
def failed_retry(user=Depends(require_owner), db: Session = Depends(get_db)):
    from app.sync import ops
    out = ops.retry_failed(db)
    db.commit()
    return out


@router.post("/now")
def sync_now(request: Request, user=Depends(require_owner)):
    """One full cycle now (register if needed, push, pull, retry, upload conflicts, heartbeat). Runs under the agent's lock: never beside the background loop."""
    a = _agent(request)
    out = a.run_cycle()
    return {**out, "last_error": a.last_error}


@router.get("/devices")
def devices_list(request: Request, user=Depends(require_owner)):
    from app.sync import ops
    try:
        return ops.devices(_agent(request))
    except ops.OpsError as exc:
        _err(exc, 502)


@router.post("/integrity")
def integrity_run(request: Request, user=Depends(require_owner)):
    """Compare this device with the cloud (per entity type and the stock ledger). Report only: nothing is fixed here."""
    from app.sync import ops
    try:
        return ops.integrity_check(_agent(request))
    except ops.OpsError as exc:
        _err(exc, 502)


def _intervals(env) -> Intervals:
    def f(name, default):
        try:
            return max(1.0, float(env.get(name) or default))
        except ValueError:
            return default
    try:
        maint = float(env.get("MEDVERSE_SYNC_MAINTENANCE_SECONDS") or 86400)          # 0 = the scheduler is off
    except ValueError:
        maint = 86400.0
    return Intervals(push_seconds=f("MEDVERSE_SYNC_PUSH_SECONDS", 5), pull_seconds=f("MEDVERSE_SYNC_PULL_SECONDS", 15), heartbeat_seconds=f("MEDVERSE_SYNC_HEARTBEAT_SECONDS", 60),
                     maintenance_seconds=max(0.0, maint))


def build_agent(*, settings, session_factory, licence_ensure, environ=None) -> SyncAgent:
    env = os.environ if environ is None else environ
    url = (env.get("MEDVERSE_SYNC_SERVER_URL") or "").strip()

    def provider():
        r = licence_ensure().sync_token()
        return r.token, r.expires_in, r.outcome

    class Lazy:                                    # the transport is built on first use so a missing / bad address is a status, not a crash at start
        _t = None

        def request(self, *a, **kw):
            if self._t is None:
                if not url:
                    raise TransportError("MEDVERSE_SYNC_SERVER_URL is not set")
                self._t = HttpTransport(url, user_agent=f"Medverse-Desktop-Sync/{app_version()}")
            return self._t.request(*a, **kw)

    from app.licensing import localshop
    return SyncAgent(session_factory, Lazy(), TokenCache(provider), app_version=app_version(), label=(env.get("COMPUTERNAME") or "this computer")[:120], intervals=_intervals(env))


def install(app, *, settings, session_factory) -> None:
    app.include_router(router)
    holder: dict = {}

    def ensure() -> SyncAgent:
        if "a" not in holder:
            holder["a"] = build_agent(settings=settings, session_factory=session_factory, licence_ensure=app.state.licence_ensure)
            app.state.sync_agent = holder["a"]
        return holder["a"]

    app.state.sync_ensure = ensure
    original = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(a):
        agent = ensure()
        from app.desktop.backup_jobs import current
        maintenance = current() is not None and current().maintenance
        background = not maintenance and not settings.testing and os.environ.get("MEDVERSE_SYNC_BACKGROUND", "1") != "0"
        if background:
            a.state.sync_thread = agent.start()
        async with original(a) as state:
            try:
                yield state
            finally:
                thread = getattr(a.state, "sync_thread", None)
                if thread is not None and thread.is_alive():
                    agent.stop.set()
                    await asyncio.to_thread(thread.join, 45)
                    if thread.is_alive():
                        # Bounded failure, never an infinite stop. The supervisor's
                        # PostgreSQL fast stop rolls back unfinished transactions.
                        raise RuntimeError("Sync worker did not stop within 45 seconds. See service.log before restarting.")
                holder.pop("a", None)

    app.router.lifespan_context = lifespan
