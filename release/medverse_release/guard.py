"""What may leave this machine. Only: releases/vX/Medverse_Setup.exe, releases/vX/manifest.json, channels/*.json (and the
server-side copy download/Medverse_Setup.exe). Everything else is refused, and a folder that CONTAINS something forbidden is
refused as a whole (raw Nuitka output, .env, venv, node_modules, private keys, FAKE builds, unsigned or tampered installers)."""
from __future__ import annotations

import re
from pathlib import Path

from . import manifest as M
from . import update_verify as V

# files the build writes next to the release that are meant to stay on this machine
LOCAL_ONLY = {"release_report.json", "Medverse_Setup.sha256.txt", "PLACEHOLDER_S6B.txt", "FAKE_DO_NOT_UPLOAD.txt",
              "FAKE_public_key.json", "README_RELEASE.txt"}
FAKE_MARKER = b"FAKE - DO NOT UPLOAD"
FORBIDDEN_NAMES = {".env", "venv", ".venv", "node_modules", ".git", "__pycache__", "build", "dist", "dist-desktop"}
FORBIDDEN_SUFFIXES = (".pem", ".key", ".pfx", ".p12", ".pyc", ".pyd", ".map", ".py", ".env", ".dist", ".build", ".onefile-build")
ALLOWED_KEY = re.compile(r"^(releases/v[0-9][0-9A-Za-z.\-]*/(Medverse_Setup\.exe|manifest\.json)|channels/(latest-stable|beta)\.json|download/Medverse_Setup\.exe)$")


class PublishRefused(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def is_allowed_key(key: str) -> bool:
    return bool(ALLOWED_KEY.match(key))


def scan_folder(root: Path) -> None:
    """Refuse the whole release folder when it holds anything that must never be near an upload."""
    root = Path(root)
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root)
        parts = set(rel.parts)
        if parts & FORBIDDEN_NAMES or any(part.startswith(".env") for part in rel.parts):
            raise PublishRefused(f"forbidden item in the release folder: {rel.as_posix()}")
        if p.is_file() and (p.name.lower().endswith(FORBIDDEN_SUFFIXES) or "private" in p.name.lower() or p.name.lower().endswith("-key.txt")):
            raise PublishRefused(f"forbidden file in the release folder: {rel.as_posix()}")
        if p.is_file() and not (p.name in LOCAL_ONLY or is_allowed_key(rel.as_posix())):
            raise PublishRefused(f"unexpected file in the release folder (not on the upload list): {rel.as_posix()}")
        if p.is_dir() and p.name.endswith((".dist", ".build")):
            raise PublishRefused(f"raw Nuitka output in the release folder: {rel.as_posix()}")


def has_pe_certificate_table(path: Path) -> bool:
    """True when the PE header has a non-empty Certificate Table (an Authenticode signature is attached). This is NOT a
    verification of the signature (that needs Windows: signtool verify /pa); it only proves a signature block exists."""
    try:
        with open(path, "rb") as fh:
            head = fh.read(4096)
            if head[:2] != b"MZ":
                return False
            e_lfanew = int.from_bytes(head[0x3C:0x40], "little")
            fh.seek(e_lfanew)
            nt = fh.read(264)
        if nt[:4] != b"PE\0\0":
            return False
        magic = int.from_bytes(nt[24:26], "little")
        dd = 24 + (112 if magic == 0x20B else 96)          # start of the data directories
        off = dd + 4 * 8                                    # entry 4 = security (certificate) table
        addr = int.from_bytes(nt[off:off + 4], "little")
        size = int.from_bytes(nt[off + 4:off + 8], "little")
        return addr > 0 and size > 0
    except (OSError, IndexError):
        return False


def check_release_for_upload(root: Path, keys: dict[str, bytes], *, require_authenticode: bool = True) -> dict:
    """All checks that must pass before ANY upload operation is even planned. Returns the verified payload."""
    root = Path(root)
    if (root / "FAKE_DO_NOT_UPLOAD.txt").exists():
        raise PublishRefused("FAKE - DO NOT UPLOAD: the folder carries the fake marker file")
    scan_folder(root)
    manifests = sorted((root / "releases").glob("v*/manifest.json"))
    if len(manifests) != 1:
        raise PublishRefused(f"expected exactly one releases/vX/manifest.json, found {len(manifests)}")
    mpath = manifests[0]
    exe = mpath.parent / M.INSTALLER_NAME
    if not exe.is_file():
        raise PublishRefused("the signed Medverse_Setup.exe is missing next to its manifest")
    with open(exe, "rb") as fh:
        head = fh.read(4096)
    if FAKE_MARKER in head:
        raise PublishRefused("FAKE - DO NOT UPLOAD: the installer is a placeholder")
    try:
        payload = V.verify_manifest_document(mpath.read_bytes(), keys, allow_fake=True)
    except V.UpdateError as exc:
        raise PublishRefused(f"manifest does not verify ({exc.code})") from None
    if payload["fake"] is not False:
        raise PublishRefused("FAKE - DO NOT UPLOAD: the manifest says fake")
    if mpath.parent.name != f"v{payload['version']}":
        raise PublishRefused("folder name and manifest version differ")
    try:
        V.verify_installer_bytes(exe, payload)
    except V.UpdateError as exc:
        raise PublishRefused(f"installer does not match its manifest ({exc.code})") from None
    if require_authenticode:
        if payload["authenticode"] != "signed" or not has_pe_certificate_table(exe):
            raise PublishRefused("the installer is not Authenticode-signed (manifest field or PE certificate table missing)")
    return payload
