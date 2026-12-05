"""Ed25519 signers (env / AWS KMS / AWS Secrets Manager), the public key registry and token encoding.

Rules (ADR D7):
* The PRIVATE key exists only at run time: in a process environment variable / mounted secret file, in AWS KMS
  (never leaves KMS) or in AWS Secrets Manager (read once into memory). It is never written to the repo,
  to a log line, to an exception message or to test output.
* This server holds ONLY the licence signing key. The update-manifest key (S6a) is a different key pair and is never
  loaded here: `KeyRegistry` refuses any key whose purpose is not "licence".
"""
from __future__ import annotations

import base64
import binascii
import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from .config import ConfigError, Settings
from .verify import DOMAIN_KEYSET, DOMAIN_LICENCE, TYP_KEYSET, TYP_LICENCE, b64u_encode

log = logging.getLogger("license_server.keys")

KMS_MAX_MESSAGE = 4096          # AWS KMS Sign accepts 0..4096 bytes for a RAW message (verified in the AWS API reference)
KMS_KEY_SPEC = "ECC_NIST_EDWARDS25519"
KMS_ALGORITHM = "ED25519_SHA_512"   # PureEd25519; requires MessageType RAW


class SignerError(RuntimeError):
    """Never contains key material."""


class Signer(Protocol):
    kid: str

    def sign(self, message: bytes) -> bytes: ...
    def public_key_raw(self) -> bytes: ...


def _raw_public(key: Ed25519PublicKey) -> bytes:
    return key.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def decode_private_key(material: str | bytes) -> Ed25519PrivateKey:
    """Accept a base64 / base64url 32-byte seed or an unencrypted PKCS#8 PEM. Errors never echo the input."""
    data = material.encode() if isinstance(material, str) else material
    data = data.strip()
    try:
        if data.startswith(b"-----BEGIN"):
            key = serialization.load_pem_private_key(data, password=None)
            if not isinstance(key, Ed25519PrivateKey):
                raise SignerError("signing key is not an Ed25519 key")
            return key
        text = data.decode("ascii")
        raw = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4)) if ("-" in text or "_" in text) else base64.b64decode(text + "=" * (-len(text) % 4), validate=True)
        if len(raw) != 32:
            raise SignerError("signing key must be a 32-byte Ed25519 seed")
        return Ed25519PrivateKey.from_private_bytes(raw)
    except SignerError:
        raise
    except (binascii.Error, ValueError, UnicodeDecodeError, TypeError):
        raise SignerError("signing key could not be read (expected base64 seed or PKCS#8 PEM)") from None


class EnvSigner:
    """Key held in memory, loaded from an environment variable or a secret file at start."""

    def __init__(self, kid: str, private_key: Ed25519PrivateKey):
        self.kid = kid
        self._key = private_key
        self._public = _raw_public(private_key.public_key())

    def sign(self, message: bytes) -> bytes:
        return self._key.sign(message)

    def public_key_raw(self) -> bytes:
        return self._public

    def __repr__(self) -> str:   # never show key material
        return f"EnvSigner(kid={self.kid!r})"

    @classmethod
    def from_settings(cls, settings: Settings) -> "EnvSigner":
        if settings.signing_key_b64:
            material: str | bytes = settings.signing_key_b64
        elif settings.signing_key_file:
            try:
                material = Path(settings.signing_key_file).read_bytes()
            except OSError:
                raise SignerError("LICENSE_SIGNING_KEY_FILE could not be read") from None
        else:
            raise SignerError("LICENSE_SIGNER=env needs LICENSE_SIGNING_KEY_B64 or LICENSE_SIGNING_KEY_FILE")
        return cls(settings.key_id, decode_private_key(material))


class KmsSigner:
    """AWS KMS asymmetric key, key spec ECC_NIST_EDWARDS25519, algorithm ED25519_SHA_512, MessageType RAW.
    The private key never leaves KMS. `client` is a boto3 'kms' client (a fake in tests)."""

    def __init__(self, kid: str, key_id: str, client: Any):
        self.kid = kid
        self._key_id = key_id
        self._client = client
        try:
            info = client.get_public_key(KeyId=key_id)
        except Exception as exc:   # botocore errors carry no key material
            raise SignerError(f"KMS get_public_key failed: {type(exc).__name__}") from None
        if info.get("KeySpec") != KMS_KEY_SPEC:
            raise SignerError(f"KMS key spec is {info.get('KeySpec')!r}, expected {KMS_KEY_SPEC}")
        if info.get("KeyUsage") != "SIGN_VERIFY":
            raise SignerError("KMS key usage must be SIGN_VERIFY")
        if KMS_ALGORITHM not in (info.get("SigningAlgorithms") or [KMS_ALGORITHM]):
            raise SignerError(f"KMS key does not offer {KMS_ALGORITHM}")
        try:
            public = serialization.load_der_public_key(info["PublicKey"])   # DER SubjectPublicKeyInfo
        except Exception:
            raise SignerError("KMS public key is not readable") from None
        if not isinstance(public, Ed25519PublicKey):
            raise SignerError("KMS public key is not Ed25519")
        self._public = _raw_public(public)

    def sign(self, message: bytes) -> bytes:
        if len(message) > KMS_MAX_MESSAGE:
            raise SignerError("message longer than the 4096 bytes KMS accepts for a RAW message")
        try:
            out = self._client.sign(KeyId=self._key_id, Message=message, MessageType="RAW", SigningAlgorithm=KMS_ALGORITHM)
        except Exception as exc:
            raise SignerError(f"KMS sign failed: {type(exc).__name__}") from None
        return bytes(out["Signature"])

    def public_key_raw(self) -> bytes:
        return self._public

    def __repr__(self) -> str:
        return f"KmsSigner(kid={self.kid!r})"


class SecretsManagerSigner(EnvSigner):
    """Seed stored in AWS Secrets Manager (SecretString: the base64 seed, or JSON {"private_key_b64": "..."}).
    Read once at start into memory; Secrets Manager does not do Ed25519 itself, it only stores the seed."""

    @classmethod
    def from_client(cls, kid: str, secret_id: str, client: Any) -> "SecretsManagerSigner":
        try:
            value = client.get_secret_value(SecretId=secret_id)
        except Exception as exc:
            raise SignerError(f"Secrets Manager read failed: {type(exc).__name__}") from None
        raw = value.get("SecretString") or ""
        if not raw and value.get("SecretBinary"):
            raw = bytes(value["SecretBinary"]).decode("ascii", "ignore")
        raw = raw.strip()
        if raw.startswith("{"):
            try:
                raw = json.loads(raw)["private_key_b64"]
            except (ValueError, KeyError, TypeError):
                raise SignerError("secret JSON needs a private_key_b64 field") from None
        return cls(kid, decode_private_key(raw))

    def __repr__(self) -> str:
        return f"SecretsManagerSigner(kid={self.kid!r})"


def build_signer(settings: Settings, *, kms_client: Any = None, secrets_client: Any = None) -> Signer:
    if settings.signer == "env":
        return EnvSigner.from_settings(settings)
    if settings.signer == "kms":
        if not settings.kms_key_id:
            raise SignerError("LICENSE_SIGNER=kms needs LICENSE_KMS_KEY_ID")
        client = kms_client or _boto_client("kms", settings.aws_region)
        return KmsSigner(settings.key_id, settings.kms_key_id, client)
    if settings.signer == "secretsmanager":
        if not settings.secret_id:
            raise SignerError("LICENSE_SIGNER=secretsmanager needs LICENSE_SECRET_ID")
        client = secrets_client or _boto_client("secretsmanager", settings.aws_region)
        return SecretsManagerSigner.from_client(settings.key_id, settings.secret_id, client)
    raise SignerError("unknown signer")


def _boto_client(name: str, region: str | None):
    try:
        import boto3   # optional dependency (requirements-aws.txt)
    except ImportError:
        raise SignerError("boto3 is not installed (pip install -r requirements-aws.txt)") from None
    return boto3.client(name, region_name=region)


# ---------------------------------------------------------------- public key registry (rotation plan)

STATUSES = ("active", "next", "retiring")   # active: signs now | next: published to apps, not signing yet | retiring: still accepted, no new signatures


@dataclass(frozen=True)
class PublicKey:
    kid: str
    raw: bytes
    status: str
    not_before: str | None = None
    not_after: str | None = None
    note: str | None = None

    def as_json(self) -> dict:
        d = {"kid": self.kid, "alg": "Ed25519", "public_key_b64": base64.b64encode(self.raw).decode("ascii"), "status": self.status}
        if self.not_before:
            d["not_before"] = self.not_before
        if self.not_after:
            d["not_after"] = self.not_after
        if self.note:
            d["note"] = self.note
        return d


class KeyRegistry:
    """The list of accepted PUBLIC keys (file keys/license_public_keys.json). Public data; safe to commit and to embed in the desktop app."""

    def __init__(self, keys: list[PublicKey], environment: str = "prod"):
        kids = [k.kid for k in keys]
        if len(set(kids)) != len(kids):
            raise ConfigError("duplicate kid in the public key file")
        if sum(1 for k in keys if k.status == "active") != 1:
            raise ConfigError("the public key file needs exactly one key with status 'active'")
        self.keys = keys
        self.environment = environment

    @classmethod
    def load(cls, path: Path) -> "KeyRegistry":
        try:
            doc = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise ConfigError(f"public key file {path} is missing or not JSON") from None
        if doc.get("purpose") != "licence":
            raise ConfigError("public key file purpose must be 'licence' (the update-manifest key is a separate file, never loaded here)")
        if doc.get("schema") != 1:
            raise ConfigError("unsupported public key file schema")
        keys: list[PublicKey] = []
        for item in doc.get("keys", []):
            if item.get("alg") != "Ed25519" or item.get("status") not in STATUSES:
                raise ConfigError("public key entry needs alg Ed25519 and a known status")
            if any(w in name.lower() for name in item for w in ("private", "secret", "seed")):
                raise ConfigError("public key file must not contain a field named private, secret or seed")
            try:
                raw = base64.b64decode(item["public_key_b64"], validate=True)
                Ed25519PublicKey.from_public_bytes(raw)
            except Exception:
                raise ConfigError(f"public key {item.get('kid')!r} is not a valid Ed25519 key") from None
            keys.append(PublicKey(item["kid"], raw, item["status"], item.get("not_before"), item.get("not_after"), item.get("note")))
        return cls(keys, doc.get("environment", "prod"))

    def accepted(self) -> dict[str, bytes]:
        return {k.kid: k.raw for k in self.keys}

    def active(self) -> PublicKey:
        return next(k for k in self.keys if k.status == "active")

    def check_signer(self, signer: Signer) -> None:
        """Start-up self-check: the configured signer must be THE active key of the file, with the same public key,
        and a probe signature must verify. Catches a wrong kid, a swapped secret or a wrong KMS key."""
        active = self.active()
        if signer.kid != active.kid:
            raise ConfigError(f"LICENSE_KEY_ID {signer.kid!r} is not the active kid {active.kid!r} of the public key file")
        if signer.public_key_raw() != active.raw:
            raise ConfigError("the configured private key does not match the public key published for the active kid")
        probe = b"startup-probe"
        try:
            Ed25519PublicKey.from_public_bytes(active.raw).verify(signer.sign(probe), probe)
        except Exception:
            raise ConfigError("the signer produced a signature that does not verify") from None

    def export(self, generated_at: str | None = None) -> dict:
        doc: dict[str, Any] = {
            "schema": 1, "purpose": "licence", "environment": self.environment,
            "token_alg": "EdDSA", "token_typ": TYP_LICENCE,
            "keys": [k.as_json() for k in self.keys],
        }
        if generated_at:
            doc["generated_at"] = generated_at
        return doc


# ---------------------------------------------------------------- token encoding

def _encode(signer: Signer, payload: dict, typ: str, domain: bytes) -> str:
    header = {"alg": "EdDSA", "kid": signer.kid, "typ": typ}
    h = b64u_encode(json.dumps(header, separators=(",", ":"), sort_keys=True).encode())
    p = b64u_encode(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode())
    signature = signer.sign(domain + f"{h}.{p}".encode("ascii"))
    return f"{h}.{p}.{b64u_encode(signature)}"


def encode_licence_token(signer: Signer, payload: dict) -> str:
    return _encode(signer, payload, TYP_LICENCE, DOMAIN_LICENCE)


def encode_owner_recovery(signer: Signer, payload: dict) -> str:
    return _encode(signer, payload, "medverse-owner-recovery/1", b"medverse-owner-recovery/1\x00")


def encode_keyset_token(signer: Signer, registry: KeyRegistry, issued_at: str) -> str:
    return _encode(signer, {"schema": 1, "purpose": "licence", "issued_at": issued_at, "keys": [k.as_json() for k in registry.keys]}, TYP_KEYSET, DOMAIN_KEYSET)
