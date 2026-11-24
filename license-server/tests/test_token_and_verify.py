"""Token format, tampering, domain separation. Uses the stand-alone verify.py, the same file the desktop app will copy."""
import ast
import json
from pathlib import Path

import pytest

from license_server.keys import EnvSigner, encode_licence_token
from license_server.verify import (DOMAIN_KEYSET, TokenError, b64u_decode, b64u_encode, licence_state, verify_licence_token)
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

PAYLOAD = {"schema": 1, "licence_id": "L1", "tenant_id": "CL-AAAA1111", "device_id": "D1", "nonce": "n" * 20,
           "issued_at": "2026-11-13T09:00:00Z", "starts_at": "2026-11-01T00:00:00Z", "expires_at": "2027-11-01T00:00:00Z", "offline_grace_days": 10}


@pytest.fixture()
def token(signer):
    return encode_licence_token(signer, PAYLOAD)


@pytest.fixture()
def keys(signer):
    return {signer.kid: signer.public_key_raw()}


def _parts(token):
    return token.split(".")


def test_roundtrip(token, keys):
    assert verify_licence_token(token, keys, expected_nonce="n" * 20, expected_tenant="CL-AAAA1111", expected_device="D1")["licence_id"] == "L1"


def test_tampered_payload_rejected(token, keys):
    h, p, s = _parts(token)
    evil = json.loads(b64u_decode(p)); evil["expires_at"] = "2099-01-01T00:00:00Z"
    forged = ".".join([h, b64u_encode(json.dumps(evil, sort_keys=True, separators=(",", ":")).encode()), s])
    with pytest.raises(TokenError) as e:
        verify_licence_token(forged, keys)
    assert e.value.code == "bad_signature"


def test_tampered_signature_rejected(token, keys):
    h, p, s = _parts(token)
    raw = bytearray(b64u_decode(s)); raw[0] ^= 1
    with pytest.raises(TokenError) as e:
        verify_licence_token(".".join([h, p, b64u_encode(bytes(raw))]), keys)
    assert e.value.code == "bad_signature"


def test_signature_from_other_key_rejected(token, signer):
    other = Ed25519PrivateKey.generate().public_key()
    from cryptography.hazmat.primitives import serialization
    raw = other.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    with pytest.raises(TokenError) as e:
        verify_licence_token(token, {signer.kid: raw})
    assert e.value.code == "bad_signature"


def test_unknown_kid_rejected(token):
    with pytest.raises(TokenError) as e:
        verify_licence_token(token, {"some-other": b"\0" * 32})
    assert e.value.code == "unknown_kid"


@pytest.mark.parametrize("alg", ["none", "HS256", "ES256", None])
def test_algorithm_is_pinned(token, keys, alg):
    h, p, s = _parts(token)
    header = json.loads(b64u_decode(h)); header["alg"] = alg
    bad = ".".join([b64u_encode(json.dumps(header).encode()), p, s])
    with pytest.raises(TokenError) as e:
        verify_licence_token(bad, keys)
    assert e.value.code == "unsupported_alg"


@pytest.mark.parametrize("bad", ["", "abc", "a.b", "a.b.c.d", "..", "a..c", "é.é.é", "x" * 9000])
def test_malformed_tokens_rejected(bad, keys):
    with pytest.raises(TokenError) as e:
        verify_licence_token(bad, keys)
    assert e.value.code == "malformed"


def test_replayed_response_has_wrong_nonce(token, keys):
    """The client sends a fresh nonce with every request; an old captured response carries the old one."""
    with pytest.raises(TokenError) as e:
        verify_licence_token(token, keys, expected_nonce="a-different-fresh-nonce")
    assert e.value.code == "nonce_mismatch"


def test_wrong_tenant_and_device_detected(token, keys):
    with pytest.raises(TokenError) as e:
        verify_licence_token(token, keys, expected_tenant="CL-OTHER000")
    assert e.value.code == "wrong_tenant"
    with pytest.raises(TokenError) as e:
        verify_licence_token(token, keys, expected_device="D2")
    assert e.value.code == "wrong_device"


def test_token_issued_in_the_future_rejected(token, keys):
    from license_server.verify import parse_iso
    with pytest.raises(TokenError) as e:
        verify_licence_token(token, keys, now=parse_iso("2026-11-13T08:00:00Z"))   # 1 h before issued_at, skew limit is 10 min
    assert e.value.code == "issued_in_future"


def test_domain_separation_keyset_signature_is_not_a_licence(signer, keys):
    """A signature made for another purpose (key-set statement / update manifest) must not verify as a licence."""
    header = b64u_encode(json.dumps({"alg": "EdDSA", "kid": signer.kid, "typ": "medverse-licence/1"}, sort_keys=True, separators=(",", ":")).encode())
    payload = b64u_encode(json.dumps(PAYLOAD).encode())
    sig = signer.sign(DOMAIN_KEYSET + f"{header}.{payload}".encode())       # wrong domain on purpose
    with pytest.raises(TokenError) as e:
        verify_licence_token(f"{header}.{payload}.{b64u_encode(sig)}", keys)
    assert e.value.code == "bad_signature"


def test_signature_without_any_domain_prefix_rejected(signer, keys):
    header = b64u_encode(json.dumps({"alg": "EdDSA", "kid": signer.kid, "typ": "medverse-licence/1"}).encode())
    payload = b64u_encode(json.dumps(PAYLOAD).encode())
    sig = signer.sign(f"{header}.{payload}".encode())
    with pytest.raises(TokenError):
        verify_licence_token(f"{header}.{payload}.{b64u_encode(sig)}", keys)


@pytest.mark.parametrize("days,expected", [(0, "valid"), (10, "valid"), (11, "grace_exceeded")])
def test_licence_state_grace(days, expected):
    from datetime import timedelta
    from license_server.verify import parse_iso
    now = parse_iso(PAYLOAD["issued_at"]) + timedelta(days=days, seconds=1 if days == 10 else 0) if days != 10 else parse_iso(PAYLOAD["issued_at"]) + timedelta(days=10)
    assert licence_state(PAYLOAD, now) == expected


def test_licence_state_expired_and_not_started():
    from license_server.verify import parse_iso
    assert licence_state(PAYLOAD, parse_iso("2027-11-01T00:00:00Z")) == "expired"
    assert licence_state(PAYLOAD, parse_iso("2026-10-01T00:00:00Z")) == "not_started"


def test_verify_module_imports_nothing_from_the_server():
    """verify.py is copied into the desktop app: it may use only the standard library and `cryptography`."""
    tree = ast.parse((Path(__file__).parent.parent / "license_server" / "verify.py").read_text(encoding="utf-8"))
    mods = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            mods |= {a.name.split(".")[0] for a in n.names}
        elif isinstance(n, ast.ImportFrom):
            assert n.level == 0, "relative import in verify.py"
            mods.add((n.module or "").split(".")[0])
    assert mods <= {"__future__", "base64", "binascii", "json", "datetime", "typing", "cryptography"}, mods
