"""The accepted licence PUBLIC keys of this build (S3b, ADR D7 rotation plan).

* Root of trust = the embedded file (embedded_keys.py). Every kid listed there is accepted (status active / next / retiring),
  so a server key rotation works without a new desktop build as long as the new kid was already listed ("next").
* The in-band `GET /v1/keys` statement is NOT honoured (decision recorded in DECISIONS.md, D7 addendum S3b): a static list is
  easier to reason about and a statement signed by a compromised key proves nothing.
* Development override: MEDVERSE_LICENSE_PUBLIC_KEYS_FILE points to another key file, but ONLY a file whose `environment` is
  "dev" or "test" is accepted, and only when the process runs with APP_ENV development/testing or with
  MEDVERSE_ALLOW_DEV_LICENCE_KEYS=1. Status then shows key_environment "dev"/"test" so nobody ships it by mistake.
"""
from __future__ import annotations

import base64
import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Mapping

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

log = logging.getLogger("medverse.licence")

_STATUSES = ("active", "next", "retiring")
try:
    from app._build_info import PRODUCTION_LICENSING
except ImportError:
    PRODUCTION_LICENSING = False


class KeyFileError(RuntimeError):
    pass


@dataclass(frozen=True)
class KeySet:
    environment: str                 # prod | dev | test
    keys: Mapping[str, bytes]        # kid -> raw 32 byte public key
    active_kid: str


def parse_key_file(doc: dict) -> KeySet:
    if not isinstance(doc, dict) or doc.get("purpose") != "licence":
        raise KeyFileError("key file purpose must be 'licence' (the update-manifest key is a different file)")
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


def load_embedded() -> KeySet:
    from app.licensing.embedded_keys import KEY_FILE
    return parse_key_file(KEY_FILE)


def resolve_keys(environ: Mapping[str, str], *, debug: bool) -> KeySet:
    """Embedded keys, unless the dev override applies (see module docstring)."""
    if PRODUCTION_LICENSING:
        keys = load_embedded()
        if keys.environment != "prod":
            raise KeyFileError("a production desktop build requires embedded production licence keys")
        return keys
    override = (environ.get("MEDVERSE_LICENSE_PUBLIC_KEYS_FILE") or "").strip()
    if not override:
        return load_embedded()
    allowed = debug or (environ.get("MEDVERSE_ALLOW_DEV_LICENCE_KEYS") or "").strip() == "1"
    if not allowed:
        log.warning("MEDVERSE_LICENSE_PUBLIC_KEYS_FILE is ignored: only development runs may replace the embedded keys.")
        return load_embedded()
    try:
        ks = parse_key_file(json.loads(Path(override).read_text(encoding="utf-8")))
    except (OSError, ValueError) as exc:
        raise KeyFileError(f"cannot read the key file override: {type(exc).__name__}") from None
    if ks.environment not in ("dev", "test"):
        raise KeyFileError("the key file override must have environment dev or test; a prod key set cannot be overridden")
    log.warning("Licence keys come from an override file (environment %s). Not for a release build.", ks.environment)
    return ks
