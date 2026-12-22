"""
`medverse_service`: the entry point of the Medverse desktop service (local-first step S2c).

    python -m app.desktop.medverse_service run    [--pg-bin <PostgreSQL bin folder>] [--console]
    python -m app.desktop.medverse_service stop   [--timeout 90]
    python -m app.desktop.medverse_service status

run     what the Windows service (WinSW) starts; also runnable in a console for development (Ctrl+C stops it cleanly)
stop    asks a running service process to stop (writes a stop-request file) and waits until it is gone; this is what the
        service wrapper calls on "stop", because a Windows service cannot rely on receiving Ctrl+C
status  prints the status file the supervisor keeps; exit code 0 only when the state is "running"

Settings: DEPLOY_MODE (single, lan_server or sync; process environment wins over medverse.env, then the install marker),
MEDVERSE_PG_BIN or --pg-bin, MEDVERSE_HOME (and the other MEDVERSE_*_DIR overrides), MEDVERSE_PORT, MEDVERSE_PG_PORT.
Everything else is read from <config>/medverse.env. Exit codes: see app/desktop/supervisor.py (0 ok, 1 error, 2 config,
3 database update failed, 4 already running).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

from dotenv import load_dotenv

from app import runtime
from app.desktop import supervisor as sv


def _paths_and_mode(require_mode: bool) -> tuple[runtime.Paths, str]:
    try:
        return runtime.load_desktop_environment(default_mode="" if require_mode else runtime.SINGLE)
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"ERROR Desktop configuration cannot be read: {exc}", file=sys.stderr)
        raise SystemExit(sv.EXIT_CONFIG) from None


def cmd_run(args) -> int:
    from app.desktop import startup_guard
    try:
        startup_guard.begin('service')
    except (OSError, RuntimeError) as exc:
        print(f"ERROR Installation security check failed; no shop data changed: {exc}", file=sys.stderr)
        return sv.EXIT_CONFIG
    paths, mode = _paths_and_mode(require_mode=True)
    try:
        startup_guard.finish(paths, args.pg_bin)
        paths.ensure()
        sv.setup_logging(paths, console=args.console)
    except (OSError, RuntimeError) as exc:        # include permission/path drift; no silent repair
        print(f"ERROR Medverse cannot use its folders under {paths.root}: {exc}", file=sys.stderr)
        return sv.EXIT_CONFIG
    load_dotenv(paths.env_file)               # non-secret settings (ports, PG bin ...); real environment variables win
    supervisor = sv.Supervisor(mode=mode, paths=paths, pg_bin=args.pg_bin)
    sv.install_signal_handlers(supervisor.stop_event)
    return supervisor.run()


def cmd_stop(args) -> int:
    paths, _ = _paths_and_mode(require_mode=False)
    lock = sv.InstanceLock(sv.run_dir(paths) / sv.LOCK_FILE_NAME)
    if not lock.is_held_by_someone():
        print("OK the service process is not running")
        return 0
    sv.request_stop(paths)
    deadline = time.monotonic() + args.timeout
    while time.monotonic() < deadline:
        if not lock.is_held_by_someone():
            print("OK the service process stopped")
            return 0
        time.sleep(0.5)
    print(f"ERROR the service process is still running after {args.timeout:.0f} seconds", file=sys.stderr)
    return 1


def cmd_status(args) -> int:
    paths, _ = _paths_and_mode(require_mode=False)
    doc = sv.StatusFile.read(sv.status_path(paths))
    alive = sv.InstanceLock(sv.run_dir(paths) / sv.LOCK_FILE_NAME).is_held_by_someone()
    if doc is None:
        print(f"no status file yet ({sv.status_path(paths)}); process running: {alive}")
        return 1
    print(json.dumps({**doc, "process_running": alive}, indent=1))
    return 0 if (alive and doc.get("state") == "running") else 1


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="medverse_service", description="Medverse desktop service")
    sub = p.add_subparsers(dest="command", required=True)
    r = sub.add_parser("run")
    r.add_argument("--pg-bin", help="folder with the PostgreSQL 16 programs (default: env MEDVERSE_PG_BIN)")
    r.add_argument("--console", action="store_true", help="also print the log to the console (development)")
    s = sub.add_parser("stop")
    s.add_argument("--timeout", type=float, default=90.0)
    sub.add_parser("status")
    t = sub.add_parser("tool", help="installer helper (detect | configure | service-xml), see app.desktop.installer_tool")
    t.add_argument("tool_args", nargs=argparse.REMAINDER)
    d = sub.add_parser("db", help="database CLI of `python -m app.desktop` (backup, restore, verify, list-backups ...), for the updater and for support; see app.desktop.cli")
    d.add_argument("db_args", nargs=argparse.REMAINDER)
    args = p.parse_args(argv)
    if args.command == "tool":
        from app.desktop import installer_tool
        return installer_tool.main(args.tool_args)
    if args.command == "db":
        from app.desktop import cli

        return cli.main(args.db_args)
    try:
        return {"run": cmd_run, "stop": cmd_stop, "status": cmd_status}[args.command](args)
    except (OSError, RuntimeError) as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        return sv.EXIT_CONFIG


if __name__ == "__main__":
    sys.exit(main())
