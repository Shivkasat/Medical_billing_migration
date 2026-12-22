"""
Backup, retention, restore and integrity checks for the managed PostgreSQL (local-first step S2b).

Backups are full `pg_dump -Fc` files with private snapshot/catalog manifests.
The incomplete legacy JSON import/export endpoints are retired (HTTP 410).
Portable encrypted recovery, status and external copies reuse this engine.

  create_backup(reason)     consistent snapshot: the row counts and the alembic revision in the manifest are read inside the
                            SAME snapshot pg_dump uses, so they describe exactly what is in the file. The file is written as
                            *.part, checked with `pg_restore --list`, fsynced, hashed, then renamed; the manifest comes last.
  apply_retention(policy)   keeps the newest N of each reason, never the only backup.
  restore_to_new_database   restore into a FRESH database next to the live one, then check it.
  restore_to_live           safety backup of the live data, restore into a fresh database, check, then swap the two names in one
                            transaction. The old data stays in `medverse_before_restore_<time>` until someone drops it.
  check_integrity           every application table's content/catalog, saved sequence state, extensions and schema;
                            older manifests retain their explicitly limited historical count checks.
Nothing here stops or starts the application; the caller (the service, S2c) must have stopped it before restore_to_live.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import threading
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable

from psycopg2 import sql

from app.desktop.pg_manager import PgError, PostgresManager, check_identifier
from app.desktop.backup_state import serialized, atomic_json, read_json, utc_now
from app.desktop.backup_inventory import inventory as database_inventory, archived_sequences

log = logging.getLogger("medverse.backup")

REASONS = ("scheduled", "pre-migrate", "manual", "pre-restore", "prejoin", "weekly")
_SAFE = re.compile(r"[^a-z0-9_-]+")


class BackupError(PgError):
    pass


@dataclass(frozen=True)
class RetentionPolicy:
    keep_scheduled: int = 14
    keep_pre_migrate: int = 5
    keep_pre_restore: int = 3
    keep_manual: int | None = None      # None = manual backups are never deleted automatically
    keep_weekly: int = 4

    def limit_for(self, reason: str) -> int | None:
        return {"scheduled": self.keep_scheduled, "pre-migrate": self.keep_pre_migrate,
                "pre-restore": self.keep_pre_restore, "manual": self.keep_manual, "weekly": self.keep_weekly}.get(reason, None)


@dataclass
class BackupInfo:
    path: str
    created_utc: str
    reason: str
    alembic_revision: str | None
    server_version: str
    size_bytes: int
    sha256: str
    database_size_bytes: int = 0
    row_counts: dict = field(default_factory=dict)
    inventory: dict | None = None
    schema_sha256: str | None = None
    recovery_config: dict | None = None
    archive_verified_utc: str | None = None
    shops: list = field(default_factory=list)
    app_version: str | None = None

    @property
    def file(self) -> Path:
        return Path(self.path)


@dataclass
class IntegrityReport:
    database: str
    ok: bool
    alembic_revision: str | None
    row_counts: dict
    problems: list = field(default_factory=list)
    schema_checked: bool = False


@dataclass
class RestoreResult:
    database: str                      # the database holding the restored data (the live name after restore_to_live)
    report: IntegrityReport
    previous_database: str | None = None
    safety_backup: str | None = None


def _valid_info(info):
    try:
        stamp = datetime.fromisoformat(info.created_utc)
        if stamp.tzinfo is None or type(info.size_bytes) is not int or info.size_bytes <= 0:
            return False
        if not re.fullmatch(r"[a-fA-F0-9]{64}", info.sha256) or not isinstance(info.row_counts, dict):
            return False
        if any(type(count) is not int or count < 0 for count in info.row_counts.values()):
            return False
        if not isinstance(info.shops, list) or any(not isinstance(shop, dict) or type(shop.get("id")) is not int or (shop.get("code") is not None and not isinstance(shop.get("code"), str)) for shop in info.shops):
            return False
        if info.inventory is not None:
            if not isinstance(info.inventory, dict) or info.inventory.get("version") != 1 or not isinstance(info.inventory.get("tables"), dict) or not isinstance(info.inventory.get("sequences"), dict):
                return False
            if not isinstance(info.schema_sha256, str) or not re.fullmatch(r"[a-fA-F0-9]{64}", info.schema_sha256):
                return False
        return True
    except (ValueError, TypeError):
        return False


def normalize_schema_dump(text: str) -> str:
    """Drop what legitimately differs between two dumps of the same schema (comments, per-dump \\restrict tokens)."""
    keep = []
    for line in text.splitlines():
        if line.startswith("--") or line.startswith("\\restrict") or line.startswith("\\unrestrict"):
            continue
        line = line.rstrip()
        # PostgreSQL can distribute a varchar[] -> text[] cast over the array
        # elements when parsing a restored CHECK constraint. Canonicalize only
        # literal varchar arrays; preserve every value, order and other SQL.
        line = re.sub(
            r"\(ARRAY\[((?:'(?:[^']|'')*'::character varying)(?:, '(?:[^']|'')*'::character varying)*)\]\)::text\[\]",
            lambda match: "ARRAY[" + re.sub(
                r"('(?:[^']|'')*'::character varying)", r"(\1)::text", match.group(1)
            ) + "]",
            line,
        )
        if line:
            keep.append(line)
    return "\n".join(keep)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _fsync_file(path: Path) -> None:
    with open(path, "r+b") as fh:
        fh.flush()
        os.fsync(fh.fileno())


def _read_revision(cur) -> str | None:
    cur.execute("SELECT to_regclass('public.alembic_version')")
    if cur.fetchone()[0] is None:
        return None
    cur.execute("SELECT version_num FROM alembic_version")
    rows = cur.fetchall()
    if len(rows) != 1:
        return None
    return rows[0][0]


def _count_tables(cur) -> dict:
    cur.execute("""SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
        WHERE n.nspname='public' AND c.relkind IN ('r','p','m') ORDER BY c.relname""")
    tables = [row[0] for row in cur.fetchall()]
    counts = {}
    for name in tables:
        cur.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier("public", name)))
        counts[name] = int(cur.fetchone()[0])
    return counts


class BackupService:
    def __init__(self, manager: PostgresManager, backup_dir: Path | None = None):
        self.m = manager
        self.dir = Path(backup_dir) if backup_dir else manager.s.paths.backups

    # -- create ---------------------------------------------------------------------------

    @serialized
    def create_backup(self, reason: str = "manual", *, now: datetime | None = None) -> BackupInfo:
        state_path = self.m.s.paths.data / "run" / "backup-status.json"
        state = read_json(state_path)
        state.update(last_attempt=utc_now(), state="running", error=None)
        atomic_json(state_path, state)
        try:
            info = self._create_backup(reason, now=now)
            state.update(state="succeeded", last_success=info.created_utc, last_verified=utc_now(), backup=info.file.name)
            atomic_json(state_path, state)
            return info
        except Exception:
            state.update(state="failed", error="Backup failed. Check available space, permissions and support logs.")
            atomic_json(state_path, state)
            raise

    def _create_backup(self, reason: str = "manual", *, now: datetime | None = None) -> BackupInfo:
        if reason not in REASONS:
            raise BackupError(f"Unknown backup reason {reason!r} (use one of {', '.join(REASONS)}).")
        now = now or datetime.now(timezone.utc)
        self.dir.mkdir(parents=True, exist_ok=True)
        self._cleanup_partials()
        db_size = self.m.database_size_bytes()
        free = shutil.disk_usage(self.dir).free
        if free < db_size + 50 * 1024 * 1024:
            raise BackupError(f"Not enough free disk space for a backup: {free // (1024 * 1024)} MB free in {self.dir}, "
                              f"the database is {db_size // (1024 * 1024)} MB. Free some space or move the backup folder.")
        stamp = now.strftime("%Y%m%d_%H%M%S")
        config = getattr(self.m.s.paths, "config", None)
        recovery_config = {name: _sha256(config / name) for name in ("secret.key", "db.key", "pg_admin.key", "medverse.env") if config and (config / name).is_file()}
        conn = self.m.connect(role="app")
        part = None
        try:
            conn.set_session(isolation_level="REPEATABLE READ", readonly=True)
            with conn.cursor() as cur:
                cur.execute("SELECT pg_export_snapshot()")
                snapshot = cur.fetchone()[0]
                cur.execute("SHOW server_version")
                server_version = cur.fetchone()[0]
                revision = _read_revision(cur)
                full_inventory = database_inventory(cur)
                shop_columns = {col[0] for col in full_inventory["tables"].get("public.clients", {}).get("columns", [])}
                shops = []
                if {"id", "client_code", "shop_name"} <= shop_columns:
                    cur.execute("SELECT id, client_code, shop_name FROM public.clients ORDER BY id")
                    shops = [{"id": row[0], "code": row[1], "name": row[2]} for row in cur.fetchall()]
                counts = {name.split(".", 1)[1]: value["rows"] for name, value in full_inventory["tables"].items() if name.startswith("public.")}
                schema = self.m._run([self.m.exe("pg_dump"), "--schema-only", "--no-owner", "--no-privileges", "--no-password", f"--snapshot={snapshot}"], env_extra=self.m.client_env("app"), timeout=300).stdout
                schema_digest = hashlib.sha256(normalize_schema_dump(schema).encode()).hexdigest()
            base = f"medverse_{stamp}_{reason}_r{_SAFE.sub('_', (revision or 'none').lower())}_{uuid.uuid4().hex[:12]}"
            final = self.dir / f"{base}.dump"
            part = self.dir / f"{base}.dump.part"
            self.m._run([self.m.exe("pg_dump"), "-Fc", "-Z", "6", "--no-password", f"--snapshot={snapshot}", "-f", str(part)],
                        env_extra=self.m.client_env("app"), timeout=3600)
            with conn.cursor() as cur:
                saved_sequences = archived_sequences(self.m, part, cur)
                if set(saved_sequences) != set(full_inventory["sequences"]):
                    raise BackupError("Sequence coverage differs from the snapshot catalog.")
                full_inventory["sequences"] = saved_sequences
            if config and any(_sha256(config / name) != digest for name, digest in recovery_config.items()):
                raise BackupError("Recovery configuration changed during database capture. Retry backup.")
        except Exception:
            if part is not None:
                part.unlink(missing_ok=True)
            raise
        finally:
            conn.rollback()
            conn.close()
        try:
            self.m._run([self.m.exe("pg_restore"), "--list", str(part)], timeout=300)      # the archive can be read back
            _fsync_file(part)
            digest, size = _sha256(part), part.stat().st_size
            os.replace(part, final)
        except Exception:
            part.unlink(missing_ok=True)
            raise
        from app.version import app_version
        info = BackupInfo(path=str(final), created_utc=now.isoformat(), reason=reason, alembic_revision=revision,
                          server_version=server_version, size_bytes=size, sha256=digest,
                          database_size_bytes=db_size, row_counts=counts, inventory=full_inventory, schema_sha256=schema_digest, recovery_config=recovery_config, archive_verified_utc=utc_now(), shops=shops, app_version=app_version())
        manifest = final.with_suffix(".json")
        tmp = manifest.with_suffix(".json.part")
        tmp.write_text(json.dumps(asdict(info), indent=2), encoding="utf-8")
        _fsync_file(tmp)
        os.replace(tmp, manifest)
        log.info("Backup written: %s (%d bytes, revision %s, reason %s)", final.name, size, revision, reason)
        return info

    def _cleanup_partials(self) -> None:
        cutoff = datetime.now().timestamp() - 3600
        for p in self.dir.glob("*.part"):
            try:
                if p.stat().st_mtime < cutoff:
                    p.unlink()
            except OSError:
                pass

    # -- list / verify / retention ----------------------------------------------------------

    def list_backups(self) -> list[BackupInfo]:
        out = []
        for manifest in sorted(self.dir.glob("medverse_*.json")):
            try:
                data = json.loads(manifest.read_text(encoding="utf-8"))
                info = BackupInfo(**data)
                if not _valid_info(info):
                    continue
            except (OSError, ValueError, TypeError):
                continue
            # the manifest may have been copied together with the dump to another folder: trust the file next to it
            dump = manifest.with_suffix(".dump")
            if not dump.is_file():
                continue
            info.path = str(dump)
            out.append(info)
        out.sort(key=lambda b: datetime.fromisoformat(b.created_utc))
        return out

    def load_info(self, dump: Path) -> BackupInfo | None:
        manifest = Path(dump).with_suffix(".json")
        try:
            info = BackupInfo(**json.loads(manifest.read_text(encoding="utf-8")))
            if not _valid_info(info):
                return None
        except (OSError, ValueError, TypeError):
            return None
        info.path = str(dump)
        return info

    def verify_backup(self, dump: Path) -> list[str]:
        """Problems found with a backup file (empty list = fine): missing file, hash mismatch, unreadable archive."""
        dump = Path(dump)
        if not dump.is_file():
            return [f"{dump} does not exist"]
        problems = []
        info = self.load_info(dump)
        if info is None:
            problems.append("Backup manifest is missing or invalid; full verification is unavailable.")
        elif info.size_bytes != dump.stat().st_size or _sha256(dump) != info.sha256:
            problems.append("the file does not match the checksum in its manifest (damaged or changed)")
        proc = self.m._run([self.m.exe("pg_restore"), "--list", str(dump)], check=False, timeout=300)
        if proc.returncode != 0:
            problems.append(f"pg_restore cannot read the archive: {(proc.stderr or '').strip()[-300:]}")
        return problems

    @serialized
    def apply_retention(self, policy: RetentionPolicy | None = None) -> list[str]:
        policy = policy or RetentionPolicy()
        backups = self.list_backups()
        if len(backups) <= 1:
            return []
        newest = backups[-1].path
        now = datetime.now(timezone.utc)
        known_good = next((b.path for b in reversed(backups)
                           if datetime.fromisoformat(b.created_utc) <= now and not self.verify_backup(b.file)), None)
        if known_good is None:
            return []  # Never age out recovery points without a verified keeper.
        drills = []
        for job_path in (self.m.s.paths.data / "run" / "backup-jobs").glob("*.json"):
            job = read_json(job_path)
            if job.get("type") == "drill" and job.get("state") == "succeeded":
                drills.append(job)
        pinned = max(drills, key=lambda j: j.get("completed_utc", ""), default={}).get("backup_id")
        deleted = []
        for reason in REASONS:
            limit = policy.limit_for(reason)
            if limit is None:
                continue
            same = [b for b in backups if b.reason == reason]
            for old in same[:max(0, len(same) - limit)]:
                if old.path in (newest, known_good) or old.file.stem == pinned:
                    continue
                self._delete(old)
                deleted.append(Path(old.path).name)
        return deleted

    @staticmethod
    def _delete(info: BackupInfo) -> None:
        dump = Path(info.path)
        dump.unlink(missing_ok=True)
        dump.with_suffix(".json").unlink(missing_ok=True)
        dump.with_suffix(".mvrecovery").unlink(missing_ok=True)

    @serialized
    def delete_manual(self, backup_id: str) -> None:
        """Reviewed support cleanup, never arbitrary paths or the last good copy."""
        backups = self.list_backups()
        target = next((b for b in backups if b.file.stem == backup_id), None)
        if target is None or target.reason != "manual":
            raise BackupError("Only an exact existing manual-backup ID may be removed here.")
        now = datetime.now(timezone.utc)
        if not any(datetime.fromisoformat(target.created_utc) < datetime.fromisoformat(b.created_utc) <= now and not self.verify_backup(b.file) for b in backups if b.path != target.path):
            raise BackupError("A newer verified recovery point must exist before removing this backup.")
        jobs = [read_json(p) for p in (self.m.s.paths.data / "run" / "backup-jobs").glob("*.json")]
        drills = [j for j in jobs if j.get("type") == "drill" and j.get("state") == "succeeded"]
        pinned = max(drills, key=lambda j: j.get("completed_utc", ""), default={}).get("backup_id")
        if pinned == backup_id or any(j.get("backup_id") == backup_id and j.get("state") in ("queued", "running", "interrupted", "failed") for j in jobs):
            raise BackupError("This recovery point is pinned by a restore drill or an unfinished operation.")
        self._delete(target)

    @serialized
    def backup_if_due(self, max_age_hours: float = 24, *, now: datetime | None = None) -> BackupInfo | None:
        """Create a 'scheduled' backup when the newest backup of any kind is older than max_age_hours."""
        now = now or datetime.now(timezone.utc)
        backups = self.list_backups()
        if backups:
            for candidate in reversed(backups):
                try:
                    newest = datetime.fromisoformat(candidate.created_utc)
                    age = now - newest
                    if timedelta(0) <= age < timedelta(hours=max_age_hours) and not self.verify_backup(candidate.file):
                        return None
                except (ValueError, TypeError):
                    continue
        info = self.create_backup("scheduled", now=now)
        self.apply_retention()
        return info

    # -- integrity ------------------------------------------------------------------------------

    def schema_dump(self, db_name: str) -> str:
        proc = self.m._run([self.m.exe("pg_dump"), "--schema-only", "--no-owner", "--no-privileges", "--no-password"],
                           env_extra=self.m.client_env("app", db_name), timeout=300)
        return normalize_schema_dump(proc.stdout)

    def check_integrity(self, db_name: str, *, expected_counts: dict | None = None, expected_revision: str | None = None,
                        compare_schema_with: str | None = None,
                        revision_ok: Callable[[str], bool] | None = None, expected_inventory: dict | None = None, expected_schema: str | None = None) -> IntegrityReport:
        problems: list[str] = []
        revision, counts = None, {}
        try:
            conn = self.m.connect(db_name, role="app")
            try:
                with conn.cursor() as cur:
                    revision = _read_revision(cur)
                    if expected_inventory is not None:
                        actual_inventory = database_inventory(cur)
                        counts = {name.split(".", 1)[1]: value["rows"] for name, value in actual_inventory["tables"].items() if name.startswith("public.")}
                        if actual_inventory != expected_inventory:
                            problems.append("Restored catalog, table content, sequence state or extension inventory differs from the backup.")
                    else:
                        counts = _count_tables(cur)
            finally:
                conn.rollback()
                conn.close()
        except Exception as exc:
            problems.append(f"cannot read the database: {self.m._scrub(str(exc))[:200]}")
        if not problems:
            if revision is None:
                problems.append("alembic_version is missing or does not hold exactly one revision")
            else:
                if expected_revision is not None and revision != expected_revision:
                    problems.append(f"alembic revision is {revision}, expected {expected_revision}")
                if revision_ok is not None and not revision_ok(revision):
                    problems.append(f"alembic revision {revision} is not known to this program (data from a newer version?)")
            if expected_counts is not None:
                for table, want in expected_counts.items():
                    have = counts.get(table)
                    if have != want:
                        problems.append(f"table {table}: {have} rows, expected {want}")
        schema_checked = False
        if not problems:
            try:
                dump = self.schema_dump(db_name)
                if expected_schema and hashlib.sha256(dump.encode()).hexdigest() != expected_schema:
                    problems.append("Restored schema objects differ from the backup inventory.")
                if "CREATE TABLE" not in dump:
                    problems.append("pg_dump --schema-only produced no tables")
                schema_checked = True
                if compare_schema_with is not None and dump != self.schema_dump(compare_schema_with):
                    problems.append(f"the schema of {db_name} differs from the schema of {compare_schema_with}")
            except PgError as exc:
                problems.append(f"pg_dump --schema-only failed: {exc}")
        return IntegrityReport(db_name, not problems, revision, counts, problems, schema_checked)

    # -- restore ------------------------------------------------------------------------------------

    @serialized
    def restore_to_new_database(self, dump: Path, db_name: str | None = None, *,
                                revision_ok: Callable[[str], bool] | None = None,
                                now: datetime | None = None) -> RestoreResult:
        dump = Path(dump)
        problems = self.verify_backup(dump)
        if problems:
            raise BackupError("Refusing to restore: " + "; ".join(problems))
        now = now or datetime.now(timezone.utc)
        db_name = check_identifier(db_name or f"medverse_restore_{now.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:8]}")
        if db_name == self.m.s.app_db:
            raise BackupError("restore_to_new_database never writes into the live database (use restore_to_live).")
        if self.m.database_exists(db_name):
            raise BackupError(f"Database {db_name} already exists; choose another name.")
        info = self.load_info(dump)
        need = (info.database_size_bytes if info and info.database_size_bytes else dump.stat().st_size * 5)
        free = shutil.disk_usage(self.m.s.paths.data).free
        if free < need + 50 * 1024 * 1024:
            raise BackupError(f"Not enough free disk space to restore: {free // (1024 * 1024)} MB free, about {need // (1024 * 1024)} MB needed.")
        self.m.create_database(db_name)
        try:
            self.m._run([self.m.exe("pg_restore"), "--no-owner", "--no-privileges", "--exit-on-error", "--single-transaction",
                         "--no-password", "-d", db_name, str(dump)], env_extra=self.m.client_env("app", db_name), timeout=3600)
        except Exception:
            self.m.drop_database(db_name)
            raise
        report = self.check_integrity(db_name, expected_counts=info.row_counts if info else None,
                                      expected_revision=info.alembic_revision if info else None, revision_ok=revision_ok,
                                      expected_inventory=info.inventory if info else None, expected_schema=info.schema_sha256 if info else None)
        if not report.ok:
            self.m.drop_database(db_name)
            raise BackupError("The restored copy failed the integrity check and was removed: " + "; ".join(report.problems))
        return RestoreResult(db_name, report)

    @serialized
    def restore_to_live(self, dump: Path, *, revision_ok: Callable[[str], bool] | None = None,
                        now: datetime | None = None) -> RestoreResult:
        """Replace the live data with a backup. The application must be stopped. The old data is kept under a new name."""
        now = now or datetime.now(timezone.utc)
        dump = Path(dump)
        problems = self.verify_backup(dump)
        if problems:
            raise BackupError("Refusing to restore: " + "; ".join(problems))
        info = self.load_info(dump)
        if revision_ok and info and not revision_ok(info.alembic_revision):
            raise BackupError("This program does not support the backup schema. Install the matching or newer supported release.")
        safety = None
        if self.m.database_exists(self.m.s.app_db):
            safety = self.create_backup("pre-restore", now=now)             # failing here aborts: never restore without a way back
        stamp = now.strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:8]
        result = self.restore_to_new_database(dump, f"medverse_restore_{stamp}", revision_ok=revision_ok, now=now)
        old_name = f"medverse_before_restore_{stamp}"
        try:
            self.m.swap_databases(result.database, old_name)
        except Exception:
            self.m.drop_database(result.database)
            raise
        log.warning("Live database replaced from %s. The previous data is kept as %s.", dump.name, old_name)
        return RestoreResult(self.m.s.app_db, result.report, previous_database=old_name, safety_backup=safety.path if safety else None)

    @serialized
    def restore_drill(self, dump: Path | None = None, *, revision_ok: Callable[[str], bool] | None = None) -> RestoreResult:
        """Prove a backup restores: restore it next to the live database, compare counts + schema, drop the copy."""
        if dump is None:
            backups = self.list_backups()
            dump = Path(backups[-1].path) if backups else Path(self.create_backup("manual").path)
        name = f"medverse_drill_{datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:8]}"
        res = self.restore_to_new_database(dump, name, revision_ok=revision_ok)
        try:
            info = self.load_info(Path(dump))
            report = self.check_integrity(res.database, expected_counts=res.report.row_counts,
                                          compare_schema_with=None if info and info.inventory else self.m.s.app_db, revision_ok=revision_ok,
                                          expected_inventory=info.inventory if info else None, expected_schema=info.schema_sha256 if info else None)
        finally:
            self.m.drop_database(res.database)
        if not report.ok:
            raise BackupError("Restore drill failed: " + "; ".join(report.problems))
        return RestoreResult(res.database, report)


class BackupScheduler:
    """Daemon thread: every `check_every_minutes` call backup_if_due(max_age_hours). Errors are logged, never raised.

    S2c starts this inside the service. It does nothing at import time and stops through stop().
    """

    def __init__(self, service: BackupService, max_age_hours: float = 24, check_every_minutes: float = 30,
                 on_error: Callable[[Exception], None] | None = None):
        self.service, self.max_age_hours = service, max_age_hours
        self.interval = check_every_minutes * 60
        self.on_error = on_error
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def run_once(self) -> BackupInfo | None:
        try:
            return self.service.backup_if_due(self.max_age_hours)
        except Exception as exc:       # a failed backup must never take the service down; it is retried on the next round
            log.error("Scheduled backup failed: %s", exc)
            if self.on_error:
                self.on_error(exc)
            return None

    def _loop(self) -> None:
        while not self._stop.is_set():
            self.run_once()
            self._stop.wait(self.interval)

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="medverse-backup", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout)
