"""medverse_updater  check | update | apply | status | write-config

  check         asks the update server, verifies the signature, prints the release notes, writes <home>\\updates\\available.json (S6c). Changes nothing else.
                Exit 0 = nothing to do or update available (see output), 1 = refused / failed. This is the ONLY command a schedule runs.
  update        what the Start menu "Check for updates" runs: check, show the release notes, ask "install now?", then apply. Needs administrator rights.
  apply         the whole update (download, verify, safe check, backup, upgrade, health check, roll back on failure). Exit 0 = updated or up to date
                (or: the update continues in a separate window, see below), 10 = postponed (not safe), 1 = failed (nothing changed),
                2 = rolled back (the old version runs again), 3 = roll back failed (needs support).
  status        prints the last update result.
  write-config  (installer only) creates <home>\\config\\updater.json when there is none; an existing file is never touched.

`apply` started from the program folder copies the updater to <home>\\updates\\runner\\ and continues there (selfcopy.py, D21 A): the installer must be
able to replace the program folder, which a running updater would block. Stage 1 then exits with 0 BEFORE the update is done; the result is in
<home>\\updates\\last_update_result.json and the update window. Run the copy yourself with --from-runner to get the real exit code.
Configuration: <home>\\config\\updater.json  {"base_url": "https://downloads.example.com", "channel": "stable", "app_dir": "C:\\\\Program Files\\\\Medverse",
"service_name": "Medverse", "trusted_thumbprints": ["<40 hex>"], "public_keys": "<path; default: update_public_keys.json next to the program>",
"local_url": "http://127.0.0.1:8470", "health_timeout_seconds": 300, "health_interval_seconds": 2}"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import installcfg, selfcopy
from . import verify as V
from .authenticode import PowerShellVerifier
from .flow import Config, Ports, Updater
from .ports import LoopbackJson, ScService, ServiceExeBackup, SilentInstaller
from .state import LAST_RESULT, now_iso, write_result
from .windows_security import execution_boundary, trusted_file, check_tree, protect_policy_files, UnsafePath

EXIT = {"up_to_date": 0, "update_available": 0, "success": 0, "deferred": 10, "failed_no_change": 1, "needs_manual": 1, "rolled_back": 2, "rollback_failed": 3}
KEYS_NAME = "update_public_keys.json"
HEALTH_TIMEOUT_RANGE = (30.0, 1800.0)
HEALTH_INTERVAL_RANGE = (0.5, 30.0)


def _answer(prompt: str) -> str:
    try:
        return input(prompt)
    except (EOFError, OSError):
        return ""  # No interactive confirmation means no installation.


def default_home() -> Path:
    pd = os.environ.get("MEDVERSE_HOME") or (os.path.join(os.environ["ProgramData"], "Medverse") if os.environ.get("ProgramData") else "")
    if not pd:
        raise SystemExit("MEDVERSE_HOME or ProgramData is not set")
    return Path(pd)


def _number(doc: dict, key: str, default: float, bounds: tuple[float, float]) -> float:
    if key not in doc:
        return default
    v = doc[key]
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not (bounds[0] <= v <= bounds[1]):
        raise SystemExit(f"updater.json: {key} must be a number between {bounds[0]:g} and {bounds[1]:g}")
    return float(v)


def build(home: Path, channel_override: str | None = None):
    from .release_integrity import check_running
    check_running('updater')
    with trusted_file(home / "config" / "updater.json"):
        cfgd = json.loads((home / "config" / "updater.json").read_text(encoding="utf-8"))
    app_dir = Path(cfgd["app_dir"])
    keys_path = Path(cfgd["public_keys"]) if cfgd.get("public_keys") else selfcopy.own_exe().parent / KEYS_NAME
    with trusted_file(keys_path):
        keys = V.load_public_keys(json.loads(keys_path.read_text(encoding="utf-8")))
    if os.name == "nt":
        check_tree(app_dir)
    cfg = Config(home=home, app_dir=app_dir, base_url=cfgd["base_url"], keys=keys, channel=channel_override or cfgd.get("channel", "stable"),
                 health_timeout=_number(cfgd, "health_timeout_seconds", Config.health_timeout, HEALTH_TIMEOUT_RANGE),
                 health_interval=_number(cfgd, "health_interval_seconds", Config.health_interval, HEALTH_INTERVAL_RANGE))
    with trusted_file(home / "config" / "install.json"):
        marker = json.loads((home / "config" / "install.json").read_text(encoding="utf-8"))
    lan = marker.get("mode") == "lan_server"
    local_url = cfgd.get("local_url", "https://127.0.0.1:8443" if lan else "http://127.0.0.1:8470")
    ports = Ports(health=LoopbackJson(local_url, ca_file=home / "config" / "tls" / "ca.pem" if lan else None), service=ScService(cfgd.get("service_name", "Medverse")),
                  backup=ServiceExeBackup(str(app_dir / "service" / "medverse_service.exe"), str(home)), installer=SilentInstaller(),
                  authenticode=PowerShellVerifier(cfgd.get("trusted_thumbprints", [])))
    return cfg, ports


def _stage1_failed(home: Path, message: str, code: str) -> int:
    res = {"state": "failed_no_change", "code": code, "from_version": None, "to_version": None, "started_at": now_iso(), "finished_at": now_iso(),
           "rolled_back": False, "message": message}
    write_result(home / "updates", res)
    print(f"failed_no_change: {message}")
    return EXIT["failed_no_change"]


def relaunch(cfg: Config, apply_args: list[str], *, popen=None, pid=None) -> int:
    """Stage 1: copy the updater out of the program folder, start the copy, return 0 without waiting. Never runs the update in place."""
    runner_root = cfg.updates / selfcopy.RUNNER_DIR
    try:
        dest = selfcopy.make_runner_copy(selfcopy.own_exe().parent, runner_root, pid=pid)
        selfcopy.spawn_runner(dest, selfcopy.runner_args(apply_args), cfg.updates, popen=popen)
    except selfcopy.RunnerError as exc:
        return _stage1_failed(cfg.home, f"The updater could not start itself outside the program folder ({exc}). Nothing was changed.", "runner_failed")
    print(f"The update continues in a separate window (copy of the updater: {dest}). Result: {cfg.updates / LAST_RESULT}")
    return 0


def _pause(enabled: bool) -> None:
    if enabled:
        try:
            input("Press Enter to close this window.")
        except EOFError:
            pass


def _apply_args(a, home: Path) -> list[str]:
    out = ["apply", "--home", str(home)]
    if a.channel:
        out += ["--channel", a.channel]
    if a.wait_seconds:
        out += ["--wait-seconds", str(a.wait_seconds)]
    if a.yes:
        out.append("--yes")
    if a.pause:
        out.append("--pause")
    return out


def main(argv=None, *, popen=None, pid=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    ap = argparse.ArgumentParser(prog="medverse_updater")
    ap.add_argument("command", choices=["check", "update", "apply", "status", "write-config"])
    ap.add_argument("--home"); ap.add_argument("--channel", choices=["stable", "beta"])
    ap.add_argument("--wait-seconds", type=float, default=0.0, help="apply: wait this long for Medverse to be idle before postponing")
    ap.add_argument("--yes", action="store_true", help="apply: do not ask 'is all work saved?'")
    ap.add_argument("--from-runner", action="store_true", help="internal: this is the copy of the updater started by stage 1 (never relaunches again)")
    ap.add_argument("--pause", action="store_true", help="wait for Enter before the window closes (Start menu shortcut)")
    for name in ("base-url", "app-dir", "service-name", "thumbprints"):
        ap.add_argument("--" + name, help="write-config only")
    ap.add_argument("--config-channel", default="stable", choices=["stable", "beta"], help="write-config only: channel written into updater.json")
    ap.add_argument("--reset-policy", action="store_true", help="installer only: replace legacy update policy with this release's trusted settings")
    a = ap.parse_args(argv)
    home = Path(a.home) if a.home else default_home()

    if a.command == "status":
        p = home / "updates" / LAST_RESULT
        print(p.read_text(encoding="utf-8") if p.exists() else '{"state": "none"}')
        return 0
    if a.command == "write-config":
        try:
            what, path = installcfg.write_config(home, base_url=a.base_url or "", channel=a.config_channel, app_dir=a.app_dir or "",
                                                 service_name=a.service_name or "Medverse", thumbprints=a.thumbprints or "", reset_policy=a.reset_policy)
        except installcfg.ConfigError as exc:
            print(f"REFUSED: {exc}", file=sys.stderr)
            return 1
        print(f"updater.json {what}: {path}")
        return 0

    try:
        with execution_boundary(home):
            result = execute(a, home, popen=popen, pid=pid)
            protect_policy_files(home)
            return result
    except (UnsafePath, OSError) as exc:
        # Do not write a result/log into an untrusted path while elevated.
        print(f"REFUSED: Execution-directory security check failed: {exc}", file=sys.stderr)
        return 1


def execute(a, home, *, popen=None, pid=None):
    cfg, ports = build(home, a.channel)
    cfg.safe_wait_seconds = a.wait_seconds
    if a.command == "apply" and selfcopy.should_relaunch(selfcopy.own_exe(), cfg.app_dir, from_runner=a.from_runner):
        return relaunch(cfg, _apply_args(a, home), popen=popen, pid=pid)
    if a.command in ("apply", "update"):
        os.chdir(cfg.updates if cfg.updates.is_dir() else cfg.home)   # a working folder inside the program folder would block the roll back's rename

    if a.command == "update":
        up = Updater(cfg, ports, notes_cb=lambda n: print("Release notes:\n" + n))
        res = up.run(check_only=True)
        print(f"{res['state']}: {res.get('message', '')}")
        if res["state"] != "update_available":
            _pause(a.pause)
            return EXIT.get(res["state"], 1)
        if _answer(f"Install version {res['to_version']} now? Medverse will close for a few minutes. Type yes: ").strip().lower() != "yes":
            print("Nothing was changed.")
            _pause(a.pause)
            return 0
        args = _apply_args(a, home)
        if selfcopy.should_relaunch(selfcopy.own_exe(), cfg.app_dir, from_runner=a.from_runner):
            return relaunch(cfg, args, popen=popen, pid=pid)
        a.from_runner = True
        a.command = "apply"

    confirm = None if a.yes or a.command == "check" else (lambda: _answer("Is all work in Medverse saved (no bill open)? Type yes: ").strip().lower() == "yes")
    up = Updater(cfg, ports, notes_cb=lambda n: print("Release notes:\n" + n), progress_cb=None, confirm_cb=confirm)
    res = up.run(check_only=a.command == "check")
    print(f"{res['state']}: {res.get('message', '')}")
    _pause(a.pause)
    return EXIT.get(res["state"], 1)


if __name__ == "__main__":
    sys.exit(main())
