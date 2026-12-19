"""Authentication, revocation (decision A) and device registration."""
from __future__ import annotations

import uuid
from datetime import timedelta

import pytest

from sync_server.services.devices import device_code
from sync_server.tokens import DOMAIN_LICENCE, TYP_SYNC, encode_ops_token, iso, b64u_encode
import json


def code(r):
    return r.json()["error"]["code"]


DEVICE_ENDPOINTS = [("POST", "/v1/events/push", {"events": [{}]}), ("GET", "/v1/events/pull", None), ("POST", "/v1/devices/heartbeat", {}), ("GET", "/v1/policy", None),
                    ("POST", "/v1/devices/register", {"device_id": str(uuid.uuid4())}), ("GET", "/v1/conflicts", None)]


def call(env, method, path, body, headers):
    return env.client.request(method, path, json=body, headers=headers)


@pytest.mark.parametrize("method,path,body", DEVICE_ENDPOINTS)
def test_every_device_endpoint_needs_a_token(env_sqlite, method, path, body):
    for h in ({}, {"Authorization": ""}, {"Authorization": "Token abc"}, {"Authorization": "Bearer"}):
        r = call(env_sqlite, method, path, body, h)
        assert r.status_code == 401 and code(r) == "auth_required", (h, r.text)


@pytest.mark.parametrize("method,path,body", DEVICE_ENDPOINTS)
def test_garbage_and_foreign_tokens_are_refused_everywhere(env_sqlite, method, path, body):
    e = env_sqlite
    for tok in ("abc", "a.b.c", e.sync_token("CL-AAAA0001", uuid.uuid4(), signer=e.keys["stranger"])):
        r = call(e, method, path, body, {"Authorization": "Bearer " + tok})
        assert r.status_code == 401 and code(r) == "token_invalid", r.text


def test_an_expired_token_is_refused_and_a_refreshed_one_works(env):
    d = env.device()
    old = d.headers
    env.clock.advance(hours=2)                                    # past the 1 h token lifetime, licence still valid
    r = d.push([d.event()], headers=old)
    assert r.status_code == 401 and code(r) == "token_expired"
    assert d.push([d.event()]).status_code == 200                # the licence server issues a fresh token (d.headers signs at the new clock time)


def test_wrong_domain_token_a_licence_token_is_refused(env_sqlite):
    """A token signed with the licence server's key for the LICENCE purpose (own domain and typ) must not open the sync API."""
    e = env_sqlite
    payload = {"scope": "sync", "tenant_id": "CL-AAAA0001", "device_id": str(uuid.uuid4()), "licence_id": str(uuid.uuid4()), "licence_expires_at": iso(e.clock.now() + timedelta(days=9)),
               "issued_at": iso(e.clock.now()), "expires_at": iso(e.clock.now() + timedelta(hours=1))}
    s = e.keys["device"]
    for typ, domain in (("medverse-licence/1", DOMAIN_LICENCE), (TYP_SYNC, DOMAIN_LICENCE)):
        h = b64u_encode(json.dumps({"alg": "EdDSA", "kid": s.kid, "typ": typ}, separators=(",", ":"), sort_keys=True).encode())
        p = b64u_encode(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode())
        tok = f"{h}.{p}.{b64u_encode(s.sign(domain + f'{h}.{p}'.encode()))}"
        r = e.client.post("/v1/devices/register", json={"device_id": str(uuid.uuid4())}, headers={"Authorization": "Bearer " + tok})
        assert r.status_code == 401 and code(r) == "token_invalid"


def test_ops_and_device_credentials_do_not_cross(env_sqlite):
    e = env_sqlite
    d = e.device()
    assert e.client.get("/v1/events/pull", headers=e.ops()).status_code == 401                                    # an ops token is not a device token
    r = e.client.post("/v1/ops/tenants/CL-AAAA0001/status", json={"status": "suspended"}, headers=d.headers)       # a device token is not an ops token
    assert r.status_code == 401
    assert e.client.get("/v1/events/pull", headers=d.headers).status_code == 200                                 # and nothing was suspended


def test_the_licence_end_date_is_enforced_per_request(env):
    d = env.device()
    tok_short = env.sync_token(d.tenant, d.licence_device_id, licence_days=0)       # licence ends right now
    r = d.push([d.event()], headers={"Authorization": "Bearer " + tok_short})
    assert r.status_code == 401 or r.status_code == 403
    assert code(r) == "licence_expired"
    env.clock.advance(days=400)
    r = d.push([d.event()], headers={"Authorization": "Bearer " + env.sync_token(d.tenant, d.licence_device_id, licence_days=30)})
    assert r.status_code == 200
    # a token that was fresh when issued but whose licence date passes before it expires:
    tok = env.sync_token(d.tenant, d.licence_device_id, licence_days=0, ttl=3600)
    assert code(d.push([d.event()], headers={"Authorization": "Bearer " + tok})) == "licence_expired"


def test_a_revoked_device_is_refused_on_every_endpoint_and_others_keep_working(env):
    a, b = env.device(), env.device()
    assert a.push([a.event()]).status_code == 200
    r = env.client.post(f"/v1/ops/tenants/{a.tenant}/licence-devices/{a.licence_device_id}/status", json={"status": "revoked", "reason": "stolen"}, headers=env.ops("licence-service", "licence-server"))
    assert r.status_code == 200 and r.json()["registered"] is True
    for method, path, body in DEVICE_ENDPOINTS:
        rr = call(env, method, path, body, a.headers)
        assert rr.status_code == 403 and code(rr) == "device_revoked", (path, rr.text)
    assert b.push([b.event()]).status_code == 200                                  # the other device of the store is unaffected
    assert a.pull(include_own=True).status_code == 403
    # the revocation is reversible by the licence server
    env.client.post(f"/v1/ops/tenants/{a.tenant}/licence-devices/{a.licence_device_id}/status", json={"status": "active"}, headers=env.ops("licence-service"))
    assert a.push([a.event()]).status_code == 200


def test_a_device_revoked_before_it_ever_registered_can_never_register(env):
    tenant, lic = "CL-AAAA0001", uuid.uuid4()
    r = env.client.post(f"/v1/ops/tenants/{tenant}/licence-devices/{lic}/status", json={"status": "revoked"}, headers=env.ops("licence-service"))
    assert r.status_code == 200 and r.json()["registered"] is False
    d = env.device(tenant, register=False, licence_device_id=lic)
    rr = d.register()
    assert rr.status_code == 403 and code(rr) == "device_revoked"


def test_suspended_tenant_stops_all_its_devices_not_others(env):
    a, other = env.device("CL-AAAA0001"), env.device("CL-BBBB0002")
    assert env.client.post("/v1/ops/tenants/CL-AAAA0001/status", json={"status": "suspended"}, headers=env.ops("licence-service")).status_code == 200
    r = a.push([a.event()])
    assert r.status_code == 403 and code(r) == "tenant_suspended"
    assert other.push([other.event()]).status_code == 200
    env.client.post("/v1/ops/tenants/CL-AAAA0001/status", json={"status": "active"}, headers=env.ops("licence-service"))
    assert a.push([a.event()]).status_code == 200


def test_an_unregistered_device_cannot_push_pull_or_heartbeat(env):
    d = env.device(register=False)
    for method, path, body in DEVICE_ENDPOINTS:
        if path == "/v1/devices/register":
            continue
        rr = call(env, method, path, body, d.headers)
        assert rr.status_code == 403 and code(rr) == "device_not_registered", path


def test_ops_api_is_disabled_without_a_key_file_and_policy_is_owner_only(env_sqlite):
    e = env_sqlite
    assert e.client.put("/v1/ops/tenants/CL-AAAA0001/policy", json={"entities": {"sales": False}}, headers=e.ops("licence-service")).status_code == 403
    assert e.client.put("/v1/ops/tenants/CL-AAAA0001/policy", json={"entities": {"sales": False}}).status_code == 401
    e.app.state.ctx.ops_keys = None
    r = e.client.put("/v1/ops/tenants/CL-AAAA0001/policy", json={"entities": {"sales": False}}, headers=e.ops())
    assert r.status_code == 503 and code(r) == "ops_disabled"


# ------------------------------------------------------------------ registration
def test_device_codes_follow_the_A_B_Z_AA_pattern():
    assert [device_code(i) for i in (1, 2, 26, 27, 28, 52, 53, 702, 703)] == ["A", "B", "Z", "AA", "AB", "AZ", "BA", "ZZ", "AAA"]


def test_register_assigns_codes_and_is_idempotent(env):
    a, b = env.device(), env.device()
    assert (a.code, b.code) == ("A", "B")
    r = a.register()                                                      # same licence device + same device id: the same answer
    assert r.status_code == 200 and r.json()["device_code"] == "A" and r.json()["device_id"] == str(a.device_id)
    assert {"limits", "policy", "last_seq", "policy_version"} <= r.json().keys() and r.json()["policy"]["sales"] is True
    assert r.json()["limits"] == {"max_event_bytes": 262144, "max_batch_events": 500, "max_batch_bytes": 5242880, "max_pull_page": 500, "schema_versions": [1, 2, 3],
                                       "rate": {"device_events_per_minute": 6000, "tenant_events_per_minute": 20000}}      # S5d added schema_versions and rate (additive)


def test_register_conflicts(env):
    a = env.device()
    other_id = a.register(device_id=str(uuid.uuid4()))                    # same licence device, a different device id (reinstall): refused, not silently re-bound
    assert other_id.status_code == 409 and code(other_id) == "device_conflict"
    c = env.device(register=False, device_id=a.device_id)                  # another licence device claiming a device id already in use in this store
    r = c.register()
    assert r.status_code == 409 and code(r) == "device_id_taken"


def test_register_validation_never_echoes_input(env_sqlite):
    d = env_sqlite.device(register=False)
    r = env_sqlite.client.post("/v1/devices/register", json={"device_id": "not-a-uuid-SECRET"}, headers=d.headers)
    assert r.status_code == 422 and "SECRET" not in r.text


def test_heartbeat_records_the_device_state(env):
    d = env.device()
    d.push([d.event(), d.event()])
    r = env.client.post("/v1/devices/heartbeat", json={"app_version": "1.2.3", "pending_events": 7, "last_cursor": 2}, headers=d.headers)
    assert r.status_code == 200 and r.json()["status"] == "ok" and r.json()["last_seq"] == 2 and r.json()["device_code"] == "A"
    from sync_server.models import Device
    from sqlalchemy.orm import Session
    with Session(env.engine) as s:
        row = s.get(Device, (d.tenant, d.licence_device_id))
        assert (row.app_version, row.pending_events, row.last_pull_cursor) == ("1.2.3", 7, 2)


def test_concurrent_first_registrations_of_one_store_get_different_codes(env_pg):
    import threading
    from fastapi.testclient import TestClient
    devs = [env_pg.device(register=False) for _ in range(6)]
    out = []

    def go(d):
        with TestClient(env_pg.app, raise_server_exceptions=False) as c:
            out.append(c.post("/v1/devices/register", json={"device_id": str(d.device_id)}, headers=d.headers))

    ts = [threading.Thread(target=go, args=(d,)) for d in devs]
    [t.start() for t in ts]
    [t.join(60) for t in ts]
    assert all(r.status_code == 200 for r in out), [r.text for r in out]
    assert sorted(r.json()["device_code"] for r in out) == ["A", "B", "C", "D", "E", "F"]
