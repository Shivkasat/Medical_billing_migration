"""S7: TOTP (RFC 6238: HMAC-SHA1, 30 s steps, 6 digits) for admin logins, standard library only.
The secret is encrypted with Fernet (key LICENSE_MFA_KEY) before it is stored and is shown ONCE, at set-up. A code is accepted for the current step and one step either
side (clock drift), and never twice: the last accepted step is stored and a code of an older or equal step is refused (replay)."""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
from urllib.parse import quote

from cryptography.fernet import Fernet, InvalidToken

STEP = 30
DIGITS = 6
WINDOW = 1


def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def _key(secret_b32: str) -> bytes:
    return base64.b32decode(secret_b32 + "=" * (-len(secret_b32) % 8), casefold=True)


def code_at(secret_b32: str, step: int) -> str:
    mac = hmac.new(_key(secret_b32), struct.pack(">Q", step), hashlib.sha1).digest()
    off = mac[-1] & 0x0F
    return str((struct.unpack(">I", mac[off:off + 4])[0] & 0x7FFFFFFF) % 10 ** DIGITS).zfill(DIGITS)


def step_of(epoch_seconds: float) -> int:
    return int(epoch_seconds // STEP)


def verify(secret_b32: str, code: str, now_epoch: float, last_step: int | None) -> int | None:
    """The accepted time step, or None. Only steps NEWER than last_step count."""
    code = (code or "").strip().replace(" ", "")
    if len(code) != DIGITS or not code.isdigit():
        return None
    cur = step_of(now_epoch)
    for step in range(cur - WINDOW, cur + WINDOW + 1):
        if last_step is not None and step <= last_step:
            continue
        if hmac.compare_digest(code_at(secret_b32, step), code):
            return step
    return None


def otpauth_uri(secret_b32: str, username: str, issuer: str = "Medverse licence server") -> str:
    return f"otpauth://totp/{quote(issuer)}:{quote(username)}?secret={secret_b32}&issuer={quote(issuer)}&algorithm=SHA1&digits={DIGITS}&period={STEP}"


def encrypt(key: str, secret_b32: str) -> str:
    return Fernet(key.encode()).encrypt(secret_b32.encode()).decode()


def decrypt(key: str, token: str) -> str | None:
    try:
        return Fernet(key.encode()).decrypt(token.encode()).decode()
    except (InvalidToken, ValueError):
        return None
