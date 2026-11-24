"""Licence keys, device secrets, hashes, passwords. Nothing here logs or returns a stored secret."""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

_ALPHABET = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"     # Crockford base32: no I, L, O, U
_KEY_BODY = re.compile(r"^[0-9A-HJKMNP-TV-Z]{20}$")
PREFIX = "MVLK"


def generate_licence_key() -> str:
    """MVLK-XXXXX-XXXXX-XXXXX-XXXXX : 20 random base32 characters = 100 bits from the OS CSPRNG."""
    body = "".join(secrets.choice(_ALPHABET) for _ in range(20))
    return PREFIX + "-" + "-".join(body[i:i + 5] for i in range(0, 20, 5))


def normalise_licence_key(raw: str) -> str | None:
    """Forgiving for typing (case, spaces, dashes, O/0 I/L/1 confusion). None = not a well-formed key."""
    if not isinstance(raw, str) or len(raw) > 64:
        return None
    text = re.sub(r"[\s-]", "", raw).upper()
    if not text.startswith(PREFIX):
        return None
    body = text[len(PREFIX):].replace("O", "0").replace("I", "1").replace("L", "1")   # only the random part: the prefix itself contains an L
    return PREFIX + body if _KEY_BODY.match(body) else None


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def hash_licence_key(raw: str) -> str | None:
    norm = normalise_licence_key(raw)
    return sha256_hex(norm) if norm else None


def key_hint(raw_key: str) -> str:
    norm = normalise_licence_key(raw_key) or ""
    return norm[-4:]


def new_device_secret() -> str:
    return secrets.token_urlsafe(32)


def new_session_token() -> str:
    return "mvadm_" + secrets.token_urlsafe(32)


def ct_equal(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())


_hasher = PasswordHasher()   # Argon2id, library defaults
_DUMMY = _hasher.hash("not-a-real-password")


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(stored: str | None, password: str) -> bool:
    """Always spends a hash computation, also for unknown users, so response time does not reveal which usernames exist."""
    try:
        return _hasher.verify(stored or _DUMMY, password) and stored is not None
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def check_password_policy(password: str, username: str) -> str | None:
    if len(password) < 12:
        return "Password must be at least 12 characters."
    if password.lower() == username.lower():
        return "Password must not equal the username."
    return None
