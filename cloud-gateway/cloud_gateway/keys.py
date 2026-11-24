"""The accepted licence PUBLIC keys (same file format as the licence server / desktop key list).

Only keys with purpose "licence" are accepted (the update-manifest key is a different key pair). Every listed kid verifies
(active / next / retiring), exactly like the desktop. A prod gateway refuses a key file whose environment is not "prod".
"""
from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

_STATUSES = ("active", "next", "retiring")


class KeyFileError(RuntimeError):
    pass


@dataclass(frozen=True)
class KeySet:
    environment: str
    keys: Mapping[str, bytes]        # kid -> raw 32 byte public key
    active_kid: str


def parse_key_file(doc: dict) -> KeySet:
    if not isinstance(doc, dict) or doc.get("purpose") != "licence":
        raise KeyFileError("key file purpose must be 'licence'")
    if doc.get("schema") != 1:
        raise KeyFileError("unsupported key file schema")
    keys: dict[str, bytes] = {}
    active: list[str] = []
    for item in doc.get("keys") or []:
        if not isinstance(item, dict) or item.get("alg") != "Ed25519" or item.get("status") not in _STATUSES:
            raise KeyFileError("key entry needs alg Ed25519 and a known status")
        if any(w in str(name).lower() for name in item for w in ("private", "secret", "seed")):
            raise KeyFileError("key file must not contain private material")
        try:
            raw = base64.b64decode(item["public_key_b64"], validate=True)
            Ed25519PublicKey.from_public_bytes(raw)
        except Exception:
            raise KeyFileError(f"key {item.get('kid')!r} is not a valid Ed25519 public key") from None
        kid = item.get("kid")
        if not isinstance(kid, str) or not kid or kid in keys:
            raise KeyFileError("missing or duplicate kid")
        keys[kid] = raw
        if item["status"] == "active":
            active.append(kid)
    if len(active) != 1:
        raise KeyFileError("the key file needs exactly one active key")
    return KeySet(str(doc.get("environment", "prod")), keys, active[0])


def load_key_file(path: Path, *, run_env: str) -> KeySet:
    try:
        ks = parse_key_file(json.loads(Path(path).read_text(encoding="utf-8")))
    except (OSError, ValueError) as exc:
        raise KeyFileError(f"cannot read the key file ({type(exc).__name__})") from None
    if run_env == "prod" and ks.environment != "prod":
        raise KeyFileError("a prod gateway refuses a key file whose environment is not 'prod' (it is a dev/test key set)")
    return ks
