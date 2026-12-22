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
    cfg = sub.add_parser("backup-config")
    cfg.add_argument("--external-directory", help="Existing external folder, writable by the installed service identity")
    cfg.add_argument("--recovery-key-out", help="Write a NEW recovery key to a separately retained file, once only")
    cleanup = sub.add_parser("backup-delete")
    cleanup.add_argument("--id", required=True)
    cleanup.add_argument("--yes", action="store_true")
    ack = sub.add_parser("recovery-ack")
    ack.add_argument("--job-id", required=True)
    ack.add_argument("--yes", action="store_true")
    portable = sub.add_parser("recover-bundle")
    portable.add_argument("--file", required=True)
    portable.add_argument("--key-file", required=True)
    portable.add_argument("--yes", action="store_true")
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

    if cmd == "backup-delete":
        if not args.yes:
            raise BackupError("Review the exact manual-backup ID and newer recovery points before confirming --yes.")
        backups.delete_manual(args.id)
        _say("Reviewed manual recovery point removed locally. External copies are retained under their separate policy.")
        return 0
    elif cmd == "backup-config":
        from app.desktop.backup_state import atomic_json
        from app.desktop.recovery_bundle import new_key
        from app.desktop.backup_state import operation_lock
        with operation_lock(backups):
            if args.recovery_key_out:
                key_path = paths.config / "backup-recovery-key.json"
                if key_path.exists():
                    raise BackupError("Recovery key already exists. It is never rotated silently.")
                destination = Path(args.recovery_key_out).absolute()
                if destination.is_relative_to(paths.root.absolute()):
                    raise BackupError("Save the recovery key separately from the managed installation.")
                key = new_key()
                with destination.open("x", encoding="ascii") as out:
                    out.write(key + "\n")
                atomic_json(key_path, {"key": key})
                _say("Recovery key saved. Keep a separate offline copy; do not share it in chat or support logs.")
            if args.external_directory:
                destination = Path(args.external_directory).absolute()
                if not destination.is_dir() or destination.is_symlink() or destination.resolve().is_relative_to(paths.root.resolve()):
                    raise BackupError("Choose an existing external folder outside the installation. Same-disk copies do not protect against disk loss.")
                atomic_json(paths.config / "backup-settings.json", {"external_directory": str(destination.resolve())})
                _say("External destination configured; actual service-identity copy/read-back verification occurs on the next backup.")
        return 0
    elif cmd == "recovery-ack":
        from app.desktop.backup_state import read_json, atomic_json, utc_now
        import re
        if not args.yes or not re.fullmatch(r"[a-f0-9]{32}", args.job_id):
            raise BackupError("After reviewing the current database and running a verified restore drill, pass an exact recovery job ID and --yes.")
        path = paths.data / "run" / "backup-jobs" / (args.job_id + ".json")
        job = read_json(path)
        if job.get("type") not in ("restore", "review") or job.get("state") not in ("failed", "interrupted"):
            raise BackupError("No interrupted recovery matching that ID.")
        from app.desktop.backup_state import offline_recovery
        with offline_recovery(backups, kind="review"):
            current_backup = backups.create_backup("manual")
            backups.restore_drill(current_backup.file)
            job.update(state="reviewed", reviewed_utc=utc_now())
            atomic_json(path, job)
        _say("Current database restore drill passed; interrupted recovery acknowledged. Restart the service to resume billing.")
        return 0
    elif cmd == "recover-bundle":
        import tempfile
        from app.desktop.recovery_bundle import unpack_bundle
        from app.desktop.backup_state import offline_recovery, recovery_checkpoint
        if not args.yes:
            raise BackupError("Stop the app/service, verify the selected shop/recovery point, then use --yes. Current shop data will be replaced.")
        with offline_recovery(backups) as job, tempfile.TemporaryDirectory(prefix="portable-restore-", dir=paths.backups) as work:
            destination = Path(work) / "unpacked"
            unpack_bundle(Path(args.file), Path(args.key_file).read_text(encoding="ascii").strip(), destination)
            secret = (destination / "config" / "secret.key").read_bytes()
            if not secret.strip():
                raise BackupError("Recovery secret is empty.")
            recovery_checkpoint(backups, job, stage="restoring")
            known = revision_checker(alembic_config(m.database_url()))
            result = backups.restore_to_live(destination / "database.dump", revision_ok=known)
            recovery_checkpoint(backups, job, stage="configuring", previous_database=result.previous_database)
            # Logical recovery keeps the fresh cluster's DB/admin passwords.
            from app.desktop.installer_tool import _atomic_write
            _atomic_write(paths.secret_key_file, secret.decode("utf-8"))
            migrate_to_head(m, backups)
            _say("Recovered logical database and original app encryption identity. Previous database retained as " + str(result.previous_database))
        _say("Restart the service. Reactivate licence, re-pair LAN/sync and reconnect Gmail as required on replacement hardware.")
        return 0
    elif cmd == "up":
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
            from app.desktop.backup_state import offline_recovery, recovery_checkpoint
            if not paths.secret_key_file.is_file():
                raise BackupError("Original application secret is missing. Use portable bundle recovery instead.")
            with offline_recovery(backups) as job:
                res = backups.restore_to_live(Path(args.file), revision_ok=known)
                recovery_checkpoint(backups, job, stage="migrating", previous_database=res.previous_database)
                migrate_to_head(m, backups)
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
