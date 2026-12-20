"""
Small files shared by the service supervisor and the launcher (local-first step S2c): the status file, the single-instance
file lock and the stop-request file. Standard library + app.runtime only, so a LAN client PC (launcher only, no database
libraries) can import it. No secret is ever written here.
"""
from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from app import runtime
from app.version import app_version

log = logging.getLogger("medverse.service")

STATUS_FILE_NAME = "service_status.json"      # in <logs>: the launcher (a normal user) must be able to read it
LOCK_FILE_NAME = "supervisor.lock"            # in <data>\\run
STOP_FILE_NAME = "stop.request"               # in <data>\\run


def run_dir(paths: runtime.Paths) -> Path:
    return paths.data / "run"


def status_path(paths: runtime.Paths) -> Path:
    return paths.logs / STATUS_FILE_NAME


def stop_request_path(paths: runtime.Paths) -> Path:
    return run_dir(paths) / STOP_FILE_NAME


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class StatusFile:
    """service_status.json: what the launcher shows while the service is not answering yet. Best effort, never raises.
    Holds no secret: only a state word, a message that already went through the PostgreSQL scrubber, pid, version, port."""

    def __init__(self, path: Path, mode: str):
        self.path, self.mode = Path(path), mode
        self.port: Optional[int] = None

    def write(self, state: str, message: str = "", **extra) -> None:
        doc = {"state": state, "message": message[:1000], "pid": os.getpid(), "version": app_version(),
               "mode": self.mode, "port": self.port, "updated_utc": _utc_now(), **extra}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(self.path.name + ".tmp")
            tmp.write_text(json.dumps(doc, indent=1), encoding="utf-8")
            os.replace(tmp, self.path)
        except OSError as exc:
            log.warning("Could not write %s: %s", self.path, exc)

    @staticmethod
    def read(path: Path) -> Optional[dict]:
        try:
            value = json.loads(Path(path).read_text(encoding="utf-8"))
            return value if isinstance(value, dict) else None
        except (OSError, ValueError):
            return None


class InstanceLock:
    """An OS file lock: held while the supervisor lives, released by the OS even after kill -9 (so a restart after a crash
    is never blocked by a stale lock file)."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self._fh = None

    def acquire(self) -> bool:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        try:
            fh = open(self.path, "a+b")
        except OSError as exc:
            raise RuntimeError("The service lock cannot be opened. Run service controls as administrator and check folder permissions.") from exc
        try:
            if os.name == "nt":
                import msvcrt
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            fh.close()
            return False
        self._fh = fh
        return True

    def release(self) -> None:
        if self._fh is None:
            return
        try:
            if os.name == "nt":
                import msvcrt
                self._fh.seek(0)
                msvcrt.locking(self._fh.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(self._fh.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        finally:
            self._fh.close()
            self._fh = None

    def is_held_by_someone(self) -> bool:
        """True when another process holds the lock right now (used by `status` and `stop`)."""
        if self._fh is not None:
            return True
        if not self.path.exists():
            return False
        try:
            # A read-only shared probe works without write permission and never
            # takes the exclusive startup lock. Startup retries fleeting probes.
            with open(self.path, "rb") as fh:
                try:
                    if os.name == "nt":
                        import msvcrt
                        msvcrt.locking(fh.fileno(), msvcrt.LK_NBRLCK, 1)
                        msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
                    else:
                        import fcntl
                        fcntl.flock(fh.fileno(), fcntl.LOCK_SH | fcntl.LOCK_NB)
                        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
                    return False
                except OSError:
                    return True
        except FileNotFoundError:
            return False
        except OSError as exc:
            raise RuntimeError("Service status is unavailable. Run service controls as administrator and check folder permissions.") from exc


def request_stop(paths: runtime.Paths) -> Path:
    """Ask a running supervisor to stop (what the Windows service wrapper's stop command does)."""
    target = stop_request_path(paths)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(_utc_now(), encoding="utf-8")
    return target
