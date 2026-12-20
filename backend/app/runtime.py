"""
Runtime / deployment-mode helpers (local-first step S2a).

Pure functions only: nothing here runs at import time, nothing reads app.config (config.py imports THIS module,
not the other way round). Everything takes the environment mapping as an argument so tests never touch the real one.

DEPLOY_MODE
    cloud       the multi-tenant SaaS (DEFAULT, behaviour unchanged)
    single      one Windows PC, loopback HTTP only
    lan_server  the server PC of a LAN install (HTTPS, per-store local CA, S4a)
    lan_client  a client PC of a LAN install: has NO backend, so the backend refuses to start in this mode
    sync        independent PC + cloud sync (loopback HTTP like `single`)

Directories (desktop modes), all under %ProgramData%\\Medverse unless overridden:
    config\\   medverse.env (non-secret settings) + secret.key (SECRET_KEY, generated on first run)
    data\\     PostgreSQL data directory etc. (S2b)         logs\\   service / app logs
    backups\\  pg_dump files (S2b)                          license\\  signed licence file (S3b)
Overrides (tests / dev): MEDVERSE_HOME (the root) and MEDVERSE_CONFIG_DIR / MEDVERSE_DATA_DIR / MEDVERSE_LOGS_DIR /
MEDVERSE_BACKUP_DIR / MEDVERSE_LICENSE_DIR (one directory each). When %ProgramData% does not exist (Linux / macOS dev
boxes) the root falls back to ~/.medverse.
"""
from __future__ import annotations

import os
import secrets
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

CLOUD = "cloud"
SINGLE = "single"
LAN_SERVER = "lan_server"
LAN_CLIENT = "lan_client"
SYNC = "sync"

ALL_MODES = (CLOUD, SINGLE, LAN_SERVER, LAN_CLIENT, SYNC)
DESKTOP_MODES = (SINGLE, LAN_SERVER, LAN_CLIENT, SYNC)
# Modes in which this backend can actually run on a desktop install (lan_client installs contain only the launcher).
BACKEND_DESKTOP_MODES = (SINGLE, LAN_SERVER, SYNC)

ENV_FILE_NAME = "medverse.env"
SECRET_KEY_FILE_NAME = "secret.key"
_MIN_SECRET_LEN = 32

# Client-side routes of the cloud-only portals (Super Admin, Sales Executive). The desktop server answers a plain 404
# for them instead of the React shell. (The bundle itself is trimmed in S2e.)
DESKTOP_BLOCKED_SPA_PREFIXES = ("/superadmin", "/sales")


def parse_mode(raw: str | None) -> str:
    """Normalise DEPLOY_MODE. Empty / missing = cloud. Anything unknown is a startup crash (same rule as config.py)."""
    value = (raw or "").strip().lower()
    if not value:
        return CLOUD
    if value not in ALL_MODES:
        raise RuntimeError(f"Invalid DEPLOY_MODE {raw!r}. Allowed values: {', '.join(ALL_MODES)}.")
    return value


def is_desktop(mode: str) -> bool:
    return mode in DESKTOP_MODES


def require_backend_mode(mode: str) -> None:
    """lan_client has no backend/database; starting one there would create a second, disconnected shop."""
    if mode == LAN_CLIENT:
        raise RuntimeError(
            "DEPLOY_MODE=lan_client has no backend: a LAN client PC only runs the launcher and talks to the LAN server. "
            "Start the backend only with DEPLOY_MODE=cloud, single, lan_server or sync."
        )


# ── directories ────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Paths:
    root: Path
    config: Path
    data: Path
    logs: Path
    backups: Path
    license: Path

    @property
    def env_file(self) -> Path:
        return self.config / ENV_FILE_NAME

    @property
    def secret_key_file(self) -> Path:
        return self.config / SECRET_KEY_FILE_NAME

    @property
    def tls(self) -> Path:
        """LAN Server CA + server certificate (S4a). Inside config\\, which the installer's ACL step locks down."""
        return self.config / "tls"

    def all_dirs(self) -> tuple[Path, ...]:
        return (self.config, self.data, self.logs, self.backups, self.license)

    def ensure(self) -> None:
        for d in self.all_dirs():
            d.mkdir(parents=True, exist_ok=True)


def resolve_paths(environ: Mapping[str, str] | None = None) -> Paths:
    env = os.environ if environ is None else environ

    def _p(name: str) -> Path | None:
        v = (env.get(name) or "").strip()
        return Path(v) if v else None

    root = _p("MEDVERSE_HOME")
    if root is None:
        program_data = (env.get("PROGRAMDATA") or env.get("ProgramData") or "").strip()
        root = Path(program_data) / "Medverse" if program_data else Path.home() / ".medverse"
    return Paths(
        root=root,
        config=_p("MEDVERSE_CONFIG_DIR") or root / "config",
        data=_p("MEDVERSE_DATA_DIR") or root / "data",
        logs=_p("MEDVERSE_LOGS_DIR") or root / "logs",
        backups=_p("MEDVERSE_BACKUP_DIR") or root / "backups",
        license=_p("MEDVERSE_LICENSE_DIR") or root / "license",
    )


# ── SECRET_KEY persistence ───────────────────────────────────────────────────────

def load_desktop_environment(default_mode: str = "single") -> tuple[Paths, str]:
    """Read the anchored per-PC config before deriving mode and dependent paths.

    Explicit process settings win. The install marker is only a mode fallback;
    this never imports application/database settings or opens a database.
    """
    import json
    from dotenv import load_dotenv
    anchor = resolve_paths()
    load_dotenv(anchor.env_file, override=False)
    raw = (os.environ.get("DEPLOY_MODE") or "").strip()
    if not raw:
        try:
            marker = json.loads((anchor.config / "install.json").read_text(encoding="utf-8"))
            if not isinstance(marker, dict):
                raise RuntimeError("The installation marker is invalid. Repair the installation.")
            raw = marker.get("mode") or default_mode
        except FileNotFoundError:
            raw = default_mode
        if not raw:
            raise RuntimeError("DEPLOY_MODE is not set. Set single, lan_server or sync in the service settings or medverse.env.")
        if not isinstance(raw, str):
            raise RuntimeError("The installed desktop mode is invalid. Repair the installation.")
        os.environ["DEPLOY_MODE"] = raw
    return resolve_paths(), parse_mode(raw)


def load_or_create_secret_key(path: Path) -> str:
    """Return the persisted SECRET_KEY, creating it atomically on the first desktop run.

    * SECRET_KEY signs sessions + CSRF and seeds the WhatsApp token encryption, so it must NEVER change once data exists.
      A file that exists but is empty or too short is therefore an ERROR, not a reason to silently make a new key.
    * Atomic no-replace publication: concurrent starters read the winning complete file.
    * POSIX: mode 0600. Windows: the installer (S2b/S3c) must set the folder ACL; Python cannot do that portably.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        key = secrets.token_hex(32)
        from app.atomic_files import create_private_file
        try:
            create_private_file(path, (key + "\n").encode("utf-8"))
        except FileExistsError:
            pass  # Another process atomically published the complete key.
        else:
            return key
    key = path.read_text(encoding="utf-8").strip()
    for _ in range(20):
        if len(key) >= _MIN_SECRET_LEN:
            break
        # Compatibility with an older process that created the final path before writing.
        # New publishers expose only a complete file; damaged existing keys are never replaced.
        time.sleep(0.05)
        key = path.read_text(encoding="utf-8").strip()
    if len(key) < _MIN_SECRET_LEN:
        raise RuntimeError(
            f"{path} exists but does not hold a valid SECRET_KEY (need at least {_MIN_SECRET_LEN} characters). "
            "It was not replaced automatically because changing the key logs everyone out and makes stored "
            "WhatsApp tokens unreadable. Restore the file from a backup, or delete it on purpose to start a new key."
        )
    return key


# ── per-mode policy (ADR D3) ────────────────────────────────────────────────────

def cookie_secure_for(mode: str, debug: bool) -> bool:
    """cloud: unchanged (`not debug`). single / sync: loopback plain HTTP -> not Secure. lan_server: HTTPS -> Secure."""
    if mode == CLOUD:
        return not debug
    if mode in (SINGLE, SYNC):
        return False
    return True   # lan_server (and lan_client, which never serves)


def hsts_for(mode: str, debug: bool) -> bool:
    """HSTS only in cloud (unchanged). It is sticky in browsers: on a LAN hostname it would brick a later switch to HTTP (D3)."""
    return mode == CLOUD and not debug


def check_single_worker(mode: str, environ: Mapping[str, str] | None = None) -> None:
    """Desktop modes keep rate limits in memory, which is only correct with ONE process."""
    if not is_desktop(mode):
        return
    env = os.environ if environ is None else environ
    raw = (env.get("WEB_CONCURRENCY") or "").strip()
    if raw:
        try:
            n = int(raw)
        except ValueError:
            raise RuntimeError(f"WEB_CONCURRENCY={raw!r} is not a number.") from None
        if n > 1:
            raise RuntimeError(
                f"DEPLOY_MODE={mode} must run with ONE worker process (WEB_CONCURRENCY={n}). "
                "Desktop installs use in-memory rate limiting, which is wrong across several processes."
            )
