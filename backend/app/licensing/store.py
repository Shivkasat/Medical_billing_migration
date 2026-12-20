"""Licence file on disk (S3b): <ProgramData>\\Medverse\\license\\licence.json

Content = {"record": {...}, "mac": "<hex>"}. The record holds the signed token AND the local state that is not signed by the
server (device_secret, last trusted time, last verdict). The MAC is HMAC-SHA256 keyed from SECRET_KEY over the canonical JSON of the
record, so an edited file (changed secret, moved "last trusted time", removed verdict) is detected and treated as `tampered`.
This stops casual edits; a local administrator who can read secret.key can forge it (an offline licence cannot defend against that).

* Writes are atomic (temp file in the same folder, fsync, os.replace). POSIX mode 0600.
* Folder ACL: the INSTALLER / `python -m app.desktop acl` protects <ProgramData>\\Medverse\\license (acl.harden_install_dirs). This module does not
  change ACLs: doing it from the service could lock the service account out. Windows ACL check = PENDING MANUAL TEST.
* device_secret is shown once by the server and kept here in clear text inside the protected folder. It never goes to logs or the API.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import tempfile
import time
from pathlib import Path

FILE_NAME = "licence.json"
SCHEMA = 1


class StoreProblem(Exception):
    """The file exists but cannot be trusted (unreadable, bad JSON, bad MAC, wrong schema)."""


def mac_key_from_secret(secret_key: str) -> bytes:
    return hmac.new(secret_key.encode("utf-8"), b"medverse-licence-file-v1", hashlib.sha256).digest()


def _canon(record: dict) -> bytes:
    return json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


class LicenceStore:
    def __init__(self, directory: Path, mac_key: bytes, guard=None):
        self.dir = Path(directory)
        self.path = self.dir / FILE_NAME
        self._mac_key = mac_key
        self.guard = guard

    def _mac(self, record: dict) -> str:
        return hmac.new(self._mac_key, _canon(record), hashlib.sha256).hexdigest()

    def exists(self) -> bool:
        return self.path.exists()

    def load(self) -> dict | None:
        """The record, None when there is no file. Raises StoreProblem when the file cannot be trusted."""
        try:
            raw = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        except (OSError, UnicodeDecodeError):
            raise StoreProblem("unreadable") from None
        try:
            doc = json.loads(raw)
            record, mac = doc["record"], doc["mac"]
        except (ValueError, KeyError, TypeError):
            raise StoreProblem("not a licence file") from None
        if not isinstance(record, dict) or not isinstance(mac, str) or not hmac.compare_digest(mac, self._mac(record)):
            raise StoreProblem("integrity check failed")
        if record.get("schema") != SCHEMA or not isinstance(record.get("licence"), dict) or not isinstance(record.get("state"), dict):
            raise StoreProblem("unsupported content")
        if self.guard is not None:
            self.guard.check(record)
        return record

    def save(self, record: dict) -> None:
        record = dict(record, schema=SCHEMA)
        if self.guard is not None:
            self.guard.save(record, self._publish)
            return
        self._publish(record)

    def _publish(self, record: dict) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        payload = json.dumps({"record": record, "mac": self._mac(record)}, indent=1, sort_keys=True)
        fd, tmp = tempfile.mkstemp(prefix=".licence-", suffix=".tmp", dir=str(self.dir))
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(payload)
                fh.flush()
                os.fsync(fh.fileno())
            try:
                os.chmod(tmp, 0o600)
            except OSError:
                pass
            for attempt in range(5):
                try:
                    os.replace(tmp, self.path)
                    break
                except PermissionError:
                    if attempt == 4:
                        raise
                    time.sleep(0.05 * (attempt + 1))
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def delete(self) -> None:
        if self.guard is not None:
            self.guard.invalidate()
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass
