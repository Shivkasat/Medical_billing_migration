"""Helper the Windows installer (Inno Setup, local-first step S3c) calls, so that every decision lives in tested Python and not in Pascal.

    medverse_service.exe tool detect    --home H
    medverse_service.exe tool configure --home H --mode single|lan_server|lan_client|sync [--version V] [--pg-bin P]
                                        [--server-url U] [--device-name N] [--pairing-code-file F] [--upgrade]
    medverse_service.exe tool acl --home H [--account "NT SERVICE\\Medverse"]
    medverse_service.exe tool service-xml --template T --out O --exe E --home H --mode M [--service-name Medverse]
    medverse_service.exe tool firewall add|remove|status [--port 8443] [--discovery-port 8444] [--program EXE]      (S4a, Windows, elevated)
    medverse_service.exe tool ledger-check --home H       (S5a: counters vs inventory ledger; exit 1 when they disagree)
    medverse_service.exe tool lan-check [--pg-port N]     (exit 1 when PostgreSQL answers on a LAN address)
    medverse_service.exe tool lan-cert ensure|rotate|show --home H [--hostname NAME]                              (S4a)
    (also: python -m app.desktop.installer_tool ...)

Everything is written under <ProgramData>\\Medverse\\config:
    install.json   marker of an installation: {schema, mode, version, installed_at, server_url?, device_name?}. NO secret in it.
                   Its existence is how the next Medverse_Setup.exe knows it must run in UPGRADE mode.
    medverse.env   non-secret settings (only created when missing: an upgrade never rewrites the owner's file)
    sync_pairing.code   sync mode only: the pairing code the owner typed, kept in the folder the ACL step locks down (read by S5). Passed in a FILE,
                   never on the command line (a command line is visible to every user and ends in logs).

Rules enforced here (and tested):
* lan_client = launcher only: no database folders, no env file, no service, no PostgreSQL. Only the marker and the server address.
* An upgrade keeps the mode, the owner's env file, the licence folder and the data: configure --upgrade only refreshes the version.
* Server address: http(s)://host[:port] only; no user name / password / path / query; checked before anything is written.
* Nothing here ever prints or logs the pairing code.
Exit codes: 0 ok, 1 refused (message on stderr), 2 bad usage.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit
from xml.sax.saxutils import escape

from app import runtime

INSTALL_FILE = "install.json"
PAIRING_FILE = "sync_pairing.code"
SCHEMA = 1
MODES = (runtime.SINGLE, runtime.LAN_SERVER, runtime.LAN_CLIENT, runtime.SYNC)
_HOST = re.compile(r"^(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*$")
_DEVICE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.-]{1,59}$")
_VERSION = re.compile(r"^[0-9A-Za-z][0-9A-Za-z._+-]{0,39}$")
_SERVICE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,31}$")


class Refused(Exception):
    pass


# ── validation ─────────────────────────────────────────────────────────────────

def check_server_url(raw: str) -> str:
    """The address a LAN client PC opens. Returns it normalised (scheme://host[:port]); raises Refused with a message the wizard can show."""
    value = (raw or "").strip()
    if not value:
        raise Refused("Enter the address of the Medverse server PC, for example https://SHOP-PC:8443")
    if "://" not in value:
        value = "https://" + value
    try:
        u = urlsplit(value)
        port = u.port
    except ValueError:
        raise Refused("The server address is not valid.") from None
    if u.scheme not in ("http", "https"):
        raise Refused("The server address must start with http:// or https://")
    if u.username or u.password:
        raise Refused("The server address must not contain a user name or password.")
    if u.path not in ("", "/") or u.query or u.fragment:
        raise Refused("Enter only the address of the server PC (no page name after it).")
    host = u.hostname or ""
    if not host or not (_HOST.match(host) or re.match(r"^\d{1,3}(\.\d{1,3}){3}$", host)):
        raise Refused("The server name or IP address is not valid.")
    if host in ("0.0.0.0", "255.255.255.255"):
        raise Refused("That is not the address of a PC. Use the name or the IP address of the server PC.")
    if port is not None and not (1 <= port <= 65535):
        raise Refused("The port number is not valid.")
    return f"{u.scheme}://{host}" + (f":{port}" if port else "")


def check_device_name(raw: str) -> str:
    v = (raw or "").strip()
    if not _DEVICE.match(v):
        raise Refused("Device name: 2 to 60 characters, letters, digits, space . _ -")
    return v


def check_mode(raw: str) -> str:
    v = (raw or "").strip().lower()
    if v not in MODES:
        raise Refused(f"Unknown install type {raw!r}. Allowed: {', '.join(MODES)}.")
    return v


# ── files ──────────────────────────────────────────────────────────────────────

def _atomic_write(path: Path, text: str, mode: int | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        if mode is not None:
            try:
                os.chmod(tmp, mode)
            except OSError:
                pass
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _paths(home: str) -> runtime.Paths:
    return runtime.resolve_paths({"MEDVERSE_HOME": home})


def read_marker(home: str) -> dict | None:
    """install.json of an existing installation, None when there is none. A damaged marker is refused, never guessed."""
    p = _paths(home).config / INSTALL_FILE
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        raise Refused(f"{p} exists but cannot be read. Nothing was changed. Restore it from a backup or ask the vendor.") from None
    if not isinstance(doc, dict) or doc.get("schema") != SCHEMA or doc.get("mode") not in MODES:
        raise Refused(f"{p} is not a valid install marker. Nothing was changed.")
    return doc


def detect(home: str) -> dict:
    m = read_marker(home)
    if m is None:
        return {"installed": False, "upgrade": False}
    return {"installed": True, "upgrade": True, "mode": m["mode"], "version": m.get("version"), "server_url": m.get("server_url"),
            "has_database_folder": _paths(home).data.exists()}


ENV_TEXT = """# Medverse settings of this PC (written by the installer; safe to edit, never put a password in this file).
# See medverse.env.example in the program folder for every option.
APP_ENV=production
{pg}"""


def check_license_url(url: str) -> str:
    """The licence server address the customer's app will use (S7 follow-up): https, or http only for this PC (same rule as the app itself)."""
    from app.licensing.transport import TransportError, validate_base_url
    if re.search(r"[\s\"]", url or ""):
        raise Refused("The licence server address is not valid.")
    try:
        return validate_base_url(url)
    except TransportError as exc:
        raise Refused(str(exc)) from None


def configure(home: str, mode: str, *, version: str, pg_bin: str | None = None, server_url: str | None = None,
              device_name: str | None = None, pairing_code: str | None = None, upgrade: bool = False, now: datetime | None = None,
              license_url: str | None = None) -> dict:
    existing = read_marker(home)
    if upgrade:
        if existing is None:
            raise Refused("There is no installation to upgrade in this folder.")
        mode = existing["mode"]                       # the chosen mode is kept, whatever the caller says
    else:
        mode = check_mode(mode)
        if existing is not None and existing["mode"] != mode:
            raise Refused(f"This PC is already installed as '{existing['mode']}'. To change the install type, uninstall first (your data is kept) "
                          "or ask the vendor; the installer will not switch it silently.")
    if not _VERSION.match(version or ""):
        raise Refused("The program version is missing or not valid.")
    lic_checked = check_license_url(license_url) if (license_url and mode != runtime.LAN_CLIENT) else None   # before any folder is made: a bad address writes nothing
    p = _paths(home)
    marker: dict = dict(existing) if existing else {}
    marker.update(schema=SCHEMA, mode=mode, version=version)
    marker.setdefault("installed_at", (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ"))

    if mode == runtime.LAN_CLIENT:
        if not upgrade:
            marker["server_url"] = check_server_url(server_url or "")
        elif server_url:
            marker["server_url"] = check_server_url(server_url)
        if not marker.get("server_url"):
            raise Refused("A LAN client needs the server address.")
    else:
        marker.pop("server_url", None)
        p.ensure()                                    # config, data, logs, backups, license
        if not p.env_file.exists():
            pg = ""
            if pg_bin:
                if re.search(r"[\r\n\"]", pg_bin):
                    raise Refused("The PostgreSQL folder is not valid.")
                pg = f"MEDVERSE_PG_BIN={pg_bin}\n"
            lic = f"MEDVERSE_LICENSE_SERVER_URL={lic_checked}\n" if lic_checked else ""   # only into a NEW file: an existing medverse.env is never touched
            _atomic_write(p.env_file, ENV_TEXT.format(pg=pg) + lic)
    if mode == runtime.SYNC:
        if not upgrade or device_name:
            marker["device_name"] = check_device_name(device_name or "")
        if pairing_code is not None:
            code = pairing_code.strip()
            if not (6 <= len(code) <= 64) or re.search(r"\s", code):
                raise Refused("The pairing code is not valid (6 to 64 characters, no spaces).")
            _atomic_write(p.config / PAIRING_FILE, code + "\n", 0o600)
    else:
        marker.pop("device_name", None)
    p.config.mkdir(parents=True, exist_ok=True)
    _atomic_write(p.config / INSTALL_FILE, json.dumps(marker, indent=1, sort_keys=True) + "\n")
    return {"mode": mode, "version": version, "upgrade": upgrade, "env_written": mode != runtime.LAN_CLIENT, "server_url": marker.get("server_url")}


def harden(home: str, account: str | None, *, is_windows: bool | None = None, run=None) -> list[list[str]]:
    """Lock config / data / backups / license of a backend install to SYSTEM, Administrators and the service account (same as `app.desktop acl`)."""
    from app.desktop import acl as acl_mod
    m = read_marker(home)
    if m is None:
        raise Refused("There is no installation in this folder.")
    if m["mode"] == runtime.LAN_CLIENT:
        raise Refused("A LAN client has no data folders to protect.")
    try:
        return acl_mod.harden_install_dirs(_paths(home), service_account=account, is_windows=is_windows, run=run)
    except acl_mod.AclError as exc:
        raise Refused(str(exc)) from None


def service_xml(template: str, *, exe: str, home: str, mode: str, service_name: str = "Medverse", pg_bin: str | None = None) -> str:
    """Fill the installed-service template (medverse-service-installed.xml.template). Same escaping rule as the PowerShell script."""
    mode = check_mode(mode)
    if mode == runtime.LAN_CLIENT:
        raise Refused("A LAN client has no service.")
    if not _SERVICE.match(service_name):
        raise Refused("The service name is not valid.")
    values = {"@@SERVICE_NAME@@": service_name, "@@SERVICE_EXE@@": exe, "@@DEPLOY_MODE@@": mode, "@@HOME@@": home, "@@PG_BIN@@": pg_bin or ""}
    out = template
    for k, v in values.items():
        out = out.replace(k, escape(v, {'"': "&quot;"}))
    if "@@" in out:
        raise Refused("The service template still has an unfilled @@ value.")
    return out


# ── command line ───────────────────────────────────────────────────────────────

def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="installer_tool", description="Medverse installer helper")
    sub = p.add_subparsers(dest="command", required=True)
    d = sub.add_parser("detect")
    d.add_argument("--home", required=True)
    c = sub.add_parser("configure")
    c.add_argument("--home", required=True)
    c.add_argument("--mode", default="")
    c.add_argument("--version", required=True)
    c.add_argument("--pg-bin")
    c.add_argument("--server-url")
    c.add_argument("--license-url", help="address of the licence server, written into a NEW medverse.env (backend modes only)")
    c.add_argument("--device-name")
    c.add_argument("--pairing-code-file")
    c.add_argument("--upgrade", action="store_true")
    a = sub.add_parser("acl")
    a.add_argument("--home", required=True)
    a.add_argument("--account")
    x = sub.add_parser("service-xml")
    x.add_argument("--template", required=True)
    x.add_argument("--out", required=True)
    x.add_argument("--exe", required=True)
    x.add_argument("--home", required=True)
    x.add_argument("--mode", required=True)
    x.add_argument("--pg-bin")
    x.add_argument("--service-name", default="Medverse")
    f = sub.add_parser("firewall")                                  # S4a: Windows Firewall rules of the LAN Server
    f.add_argument("action", choices=["add", "remove", "status"])
    f.add_argument("--port", type=int, default=8443)
    f.add_argument("--discovery-port", type=int, default=8444)
    f.add_argument("--program")
    lc = sub.add_parser("ledger-check")                             # S5a: stock counters against the inventory ledger
    lc.add_argument("--home", required=True)
    q = sub.add_parser("lan-check")                                 # S4a: PostgreSQL must not be reachable from the network
    q.add_argument("--pg-port", type=int, default=0)
    k = sub.add_parser("lan-cert")                                  # S4a: per-store CA + server certificate
    k.add_argument("action", choices=["ensure", "rotate", "show"])
    k.add_argument("--home", required=True)
    k.add_argument("--hostname")
    ca = sub.add_parser("validate-lan-ca")
    ca.add_argument("--file", required=True)
    security = sub.add_parser("secure-execution")
    security.add_argument("--home", required=True)
    security.add_argument("--policy-only", action="store_true")
    security.add_argument("--service-account", default="NT SERVICE\\Medverse")
    integrity = sub.add_parser('verify-release')
    integrity.add_argument('--prune-assets', action='store_true')
    return p


def main(argv: list[str] | None = None) -> int:
    try:
        args = _parser().parse_args(argv)
    except SystemExit as exc:
        return 2 if exc.code else 0
    try:
        if args.command == 'verify-release':
            from app.desktop import release_integrity as integrity
            from app.desktop import windows_security
            try:
                if integrity.trust.PRODUCTION:
                    root = integrity.running_executable().parent
                    # Inno still owns writable uninstall metadata at ssPostInstall.
                    # Inspect ACLs/links here; the signed component scan separately
                    # verifies stable file contents. Runtime/updater locks stay strict.
                    windows_security.check_tree(root.parent, deny_writers=False)
                    role = 'service' if root.name == 'service' else 'launcher'
                    from app.desktop.release_cleanup import prune_obsolete_assets
                    removed = prune_obsolete_assets(root, role) if args.prune_assets else 0
                    integrity.verify_component(root, role)
                    print(json.dumps({'verified': True, 'obsolete_assets_removed': removed}))
                else:
                    print(json.dumps({'verified': False, 'development_only': True}))
            except (OSError, RuntimeError) as exc:
                raise Refused(str(exc)) from None
        elif args.command == "secure-execution":
            from app.desktop.windows_security import prepare_execution_dirs, protect_policy_files, UnsafePath
            try:
                quarantined = [] if args.policy_only else prepare_execution_dirs(args.home, service_account=args.service_account)
                if args.policy_only:
                    protect_policy_files(args.home)
                print(json.dumps({"quarantined": quarantined, "protected": True}))
            except (UnsafePath, OSError) as exc:
                raise Refused(str(exc)) from None
        elif args.command == "validate-lan-ca":
            from cryptography import x509
            from app.desktop.lan_cert import validate_local_ca, LanCertError
            try:
                cert = x509.load_pem_x509_certificate(Path(args.file).read_bytes())
                print(json.dumps({"sha256": validate_local_ca(cert)}))
            except (OSError, ValueError, LanCertError) as exc:
                raise Refused(str(exc)) from None
        elif args.command == "detect":
            print(json.dumps(detect(args.home)))
        elif args.command == "configure":
            code = None
            if args.pairing_code_file:
                try:
                    code = Path(args.pairing_code_file).read_text(encoding="utf-8")
                except OSError:
                    raise Refused("The pairing code file cannot be read.") from None
            print(json.dumps(configure(args.home, args.mode, version=args.version, pg_bin=args.pg_bin, server_url=args.server_url, license_url=args.license_url,
                                       device_name=args.device_name, pairing_code=code, upgrade=args.upgrade)))
        elif args.command == "acl":
            print(json.dumps({"protected": len(harden(args.home, args.account))}))
        elif args.command == "firewall":
            from app.desktop import firewall
            try:
                if args.action == "add":
                    print(json.dumps({"rules": firewall.run_commands(firewall.add_commands(args.port, args.discovery_port, args.program))}))
                elif args.action == "remove":
                    print(json.dumps({"rules": firewall.run_commands(firewall.remove_commands())}))
                else:
                    print(json.dumps(firewall.status()))
            except firewall.FirewallError as exc:
                raise Refused(str(exc)) from None
        elif args.command == "ledger-check":
            from sqlalchemy import create_engine
            from sqlalchemy.orm import Session
            from app.core import ledger
            from app.desktop.pg_manager import PgSettings, PostgresManager
            from app.models.platform import Client

            mgr = PostgresManager(PgSettings.from_environment({**os.environ, "MEDVERSE_HOME": args.home}))
            eng = create_engine(mgr.database_url())
            results = []
            with Session(eng) as db:
                for cid, code in db.query(Client.id, Client.client_code).all():
                    r = ledger.integrity(db, cid)
                    results.append({"client": code, "ok": r["ok"], "checked": r["checked"], "mismatches": len(r["products"]) + len(r["batches"]) + len(r["branches"])})
            print(json.dumps({"results": results, "ok": all(x["ok"] for x in results)}))
            if not all(x["ok"] for x in results):
                raise Refused("The stock counters and the inventory ledger disagree; see the numbers above and ask Medverse support.")
        elif args.command == "lan-check":
            from app.desktop import exposure, pg_manager
            port = args.pg_port or pg_manager.parse_port(os.environ.get("MEDVERSE_PG_PORT"))
            bad = exposure.exposed_on(port)
            print(json.dumps({"pg_port": port, "addresses_checked": exposure.non_loopback_addresses(), "exposed_on": bad, "ok": not bad}))
            if bad:
                raise Refused(f"PostgreSQL port {port} is reachable on {', '.join(bad)}. It must listen on 127.0.0.1 only.")
        elif args.command == "lan-cert":
            from app.desktop import lan_cert
            tls = runtime.resolve_paths({"MEDVERSE_HOME": args.home}).tls
            try:
                if args.action == "show":
                    print(json.dumps(lan_cert.describe(tls)))
                else:
                    fn = lan_cert.ensure_lan_tls if args.action == "ensure" else lan_cert.rotate_ca
                    r = fn(tls, hostname=args.hostname)
                    print(json.dumps({"ca_created": r.ca_created, "server_issued": r.server_issued, "reasons": r.reasons, **lan_cert.describe(tls)}))
            except lan_cert.LanCertError as exc:
                raise Refused(str(exc)) from None
        elif args.command == "service-xml":
            text = service_xml(Path(args.template).read_text(encoding="utf-8"), exe=args.exe, home=args.home, mode=args.mode,
                               service_name=args.service_name, pg_bin=args.pg_bin)
            _atomic_write(Path(args.out), text)
            print(json.dumps({"written": args.out}))
    except Refused as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
