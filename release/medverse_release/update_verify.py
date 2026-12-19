"""Stand-alone verifier for signed UPDATE manifests (D7: its own Ed25519 key pair, its own signing domain).

COPY THIS FILE INTO THE UPDATER (S6b). Standard library + `cryptography` only; it imports nothing from the rest of
medverse_release (a test enforces that). The licence verifier (licensing/verify.py in the desktop app) is a different file with a
different DOMAIN, so a licence signature can never pass here and an update signature can never pass there.

File format (UTF-8 JSON):
  {"payload": {...manifest fields...}, "signature": {"alg": "Ed25519", "kid": "<key id>", "sig": "<base64url>"}}
Signed bytes = DOMAIN_UPDATE + canonical JSON of "payload" (sorted keys, no spaces, UTF-8, ensure_ascii).

What the updater must call, in this order:
  payload = verify_manifest_document(text, keys, expected_channel="stable")          # signature, typ, channel, fake, shape
  decision = check_update(payload, installed_version)                                  # up_to_date | update_available; raises on downgrade / too old
  verify_installer_bytes(path_or_bytes, payload)                                       # size + SHA-256 of the downloaded file
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import re
from pathlib import Path
from typing import Mapping

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

DOMAIN_UPDATE = b"medverse-update-v1\x00"
TYP_UPDATE = "medverse-update/1"
CHANNELS = ("stable", "beta")
MAX_MANIFEST_BYTES = 64 * 1024
REQUIRED_FIELDS = ("typ", "product", "version", "channel", "min_supported_version", "db_schema_revision",
                   "notes", "released_at", "installer", "fake", "authenticode")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_VERSION_RE = re.compile(r"^(\d+)\.(\d+)(?:\.(\d+))?(?:-(beta|rc)\.(\d+))?$")


class UpdateError(Exception):
    """`code` is one of: malformed, unsupported_alg, unsupported_typ, unknown_kid, bad_signature, wrong_channel, fake_release,
    bad_version, bad_hash, bad_size, not_newer, installed_below_min_supported, wrong_registry."""

    def __init__(self, code: str, message: str = ""):
        super().__init__(message or code)
        self.code = code


def b64u_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def b64u_decode(text: str) -> bytes:
    if not isinstance(text, str) or not text or any(c not in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_-" for c in text):
        raise UpdateError("malformed", "not base64url text")
    try:
        return base64.b64decode(text + "=" * (-len(text) % 4), altchars=b"-_", validate=True)
    except (binascii.Error, ValueError) as exc:
        raise UpdateError("malformed", "bad base64url") from exc


def canonical_bytes(payload: Mapping) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def signing_input(payload: Mapping) -> bytes:
    return DOMAIN_UPDATE + canonical_bytes(payload)


def parse_version(text: str) -> tuple:
    """1.0 < 1.0.1 < 1.1-beta.1 < 1.1-rc.1 < 1.1 (a prerelease is older than its release). Anything else is rejected."""
    m = _VERSION_RE.match(text) if isinstance(text, str) else None
    if not m:
        raise UpdateError("bad_version", f"version {text!r} is not N.N[.N][-beta.N|-rc.N]")
    major, minor, patch, pre, pre_n = m.groups()
    rank = {None: 2, "rc": 1, "beta": 0}[pre]
    return (int(major), int(minor), int(patch or 0), rank, int(pre_n or 0))


def load_public_keys(registry: Mapping) -> dict[str, bytes]:
    """Read the shipped registry (keys/update_public_keys.json). Refuses a registry of another purpose (e.g. the licence keys)."""
    if not isinstance(registry, Mapping) or registry.get("purpose") != "update":
        raise UpdateError("wrong_registry", "key registry purpose must be 'update'")
    out: dict[str, bytes] = {}
    for k in registry.get("keys", []):
        if k.get("alg") != "Ed25519" or k.get("status") not in ("active", "retired"):
            continue
        raw = base64.b64decode(k["public_key_b64"])
        if len(raw) != 32:
            raise UpdateError("wrong_registry", "public key is not 32 bytes")
        out[k["kid"]] = raw
    return out


def verify_manifest_document(text: str | bytes, keys: Mapping[str, bytes], *, expected_channel: str | None = None,
                             allow_fake: bool = False) -> dict:
    raw = text.encode("utf-8") if isinstance(text, str) else text
    if len(raw) > MAX_MANIFEST_BYTES:
        raise UpdateError("malformed", "manifest too large")
    try:
        doc = json.loads(raw)
    except (ValueError, UnicodeDecodeError) as exc:
        raise UpdateError("malformed", "not JSON") from exc
    if not isinstance(doc, dict) or not isinstance(doc.get("payload"), dict) or not isinstance(doc.get("signature"), dict):
        raise UpdateError("malformed", "expected {payload, signature}")
    sig = doc["signature"]
    if sig.get("alg") != "Ed25519":                      # pinned: never "none", never a document-supplied algorithm
        raise UpdateError("unsupported_alg")
    kid = sig.get("kid")
    pub = keys.get(kid) if isinstance(kid, str) else None
    if pub is None:
        raise UpdateError("unknown_kid")
    signature = b64u_decode(sig.get("sig", ""))
    try:
        Ed25519PublicKey.from_public_bytes(pub).verify(signature, signing_input(doc["payload"]))
    except (InvalidSignature, ValueError):
        raise UpdateError("bad_signature") from None
    payload = doc["payload"]                             # only now is anything in it trusted
    if payload.get("typ") != TYP_UPDATE:
        raise UpdateError("unsupported_typ")
    missing = [f for f in REQUIRED_FIELDS if f not in payload]
    inst = payload.get("installer")
    if missing or not isinstance(inst, dict) or not all(k in inst for k in ("file", "path", "size", "sha256")):
        raise UpdateError("malformed", "missing fields: " + ",".join(missing or ["installer.*"]))
    if not isinstance(inst["sha256"], str) or not _SHA256_RE.match(inst["sha256"]) or not isinstance(inst["size"], int) or inst["size"] <= 0:
        raise UpdateError("malformed", "installer hash or size is not valid")
    if payload["channel"] not in CHANNELS:
        raise UpdateError("wrong_channel", "unknown channel")
    if expected_channel is not None and payload["channel"] != expected_channel:
        raise UpdateError("wrong_channel", f"manifest is for {payload['channel']!r}, expected {expected_channel!r}")
    if payload["fake"] is not False and not allow_fake:  # FAKE placeholder builds are never accepted by a real updater
        raise UpdateError("fake_release")
    if parse_version(payload["min_supported_version"]) > parse_version(payload["version"]):
        raise UpdateError("bad_version", "min_supported_version is newer than version")
    return payload


def check_update(payload: Mapping, installed_version: str) -> str:
    """'up_to_date' (same version), 'update_available'. Raises not_newer for an OLDER manifest (a rolled-back or replayed
    channel file must never downgrade a customer) and installed_below_min_supported when a direct upgrade is not allowed."""
    new, cur = parse_version(payload["version"]), parse_version(installed_version)
    if new < cur:
        raise UpdateError("not_newer", "manifest version is older than the installed version")
    if new == cur:
        return "up_to_date"
    if cur < parse_version(payload["min_supported_version"]):
        raise UpdateError("installed_below_min_supported", "install an intermediate version first or reinstall")
    return "update_available"


def verify_installer_bytes(source: str | Path | bytes, payload: Mapping) -> None:
    inst = payload["installer"]
    h = hashlib.sha256()
    size = 0
    if isinstance(source, (bytes, bytearray)):
        h.update(source)
        size = len(source)
    else:
        with open(source, "rb") as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                h.update(chunk)
                size += len(chunk)
    if size != inst["size"]:
        raise UpdateError("bad_size", f"installer is {size} bytes, manifest says {inst['size']}")
    if h.hexdigest() != inst["sha256"]:
        raise UpdateError("bad_hash")
