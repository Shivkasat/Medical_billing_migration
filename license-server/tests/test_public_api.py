"""The desktop-facing API: every outcome the S3a prompt lists, plus the edge cases around it."""
import json
from datetime import timedelta

import pytest
from sqlalchemy import text

from license_server.verify import TokenError, b64u_decode, b64u_encode, verify_licence_token

from .conftest import activate, code, fp, nonce, refresh

PAYLOAD_FIELDS = {"schema", "licence_id", "tenant_id", "device_id", "plan", "term", "limits", "starts_at", "expires_at", "issued_at",
                  "offline_grace_days", "nonce", "response_id"}


# ---------------------------------------------------------------- valid
def test_activate_valid_returns_signed_token_with_all_fields(client, admin, accepted):
    lic = admin.new_licence(plan="standard")
    n = nonce()
    r = activate(client, lic["key"], "pc-1", n=n)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "activate" and body["kid"] == "lic-test-1" and body["device_secret"] and body["device_id"]
    p = verify_licence_token(body["token"], accepted, expected_nonce=n, expected_device=body["device_id"], expected_tenant=lic["store_id"])
    assert set(p) == PAYLOAD_FIELDS
    assert p["licence_id"] == lic["id"] and p["tenant_id"] == lic["store_id"] and p["plan"] == "standard" and p["term"] == "annual"
    assert p["limits"] == {"device_limit": 2, "max_users": 10, "max_branches": 2}
    assert p["offline_grace_days"] == 10 and p["issued_at"] == "2026-11-13T09:00:00Z" and p["expires_at"] == "2027-11-13T09:00:00Z"


def test_key_typing_is_forgiving(client, admin):
    lic = admin.new_licence()
    sloppy = lic["key"].lower().replace("-", " ")
    assert activate(client, sloppy).status_code == 200


def test_activate_with_matching_tenant_ok(client, admin):
    lic = admin.new_licence()
    assert activate(client, lic["key"], tenant_id=lic["store_id"]).status_code == 200


def test_refresh_valid_issues_new_token_bound_to_new_nonce(client, admin, accepted, clock):
    lic = admin.new_licence()
    act = activate(client, lic["key"]).json()
    clock.advance(days=3)
    n = nonce()
    r = refresh(client, act, n=n, tenant_id=lic["store_id"])
    assert r.status_code == 200, r.text
    p = verify_licence_token(r.json()["token"], accepted, expected_nonce=n, expected_device=act["device_id"])
    assert p["issued_at"] == "2026-11-16T09:00:00Z"


def test_refresh_updates_last_seen_and_version(client, admin, clock):
    lic = admin.new_licence()
    act = activate(client, lic["key"]).json()
    clock.advance(hours=5)
    assert refresh(client, act).status_code == 200
    dev = admin.get(f"/admin/v1/licences/{lic['id']}").json()["devices"][0]
    assert dev["last_seen_at"] == "2026-11-13T14:00:00Z" and dev["first_seen_at"] == "2026-11-13T09:00:00Z"


# ---------------------------------------------------------------- invalid / unknown
@pytest.mark.parametrize("key", ["MVLK-AAAAA-AAAAA-AAAAA-AAAAA", "garbage", "MVLK", "MVLK-00000-00000-00000-0000", "x" * 60, "AAAA-BBBB"])
def test_unknown_or_malformed_key(client, admin, key):
    admin.new_licence()
    r = activate(client, key)
    assert r.status_code == 404 and code(r) == "licence_unknown"
    assert set(r.json()["error"]) == {"code", "message", "details"}


def test_request_validation_errors_do_not_echo_input(client):
    secret_key = "MVLK-SECRET-SECRET-SECRET-SECRET"
    r = client.post("/v1/licences/activate", json={"license_key": secret_key, "fingerprint_hash": "not-hex", "device_name": "x", "nonce": "short"})
    assert r.status_code == 422 and code(r) == "invalid_request"
    assert secret_key not in r.text and "not-hex" not in r.text


def test_extra_fields_refused(client, admin):
    lic = admin.new_licence()
    r = client.post("/v1/licences/activate", json={"license_key": lic["key"], "fingerprint_hash": fp("a"), "device_name": "a", "nonce": nonce(), "is_admin": True})
    assert r.status_code == 422


# ---------------------------------------------------------------- expired / not started
def test_expired_licence_refused_at_activation_and_refresh(client, admin, clock):
    lic = admin.new_licence(term="monthly")
    act = activate(client, lic["key"]).json()
    clock.advance(days=40)
    r = activate(client, lic["key"], "pc-2")
    assert r.status_code == 403 and code(r) == "licence_expired" and r.json()["error"]["details"]["expires_at"] == "2026-12-13T09:00:00Z"
    r = refresh(client, act)
    assert r.status_code == 403 and code(r) == "licence_expired"


def test_expiry_is_exact_to_the_second(client, admin, clock):
    lic = admin.new_licence(term="monthly")           # expires 2026-12-13T09:00:00Z
    clock.set(clock.now().replace(month=12, day=13, hour=8, minute=59, second=59))
    assert activate(client, lic["key"]).status_code == 200
    clock.advance(seconds=1)
    assert code(activate(client, lic["key"], "pc-2")) == "licence_expired"


def test_licence_not_started_yet(client, admin):
    lic = admin.new_licence(starts_at="2026-12-01T00:00:00Z", expires_at="2027-12-01T00:00:00Z")
    r = activate(client, lic["key"])
    assert r.status_code == 403 and code(r) == "licence_not_started"


# ---------------------------------------------------------------- revoked
def test_revoked_licence_refused_everywhere_then_reinstated(client, admin):
    lic = admin.new_licence()
    act = activate(client, lic["key"]).json()
    assert admin.post(f"/admin/v1/licences/{lic['id']}/revoke", {"reason": "chargeback"}).status_code == 200
    r = activate(client, lic["key"], "pc-2")
    assert r.status_code == 403 and code(r) == "licence_revoked"
    assert code(refresh(client, act)) == "licence_revoked"
    assert admin.post(f"/admin/v1/licences/{lic['id']}/reinstate").status_code == 200
    assert refresh(client, act).status_code == 200


# ---------------------------------------------------------------- device limit
def test_device_limit_reached(client, admin):
    lic = admin.new_licence(plan="standard")           # device_limit 2
    assert activate(client, lic["key"], "pc-1").status_code == 200
    assert activate(client, lic["key"], "pc-2").status_code == 200
    r = activate(client, lic["key"], "pc-3")
    assert r.status_code == 409 and code(r) == "device_limit_reached" and r.json()["error"]["details"] == {"device_limit": 2}


def test_same_device_activating_again_does_not_use_a_second_slot(client, admin):
    lic = admin.new_licence(plan="starter")            # limit 1
    first = activate(client, lic["key"], "pc-1").json()
    again = activate(client, lic["key"], "pc-1")
    assert again.status_code == 200 and again.json()["status"] == "reactivate" and again.json()["device_id"] == first["device_id"]
    assert code(activate(client, lic["key"], "pc-2")) == "device_limit_reached"


def test_reactivation_gives_a_new_secret_and_kills_the_old_one(client, admin):
    lic = admin.new_licence(plan="starter")
    first = activate(client, lic["key"]).json()
    second = activate(client, lic["key"]).json()
    assert first["device_secret"] != second["device_secret"]
    r = refresh(client, first)                          # a copied/old install
    assert r.status_code == 401 and code(r) == "device_auth_failed"
    assert refresh(client, second).status_code == 200


def test_custom_device_limit_override(client, admin):
    lic = admin.new_licence(plan="starter", device_limit=3)
    for i in range(3):
        assert activate(client, lic["key"], f"pc-{i}").status_code == 200
    assert code(activate(client, lic["key"], "pc-9")) == "device_limit_reached"


# ---------------------------------------------------------------- deactivate + re-activate
def test_deactivate_frees_the_slot_and_reactivate_works(client, admin):
    lic = admin.new_licence(plan="starter")             # limit 1
    a1 = activate(client, lic["key"], "pc-1").json()
    assert code(activate(client, lic["key"], "pc-2")) == "device_limit_reached"
    d = client.post("/v1/devices/deactivate", json={"device_id": a1["device_id"], "device_secret": a1["device_secret"]})
    assert d.status_code == 200 and d.json() == {"status": "deactivated", "device_id": a1["device_id"]}
    # the old device can no longer refresh
    assert code(refresh(client, a1)) == "device_deactivated"
    # another PC takes the slot
    a2 = activate(client, lic["key"], "pc-2")
    assert a2.status_code == 200 and a2.json()["status"] == "activate"
    # and the first PC cannot come back while the slot is taken
    assert code(activate(client, lic["key"], "pc-1")) == "device_limit_reached"
    # after pc-2 leaves, pc-1 re-activates (same device row, status reactivate)
    a2j = a2.json()
    client.post("/v1/devices/deactivate", json={"device_id": a2j["device_id"], "device_secret": a2j["device_secret"]})
    back = activate(client, lic["key"], "pc-1")
    assert back.status_code == 200 and back.json()["status"] == "reactivate" and back.json()["device_id"] == a1["device_id"]


def test_deactivate_is_idempotent_and_needs_the_secret(client, admin):
    lic = admin.new_licence()
    a = activate(client, lic["key"]).json()
    bad = client.post("/v1/devices/deactivate", json={"device_id": a["device_id"], "device_secret": "x" * 30})
    assert bad.status_code == 401 and code(bad) == "device_auth_failed"
    ok = {"device_id": a["device_id"], "device_secret": a["device_secret"]}
    assert client.post("/v1/devices/deactivate", json=ok).status_code == 200
    assert client.post("/v1/devices/deactivate", json=ok).status_code == 200      # retry after a lost answer
    rows = admin.get(f"/admin/v1/licences/{lic['id']}").json()["activations"]
    assert [x["action"] for x in rows if x["result"] == "ok"].count("deactivate") == 1


def test_deactivate_unknown_device(client):
    r = client.post("/v1/devices/deactivate", json={"device_id": "11111111-1111-1111-1111-111111111111", "device_secret": "x" * 30})
    assert r.status_code == 404 and code(r) == "device_unknown"


def test_admin_deactivation_blocks_refresh(client, admin):
    lic = admin.new_licence()
    a = activate(client, lic["key"]).json()
    assert admin.post(f"/admin/v1/devices/{a['device_id']}/deactivate").json()["deactivated_by"] == "admin"
    assert code(refresh(client, a)) == "device_deactivated"


# ---------------------------------------------------------------- wrong tenant
def test_wrong_tenant_on_activate_and_refresh(client, admin):
    lic = admin.new_licence()
    other = admin.new_licence(store_id="CL-OTHER001")
    r = activate(client, lic["key"], tenant_id=other["store_id"])
    assert r.status_code == 403 and code(r) == "wrong_tenant"
    a = activate(client, lic["key"]).json()
    r = refresh(client, a, tenant_id=other["store_id"])
    assert r.status_code == 403 and code(r) == "wrong_tenant"


def test_tenant_ids_longer_than_the_desktop_column_are_refused(client, admin):
    c = admin.post("/admin/v1/customers", {"name": "x"}).json()
    r = admin.post("/admin/v1/tenants", {"customer_id": c["id"], "name": "t", "store_id": "CL-" + "A" * 30})
    assert r.status_code == 422          # clients.client_code is String(20)


# ---------------------------------------------------------------- replay / tamper
def test_replayed_response_is_detected_by_the_client_check(client, admin, accepted):
    lic = admin.new_licence()
    act = activate(client, lic["key"]).json()
    old_token = refresh(client, act).json()["token"]
    fresh_nonce = nonce()
    new_token = refresh(client, act, n=fresh_nonce).json()["token"]
    verify_licence_token(new_token, accepted, expected_nonce=fresh_nonce)
    with pytest.raises(TokenError) as e:                # attacker answers the new request with the captured old response
        verify_licence_token(old_token, accepted, expected_nonce=fresh_nonce)
    assert e.value.code == "nonce_mismatch"


def test_replayed_request_is_refused_by_the_server(client, admin):
    lic = admin.new_licence()
    n = nonce()
    assert activate(client, lic["key"], n=n).status_code == 200
    r = activate(client, lic["key"], "pc-2", n=n)
    assert r.status_code == 409 and code(r) == "nonce_replayed"
    a = activate(client, lic["key"], "pc-3").json()
    assert refresh(client, a, n=n).status_code == 409           # nonces are unique across endpoints too


def test_failed_request_does_not_burn_the_nonce(client, admin):
    lic = admin.new_licence()
    n = nonce()
    assert code(activate(client, "MVLK-AAAAA-AAAAA-AAAAA-AAAAA", n=n)) == "licence_unknown"
    assert activate(client, lic["key"], n=n).status_code == 200


def test_tampered_signature_and_payload_from_the_real_server_rejected(client, admin, accepted):
    lic = admin.new_licence()
    token = activate(client, lic["key"]).json()["token"]
    h, p, s = token.split(".")
    flipped = bytearray(b64u_decode(s)); flipped[5] ^= 0x40
    with pytest.raises(TokenError) as e:
        verify_licence_token(f"{h}.{p}.{b64u_encode(bytes(flipped))}", accepted)
    assert e.value.code == "bad_signature"
    payload = json.loads(b64u_decode(p)); payload["limits"]["device_limit"] = 999
    with pytest.raises(TokenError):
        verify_licence_token(f"{h}.{b64u_encode(json.dumps(payload, sort_keys=True, separators=(',', ':')).encode())}.{s}", accepted)


def test_token_signed_by_an_unknown_key_rejected(client, admin, accepted):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from license_server.keys import EnvSigner, encode_licence_token
    forger = EnvSigner("lic-test-1", Ed25519PrivateKey.generate())        # same kid, attacker's key
    token = encode_licence_token(forger, {"nonce": "n" * 20, "issued_at": "2026-11-13T09:00:00Z"})
    with pytest.raises(TokenError) as e:
        verify_licence_token(token, accepted)
    assert e.value.code == "bad_signature"


# ---------------------------------------------------------------- device auth and fingerprint
def test_refresh_errors(client, admin):
    lic = admin.new_licence()
    a = activate(client, lic["key"]).json()
    assert code(refresh(client, a, secret="z" * 40)) == "device_auth_failed"
    unknown = dict(a, device_id="22222222-2222-2222-2222-222222222222")
    assert code(refresh(client, unknown)) == "device_unknown"
    r = refresh(client, a, device="a-different-computer")        # the install was copied to another PC
    assert r.status_code == 403 and code(r) == "fingerprint_mismatch"


def test_denied_attempts_on_known_licences_are_in_the_history(client, admin, clock):
    lic = admin.new_licence(term="monthly")
    a = activate(client, lic["key"]).json()
    clock.advance(days=40)
    refresh(client, a)
    admin.relogin()
    rows = admin.get(f"/admin/v1/licences/{lic['id']}").json()["activations"]
    assert [(x["action"], x["result"], x["error_code"]) for x in rows][:2] == [("refresh", "denied", "licence_expired"), ("activate", "ok", None)]


# ---------------------------------------------------------------- renew / grace
def test_renew_extends_and_next_refresh_returns_the_new_expiry(client, admin, accepted, clock):
    lic = admin.new_licence(term="monthly")
    a = activate(client, lic["key"]).json()
    clock.advance(days=20)
    admin.relogin()
    assert admin.post(f"/admin/v1/licences/{lic['id']}/renew", {}).json()["expires_at"] == "2027-01-13T09:00:00Z"
    p = verify_licence_token(refresh(client, a).json()["token"], accepted)
    assert p["expires_at"] == "2027-01-13T09:00:00Z"


def test_renew_after_expiry_restores_access(client, admin, clock):
    lic = admin.new_licence(term="monthly")
    a = activate(client, lic["key"]).json()
    clock.advance(days=45)
    assert code(refresh(client, a)) == "licence_expired"
    admin.relogin()
    assert admin.post(f"/admin/v1/licences/{lic['id']}/renew", {}).status_code == 200

    assert refresh(client, a).status_code == 200


def test_offline_grace_days_default_and_range(client, admin, accepted):
    lic = admin.new_licence(offline_grace_days=14)
    assert verify_licence_token(activate(client, lic["key"]).json()["token"], accepted)["offline_grace_days"] == 14
    for bad in (6, 16):
        c = admin.post("/admin/v1/customers", {"name": "g"}).json()
        t = admin.post("/admin/v1/tenants", {"customer_id": c["id"], "name": "g"}).json()
        assert admin.post("/admin/v1/licences", {"tenant_id": t["id"], "plan": "starter", "term": "annual", "offline_grace_days": bad}).status_code == 422


# ---------------------------------------------------------------- no secrets at rest
def test_plaintext_key_and_secret_are_never_stored(client, admin, engine):
    lic = admin.new_licence()
    a = activate(client, lic["key"]).json()
    refresh(client, a)
    needles = [lic["key"], lic["key"].replace("-", ""), a["device_secret"]]
    with engine.connect() as c:
        for table in ("licences", "devices", "activations", "audit_log", "tenants", "customers", "request_nonces", "admin_sessions", "admin_users"):
            dump = json.dumps([[str(v) for v in row] for row in c.execute(text(f"select * from {table}")).fetchall()])
            for n in needles:
                assert n not in dump, f"{n[:6]}... found in {table}"


def test_licence_list_and_detail_never_return_key_or_hashes(admin, client):
    lic = admin.new_licence()
    activate(client, lic["key"])
    blob = admin.get("/admin/v1/licences").text + admin.get(f"/admin/v1/licences/{lic['id']}").text
    assert lic["key"] not in blob and "key_hash" not in blob and "secret_hash" not in blob and "fingerprint_hash" not in blob
    assert lic["licence"]["key_hint"] == lic["key"].replace("-", "")[-4:]
