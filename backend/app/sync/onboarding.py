"""Device onboarding / join state machine (S5d item 1; PLAN: pairing code -> register -> role -> snapshot | pull | guided merge).

States (persisted in sync_state `onboarding_state`; a crash resumes at the saved state, every step is idempotent):

    unpaired -> paired -> registered -> role_decided -> ( snapshot | pulling | holding -> merge_pending -> merging ) -> live

Roles (sync_state `onboarding_role`):
    first_with_data  the store's log is empty and this device has data   -> publish a snapshot
    first_empty      the log is empty and the device has no data          -> live at once
    joiner_empty     the log has events, the device has no data           -> pull everything
    joiner_with_data the log has events and the device has data of its own -> mandatory backup, hold, report, OWNER approval, merge (merge.py)

The pairing code (`config/sync_pairing.code`, written by the installer) is READ here, checked for shape, and the FILE IS DELETED once the device is registered.
It is never logged, never stored and never sent in a URL. The server's trust comes from the signed sync token of the licence, not from this code (see DECISIONS D16).

A MANDATORY pre-join backup is taken before a device that has data does anything else; if it fails or cannot be verified the flow STOPS at `role_decided`
(status says why) - nothing is published, nothing from the server is applied. `rollback` restores that backup.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.sync import SyncInbox, SyncMerge, SyncOutbox
from app.sync import capture, merge, snapshot

STATES = ("unpaired", "paired", "registered", "role_decided", "snapshot", "pulling", "holding", "merge_pending", "merging", "live")
WAITING = {"merge_pending"}                       # waits for a human, not a failure


class OnboardingError(Exception):
    pass


# ───────────────────────── pairing file ─────────────────────────
def read_pairing(path: Path | None) -> str | None:
    if path is None or not Path(path).is_file():
        return None
    code = Path(path).read_text(encoding="utf-8").strip()
    if not (6 <= len(code) <= 64) or any(c.isspace() for c in code):
        raise OnboardingError("The pairing code is not valid (6 to 64 characters, no spaces).")
    return code


# ───────────────────────── backup / restore ─────────────────────────
def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class SqliteBackup:
    """A consistent copy of a SQLite database through the sqlite3 backup API (works while the app is running) and a restore that copies it back."""

    def __init__(self, engine, folder: Path):
        self.engine, self.folder = engine, Path(folder)

    def backup(self, label: str = "prejoin") -> dict:
        self.folder.mkdir(parents=True, exist_ok=True)
        dest = self.folder / f"{label}-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%f')}.sqlite"
        raw = self.engine.raw_connection()
        try:
            src = raw.driver_connection
            out = sqlite3.connect(str(dest))
            try:
                src.backup(out)
            finally:
                out.close()
        finally:
            raw.close()
        return verify_sqlite(dest)

    def restore(self, info: dict) -> None:
        path = Path(info["path"])
        if _sha(path) != info["sha256"]:
            raise OnboardingError("The backup file changed since it was taken; refusing to restore it.")
        raw = self.engine.raw_connection()
        try:
            dst = raw.driver_connection
            src = sqlite3.connect(str(path))
            try:
                src.backup(dst)
            finally:
                src.close()
        finally:
            raw.close()


def verify_sqlite(path: Path) -> dict:
    con = sqlite3.connect(str(path))
    try:
        ok = con.execute("PRAGMA integrity_check").fetchone()[0]
        counts = {t: con.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in ("products", "sales", "customers") if con.execute("SELECT 1 FROM sqlite_master WHERE name=?", (t,)).fetchone()}
    finally:
        con.close()
    if ok != "ok":
        raise OnboardingError(f"The backup failed its integrity check: {ok}")
    return {"path": str(path), "sha256": _sha(path), "bytes": Path(path).stat().st_size, "counts": counts, "kind": "sqlite"}


class PgBackup:
    """pg_dump -Fc / pg_restore --clean --if-exists. `url` is a postgresql:// URL (never logged). The desktop product passes the app's own BackupService instead (backup_fn)."""

    def __init__(self, url: str, pg_bin: str, folder: Path):
        import re
        self.url, self.bin, self.folder = re.sub(r"^postgresql\+\w+://", "postgresql://", str(url)), pg_bin, Path(folder)      # libpq wants the plain scheme

    def _connection(self):
        from sqlalchemy.engine import make_url
        url = make_url(self.url)
        env = dict(os.environ, PGPASSWORD=url.password or "")
        return ["--dbname", url.set(password=None).render_as_string(hide_password=False)], env

    def backup(self, label: str = "prejoin") -> dict:
        self.folder.mkdir(parents=True, exist_ok=True)
        dest = self.folder / f"{label}-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%f')}.dump"
        args, env = self._connection()
        r = subprocess.run([os.path.join(self.bin, "pg_dump"), "-Fc", "-f", str(dest), *args], env=env, capture_output=True, text=True, timeout=3600)
        if r.returncode != 0:
            raise OnboardingError("pg_dump failed: " + r.stderr.strip()[-300:])
        lst = subprocess.run([os.path.join(self.bin, "pg_restore"), "-l", str(dest)], capture_output=True, text=True, timeout=600)
        if lst.returncode != 0 or "TABLE DATA" not in lst.stdout:
            raise OnboardingError("The backup could not be listed back (pg_restore -l failed).")
        return {"path": str(dest), "sha256": _sha(dest), "bytes": dest.stat().st_size, "kind": "pg"}

    def restore(self, info: dict) -> None:
        if _sha(Path(info["path"])) != info["sha256"]:
            raise OnboardingError("The backup file changed since it was taken; refusing to restore it.")
        args, env = self._connection()
        r = subprocess.run([os.path.join(self.bin, "pg_restore"), "--clean", "--if-exists", "--no-owner", *args, info["path"]], env=env, capture_output=True, text=True, timeout=3600)
        if r.returncode not in (0, 1):                 # 1 = warnings only (e.g. a missing object to drop)
            raise OnboardingError("pg_restore failed: " + r.stderr.strip()[-300:])


# ───────────────────────── the machine ─────────────────────────
class Onboarding:
    def __init__(self, sf: Callable[[], Session], agent, *, pairing_file: Path | None = None, backup=None):
        self.sf, self.agent, self.pairing_file, self.backup = sf, agent, (Path(pairing_file) if pairing_file else None), backup
        self.hook: Callable[[str], None] = lambda point: None      # crash-injection points (tests); never set in the product
        self.reason: str | None = None

    # ----- persisted state
    def state(self) -> str | None:
        with self.sf() as db:
            return capture.get_state(db, "onboarding_state")

    def _set(self, db: Session, state: str, **extra) -> None:
        capture.set_state(db, "onboarding_state", state)
        for k, v in extra.items():
            capture.set_state(db, k, v if v is None or isinstance(v, str) else json.dumps(v))
        capture.log_event(db, "info", "onboarding", state)

    def role(self) -> str | None:
        with self.sf() as db:
            return capture.get_state(db, "onboarding_role")

    def start(self) -> str:
        with self.sf() as db:
            cur = capture.get_state(db, "onboarding_state")
            if cur is None:
                if snapshot.done(db):
                    raise OnboardingError("This device has already been through the sync set-up.")
                self._set(db, "unpaired")
                db.commit()
                return "unpaired"
            return cur

    def info(self) -> dict:
        with self.sf() as db:
            m = merge.current(db)
            return {"state": capture.get_state(db, "onboarding_state"), "role": capture.get_state(db, "onboarding_role"), "reason": self.reason,
                    "prejoin_backup": json.loads(capture.get_state(db, "prejoin_backup") or "null"), "merge": None if m is None else {"id": m.id, "state": m.state},
                    "held_events": merge.held_count(db)}

    # ----- one step
    def step(self) -> str | None:
        with self.agent.lock:
            return self._step_locked()

    def _step_locked(self) -> str | None:
        st = self.state()
        if st is None:
            raise OnboardingError("Onboarding has not been started.")
        self.reason = None
        h = getattr(self, "_s_" + st, None)
        if h is None:
            return st
        h()
        return self.state()

    def run(self, max_steps: int = 50) -> str | None:
        """Advance until `live`, a human decision is needed, or something cannot continue now (offline, backup failed ...; `reason` says what)."""
        prev = None
        for _ in range(max_steps):
            cur = self.state()
            if cur in ("live",) or cur in WAITING and not self._merge_decided():
                if cur != "live":
                    self.reason = "waiting for the owner to approve the merge report"
                return cur
            nxt = self.step()
            if nxt == cur and nxt == prev:
                return nxt
            if nxt == cur and self.reason:
                return nxt
            prev = cur
        return self.state()

    def _merge_decided(self) -> bool:
        with self.sf() as db:
            m = merge.current(db)
            return m is not None and m.state in ("approved", "publishing", "cancelled")

    # ----- steps
    def _s_unpaired(self) -> None:
        with self.sf() as db:
            registered = capture.get_state(db, "registered") == str(capture.device_info(db).device_id)
            db.commit()
        try:
            code = read_pairing(self.pairing_file)
        except OnboardingError as exc:
            self.reason = str(exc)
            return
        if code is None and not registered:
            self.reason = "no pairing code found (config/sync_pairing.code)"
            return
        self.hook("after_pairing_read")
        with self.sf() as db:
            self._set(db, "paired")
            db.commit()

    def _s_paired(self) -> None:
        try:
            self.agent.pairing_code = read_pairing(self.pairing_file)       # S5e (R18): offered to the server for this ONE register call (it only checks it when the owner set one)
        except OnboardingError:
            self.agent.pairing_code = None
        if not self.agent.ensure_registered():
            self.reason = self.agent.last_error or "the sync server could not be reached"
            return
        self.hook("after_register_before_state")
        with self.sf() as db:
            self._set(db, "registered")
            db.commit()

    def _s_registered(self) -> None:
        self._consume_pairing_file()
        with self.sf() as db:
            last_seq = int(capture.get_state(db, "register_last_seq", 0) or 0)
            has = snapshot.has_data(db)
            role = ("first_with_data" if has else "first_empty") if last_seq == 0 else ("joiner_with_data" if has else "joiner_empty")
            self.hook("before_role_saved")
            self._set(db, "role_decided", onboarding_role=role)
            db.commit()

    def _consume_pairing_file(self) -> None:
        if self.pairing_file and self.pairing_file.is_file():
            try:
                size = self.pairing_file.stat().st_size
                with open(self.pairing_file, "r+b") as f:             # overwrite, then remove: the code does not stay on the disk
                    f.write(b"\0" * size)
                self.pairing_file.unlink()
            except OSError:
                pass

    def _s_role_decided(self) -> None:
        with self.sf() as db:
            role = capture.get_state(db, "onboarding_role")
            has = snapshot.has_data(db)
            done_backup = capture.get_state(db, "prejoin_backup")
        if has and not done_backup:                                    # MANDATORY for every device that holds data
            if self.backup is None:
                self.reason = "backup_failed: no backup service is configured; nothing is published or applied"
                return
            try:
                self.hook("before_backup")
                info = self.backup.backup("prejoin")
            except OnboardingError as exc:
                self.reason = f"backup_failed: {exc}"
                with self.sf() as db:
                    capture.log_event(db, "error", "prejoin_backup_failed", str(exc)[:300])
                    db.commit()
                return
            except Exception as exc:
                self.reason = f"backup_failed: {type(exc).__name__}"
                return
            with self.sf() as db:
                capture.set_state(db, "prejoin_backup", json.dumps(info))
                db.commit()
            self.hook("after_backup")
        nxt = {"first_with_data": "snapshot", "first_empty": "live", "joiner_empty": "pulling", "joiner_with_data": "holding"}[role]
        with self.sf() as db:
            if nxt == "live":
                capture.set_state(db, "snapshot_done", "skipped: first device, nothing to publish")
            if nxt == "holding":
                cid = self.agent._client_id(db)
                merge.remember_local_caps(db, cid)                       # BEFORE anything from the server is stored
            self._set(db, nxt)
            db.commit()

    def _s_snapshot(self) -> None:
        with self.sf() as db:
            cid = self.agent._client_id(db)
            if not snapshot.done(db):
                snapshot.run(db, cid)
        self.hook("after_snapshot")
        with self.sf() as db:
            self._set(db, "live")
            db.commit()

    def _pull(self, hold: bool) -> bool:
        """Pull the whole log (resumable: the cursor moves in the transaction that stores the page). -> True when finished."""
        for _ in range(100000):
            with self.sf() as db:
                cursor = int(capture.get_state(db, "pull_cursor", 0) or 0)
            reply = self.agent._call("GET", "/v1/events/pull", params={"after": cursor, "limit": 500})
            if reply is None:
                self.reason = self.agent.last_error or "the sync server could not be reached"
                return False
            if reply.status != 200 or not reply.body:
                self.agent._handle_refusal(reply)
                self.reason = self.agent.last_error
                return False
            body = reply.body
            with self.sf() as db:
                cid = self.agent._client_id(db)
                if hold:
                    merge.hold_page(db, cid, body)
                else:
                    from app.sync import apply as apply_mod
                    apply_mod.store_page(db, cid, body["events"])
                    apply_mod.apply_pending(db, cid)
                    capture.set_state(db, "pull_cursor", body["next_cursor"])
                db.commit()
            self.hook("after_pull_page")
            if not body["has_more"]:
                return True
        return False

    def _s_pulling(self) -> None:
        if not self._pull(hold=False):
            return
        with self.sf() as db:
            capture.set_state(db, "snapshot_done", "skipped: joined with no data (pulled)")
            self._set(db, "live")
            db.commit()

    def _s_holding(self) -> None:
        if not self._pull(hold=True):
            return
        with self.sf() as db:
            cid = self.agent._client_id(db)
            pre = json.loads(capture.get_state(db, "prejoin_backup") or "null")
            m = merge.current(db)
            if m is None or m.state not in ("reported", "approved", "publishing"):
                merge.create_report(db, cid, backup_ref=(pre or {}).get("path"))
            self._set(db, "merge_pending")
            db.commit()

    def _s_merge_pending(self) -> None:
        with self.sf() as db:
            m = merge.current(db)
            st = m.state if m else None
            if st in ("approved", "publishing"):
                self._set(db, "merging")
                db.commit()
            elif st == "cancelled":                                       # a cancelled report: build a fresh one from the same held events
                cid = self.agent._client_id(db)
                pre = json.loads(capture.get_state(db, "prejoin_backup") or "null")
                merge.create_report(db, cid, backup_ref=(pre or {}).get("path"))
                db.commit()
            else:
                self.reason = "waiting for the owner to approve the merge report"

    def _s_merging(self) -> None:
        with self.sf() as db:
            m = merge.current(db)
            mid = m.id
        with self.sf() as db:
            merge.execute(db, mid, hook=self.hook)
        with self.sf() as db:
            self._set(db, "live")
            db.commit()

    # ----- owner actions
    def approve_merge(self, by: str) -> dict:
        with self.sf() as db:
            m = merge.current(db)
            if m is None:
                raise merge.MergeError("There is no merge report yet.")
            merge.approve(db, m.id, by)
            db.commit()
            return {"id": m.id, "state": m.state}

    def rollback(self) -> dict:
        """Restore the mandatory pre-join backup (the owner decided the join was wrong). Everything done since is gone; the device is as it was before the join."""
        with self.sf() as db:
            info = json.loads(capture.get_state(db, "prejoin_backup") or "null")
        if not info or self.backup is None:
            raise OnboardingError("There is no pre-join backup to restore.")
        self.backup.restore(info)
        return {"restored": info["path"], "counts": info.get("counts")}
