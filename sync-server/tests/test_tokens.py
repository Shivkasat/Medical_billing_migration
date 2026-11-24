"""Token format and domain separation. Includes the REAL licence verifier (license-server/license_server/verify.py, loaded by path) when it is next to this project."""
from __future__ import annotations

import base64
import importlib.util
import json
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from sync_server import tokens as T
from sync_server.keys import KeyRegistry, LocalSigner
from sync_server.config import ConfigError

NOW = datetime(2026, 11, 21, 10, 0, 0, tzinfo=timezone.utc)
LICENCE_VERIFY = Path(__file__).resolve().parents[2] / "license-server" / "license_server" / "verify.py"


@pytest.fixture
def signer():
    return LocalSigner("k1")


def make(signer, **kw):
    args = dict(tenant_id="CL-AAAA0001", licence_device_id=str(uuid.uuid4()), licence_id=str(uuid.uuid4()), licence_expires_at=NOW + timedelta(days=30), issued_at=NOW, ttl_seconds=3600)
    args.update(kw)
    return T.encode_sync_token(signer, **args)


def keys_of(*signers):
    return {s.kid: s.public_key_raw() for s in signers}


def code_of(fn, *a, **kw):
    with pytest.raises(T.TokenError) as ei:
        fn(*a, **kw)
    return ei.value.code


def test_a_good_token_verifies_and_returns_typed_claims(signer):
    did = uuid.uuid4()
    c = T.verify_sync_token(make(signer, licence_device_id=str(did)), keys_of(signer), now=NOW)
    assert c["tenant_id"] == "CL-AAAA0001" and c["device_id"] == did and isinstance(c["licence_id"], uuid.UUID)


def test_expired_future_and_overlong_tokens(signer):
    assert code_of(T.verify_sync_token, make(signer), keys_of(signer), now=NOW + timedelta(hours=1, seconds=1)) == "expired"
    assert code_of(T.verify_sync_token, make(signer, issued_at=NOW + timedelta(hours=2)), keys_of(signer), now=NOW) == "not_yet_valid"
    assert code_of(T.verify_sync_token, make(signer, ttl_seconds=3 * 86400), keys_of(signer), now=NOW) == "lifetime_too_long"       # long-lived tokens are refused


def test_a_token_whose_licence_has_ended_is_refused_even_if_fresh(signer):
    assert code_of(T.verify_sync_token, make(signer, licence_expires_at=NOW - timedelta(seconds=1)), keys_of(signer), now=NOW) == "licence_expired"


def test_tampering_and_wrong_keys(signer):
    tok = make(signer)
    h, p, s = tok.split(".")
    payload = json.loads(base64.urlsafe_b64decode(p + "=="))
    payload["tenant_id"] = "CL-OTHER000"
    forged = ".".join([h, T.b64u_encode(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode()), s])
    assert code_of(T.verify_sync_token, forged, keys_of(signer), now=NOW) == "bad_signature"                                          # tenant swapped inside a signed token
    assert code_of(T.verify_sync_token, make(LocalSigner("k1")), keys_of(signer), now=NOW) == "bad_signature"                         # same kid, other private key
    assert code_of(T.verify_sync_token, make(LocalSigner("other")), keys_of(signer), now=NOW) == "unknown_kid"


@pytest.mark.parametrize("bad", ["", "a.b", "a.b.c.d", "....", "x" * 5000, None, 5])
def test_malformed_tokens(signer, bad):
    assert code_of(T.verify_sync_token, bad, keys_of(signer), now=NOW) == "malformed"


def test_alg_none_and_hs256_are_never_accepted(signer):
    h = T.b64u_encode(json.dumps({"alg": "none", "kid": "k1", "typ": T.TYP_SYNC}).encode())
    p = T.b64u_encode(b"{}")
    assert code_of(T.verify_sync_token, f"{h}.{p}.AAAA", keys_of(signer), now=NOW) == "unsupported_alg"
    h = T.b64u_encode(json.dumps({"alg": "HS256", "kid": "k1", "typ": T.TYP_SYNC}).encode())
    assert code_of(T.verify_sync_token, f"{h}.{p}.AAAA", keys_of(signer), now=NOW) == "unsupported_alg"


@pytest.mark.parametrize("tenant", ["", "x" * 21, "a b", "a/b", "a;b", None, 5])
def test_malformed_tenant_claims_are_refused(signer, tenant):
    tok = T._encode(signer, {"scope": "sync", "tenant_id": tenant, "device_id": str(uuid.uuid4()), "licence_id": str(uuid.uuid4()),
                             "licence_expires_at": T.iso(NOW + timedelta(days=1)), "issued_at": T.iso(NOW), "expires_at": T.iso(NOW + timedelta(hours=1))}, T.TYP_SYNC, T.DOMAIN_SYNC)
    assert code_of(T.verify_sync_token, tok, keys_of(signer), now=NOW) == "bad_claims"


# ------------------------------------------------------------------ domain separation, both directions
def test_an_ops_token_is_not_a_device_token_and_back(signer):
    ops = T.encode_ops_token(signer, sub="o", role="owner", issued_at=NOW)
    dev = make(signer)
    assert code_of(T.verify_sync_token, ops, keys_of(signer), now=NOW) == "unsupported_typ"
    assert code_of(T.verify_ops_token, dev, keys_of(signer), now=NOW) == "unsupported_typ"


def test_even_with_a_forged_typ_the_signature_domain_still_refuses(signer):
    """Someone re-labels the header of an ops token as a sync token: the typ now matches, the SIGNATURE does not (it covers another domain prefix)."""
    ops = T.encode_ops_token(signer, sub="o", role="owner", issued_at=NOW)
    _, p, s = ops.split(".")
    h = T.b64u_encode(json.dumps({"alg": "EdDSA", "kid": "k1", "typ": T.TYP_SYNC}, separators=(",", ":"), sort_keys=True).encode())
    assert code_of(T.verify_sync_token, f"{h}.{p}.{s}", keys_of(signer), now=NOW) == "bad_signature"


def test_a_licence_token_signed_with_the_same_key_is_not_accepted_as_a_sync_token(signer):
    """The licence server signs licence tokens with the SAME key pair that signs sync tokens: only the domain prefix separates them."""
    payload = {"tenant_id": "CL-AAAA0001", "device_id": str(uuid.uuid4()), "licence_id": str(uuid.uuid4()), "licence_expires_at": T.iso(NOW + timedelta(days=1)),
               "issued_at": T.iso(NOW), "expires_at": T.iso(NOW + timedelta(hours=1)), "scope": "sync"}
    as_licence = T._encode(signer, payload, "medverse-licence/1", T.DOMAIN_LICENCE)
    assert code_of(T.verify_sync_token, as_licence, keys_of(signer), now=NOW) == "unsupported_typ"
    relabelled = T._encode(signer, payload, T.TYP_SYNC, T.DOMAIN_LICENCE)                    # right typ, licence domain
    assert code_of(T.verify_sync_token, relabelled, keys_of(signer), now=NOW) == "bad_signature"


@pytest.mark.skipif(not LICENCE_VERIFY.exists(), reason="license-server is not next to sync-server")
def test_real_licence_verifier_refuses_a_sync_token_and_the_sync_verifier_refuses_a_real_licence_token(signer):
    spec = importlib.util.spec_from_file_location("licence_verify_under_test", LICENCE_VERIFY)
    lv = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(lv)
    keys = keys_of(signer)
    sync_tok = make(signer)
    with pytest.raises(lv.TokenError) as ei:
        lv.verify_licence_token(sync_tok, keys)
    assert ei.value.code in ("unsupported_typ", "bad_signature")
    # a genuine licence token built exactly like the licence server builds it (its own domain + typ)
    h = lv.b64u_encode(json.dumps({"alg": "EdDSA", "kid": "k1", "typ": lv.TYP_LICENCE}, separators=(",", ":"), sort_keys=True).encode())
    p = lv.b64u_encode(json.dumps({"tenant_id": "CL-AAAA0001", "device_id": str(uuid.uuid4())}, separators=(",", ":"), sort_keys=True).encode())
    licence_tok = f"{h}.{p}.{lv.b64u_encode(signer.sign(lv.DOMAIN_LICENCE + f'{h}.{p}'.encode()))}"
    assert lv.verify_licence_token(licence_tok, keys)["tenant_id"] == "CL-AAAA0001"          # the fixture really is a valid licence token...
    assert code_of(T.verify_sync_token, licence_tok, keys, now=NOW) == "unsupported_typ"        # ...and the sync verifier still refuses it
    assert T.DOMAIN_SYNC != lv.DOMAIN_LICENCE and not T.DOMAIN_SYNC.startswith(lv.DOMAIN_LICENCE) and not lv.DOMAIN_LICENCE.startswith(T.DOMAIN_SYNC)


def test_ops_token_claims(signer):
    assert T.verify_ops_token(T.encode_ops_token(signer, sub="o", role="owner", issued_at=NOW), keys_of(signer), now=NOW) == {"sub": "o", "role": "owner"}
    assert code_of(T.verify_ops_token, T.encode_ops_token(signer, sub="o", role="root", issued_at=NOW), keys_of(signer), now=NOW) == "bad_claims"
    assert code_of(T.verify_ops_token, T.encode_ops_token(signer, sub="o", role="owner", issued_at=NOW, ttl_seconds=86400), keys_of(signer), now=NOW) == "lifetime_too_long"


# ------------------------------------------------------------------ key files
def test_key_file_rules(tmp_path, signer):
    good = tmp_path / "g.json"
    good.write_text(json.dumps(signer.public_key_file_doc("licence")))
    assert KeyRegistry.load(good, "licence").accepted() == {"k1": signer.public_key_raw()}
    with pytest.raises(ConfigError, match="purpose"):
        KeyRegistry.load(good, "sync-ops")                                       # the wrong kind of key file is refused at start-up
    doc = signer.public_key_file_doc("licence")
    doc["keys"][0]["private_key_b64"] = "x"
    bad = tmp_path / "b.json"
    bad.write_text(json.dumps(doc))
    with pytest.raises(ConfigError, match="private"):
        KeyRegistry.load(bad, "licence")                                         # a file that contains private material is refused
    with pytest.raises(ConfigError):
        KeyRegistry.load(tmp_path / "missing.json", "licence")
