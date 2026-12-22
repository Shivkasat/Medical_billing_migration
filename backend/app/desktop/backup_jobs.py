"""One managed runner for desktop scheduling, owner jobs and recovery status."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
import threading
import uuid
import time
import tempfile
import os

from app.desktop.backup import BackupError
from app.desktop.backup_state import atomic_json, read_json, utc_now, operation_lock
from app.desktop.recovery_bundle import create_bundle, copy_verified, new_key, unpack_bundle

_controller = None


def removable_destinations():
    """Approved removable volumes, discovered on the server rather than browser paths."""
    if os.name != "nt":
        return []
    import ctypes
    from ctypes import wintypes as W
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetDriveTypeW.argtypes = [W.LPCWSTR]
    kernel.GetVolumeInformationW.argtypes = [W.LPCWSTR, W.LPWSTR, W.DWORD, ctypes.POINTER(W.DWORD), W.LPVOID, W.LPVOID, W.LPWSTR, W.DWORD]
    result = []
    drives = kernel.GetLogicalDrives()
    for index in range(26):
        root = f"{chr(65 + index)}:\\"
        serial = W.DWORD()
        if drives & (1 << index) and kernel.GetDriveTypeW(root) == 2 and kernel.GetVolumeInformationW(root, None, 0, ctypes.byref(serial), None, None, None, 0):
            result.append({"id": f"{chr(65 + index)}-{serial.value}", "label": f"Removable drive {chr(65 + index)}:", "path": str(Path(root) / "MediverseBackups")})
    return result


def current():
    return _controller


def belongs_to_shop(info, code):
    return bool(code) and len(info.shops) == 1 and info.shops[0].get("code") == code


class BackupJobs:
    def __init__(self, service):
        self.service = service
        self.directory = service.m.s.paths.data / "run" / "backup-jobs"
        self.directory.mkdir(parents=True, exist_ok=True)
        self.settings_file = service.m.s.paths.config / "backup-settings.json"
        self.key_file = service.m.s.paths.config / "backup-recovery-key.json"
        self.lock = threading.Lock()
        self.thread = None
        self.restore_request = None
        self.maintenance = False
        for path in self.directory.glob("*.json"):
            job = read_json(path)
            if job.get("type") in ("restore", "review") and job.get("state") in ("queued", "running", "failed", "interrupted"):
                self.maintenance = True
            if job.get("state") in ("queued", "running"):
                job.update(state="interrupted", error="The service restarted before this job completed. Retry backup; review interrupted recovery before billing.")
                atomic_json(path, job)
                if job.get("type") in ("restore", "review"):
                    self.maintenance = True

    def register(self):
        global _controller
        _controller = self
        return self

    def jobs(self):
        return sorted([j for p in self.directory.glob("*.json") if (j := read_json(p)).get("id")], key=lambda j: j.get("created_utc", ""), reverse=True)

    def write(self, job):
        atomic_json(self.directory / (job["id"] + ".json"), job)
        # Keep interrupted recovery evidence; bound ordinary job history.
        for old in self.jobs()[100:]:
            if old.get("type") != "restore" and old.get("state") not in ("running", "queued"):
                (self.directory / (old["id"] + ".json")).unlink(missing_ok=True)

    def status(self, shop_code=None):
        state = read_json(self.service.m.s.paths.data / "run" / "backup-status.json")
        if shop_code:
            own = next((b for b in reversed(self.service.list_backups()) if belongs_to_shop(b, shop_code)), None)
            if own is None:
                state.update(last_success=None, last_verified=None, backup=None)
            else:
                state.update(last_success=own.created_utc, last_verified=own.archive_verified_utc, backup=own.file.name)
        success = state.get("last_success")
        due, overdue = None, True
        if success:
            try:
                value = datetime.fromisoformat(success)
                due = (value + timedelta(hours=24)).isoformat()
                age = datetime.now(timezone.utc) - value
                overdue = age < timedelta(0) or age >= timedelta(hours=24, minutes=30)
            except (ValueError, TypeError):
                pass
        settings = read_json(self.settings_file)
        external = read_json(self.directory / "external-state.json")
        if state.get("backup") and external.get("file") != Path(state["backup"]).with_suffix(".mvrecovery").name and settings.get("external_directory"):
            external = {"state": "pending", "last_verified": external.get("at")}
        # Never return recovery material, hashes, SQL or file system credentials.
        return {**state, "automatic": True, "next_due": due, "overdue": overdue,
                "portable_enabled": self.key_file.is_file(), "external_configured": bool(settings.get("external_directory")),
                "external": external, "maintenance": self.maintenance, "busy": self.lock.locked(),
                "portable": read_json(self.directory / "portable-state.json"),
                "storage_bytes": sum(p.stat().st_size for p in self.service.dir.glob("*") if p.is_file()),
                "manual_limit": 20,
                "incomplete_backups": max(0, len(list(self.service.dir.glob("medverse_*.dump"))) - len(self.service.list_backups())),
                "jobs": [j for j in self.jobs() if j.get("id")][:20]}

    def initialize_key(self):
        with operation_lock(self.service):
            if self.key_file.exists():
                raise BackupError("A recovery key already exists. Use the separately saved copy; it is never rotated silently.")
            key = new_key()
            atomic_json(self.key_file, {"key": key})
            return key

    def select_destination(self, destination_id):
        selected = next((d for d in removable_destinations() if d["id"] == destination_id), None)
        if not selected:
            raise BackupError("Selected removable drive is not available. Refresh the drive list.")
        directory = Path(selected["path"])
        if directory.is_symlink():
            raise BackupError("Linked backup destinations are not accepted.")
        directory.mkdir(exist_ok=True)
        probe = directory / (".mediverse-probe-" + uuid.uuid4().hex)
        try:
            probe.write_bytes(b"Mediverse service destination test")
            if probe.read_bytes() != b"Mediverse service destination test":
                raise BackupError("Drive read-back probe failed.")
        finally:
            probe.unlink(missing_ok=True)
        with operation_lock(self.service):
            atomic_json(self.settings_file, {"external_directory": str(directory), "volume_id": selected["id"]})

    def history(self, shop_code=None):
        result = []
        drills = {}
        for job in self.jobs():
            if job.get("type") == "drill" and job.get("state") == "succeeded":
                drills.setdefault(job.get("backup_id"), job.get("completed_utc"))
        for info in reversed(self.service.list_backups()):
            if shop_code and not belongs_to_shop(info, shop_code):
                continue
            # History is metadata only, not an expensive archive scan in HTTP.
            # Restore/drill always recompute checksums and inspect the archive.
            verified = bool(info.archive_verified_utc and info.file.stat().st_size == info.size_bytes)
            result.append({"id": info.file.stem, "created_utc": info.created_utc, "reason": info.reason,
                           "size_bytes": info.size_bytes, "verified": verified, "verified_utc": info.archive_verified_utc,
                           "coverage": "catalog-and-content" if info.inventory else "legacy-counts-only",
                           "drill_verified_utc": drills.get(info.file.stem),
                           "portable": info.file.with_suffix(".mvrecovery").is_file(), "revision": info.alembic_revision})
        return result

    def resolve(self, backup_id):
        # Opaque ID lookup only: browser input is never interpreted as a path.
        for info in self.service.list_backups():
            if info.file.stem == backup_id:
                return info
        raise BackupError("Backup not found.")

    def check_compatibility(self, info):
        from app.desktop.migrate import alembic_config, revision_checker
        known = revision_checker(alembic_config(self.service.m.database_url()))
        if not known(info.alembic_revision):
            raise BackupError("This release does not support the backup schema. Use the matching or newer supported installer.")

    def _portable(self, info):
        saved = read_json(self.key_file)
        if not saved.get("key"):
            return
        bundle = info.file.with_suffix(".mvrecovery")
        if not bundle.exists():
            try:
                bundle = create_bundle(self.service, info, saved["key"])
                atomic_json(self.directory / "portable-state.json", {"state": "verified", "file": bundle.name, "at": utc_now()})
            except Exception:
                atomic_json(self.directory / "portable-state.json", {"state": "failed", "file": bundle.name, "at": utc_now(), "error": "Portable recovery inventory or encryption verification failed. Local database backup retained; check support logs."})
                raise
        else:
            with tempfile.TemporaryDirectory(prefix="bundle-check-", dir=self.service.dir) as work:
                manifest = unpack_bundle(bundle, saved["key"], Path(work) / "verified")
                if manifest["files"]["database.dump"]["sha256"] != info.sha256:
                    raise BackupError("Portable bundle does not match its database recovery point.")
        settings = read_json(self.settings_file)
        destination = settings.get("external_directory")
        if destination:
            try:
                if settings.get("volume_id") and not any(d["id"] == settings["volume_id"] for d in removable_destinations()):
                    raise BackupError("Configured backup volume is disconnected or has changed.")
                result = copy_verified(bundle, Path(destination))
            except (OSError, BackupError):
                result = {"state": "pending", "file": bundle.name, "at": utc_now(), "error": "External drive unavailable or copy verification failed; local backup is retained."}
            atomic_json(self.directory / "external-state.json", result)

    def backup_if_due(self, max_age_hours=24):
        if self.maintenance or not self.lock.acquire(blocking=False):
            return None
        try:
            info, drill = self._scheduled_pass(max_age_hours)
        finally:
            self.lock.release()
        if drill:
            try:
                self.submit("drill", drill)
            except BackupError:
                pass  # An owner job won the race; quiet-window drill retries later.
        return info

    def _scheduled_pass(self, max_age_hours):
        # Called by the existing BackupScheduler; same OS lock as all support CLI,
        # migration and owner jobs. Copy retry does not delay local backups.
        with operation_lock(self.service):
            candidates = self.service.list_backups()
            connection = self.service.m.connect()
            try:
                with connection.cursor() as cursor:
                    cursor.execute("SELECT client_code FROM public.clients ORDER BY client_code")
                    current_codes = [row[0] for row in cursor.fetchall()]
            finally:
                connection.close()
            latest_codes = sorted((shop.get("code") for shop in candidates[-1].shops), key=lambda value: (value is None, value or "")) if candidates else None
            weekly = next((b for b in reversed(candidates) if b.reason == "weekly"), None)
            weekly_age = datetime.now(timezone.utc) - datetime.fromisoformat(weekly.created_utc) if weekly else None
            weekly_due = time.localtime().tm_hour == 3 and (weekly_age is None or weekly_age < timedelta(0) or weekly_age >= timedelta(days=7))
            if weekly_due:
                info = self.service.create_backup("weekly")
                self.service.apply_retention()
            elif candidates and latest_codes != current_codes:
                # First activation (or an explicitly changed installation) needs
                # its own snapshot; a pre-activation empty dump is not protection.
                info = self.service.create_backup("scheduled")
                self.service.apply_retention()
            else:
                info = self.service.backup_if_due(max_age_hours)
            candidates = self.service.list_backups()
            if info or candidates:
                self._portable(info or candidates[-1])
        # Quiet-window weekly drill; never run expensive restore tests every day.
        last = next((j for j in self.jobs() if j.get("type") == "drill" and j.get("state") == "succeeded"), None)
        stale = not last or datetime.now(timezone.utc) - datetime.fromisoformat(last["completed_utc"]) >= timedelta(days=7)
        drill = candidates[-1].file.stem if candidates and stale and time.localtime().tm_hour == 3 and not self.maintenance else None
        return info, drill

    def submit(self, kind, backup_id=None):
        if kind not in ("backup", "drill", "restore"):
            raise BackupError("Unsupported backup job.")
        if self.maintenance or not self.lock.acquire(blocking=False):
            raise BackupError("Another backup/recovery job needs to finish first.")
        job = {"id": uuid.uuid4().hex, "type": kind, "backup_id": backup_id, "state": "queued", "created_utc": utc_now()}
        try:
            if kind == "backup" and sum(b.reason == "manual" for b in self.service.list_backups()) >= 20:
                raise BackupError("The 20 manual-backup limit is reached. Ask installation administration to review old recovery points; automatic backups continue.")
            if kind in ("drill", "restore"):
                info = self.resolve(backup_id)
                if self.service.verify_backup(info.file):
                    raise BackupError("Backup verification failed.")
                if not info.inventory:
                    raise BackupError("This legacy backup needs an administrator-assisted restore; full catalog verification is unavailable.")
                self.check_compatibility(info)
            self.write(job)
            if kind == "restore":
                self.maintenance = True
                self.restore_request = job
            else:
                self.thread = threading.Thread(target=self._run, args=(job,), name="medverse-backup-job", daemon=True)
                self.thread.start()
            return job
        except Exception:
            self.lock.release()
            raise

    def _run(self, job):
        try:
            job.update(state="running", started_utc=utc_now())
            self.write(job)
            with operation_lock(self.service):
                if job["type"] == "backup":
                    info = self.service.create_backup("manual")
                    job["backup_id"] = info.file.stem
                    self._portable(info)
                else:
                    info = self.resolve(job["backup_id"])
                    self.service.restore_drill(info.file)
                    job["coverage"] = "all catalog tables, contents, sequences, extensions and schema"
                job.update(state="succeeded", completed_utc=utc_now())
        except Exception:
            import logging
            logging.getLogger("medverse.backup").exception("Backup job failed")
            job.update(state="failed", error="Backup/recovery verification failed. Existing recovery points are retained. See support logs.", completed_utc=utc_now())
        finally:
            try:
                self.write(job)
            finally:
                self.lock.release()

    def finish_restore(self, job, error=None):
        job.update(state="failed" if error else "succeeded", completed_utc=utc_now())
        if error:
            job["error"] = "Recovery needs administrator review. Billing remains paused; previous database and safety backup were retained."
        self.write(job)
        self.restore_request = None
        self.maintenance = bool(error)
        self.lock.release()
