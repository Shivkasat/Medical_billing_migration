"""'Is it safe to update now?' for the S6b updater (desktop modes only; never registered in the cloud).

The updater (a separate program, `updater/`) asks GET /api/update/safe on the loopback address before it stops the service. The server can only know
what it is doing itself, so the answer is "not safe" while:
  * a mutating request (POST / PUT / PATCH / DELETE: saving a bill, a purchase, a refund ...) is still being handled, or ended less than GRACE_SECONDS ago;
  * the sync agent is inside a cycle (it holds the agent lock: a push or pull batch is half way).
A bill that is only being typed in the browser is not known to the server: the updater therefore also asks the person to confirm.
GET /api/update/last-result gives the shop owner the result of the last update (the file the updater writes under <home>/updates/).
Nothing here changes data."""
from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path
from typing import Callable

from fastapi import APIRouter, Depends, HTTPException, Request

from app.licensing.router import is_loopback, require_owner

MUTATING = frozenset({"POST", "PUT", "PATCH", "DELETE"})
GRACE_SECONDS = 3.0
LAST_RESULT_NAME = "last_update_result.json"
AVAILABLE_NAME = "available.json"      # S6c: written by `medverse_updater check` (never by this app)
AVAILABLE_FIELDS = ("version", "installed_version", "channel", "notes", "released_at", "checked_at")


class ActivityTracker:
    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self._clock = clock
        self._lock = threading.Lock()
        self._in_flight = 0
        self._last_end: float | None = None

    def begin(self) -> None:
        with self._lock:
            self._in_flight += 1

    def end(self) -> None:
        with self._lock:
            self._in_flight = max(0, self._in_flight - 1)
            self._last_end = self._clock()

    def snapshot(self) -> tuple[int, float | None]:
        with self._lock:
            since = None if self._last_end is None else self._clock() - self._last_end
            return self._in_flight, since


class ActivityMiddleware:
    """Pure ASGI (no BaseHTTPMiddleware): counts mutating requests while they run. The update endpoints themselves are not counted."""

    def __init__(self, app, tracker: ActivityTracker):
        self.app, self.tracker = app, tracker

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope.get("method") in MUTATING and not scope.get("path", "").startswith("/api/update/"):
            self.tracker.begin()
            try:
                await self.app(scope, receive, send)
            finally:
                self.tracker.end()
        else:
            await self.app(scope, receive, send)


def reasons_not_safe(tracker: ActivityTracker, agent=None) -> list[str]:
    reasons: list[str] = []
    in_flight, since = tracker.snapshot()
    if in_flight > 0:
        reasons.append("request_in_progress")
    elif since is not None and since < GRACE_SECONDS:
        reasons.append("recent_write")
    if agent is not None and hasattr(agent, "lock"):
        if agent.lock.acquire(blocking=False):      # free: no cycle is running
            agent.lock.release()
        else:
            reasons.append("sync_cycle_running")
    return reasons


router = APIRouter(prefix="/api/update", tags=["update (desktop)"])


@router.get("/safe")
def update_safe(request: Request):
    if not is_loopback(request):                     # only the updater on this PC; a LAN client must never be able to ask (or to learn the shop is busy)
        raise HTTPException(status_code=403, detail="Only this PC can ask.")
    reasons = reasons_not_safe(request.app.state.update_activity, getattr(request.app.state, "sync_agent", None))
    from app.desktop.backup_jobs import current
    jobs = current()
    if jobs and (jobs.maintenance or jobs.lock.locked()):
        reasons.append("backup_or_recovery_in_progress")
    if jobs:
        from app.desktop.svc_files import InstanceLock
        try:
            if InstanceLock(jobs.service.m.s.paths.data / "run" / "backup.lock").is_held_by_someone():
                reasons.append("backup_archive_in_progress")
        except RuntimeError:
            reasons.append("backup_status_unavailable")

    return {"safe": not reasons, "reasons": reasons}


def last_result_path() -> Path:
    from app import runtime
    return runtime.resolve_paths().root / "updates" / LAST_RESULT_NAME


def _version_key(text) -> tuple | None:
    """'1.2' / '1.2.3' / '1.2-beta.1' / '0.0.0-dev' -> sortable key (a release is newer than its own beta); None if it is not a version."""
    m = re.fullmatch(r"(\d+(?:\.\d+){1,2})(?:-([A-Za-z]+)(?:\.(\d+))?)?", str(text or "").strip())
    if not m:
        return None
    nums = [int(x) for x in m.group(1).split(".")]
    nums += [0] * (3 - len(nums))
    rank = 2 if not m.group(2) else (1 if m.group(2).lower() == "rc" else 0)      # release > rc > beta (same order as the release tool); '-dev' sorts lowest
    return (tuple(nums), rank, int(m.group(3) or 0))


def read_available(updates_dir: Path, running_version: str) -> dict | None:
    """What `check` found (updates/available.json), or None. Dropped when it is not NEWER than the running version: after a manual install or an
    update the file may still be on disk until the next check, and a banner for a version that is already running would be wrong."""
    try:
        data = json.loads((updates_dir / AVAILABLE_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    offered, running = _version_key(data.get("version")), _version_key(running_version)
    if offered is None or (running is not None and offered <= running):
        return None
    return {k: data.get(k) for k in AVAILABLE_FIELDS if k in data}


@router.get("/last-result")
def update_last_result(user=Depends(require_owner)):
    from app.version import app_version
    p = last_result_path()
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = None
    # only the fields the screen shows; the updater's log has the rest
    keys = ("state", "from_version", "to_version", "started_at", "finished_at", "message", "rolled_back", "log_file")
    out = {k: data.get(k) for k in keys if k in data} if isinstance(data, dict) else {"state": "none"}
    available = read_available(p.parent, app_version())
    if available:
        out["available"] = available
    return out


def install(app) -> None:
    tracker = ActivityTracker()
    app.state.update_activity = tracker
    app.add_middleware(ActivityMiddleware, tracker=tracker)
    app.include_router(router)
