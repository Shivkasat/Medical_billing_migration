"""Signing of update manifests with the UPDATE key (never the licence key). The private key lives only in the environment or in
a file OUTSIDE the repo; it is never written, logged or put in an exception message."""
from __future__ import annotations

import base64
import binascii
import os
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey  # noqa: F401 (also used by __main__)

from . import update_verify as V

ENV_KEY_B64 = "MEDVERSE_UPDATE_SIGNING_KEY_B64"
ENV_KEY_FILE = "MEDVERSE_UPDATE_SIGNING_KEY_FILE"
REPO_ROOT = Path(__file__).resolve().parents[2]


class SigningError(RuntimeError):
    """Never contains key material."""


def decode_private_key(material: str | bytes) -> Ed25519PrivateKey:
    data = (material.encode() if isinstance(material, str) else material).strip()
    try:
        if data.startswith(b"-----BEGIN"):
            key = serialization.load_pem_private_key(data, password=None)
            if not isinstance(key, Ed25519PrivateKey):
                raise SigningError("signing key is not an Ed25519 key")
            return key
        text = data.decode("ascii")
        raw = base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
        if len(raw) != 32:
            raise SigningError("signing key must be a 32-byte Ed25519 seed")
        return Ed25519PrivateKey.from_private_bytes(raw)
    except SigningError:
        raise
    except (binascii.Error, ValueError, UnicodeDecodeError, TypeError):
        raise SigningError("signing key could not be read (expected base64 seed or PKCS#8 PEM)") from None


def _inside(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def load_private_key(env: dict | None = None, repo_root: Path = REPO_ROOT) -> Ed25519PrivateKey:
    env = os.environ if env is None else env
    if env.get(ENV_KEY_B64):
        return decode_private_key(env[ENV_KEY_B64])
    if env.get(ENV_KEY_FILE):
        p = Path(env[ENV_KEY_FILE])
        if _inside(p, repo_root):                         # a key file inside the repo would be committed one day: refuse
            raise SigningError(f"{ENV_KEY_FILE} points inside the repository; keep the private key outside it")
        try:
            return decode_private_key(p.read_bytes())
        except OSError:
            raise SigningError(f"{ENV_KEY_FILE} could not be read") from None
    raise SigningError(f"no update signing key: set {ENV_KEY_FILE} (path outside the repo) or {ENV_KEY_B64}")


def public_raw(key: Ed25519PrivateKey) -> bytes:
    return key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def generate_keypair() -> tuple[str, str]:
    """(private seed base64url, public key base64). The caller decides where the private half goes; this module never writes it."""
    key = Ed25519PrivateKey.generate()
    seed = key.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption())
    return V.b64u_encode(seed), base64.b64encode(public_raw(key)).decode()


def sign_payload(payload: dict, key: Ed25519PrivateKey, kid: str) -> dict:
    sig = key.sign(V.signing_input(payload))
    return {"payload": payload, "signature": {"alg": "Ed25519", "kid": kid, "sig": V.b64u_encode(sig)}}
