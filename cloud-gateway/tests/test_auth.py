"""Token checks (real Ed25519 signatures, no network, no licence-server code)."""
from __future__ import annotations

import json
from datetime import timedelta

import pytest

from cloud_gateway.keys import KeyFileError, load_key_file, parse_key_file
from cloud_gateway.vendors.base import HttpResult

from .conftest import TENANT, World
from .factory import DOMAIN_KEYSET, Signer, b64u, key_file


def code(r) -> str:
    return r.json()["error"]["code"]


def reason(r) -> str:
    return r.json()["error"]["details"].get("reason", "")


def test_valid_token_is_accepted(world, scan_body):
    r = world.post("/v1/bill-scan", scan_body)
    assert r.status_code == 200, r.text
    assert r.json()["success"] is True and r.json()["raw"]["invoice_no"] == "INV-7"
    assert r.headers["X-Request-Id"] and r.headers["Cache-Control"] == "no-store"


def test_missing_and_malformed_authorization(world, scan_body):
    assert code(world.client.post("/v1/bill-scan", json=scan_body)) == "token_missing"
    for h in ({"Authorization": "Basic abc"}, {"Authorization": "Bearer"}, {"Authorization": "Bearer "}):
        r = world.client.post("/v1/bill-scan", json=scan_body, headers={**h, "X-Medverse-Tenant": TENANT})
        assert r.status_code == 401 and code(r) == "token_missing"


def test_expired_licence(world, scan_body):
    tok = world.token(expires_in=timedelta(days=-1), issued_ago=timedelta(hours=1))
    r = world.post("/v1/bill-scan", scan_body, token=tok)
    assert r.status_code == 403 and code(r) == "licence_expired"


def test_licence_expires_while_token_is_in_use(world, scan_body):
    tok = world.token(expires_in=timedelta(minutes=5))
    assert world.post("/v1/bill-scan", scan_body, token=tok).status_code == 200
    world.clock.advance(minutes=6)
    assert code(world.post("/v1/bill-scan", scan_body, token=tok)) == "licence_expired"


def test_licence_not_started(world, scan_body):
    r = world.post("/v1/bill-scan", scan_body, token=world.token(starts_ago=timedelta(days=-2)))
    assert r.status_code == 403 and code(r) == "licence_not_started"


def test_stale_token_is_refused_but_fresh_one_works(world, scan_body):
    old = world.token(issued_ago=timedelta(hours=73))
    r = world.post("/v1/bill-scan", scan_body, token=old)
    assert r.status_code == 401 and code(r) == "token_stale"
    assert world.post("/v1/bill-scan", scan_body, token=world.token(issued_ago=timedelta(hours=71))).status_code == 200


def test_token_age_never_exceeds_the_tokens_own_grace(world, scan_body):
    short = world.token(issued_ago=timedelta(hours=30), grace_days=1)         # grace 1 day = 24 h < 72 h setting
    assert code(world.post("/v1/bill-scan", scan_body, token=short)) == "token_stale"


def test_token_from_the_future_is_refused(world, scan_body):
    r = world.post("/v1/bill-scan", scan_body, token=world.token(issued_ago=timedelta(hours=-2)))
    assert r.status_code == 401 and reason(r) == "issued_in_future"


def test_wrong_key_id(world, scan_body):
    tok = world.other.sign(world.payload())                                    # kid lic-test-2 is not on the list
    r = world.post("/v1/bill-scan", scan_body, token=tok)
    assert r.status_code == 401 and code(r) == "token_invalid" and reason(r) == "unknown_kid"


def test_right_kid_but_signed_by_another_private_key(world, scan_body):
    impostor = Signer("lic-test-1")                                            # same kid, different private key
    r = world.post("/v1/bill-scan", scan_body, token=impostor.sign(world.payload()))
    assert r.status_code == 401 and reason(r) == "bad_signature"


def test_tampered_payload(world, scan_body):
    h, p, s = world.token().split(".")
    payload = json.loads(__import__("base64").urlsafe_b64decode(p + "=" * (-len(p) % 4)))
    payload["tenant_id"] = "CL-OTHER000"
    forged = ".".join([h, b64u(json.dumps(payload).encode()), s])
    r = world.post("/v1/bill-scan", scan_body, token=forged, tenant="CL-OTHER000")
    assert r.status_code == 401 and reason(r) == "bad_signature"


def test_tampered_expiry_is_caught(world, scan_body):
    h, p, s = world.token(expires_in=timedelta(days=1)).split(".")
    payload = json.loads(__import__("base64").urlsafe_b64decode(p + "=" * (-len(p) % 4)))
    payload["expires_at"] = "2099-01-01T00:00:00Z"
    r = world.post("/v1/bill-scan", scan_body, token=".".join([h, b64u(json.dumps(payload).encode()), s]))
    assert reason(r) == "bad_signature"


@pytest.mark.parametrize("header,expect", [({"alg": "none"}, "unsupported_alg"), ({"alg": "HS256"}, "unsupported_alg"), ({"typ": "JWT"}, "unsupported_typ")])
def test_header_is_pinned(world, scan_body, header, expect):
    tok = world.signer.sign(world.payload(), header=header)
    assert reason(world.post("/v1/bill-scan", scan_body, token=tok)) == expect


def test_signature_for_another_purpose_is_worthless(world, scan_body):
    tok = world.signer.sign(world.payload(), domain=DOMAIN_KEYSET)             # key-set domain, not the licence domain
    assert reason(world.post("/v1/bill-scan", scan_body, token=tok)) == "bad_signature"


@pytest.mark.parametrize("token", ["", "a.b", "a.b.c.d", "....", "x" * 9000, "not-a-token"])
def test_garbage_tokens(world, scan_body, token):
    r = world.client.post("/v1/bill-scan", json=scan_body, headers={"Authorization": f"Bearer {token or 'x'}", "X-Medverse-Tenant": TENANT})
    assert r.status_code == 401 and code(r) == "token_invalid"


def test_tenant_header_must_match_the_token(world, scan_body):
    r = world.post("/v1/bill-scan", scan_body, tenant="CL-ANOTHER1")
    assert r.status_code == 403 and code(r) == "wrong_tenant"
    r2 = world.post("/v1/bill-scan", scan_body, tenant=None)
    assert r2.status_code == 422 and code(r2) == "invalid_request"


@pytest.mark.parametrize("tenant", ["", "CL TEST", "CL-TEST0001;DROP", "x" * 21])
def test_malformed_tenant_header(world, scan_body, tenant):
    r = world.client.post("/v1/bill-scan", json=scan_body, headers={"Authorization": "Bearer " + world.token(), "X-Medverse-Tenant": tenant})
    assert r.status_code in (403, 422)


def test_malformed_tenant_inside_a_signed_token(world, scan_body):
    tok = world.token(tenant="CL TEST !")
    assert code(world.post("/v1/bill-scan", scan_body, token=tok, tenant="CL TEST !")) in ("token_invalid", "invalid_request")


def test_revoked_licence_and_tenant_via_denylist(tmp_path, scan_body):
    deny = tmp_path / "deny.json"
    w = World({"GATEWAY_DENYLIST_FILE": str(deny)})
    assert w.post("/v1/bill-scan", scan_body).status_code == 200
    deny.write_text(json.dumps({"licences": ["11111111-1111-4111-8111-111111111111"]}))
    r = w.post("/v1/bill-scan", scan_body)
    assert r.status_code == 403 and code(r) == "licence_revoked"
    deny.write_text(json.dumps({"tenants": [TENANT]}))
    import os
    os.utime(deny, (deny.stat().st_atime, deny.stat().st_mtime + 5))
    assert code(w.post("/v1/bill-scan", scan_body)) == "licence_revoked"
    deny.write_text(json.dumps({"devices": ["22222222-2222-4222-8222-222222222222"]}))
    os.utime(deny, (deny.stat().st_atime, deny.stat().st_mtime + 10))
    assert code(w.post("/v1/bill-scan", scan_body)) == "licence_revoked"
    deny.write_text("{}")
    os.utime(deny, (deny.stat().st_atime, deny.stat().st_mtime + 15))
    assert w.post("/v1/bill-scan", scan_body).status_code == 200                # list emptied = allowed again


def test_damaged_denylist_keeps_the_last_good_list(tmp_path, scan_body):
    import os
    deny = tmp_path / "deny.json"
    deny.write_text(json.dumps({"tenants": [TENANT]}))
    w = World({"GATEWAY_DENYLIST_FILE": str(deny)})
    assert code(w.post("/v1/bill-scan", scan_body)) == "licence_revoked"
    deny.write_text("{ not json")
    os.utime(deny, (deny.stat().st_atime, deny.stat().st_mtime + 5))
    assert code(w.post("/v1/bill-scan", scan_body)) == "licence_revoked"        # fail closed on the previous list


def test_a_revoked_licence_dies_by_age_without_the_denylist(world, scan_body):
    """The licence server stops issuing tokens to a revoked licence; the last one stops working at the age limit."""
    tok = world.token()
    assert world.post("/v1/bill-scan", scan_body, token=tok).status_code == 200
    world.clock.advance(hours=72)
    assert code(world.post("/v1/bill-scan", scan_body, token=tok)) == "token_stale"


def test_failed_auth_throttle_per_client(scan_body):
    w = World({"GATEWAY_AUTH_FAIL_PER_MIN_PER_IP": "5"})
    bad = {"Authorization": "Bearer junk.junk.junk", "X-Medverse-Tenant": TENANT}
    codes = [w.client.post("/v1/bill-scan", json=scan_body, headers=bad).status_code for _ in range(7)]
    assert codes[:5] == [401] * 5 and codes[5] == 429
    assert w.client.post("/v1/bill-scan", json=scan_body, headers=bad).headers["Retry-After"]


def test_validation_runs_after_authentication(world):
    r = world.client.post("/v1/bill-scan", json={"nonsense": 1})
    assert r.status_code == 401                                                # not a 422: unauthenticated callers learn nothing about the schema


def test_dev_key_set_is_refused_by_a_prod_gateway(tmp_path):
    f = tmp_path / "keys.json"
    f.write_text(json.dumps(key_file(Signer("k").entry(), environment="dev")))
    with pytest.raises(KeyFileError):
        load_key_file(f, run_env="prod")
    assert load_key_file(f, run_env="test").environment == "dev"


def test_key_file_rules():
    s = Signer("k1")
    with pytest.raises(KeyFileError):
        parse_key_file({**key_file(s.entry()), "purpose": "update"})                  # the update key is a different key pair
    with pytest.raises(KeyFileError):
        parse_key_file(key_file({**s.entry(), "private_key_b64": "AAAA"}))
    with pytest.raises(KeyFileError):
        parse_key_file(key_file(s.entry("next")))                                    # needs exactly one active key
    two = parse_key_file(key_file(s.entry("active"), Signer("k2").entry("next")))
    assert set(two.keys) == {"k1", "k2"}


def test_a_listed_next_key_verifies_too(scan_body):
    a, b = Signer("lic-a"), Signer("lic-b")
    w = World()
    w.keyset = parse_key_file(key_file(a.entry("active"), b.entry("next")))
    from cloud_gateway.main import create_app
    from fastapi.testclient import TestClient
    app = create_app(w.settings, http=w.http, clock=w.clock, keys=w.keyset)
    c = TestClient(app)
    h = {"Authorization": "Bearer " + b.sign(w.payload()), "X-Medverse-Tenant": TENANT}
    assert c.post("/v1/bill-scan", json=scan_body, headers=h).status_code == 200
