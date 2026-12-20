"""
Automatic database migration for a desktop install (local-first step S2b).

migrate_to_head() runs Alembic from Python (no CLI, no subprocess):
  * a brand-new empty database: no backup (nothing to protect), upgrade to head;
  * a database already at head: nothing to do, no backup;
  * a database behind head: a pg_dump backup is taken AND read back first (reason "pre-migrate"); if the backup fails
    the migration does not start; then `upgrade head`;
  * a database at a revision this program does not know (data made by a NEWER version): refuse, change nothing.
On any failure the caller gets MigrationFailed carrying the backup path, the revision before and the revision now, and
must NOT start the application. env.py runs all pending revisions in ONE transaction on PostgreSQL, so a failed upgrade
leaves the database at the revision it had before; the backup is kept anyway.

Alembic is configured programmatically (no alembic.ini): env.py calls logging.config.fileConfig() whenever a config
FILE is given, and that would replace the service's own log handlers.
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect, pool

from app.desktop.backup import BackupInfo, BackupService
from app.desktop.pg_manager import EnsureResult, PgError, PostgresManager

log = logging.getLogger("medverse.migrate")

_ADVISORY_LOCK_KEY = 7240513     # arbitrary constant: "a migration is running"


class MigrationFailed(PgError):
    def __init__(self, message: str, *, backup: str | None, from_revision: str | None, now_revision: str | None):
        super().__init__(message)
        self.backup = backup
        self.from_revision = from_revision
        self.now_revision = now_revision


class DatabaseNewerThanProgram(PgError):
    pass


@dataclass
class MigrationResult:
    from_revision: str | None
    to_revision: str | None
    head: str
    migrated: bool
    fresh_database: bool
    backup: BackupInfo | None = None


def default_script_location() -> Path:
    from app import frozen

    return frozen.alembic_dir()          # source: backend/alembic; compiled build: <install>/alembic (shipped as data, S2d)


def alembic_config(url: str, script_location: Path | str | None = None) -> Config:
    cfg = Config()                                                    # no file => env.py skips fileConfig()
    cfg.set_main_option("script_location", str(script_location or default_script_location()))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return cfg


def head_revision(cfg: Config) -> str:
    heads = ScriptDirectory.from_config(cfg).get_heads()
    if len(heads) != 1:
        raise PgError(f"The program has {len(heads)} migration heads ({', '.join(heads)}); expected exactly one.")
    return heads[0]


def revision_checker(cfg: Config) -> Callable[[str], bool]:
    script = ScriptDirectory.from_config(cfg)

    def known(rev: str) -> bool:
        try:
            return script.get_revision(rev) is not None
        except Exception:
            return False

    return known


def database_state(url: str) -> tuple[bool, str | None]:
    """(has user tables, current alembic revision or None)."""
    engine = create_engine(url, poolclass=pool.NullPool)
    try:
        with engine.connect() as conn:
            tables = set(inspect(conn).get_table_names()) - {"alembic_version"}
            current = MigrationContext.configure(conn).get_current_revision()
        return bool(tables), current
    finally:
        engine.dispose()


def migrate_to_head(manager: PostgresManager, backups: BackupService | None = None, *,
                    script_location: Path | str | None = None,
                    upgrade: Callable[[Config, str], None] | None = None) -> MigrationResult:
    url = manager.database_url()
    cfg = alembic_config(url, script_location)
    head = head_revision(cfg)
    known = revision_checker(cfg)
    has_tables, current = database_state(url)
    if current is not None and not known(current):
        raise DatabaseNewerThanProgram(
            f"The database is at migration {current}, which this program does not know. It was probably used by a newer "
            "version of Medverse. Nothing was changed. Install the newer version again, or restore a backup made by this one."
        )
    fresh = not has_tables and current is None
    if current == head:
        return MigrationResult(current, current, head, migrated=False, fresh_database=False)

    backups = backups or BackupService(manager)
    lock = manager.connect(role="app")
    lock.autocommit = True  # Session advisory lock; no idle transaction during backup/Alembic.
    try:
        with lock.cursor() as cur:
            cur.execute("SELECT pg_try_advisory_lock(%s)", (_ADVISORY_LOCK_KEY,))
            if not cur.fetchone()[0]:
                raise PgError("Another process is migrating this database right now.")
        backup = None
        if not fresh:
            try:
                backup = backups.create_backup("pre-migrate")
                problems = backups.verify_backup(backup.file)
                if problems:
                    raise PgError("; ".join(problems))
            except Exception as exc:
                raise MigrationFailed(
                    f"The backup before the update failed, so the database was NOT changed: {exc}",
                    backup=None, from_revision=current, now_revision=current) from exc
        # env.py imports app.config (needs DATABASE_URL); it only uses the explicit sqlalchemy.url option for the connection
        os.environ.setdefault("DATABASE_URL", url)
        log.info("Migrating the database from %s to %s%s", current or "empty", head, " (backup taken first)" if backup else "")
        try:
            (upgrade or (lambda c, rev: command.upgrade(c, rev)))(cfg, "head")
        except Exception as exc:
            try:
                _, now_rev = database_state(url)
            except Exception:
                now_rev = "unknown"
            where = f" The backup made just before is kept: {backup.path}" if backup else ""
            raise MigrationFailed(
                f"The database update failed and the application must not start. The database is at {now_rev or 'empty'} "
                f"(it was at {current or 'empty'}).{where} Reason: {manager._scrub(str(exc))[:500]}",
                backup=backup.path if backup else None, from_revision=current, now_revision=now_rev) from exc
        _, after = database_state(url)
        if after != head:
            raise MigrationFailed(f"After the update the database is at {after}, not {head}.",
                                  backup=backup.path if backup else None, from_revision=current, now_revision=after)
        return MigrationResult(current, after, head, migrated=True, fresh_database=fresh, backup=backup)
    finally:
        lock.close()          # closing the session releases the advisory lock


def prepare_database(manager: PostgresManager, backups: BackupService | None = None,
                     **kw) -> tuple[EnsureResult, MigrationResult]:
    """Start-up sequence for the service: initdb if needed, start PostgreSQL, create role/db, migrate to head."""
    ensured = manager.ensure_running()
    return ensured, migrate_to_head(manager, backups, **kw)
