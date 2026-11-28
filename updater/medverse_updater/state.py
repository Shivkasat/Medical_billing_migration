"""Update log (JSON lines), the 'last update result' file the Medverse app shows, and a lock so two updaters never run together.
Everything lives in <home>\\updates\\ : the updater writes nowhere else in ProgramData."""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

LAST_RESULT = "last_update_result.json"
LOG_NAME = "update.log"
LOCK_NAME = "update.lock"
STALE_LOCK_SECONDS = 6 * 3600


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Busy(Exception):
    pass


class UpdateLog:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def event(self, name: str, **fields) -> None:
        line = json.dumps({"ts": now_iso(), "event": name, **fields}, sort_keys=True, default=str)
        with open(self.path, "a", encoding="utf-8") as fh:
            fh.write(line + "\n"); fh.flush(); os.fsync(fh.fileno())


def write_result(updates_dir: Path, result: dict) -> Path:
    updates_dir = Path(updates_dir); updates_dir.mkdir(parents=True, exist_ok=True)
    target = updates_dir / LAST_RESULT
    tmp = updates_dir / (LAST_RESULT + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(result, fh, indent=2, sort_keys=True); fh.flush(); os.fsync(fh.fileno())
    os.replace(tmp, target)
    return target


class UpdateLock:
    def __init__(self, path: Path, clock=time.time):
        self.path, self._clock = Path(path), clock
        self._held = False

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        for _ in range(2):
            try:
                fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            except FileExistsError:
                try:
                    age = self._clock() - self.path.stat().st_mtime
                except OSError:
                    continue
                if age < STALE_LOCK_SECONDS:
                    raise Busy("another update is running (or one was interrupted less than 6 hours ago)")
                self.path.unlink(missing_ok=True)       # a crashed run from long ago
                continue
            with os.fdopen(fd, "w") as fh:
                fh.write(f"{os.getpid()} {now_iso()}\n")
            self._held = True
            return self
        raise Busy("could not take the update lock")

    def __exit__(self, *exc):
        if self._held:
            self.path.unlink(missing_ok=True)
        return False
