"""`medverse_updater write-config`: what the installer calls to create <home>\\config\\updater.json (S6c, D21 C).

The installer is Pascal and cannot be tested here, so the rules live in this tested Python (the same pattern as `tool configure`):
  * ordinary calls keep an existing updater.json. The full installer uses reset_policy to replace legacy policy with this build's trusted settings;
  * a new one needs an https update address, a channel and at least one certificate thumbprint (40 hex characters): an empty list would make
    the updater refuse every installer, so it is refused here, at install time, not found out on the day of the first update;
  * the file is written atomically (a half-written file is never seen by the updater).
"""
from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

_THUMB = re.compile(r"^[0-9A-Fa-f]{40}$")
CHANNELS = ("stable", "beta")


class ConfigError(Exception):
    pass


def parse_thumbprints(text: str) -> list[str]:
    """'AA..;BB..' or 'AA..,BB..' -> upper-case list. Spaces inside a thumbprint (as shown by Windows) are removed."""
    out = []
    for part in re.split(r"[;,]", text or ""):
        t = re.sub(r"\s+", "", part)
        if not t:
            continue
        if not _THUMB.match(t):
            raise ConfigError(f"'{t[:12]}...' is not a certificate thumbprint (40 hexadecimal characters)")
        out.append(t.upper())
    if not out:
        raise ConfigError("at least one trusted certificate thumbprint is required (an empty list would refuse every update)")
    return list(dict.fromkeys(out))


def validate_base_url(url: str) -> str:
    u = urlsplit((url or "").strip())
    if u.scheme != "https" or not u.hostname or u.username or u.password or u.query or u.fragment:
        raise ConfigError("the update address must be a plain https:// address without a user name, password, query or fragment")
    return url.strip().rstrip("/")


def build_document(*, base_url: str, channel: str, app_dir: str, service_name: str, thumbprints: str) -> dict:
    if channel not in CHANNELS:
        raise ConfigError(f"channel must be one of {CHANNELS}")
    if not str(app_dir).strip():
        raise ConfigError("the program folder is required")
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", service_name or ""):
        raise ConfigError("the service name is not valid")
    return {"base_url": validate_base_url(base_url), "channel": channel, "app_dir": str(app_dir), "service_name": service_name,
            "trusted_thumbprints": parse_thumbprints(thumbprints)}


def write_config(home: Path, *, reset_policy=False, **kw) -> tuple[str, Path]:
    """('kept' | 'written', path). Validation happens only when something would be written."""
    path = Path(home) / "config" / "updater.json"
    if path.exists() and not reset_policy:
        return "kept", path
    doc = build_document(**kw)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".updater-policy-", dir=path.parent)
    tmp = Path(temporary)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, indent=2)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)
    return "written", path
