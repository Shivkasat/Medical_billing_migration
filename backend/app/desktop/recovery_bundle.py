"""Portable encrypted backups using PyCA's authenticated AES-GCM implementation.

Recovery keys are random keys, not passwords. Keep a separate offline copy.
The local managed dump remains ACL-protected for migrations and fast recovery.
"""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import secrets
import shutil
import tempfile
import zipfile
from dataclasses import fields

from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.exceptions import InvalidTag

from app.desktop.backup import BackupError, _sha256
from app.desktop.backup_state import utc_now

MAGIC = b"MEDIVERSE-RECOVERY-1\n"
CHUNK = 1024 * 1024
CONFIG = frozenset({"secret.key", "db.key", "pg_admin.key", "medverse.env"})


def classify_storage(paths):
    """New managed storage must acquire a recovery action, not disappear silently."""
    if {field.name for field in fields(paths)} - {"root", "config", "data", "logs", "backups", "license"}:
        raise BackupError("A new managed storage category needs a recovery inventory before portable protection is complete.")
    known_root = {"config", "data", "logs", "backups", "license", "updates", "service"}
    known_root.update(path.name for path in paths.all_dirs() if path.parent == paths.root)
    if any(item.name not in known_root for item in paths.root.iterdir()):
        raise BackupError("Unclassified installation storage needs support review before portable protection is complete.")
    if any(item.name not in {"pgdata", "pgdata.initializing", "run"} for item in paths.data.iterdir()):
        raise BackupError("Unclassified file-backed application data needs a recovery action before portable protection is complete.")


def new_key():
    return base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii")


def decode_key(value):
    try:
        key = base64.b64decode(value.strip(), altchars=b"-_", validate=True)
        if len(key) != 32:
            raise ValueError()
        return key
    except (ValueError, TypeError) as exc:
        raise BackupError("Invalid recovery key. Use the separately saved recovery key.") from exc


def encrypt_file(source, target, key):
    nonce = secrets.token_bytes(12)
    encryptor = Cipher(algorithms.AES(decode_key(key)), modes.GCM(nonce)).encryptor()
    encryptor.authenticate_additional_data(MAGIC)
    temporary = target.with_suffix(target.suffix + ".part")
    try:
        with Path(source).open("rb") as src, temporary.open("xb") as out:
            out.write(MAGIC + nonce)
            while block := src.read(CHUNK):
                out.write(encryptor.update(block))
            out.write(encryptor.finalize())
            out.write(encryptor.tag)
            out.flush()
            os.fsync(out.fileno())
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)


def decrypt_file(source, target, key):
    source, target = Path(source), Path(target)
    remaining = source.stat().st_size - len(MAGIC) - 12 - 16
    if remaining < 0:
        raise BackupError("Incomplete recovery bundle.")
    try:
        with source.open("rb") as src:
            if src.read(len(MAGIC)) != MAGIC:
                raise BackupError("Unsupported recovery bundle format.")
            nonce = src.read(12)
            src.seek(-16, os.SEEK_END)
            tag = src.read(16)
            src.seek(len(MAGIC) + 12)
            decryptor = Cipher(algorithms.AES(decode_key(key)), modes.GCM(nonce, tag)).decryptor()
            decryptor.authenticate_additional_data(MAGIC)
            with target.open("xb") as out:
                while remaining:
                    block = src.read(min(CHUNK, remaining))
                    if not block:
                        raise BackupError("Incomplete recovery bundle.")
                    remaining -= len(block)
                    out.write(decryptor.update(block))
                out.write(decryptor.finalize())
                out.flush()
                os.fsync(out.fileno())
    except (InvalidTag, OSError, BackupError):
        target.unlink(missing_ok=True)
        raise BackupError("Bundle verification failed. Check the recovery key and file integrity.") from None


def create_bundle(service, info, key):
    from app.desktop.backup_state import operation_lock
    with operation_lock(service):
        return _create_bundle(service, info, key)


def _create_bundle(service, info, key):
    problems = service.verify_backup(info.file)
    if problems or not info.inventory:
        raise BackupError("A fully inventoried, verified database backup is required for a portable bundle.")
    if any(name != "plpgsql" for name, version in info.inventory.get("extensions", [])) or info.inventory.get("custom_tablespaces") or any(name not in ("sql", "plpgsql") for name in info.inventory.get("routine_languages", [])):
        raise BackupError("Unclassified database extension, tablespace or routine dependency needs a supported recovery recipe before portable protection is complete.")
    config = service.m.s.paths.config
    classify_storage(service.m.s.paths)
    if not (config / "secret.key").is_file():
        raise BackupError("The existing shop session/encryption secret is required for recovery.")
    known = CONFIG | {"install.json", "updater.json", "sync_pairing.code", "tls", "backup-settings.json", "backup-recovery-key.json"}
    if any(item.name not in known for item in config.iterdir()):
        raise BackupError("Unclassified installation configuration exists. Support must add its recovery action before portable protection can be complete.")
    if not info.recovery_config or any(_sha256(config / name) != digest for name, digest in info.recovery_config.items()):
        raise BackupError("Recovery configuration no longer matches this database recovery point. Create a new backup.")
    target = info.file.with_suffix(".mvrecovery")
    manifest = {"format": 1, "created_utc": info.created_utc, "files": {},
                "recovery_actions": {"database": "logical restore into managed PostgreSQL",
                    "secret.key": "preserve encryption identity; install offline before app start",
                    "db.key": "reference only; fresh cluster keeps its newly provisioned DB credentials",
                    "pg_admin.key": "reference only; original key needed only for original physical cluster",
                    "medverse.env": "reference only; review machine-specific paths and network settings",
                    "licence": "supported reactivation/rebinding required on replacement PC",
                    "gmail": "reconnect Google account on replacement PC",
                    "tls": "regenerate per-machine LAN identity and trust through installer"}}
    # Supported desktop uploaded assets live in the database. Never sweep arbitrary
    # ProgramData directories, signing keys or machine credentials into a bundle.
    with tempfile.TemporaryDirectory(prefix="bundle-", dir=service.dir) as work:
        archive = Path(work) / "recovery.zip"
        sources = {"database.dump": info.file, "database.json": info.file.with_suffix(".json")}
        sources.update({"config/" + name: config / name for name in CONFIG if (config / name).exists()})
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_STORED, allowZip64=True) as out:
            for name, source in sources.items():
                if source.is_symlink() or not source.is_file():
                    raise BackupError("A required recovery file is linked or unavailable.")
                before = (_sha256(source), source.stat().st_size)
                out.write(source, name)
                if before != (_sha256(source), source.stat().st_size):
                    raise BackupError("Recovery configuration changed during capture. Retry the backup.")
                manifest["files"][name] = {"sha256": before[0], "size": before[1]}
            out.writestr("recovery.json", json.dumps(manifest))
        encrypt_file(archive, target, key)
        # Verify authenticated encryption before advertising a complete bundle.
        checked = Path(work) / "checked.zip"
        decrypt_file(target, checked, key)
        if _sha256(checked) != _sha256(archive):
            target.unlink(missing_ok=True)
            raise BackupError("Encrypted bundle verification failed.")
    return target


def unpack_bundle(bundle, key, destination):
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=False)
    archive = destination / "verified.zip"
    decrypt_file(bundle, archive, key)
    allowed = {"database.dump", "database.json", "recovery.json"} | {"config/" + name for name in CONFIG}
    with zipfile.ZipFile(archive) as src:
        names = src.namelist()
        if len(names) != len(set(names)) or not set(names) <= allowed or not {"database.dump", "database.json", "recovery.json", "config/secret.key"} <= set(names):
            raise BackupError("Unsupported or incomplete recovery inventory.")
        if src.getinfo("recovery.json").file_size > 1024 * 1024:
            raise BackupError("Invalid recovery inventory size.")
        manifest = json.loads(src.read("recovery.json"))
        if manifest.get("format") != 1 or set(manifest.get("files", {})) != set(names) - {"recovery.json"}:
            raise BackupError("Recovery inventory does not match bundle contents.")
        required = sum(entry["size"] for entry in manifest["files"].values())
        if shutil.disk_usage(destination).free < required + 50 * CHUNK:
            raise BackupError("Not enough free space to open recovery bundle.")
        for name, entry in manifest["files"].items():
            item = src.getinfo(name)
            if item.file_size != entry["size"] or (name.startswith("config/") and item.file_size > 1024 * 1024):
                raise BackupError("Invalid recovery file size.")
            target = destination / name
            target.parent.mkdir(parents=True, exist_ok=True)
            with src.open(name) as inp, target.open("xb") as out:
                shutil.copyfileobj(inp, out, CHUNK)
            if _sha256(target) != entry["sha256"]:
                raise BackupError("Recovery file does not match its protected inventory.")
    archive.unlink()
    return manifest


def copy_verified(bundle, destination):
    """Destination is locally configured by installation administration, never a browser path."""
    destination = Path(destination)
    if not destination.is_dir() or destination.is_symlink():
        raise BackupError("External backup drive is unavailable.")
    target = destination / bundle.name
    temporary = destination / (bundle.name + ".part")
    try:
        with bundle.open("rb") as inp, temporary.open("xb") as out:
            shutil.copyfileobj(inp, out, CHUNK)
            out.flush()
            os.fsync(out.fileno())
        if _sha256(temporary) != _sha256(bundle):
            raise BackupError("External copy failed read-back verification.")
        os.replace(temporary, target)
        return {"state": "verified", "at": utc_now(), "file": bundle.name}
    finally:
        temporary.unlink(missing_ok=True)
