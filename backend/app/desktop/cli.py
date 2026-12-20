"""
Command line for the desktop database lifecycle (local-first step S2b):

    python -m app.desktop --pg-bin <PostgreSQL bin folder> <command>

    up                       initdb if needed, start PostgreSQL, create role + database, migrate to head (backup first)
    init | start | stop | restart | status
    migrate                  alembic upgrade head (backup first when the database is behind)
    backup [--reason manual|scheduled] [--if-due HOURS]      list-backups      retention
    verify <file>            checksum + archive check of a backup file
    drill [--file F]         restore a backup next to the live database, compare, drop the copy
    restore --file F [--into NAME | --replace-live --yes]    (replace-live: stop the application first)
    dbs | drop-db NAME       databases in the managed server (only medverse_* names can be dropped)
    db-url                   the connection URL with the password hidden
    acl [--account A] [--grant-current-user] | acl-show      folder permissions (Windows icacls)

Exit codes: 0 ok, 1 error, 2 bad usage, 3 database update failed (the backup is kept; do NOT start the application).
Runs in a desktop mode only: DEPLOY_MODE defaults to `single` here and `cloud` is refused. It reads <config>\\medverse.env.
No command ever prints a password.
"""
from __future__ import annotations

import argparse
import getpass
import json
import logging
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

from app import runtime
from app.desktop import acl as acl_mod
from app.desktop.backup import BackupError, BackupService, RetentionPolicy
from app.desktop.migrate import (DatabaseNewerThanProgram, MigrationFailed, alembic_config, migrate_to_head,
                                 prepare_database, revision_checker)
from app.desktop.pg_manager import PgError, PgSettings, PostgresManager, redact_url


def _bootstrap(args) -> tuple[PostgresManager, runtime.Paths]:
    if (os.environ.get("DEPLOY_MODE") or "").strip() == runtime.CLOUD:
        raise PgError("app.desktop is for desktop installs; DEPLOY_MODE=cloud is not allowed here.")
    paths, mode = runtime.load_desktop_environment()
    if mode == runtime.CLOUD:
        raise PgError("app.desktop is for desktop installs; DEPLOY_MODE=cloud is not allowed here.")
    paths.ensure()
    load_dotenv(paths.env_file)
    settings = PgSettings.from_environment(paths=paths, bin_dir=args.pg_bin)
    return PostgresManager(settings), paths


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m app.desktop", description="Medverse desktop database lifecycle")
    p.add_argument("--pg-bin", help="folder with the PostgreSQL 16 programs (default: env MEDVERSE_PG_BIN)")
    sub = p.add_subparsers(dest="command", required=True)
    for name in ("up", "init", "start", "stop", "restart", "status", "migrate", "list-backups", "retention", "dbs", "db-url", "acl-show", "space-plan"):
        sub.add_parser(name)
    b = sub.add_parser("backup")
    b.add_argument("--reason", default="manual", choices=["manual", "scheduled"])
    b.add_argument("--if-due", type=float, metavar="HOURS", help="only when the newest backup is older than HOURS")
    v = sub.add_parser("verify")
    v.add_argument("file")
    d = sub.add_parser("drill")
    d.add_argument("--file")
    r = sub.add_parser("restore")
    r.add_argument("--file", required=True)
    r.add_argument("--into", help="restore into a NEW database with this name (the live one is not touched)")
    r.add_argument("--replace-live", action="store_true", help="replace the live data (the application must be stopped)")
    r.add_argument("--yes", action="store_true", help="confirm --replace-live")
    x = sub.add_parser("drop-db")
    x.add_argument("name")
    a = sub.add_parser("acl")
    a.add_argument("--account", help='service account, e.g. "NT SERVICE\\Medverse"')
    a.add_argument("--grant-current-user", action="store_true", help="also keep the current user (development)")
    return p


def _say(msg: str) -> None:
    print(msg, flush=True)


def _current_user() -> str:
    domain = os.environ.get("USERDOMAIN")
    return f"{domain}\\{getpass.getuser()}" if domain else getpass.getuser()


def run(args) -> int:
    m, paths = _bootstrap(args)
    cmd = args.command
    if cmd == "space-plan":
        physical = 0
        def unreadable(error):
            raise BackupError('Managed storage could not be fully inspected; update capacity is unknown.') from error
        for directory, names, files in os.walk(m.s.paths.data, followlinks=False, onerror=unreadable):
            for name in (*names, *files):
                path = Path(directory) / name
                info = path.lstat()
                if path.is_symlink() or getattr(info, "st_file_attributes", 0) & 0x400:
                    raise BackupError("Custom linked/tablespace storage requires a manual capacity review before updating.")
                if path.is_file():
                    physical += info.st_size
        _say(json.dumps({"data_dir": str(m.s.paths.data), "backup_dir": str(paths.backups), "data_bytes": physical}))
        return 0
    backups = BackupService(m)

    if cmd == "up":
        ensured, res = prepare_database(m, backups)
        _say(f"OK database ready on 127.0.0.1:{ensured.port} (new cluster: {ensured.initialized_now}, started now: {ensured.started_now}, "
             f"role/db created: {ensured.provisioned_now})")
        _say(f"OK migration: {res.from_revision or 'empty'} -> {res.to_revision} (head {res.head}); migrated now: {res.migrated}; "
             f"backup: {res.backup.path if res.backup else 'none needed'}")
        _say(f"OK url {ensured.database_url_redacted}")
    elif cmd == "init":
        _say(f"OK {'created a new data folder' if m.initialize() else 'data folder already exists'}: {m.s.pgdata}")
    elif cmd == "start":
        started = m.start()
        m.provision()
        _say(f"OK {'started' if started else 'was already running'} on 127.0.0.1:{m.s.port}")
    elif cmd == "stop":
        _say("OK stopped" if m.stop() else "OK was not running")
    elif cmd == "restart":
        m.restart()
        _say("OK restarted")
    elif cmd == "status":
        st = m.status()
        _say(f"initialized={m.is_initialized()} running={st.running} pid={st.pid} ready={st.ready} port={m.s.port} data={m.s.pgdata}")
    elif cmd == "migrate":
        res = migrate_to_head(m, backups)
        _say(f"OK migration: {res.from_revision or 'empty'} -> {res.to_revision}; migrated now: {res.migrated}; "
             f"backup: {res.backup.path if res.backup else 'none needed'}")
    elif cmd == "backup":
        if args.if_due is not None:
            info = backups.backup_if_due(args.if_due)
            _say(f"OK backup written: {info.path}" if info else f"OK no backup needed (newest is younger than {args.if_due} hours)")
        else:
            info = backups.create_backup(args.reason)
            _say(f"OK backup written: {info.path} ({info.size_bytes} bytes, revision {info.alembic_revision}, "
                 f"{sum(info.row_counts.values())} rows in {len(info.row_counts)} key tables)")
    elif cmd == "list-backups":
        for b in backups.list_backups():
            _say(f"{b.created_utc}  {b.reason:<12} {b.alembic_revision}  {b.size_bytes:>12} bytes  {Path(b.path).name}")
        _say(f"OK {len(backups.list_backups())} backups in {backups.dir}")
    elif cmd == "retention":
        gone = backups.apply_retention(RetentionPolicy())
        _say(f"OK removed {len(gone)} old backups: {', '.join(gone) if gone else '-'}")
    elif cmd == "verify":
        problems = backups.verify_backup(Path(args.file))
        if problems:
            raise BackupError("; ".join(problems))
        _say(f"OK {args.file} is readable and matches its checksum")
    elif cmd in ("drill", "restore"):
        known = revision_checker(alembic_config(m.database_url()))
        if cmd == "drill":
            res = backups.restore_drill(Path(args.file) if args.file else None, revision_ok=known)
            _say(f"OK drill passed: revision {res.report.alembic_revision}, key table counts {res.report.row_counts}, "
                 f"schema compared with the live database: {res.report.schema_checked}")
        elif args.replace_live:
            if not args.yes:
                raise PgError("--replace-live replaces the live data. Stop the application, then add --yes.")
            res = backups.restore_to_live(Path(args.file), revision_ok=known)
            _say(f"OK live database replaced. Safety backup of the old data: {res.safety_backup}; the old data is also kept as "
                 f"database {res.previous_database}. Counts now: {res.report.row_counts}")
        else:
            res = backups.restore_to_new_database(Path(args.file), args.into, revision_ok=known)
            _say(f"OK restored into new database {res.database}: revision {res.report.alembic_revision}, counts {res.report.row_counts}")
    elif cmd == "dbs":
        _say("OK databases: " + ", ".join(m.list_databases()))
    elif cmd == "drop-db":
        if not args.name.startswith("medverse_"):
            raise PgError("Only databases whose name starts with medverse_ can be dropped here.")
        m.drop_database(args.name)
        _say(f"OK dropped {args.name}")
    elif cmd == "db-url":
        _say(redact_url(m.database_url()))
    elif cmd == "acl":
        extra = [_current_user()] if args.grant_current_user else []
        done = acl_mod.harden_install_dirs(paths, service_account=args.account, extra_accounts=extra)
        for argv in done:
            _say("OK " + " ".join(argv))
    elif cmd == "acl-show":
        for p in (paths.config, paths.data, paths.backups, paths.license):
            _say(f"--- {p}\n{acl_mod.describe_acl(p)}")
    return 0


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s", stream=sys.stderr)
    args = _build_parser().parse_args(argv)
    try:
        return run(args)
    except MigrationFailed as exc:
        print(f"ERROR database update failed: {exc}", file=sys.stderr)
        return 3
    except DatabaseNewerThanProgram as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        return 3
    except (PgError, OSError, RuntimeError) as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
