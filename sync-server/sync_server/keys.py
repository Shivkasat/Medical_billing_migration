"""PUBLIC key registries (device-token keys, ops keys) and a LOCAL signer used by tests, the dev CLI and by the licence server's copy of the issuer.

This server never needs a private key to run. `LocalSigner` exists so the token format can be tested end to end and so the licence server can import / copy
`encode_*` (S5c / the licence-server change that issues sync tokens)."""
from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from .config import ConfigError

PURPOSE_DEVICE = "licence"      # the licence server's key file; the licence server signs sync tokens with its licence key under the SYNC domain (see tokens.py)
PURPOSE_OPS = "sync-ops"


@dataclass(frozen=True)
class PublicKey:
    kid: str
    raw: bytes
    status: str


class KeyRegistry:
    def __init__(self, keys: list[PublicKey], purpose: str, environment: str = "prod"):
        kids = [k.kid for k in keys]
        if len(set(kids)) != len(kids):
            raise ConfigError("duplicate kid in the public key file")
        if not keys:
            raise ConfigError("the public key file holds no keys")
        self.keys, self.purpose, self.environment = keys, purpose, environment

    @classmethod
    def load(cls, path: Path, purpose: str) -> "KeyRegistry":
        try:
            doc = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise ConfigError(f"public key file {path} is missing or not JSON") from None
        if doc.get("purpose") != purpose:
            raise ConfigError(f"public key file purpose must be {purpose!r}")
        if doc.get("schema") != 1:
            raise ConfigError("unsupported public key file schema")
        keys: list[PublicKey] = []
        for item in doc.get("keys", []):
            if item.get("alg") != "Ed25519" or item.get("status") not in ("active", "next", "retiring"):
                raise ConfigError("public key entry needs alg Ed25519 and a known status")
            if any(w in name.lower() for name in item for w in ("private", "secret", "seed")):
                raise ConfigError("public key file must not contain a field named private, secret or seed")
            try:
                raw = base64.b64decode(item["public_key_b64"], validate=True)
                Ed25519PublicKey.from_public_bytes(raw)
            except Exception:
                raise ConfigError(f"public key {item.get('kid')!r} is not a valid Ed25519 key") from None
            keys.append(PublicKey(item["kid"], raw, item["status"]))
        return cls(keys, purpose, doc.get("environment", "prod"))

    def accepted(self) -> dict[str, bytes]:
        return {k.kid: k.raw for k in self.keys}


class LocalSigner:
    def __init__(self, kid: str, private_key: Ed25519PrivateKey | None = None):
        self.kid = kid
        self._key = private_key or Ed25519PrivateKey.generate()

    def sign(self, message: bytes) -> bytes:
        return self._key.sign(message)

    def public_key_raw(self) -> bytes:
        return self._key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)

    def public_key_file_doc(self, purpose: str, environment: str = "dev") -> dict:
        return {"schema": 1, "purpose": purpose, "environment": environment,
                "keys": [{"kid": self.kid, "alg": "Ed25519", "public_key_b64": base64.b64encode(self.public_key_raw()).decode("ascii"), "status": "active"}]}

    def __repr__(self) -> str:   # never show key material
        return f"LocalSigner(kid={self.kid!r})"
