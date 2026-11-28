"""python -m medverse_updater  check | apply | status   (run as administrator on the PC; the installer needs it)

  check   asks the update server, verifies the signature, prints the release notes. Changes nothing. Exit 0 = nothing to do or update available (see output), 1 = refused / failed.
  apply   the whole update (download, verify, safe check, backup, upgrade, health check, roll back on failure). Exit 0 = updated or up to date, 10 = postponed (not safe), 1 = failed (nothing changed),
          2 = rolled back (the old version runs again), 3 = roll back failed (needs support).
  status  prints the last update result.
Configuration: <home>\\config\\updater.json  {"base_url": "https://downloads.example.com", "channel": "stable", "app_dir": "C:\\\\Program Files\\\\Medverse",
"service_name": "Medverse", "trusted_thumbprints": ["<40 hex>"], "public_keys": "<path of update_public_keys.json>"}"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import verify as V
from .authenticode import PowerShellVerifier
from .flow import Config, Ports, Updater
from .ports import LoopbackJson, ScService, ServiceExeBackup, SilentInstaller
from .state import LAST_RESULT

EXIT = {"up_to_date": 0, "update_available": 0, "success": 0, "deferred": 10, "failed_no_change": 1, "needs_manual": 1, "rolled_back": 2, "rollback_failed": 3}


def default_home() -> Path:
    pd = os.environ.get("MEDVERSE_HOME") or (os.path.join(os.environ["ProgramData"], "Medverse") if os.environ.get("ProgramData") else "")
    if not pd:
        raise SystemExit("MEDVERSE_HOME or ProgramData is not set")
    return Path(pd)


def build(home: Path, channel_override: str | None = None):
    cfgd = json.loads((home / "config" / "updater.json").read_text(encoding="utf-8"))
    app_dir = Path(cfgd["app_dir"])
    keys = V.load_public_keys(json.loads(Path(cfgd["public_keys"]).read_text(encoding="utf-8")))
    cfg = Config(home=home, app_dir=app_dir, base_url=cfgd["base_url"], keys=keys, channel=channel_override or cfgd.get("channel", "stable"))
    ports = Ports(health=LoopbackJson(cfgd.get("local_url", "http://127.0.0.1:8470")), service=ScService(cfgd.get("service_name", "Medverse")),
                  backup=ServiceExeBackup(str(app_dir / "service" / "medverse_service.exe"), str(home)), installer=SilentInstaller(),
                  authenticode=PowerShellVerifier(cfgd.get("trusted_thumbprints", [])))
    return cfg, ports


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="medverse_updater")
    ap.add_argument("command", choices=["check", "apply", "status"])
    ap.add_argument("--home"); ap.add_argument("--channel", choices=["stable", "beta"])
    ap.add_argument("--wait-seconds", type=float, default=0.0, help="apply: wait this long for Medverse to be idle before postponing")
    ap.add_argument("--yes", action="store_true", help="apply: do not ask 'is all work saved?'")
    a = ap.parse_args(argv)
    home = Path(a.home) if a.home else default_home()
    if a.command == "status":
        p = home / "updates" / LAST_RESULT
        print(p.read_text(encoding="utf-8") if p.exists() else '{"state": "none"}')
        return 0
    cfg, ports = build(home, a.channel)
    cfg.safe_wait_seconds = a.wait_seconds
    confirm = None if a.yes or a.command == "check" else (lambda: input("Is all work in Medverse saved (no bill open)? Type yes: ").strip().lower() == "yes")
    up = Updater(cfg, ports, notes_cb=lambda n: print("Release notes:\n" + n), progress_cb=None, confirm_cb=confirm)
    res = up.run(check_only=a.command == "check")
    print(f"{res['state']}: {res.get('message', '')}")
    return EXIT.get(res["state"], 1)


if __name__ == "__main__":
    sys.exit(main())
