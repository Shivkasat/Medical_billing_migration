"""Release metadata: version, channel, min supported version, Alembic head, notes, size, hash (the signature is added by signing.py)."""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from pathlib import Path

from . import update_verify as V

INSTALLER_NAME = "Medverse_Setup.exe"
PRODUCT = "medverse-desktop"
_REV = re.compile(r"^revision\s*(?::[^=]+)?=\s*['\"]([^'\"]+)['\"]", re.M)
_DOWN = re.compile(r"^down_revision\s*(?::[^=]+)?=\s*(.+)$", re.M)


def alembic_head(versions_dir: Path) -> str:
    """The one revision that no other revision names as its down_revision. Fails when there is not exactly one head."""
    revs, downs = set(), set()
    for f in sorted(Path(versions_dir).glob("*.py")):
        text = f.read_text(encoding="utf-8")
        m = _REV.search(text)
        if not m:
            continue
        revs.add(m.group(1))
        d = _DOWN.search(text)
        if d:
            downs.update(re.findall(r"['\"]([^'\"]+)['\"]", d.group(1)))
    heads = sorted(revs - downs)
    if len(heads) != 1:
        raise ValueError(f"expected exactly one Alembic head, found {heads}")
    return heads[0]


def sha256_file(path: Path) -> tuple[str, int]:
    h, n = hashlib.sha256(), 0
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
            n += len(chunk)
    return h.hexdigest(), n


def build_payload(*, version: str, channel: str, min_supported_version: str, db_schema_revision: str, notes: str,
                  installer: Path, fake: bool, authenticode: str, released_at: str | None = None, updater_version: str | None = None) -> dict:
    V.parse_version(version)
    V.parse_version(min_supported_version)
    if channel not in V.CHANNELS:
        raise ValueError(f"channel must be one of {V.CHANNELS}")
    if V.parse_version(min_supported_version) > V.parse_version(version):
        raise ValueError("min_supported_version cannot be newer than version")
    if authenticode not in ("signed", "unsigned", "not_run"):
        raise ValueError("authenticode must be signed | unsigned | not_run")
    digest, size = sha256_file(installer)
    return {
        "typ": V.TYP_UPDATE, "product": PRODUCT, "version": version, "channel": channel,
        "min_supported_version": min_supported_version, "db_schema_revision": db_schema_revision,
        "notes": notes, "released_at": released_at or datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "installer": {"file": INSTALLER_NAME, "path": f"releases/v{version}/{INSTALLER_NAME}", "size": size, "sha256": digest},
        # S6c: the updater program is INSIDE the installer ({app}\\updater\\medverse_updater.exe), so it is covered by the installer's size, SHA-256 and signature;
        # the manifest only says that it is there and which version it came with. None = a release made without it (never the case for a S6c build).
        "updater": ({"included": True, "version": updater_version, "location": "inside Medverse_Setup.exe, installed to {app}\\updater\\medverse_updater.exe"}
                    if updater_version else {"included": False}),
        "fake": bool(fake), "authenticode": authenticode,
    }
