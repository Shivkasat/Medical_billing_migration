"""Private, database-independent backup state and cross-process coordination."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from functools import wraps
import json
import os
from pathlib import Path
import threading
import time
import uuid

from app.desktop.svc_files import InstanceLock

_held = threading.local()


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def read_json(path, default=None):
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else ({} if default is None else default)
    except (OSError, ValueError):
        return {} if default is None else default


def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".part")
    try:
        with temporary.open("x", encoding="utf-8") as out:
            json.dump(value, out, indent=2)
            out.flush()
            os.fsync(out.fileno())
        # Windows readers and antivirus can briefly hold a non-delete-shared
        # handle. Keep publication atomic; retry only the transient denial and
        # never delete the last durable state as a workaround.
        for attempt in range(6):
            try:
                os.replace(temporary, path)
                break
            except PermissionError:
                if attempt == 5:
                    raise
                time.sleep(.05 * (2 ** attempt))
    finally:
        temporary.unlink(missing_ok=True)


@contextmanager
def operation_lock(service):
    from app.desktop.backup import BackupError
    path = service.m.s.paths.data / "run" / "backup.lock"
    key = str(path.absolute())
    held = getattr(_held, "paths", set())
    if key in held:
        yield
        return
    lock = InstanceLock(path)
    if not lock.acquire():
        raise BackupError("Another backup or recovery operation is running. Try again when it finishes.")
    _held.paths = held | {key}
    try:
        yield
    finally:
        _held.paths = held
        lock.release()


def serialized(method):
    @wraps(method)
    def invoke(self, *args, **kwargs):
        with operation_lock(self):
            return method(self, *args, **kwargs)
    return invoke


def recovery_checkpoint(service, job, **fields):
    job.update(fields)
    atomic_json(service.m.s.paths.data / "run" / "backup-jobs" / (job["id"] + ".json"), job)


def invalidate_restored_sessions(service):
    connection = service.m.connect()
    try:
        with connection, connection.cursor() as cursor:
            cursor.execute("UPDATE public.clients SET force_logout_after=CURRENT_TIMESTAMP")
    finally:
        connection.close()


@contextmanager
def offline_recovery(service, kind="restore"):
    """One support-CLI maintenance boundary; refuses a running supervisor."""
    from app.desktop.backup import BackupError
    from app.desktop.svc_files import LOCK_FILE_NAME
    import logging
    guard = InstanceLock(service.m.s.paths.data / "run" / LOCK_FILE_NAME)
    if not guard.acquire():
        raise BackupError("Stop the installed Medverse service before offline recovery.")
    job = {"id": uuid.uuid4().hex, "type": kind, "state": "running", "stage": "preparing", "created_utc": utc_now()}
    try:
        with operation_lock(service):
            try:
                recovery_checkpoint(service, job)
                service.m.ensure_running()
                yield job
                invalidate_restored_sessions(service)
                job["sessions_invalidated"] = True
                recovery_checkpoint(service, job, state="succeeded", stage="completed", completed_utc=utc_now())
                if kind == "restore":
                    for path in (service.m.s.paths.data / "run" / "backup-jobs").glob("*.json"):
                        prior = read_json(path)
                        if prior.get("id") != job["id"] and prior.get("type") in ("restore", "review") and prior.get("state") in ("queued", "running", "failed", "interrupted"):
                            prior.update(state="superseded", resolved_by=job["id"])
                            atomic_json(path, prior)
            except Exception:
                recovery_checkpoint(service, job, state="interrupted", error="Offline recovery did not complete. Review the retained database and safety backup before resuming billing.")
                raise
            finally:
                try:
                    service.m.stop()
                except Exception:
                    logging.getLogger("medverse.backup").exception("PostgreSQL cleanup after offline recovery failed")
    finally:
        guard.release()
