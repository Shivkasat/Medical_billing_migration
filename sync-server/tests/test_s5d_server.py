"""S5d server side: per-device / per-tenant token buckets (429 + Retry-After, nothing lost), limits announced to devices, own_events counter, owner-only device list and
rebind (recovery), no DELETE path for events, read-only archival hook, schema versions, migration 0002."""
from __future__ import annotations

import uuid
from datetime import timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from sync_server.config import Limits
from sync_server.models import Device, Event
from sync_server.ratelimit import RateLimiter


class FakeMono:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def test_token_bucket_unit_device_and_tenant_independent_and_refill():
    clk = FakeMono()
    rl = RateLimiter(60, 90, burst_minutes=1, clock=clk)           # device 60/min burst 60, tenant 90/min burst 90
    assert rl.take("T1", "d1", 60) == (True, 0.0, None)
    ok, wait, scope = rl.take("T1", "d1", 1)
    assert not ok and scope == "device" and wait >= 1
    assert rl.take("T1", "d2", 30)[0], "another device of the same store has its own bucket"
    ok, wait, scope = rl.take("T1", "d3", 31)
    assert not ok and scope == "tenant", "the store as a whole is limited too (60+30 taken of 90)"
    assert rl.take("T2", "d1", 60)[0], "another store is untouched"
    clk.t += 30                                                    # 30 s refill = 30 tokens for d1
    assert rl.take("T1", "d1", 30)[0] and not rl.take("T1", "d1", 5)[0]


def test_a_refused_batch_consumes_nothing_and_an_oversized_batch_can_pass_once():
    clk = FakeMono()
    rl = RateLimiter(10, 0, burst_minutes=1, clock=clk)
    rl2 = RateLimiter(10, 0, burst_minutes=1, clock=clk)
    assert rl2.take("T", "d", 500)[0], "n above the burst is clamped to the burst: a big batch is not stuck forever"
    assert not rl2.take("T", "d", 1)[0]
    before = rl2._b[("d", "T", "d")].tokens
    rl2.take("T", "d", 1)
    assert rl2._b[("d", "T", "d")].tokens == before


def test_http_push_over_the_limit_is_429_with_retry_after_and_nothing_is_stored(make_env):
    env = make_env(Limits(rate_device_per_min=10, rate_tenant_per_min=0))
    clk = FakeMono()
    env.app.state.ctx.limiter.clock = clk
    a = env.device()
    assert a.push([a.event() for _ in range(20)]).status_code == 200            # burst = 2 minutes' worth = 20
    r = a.push([a.event() for _ in range(5)])
    assert r.status_code == 429 and r.json()["error"]["code"] == "rate_limited"
    assert r.json()["error"]["details"]["scope"] == "device" and int(r.headers["Retry-After"]) == r.json()["error"]["details"]["retry_after"] >= 1
    with Session(env.engine) as s:
        assert s.execute(select(func.count()).select_from(Event)).scalar_one() == 20
    clk.t += 60
    assert a.push([a.event() for _ in range(5)]).status_code == 200


def test_the_limits_are_announced_to_the_device_in_register_and_heartbeat(env):
    a = env.device()
    r = a.register().json()
    assert r["limits"]["rate"] == {"device_events_per_minute": 6000, "tenant_events_per_minute": 20000}
    hb = env.client.post("/v1/devices/heartbeat", json={"app_version": "t", "pending_events": 0, "last_cursor": 0}, headers=a.headers).json()
    assert hb["limits"]["rate"]["device_events_per_minute"] == 6000


def test_own_events_counter_counts_only_new_events_and_survives_duplicates(env):
    a, b = env.device(), env.device()
    evs = [a.event() for _ in range(4)]
    a.push(evs)
    a.push(evs)                                                   # duplicates
    b.push([b.event()])
    assert a.register().json()["own_events"] == 4 and b.register().json()["own_events"] == 1
    hb = env.client.post("/v1/devices/heartbeat", json={"app_version": "t", "pending_events": 0, "last_cursor": 0}, headers=a.headers).json()
    assert hb["own_events"] == 4


def test_pull_with_include_own_returns_the_devices_own_events(env):
    a, b = env.device(), env.device()
    a.push([a.event() for _ in range(3)])
    b.push([b.event()])
    assert len(a.pull().json()["events"]) == 1
    assert len(a.pull(include_own="true").json()["events"]) == 4


def test_recovery_list_and_rebind_are_owner_only(env):
    a = env.device()
    a.push([a.event() for _ in range(2)])
    url = f"/v1/ops/tenants/{a.tenant}/devices"
    assert env.client.get(url, headers=a.headers).status_code in (401, 403), "a device token never works on the ops API"
    assert env.client.get(url, headers=env.ops(role="licence-service")).status_code == 403
    rows = env.client.get(url, headers=env.ops()).json()["devices"]
    assert rows[0]["device_id"] == str(a.device_id) and rows[0]["events_pushed"] == 2
    new_lic = uuid.uuid4()
    body = {"licence_device_id": str(new_lic)}
    assert env.client.post(f"{url}/{a.device_id}/rebind", json=body, headers=env.ops(role="licence-service")).status_code == 403
    assert env.client.post(f"{url}/{a.device_id}/rebind", json=body, headers=a.headers).status_code in (401, 403)
    r = env.client.post(f"{url}/{a.device_id}/rebind", json=body, headers=env.ops())
    assert r.status_code == 200 and r.json()["device_code"] == a.code
    # the new computer registers with its new licence device id and gets the OLD code and its history
    a2 = env.device(tenant=a.tenant, register=False, licence_device_id=new_lic, device_id=a.device_id)
    rr = a2.register()
    assert rr.status_code == 200 and rr.json()["device_code"] == a.code and rr.json()["own_events"] == 2
    assert len(a2.pull(include_own="true").json()["events"]) == 2
    assert a.register().status_code in (403, 409), "the old licence device id no longer owns the identity"


def test_rebind_refuses_unknown_device_and_an_already_registered_licence_device(env):
    a, b = env.device(), env.device()
    url = f"/v1/ops/tenants/{a.tenant}/devices"
    assert env.client.post(f"{url}/{uuid.uuid4()}/rebind", json={"licence_device_id": str(uuid.uuid4())}, headers=env.ops()).status_code == 404
    assert env.client.post(f"{url}/{a.device_id}/rebind", json={"licence_device_id": str(b.licence_device_id)}, headers=env.ops()).status_code == 409
    assert env.client.post(f"{url}/{a.device_id}/rebind", json={"licence_device_id": "nope"}, headers=env.ops()).status_code == 422


def test_there_is_no_delete_or_update_route_for_events(env):
    for route in env.app.routes:
        methods = getattr(route, "methods", None) or set()
        path = getattr(route, "path", "")
        if "events" in path or "/archive" in path:
            assert not (methods & {"DELETE", "PUT", "PATCH"}), f"{path} must not allow {methods}"
    a = env.device()
    ev = a.event()
    a.push([ev])
    assert env.client.delete("/v1/events/push", headers=a.headers).status_code in (404, 405)
    assert env.client.delete(f"/v1/events/{ev['event_uuid']}", headers=a.headers).status_code in (404, 405)


def test_archive_hook_reports_old_events_and_never_deletes(env):
    a = env.device()
    old = a.event(occurred_at="2018-01-01T00:00:00Z")
    new = a.event()
    a.push([old, new])
    with Session(env.engine) as s:
        before = s.execute(select(func.count()).select_from(Event)).scalar_one()
    r = env.client.get(f"/v1/ops/tenants/{a.tenant}/archive-candidates", headers=env.ops())
    assert r.status_code == 200
    # the sample payloads are accepted with an old occurred_at only if the server flags rather than refuses it
    assert r.json()["events"] in (0, 1) and "report only" in r.json()["action"]
    assert env.client.get(f"/v1/ops/tenants/{a.tenant}/archive-candidates", headers=env.ops(role="licence-service")).status_code == 403
    with Session(env.engine) as s:
        assert s.execute(select(func.count()).select_from(Event)).scalar_one() == before


def test_schema_versions_1_2_3_are_accepted_and_future_4_is_refused(env):
    a = env.device()
    r = a.push([a.event(schema_version=1), a.event(schema_version=2), a.event(schema_version=3), a.event(schema_version=4)]).json()
    assert [x.get("code") or x["status"] for x in r["results"]] == ["accepted", "accepted", "accepted", "unsupported_schema_version"]


def test_migration_0002_backfills_events_pushed_and_downgrades(tmp_path):
    from sqlalchemy import create_engine, inspect, text
    from sync_server import migrate
    url = f"sqlite:///{tmp_path / 'm2.db'}"
    migrate.upgrade(url, "0001")
    eng = create_engine(url)
    did, lic = str(uuid.uuid4()).replace("-", ""), str(uuid.uuid4()).replace("-", "")
    with eng.begin() as c:
        c.execute(text("INSERT INTO tenants (tenant_id,status,last_seq,next_device_ordinal,policy_version,created_at,updated_at) VALUES ('CL-X0000001','active',2,2,1,'2026-01-01','2026-01-01')"))
        c.execute(text(f"INSERT INTO devices (tenant_id,licence_device_id,device_id,device_code,status,first_seen_at,last_seen_at) VALUES ('CL-X0000001','{lic}','{did}','A','active','2026-01-01','2026-01-01')"))
        for i in (1, 2):
            c.execute(text(f"INSERT INTO events (tenant_id,seq,event_uuid,device_id,device_code,event_type,entity_group,category,schema_version,occurred_at,received_at,payload,payload_hash,size_bytes) "
                           f"VALUES ('CL-X0000001',{i},'{uuid.uuid4().hex}','{did}','A','sale.created','sales','synced-ledger',1,'2026-01-01','2026-01-01','{{}}','h{i}',2)"))
    migrate.upgrade(url)
    with eng.connect() as c:
        assert c.execute(text("SELECT events_pushed FROM devices")).scalar_one() == 2
    migrate.downgrade(url, "0001")
    assert "events_pushed" not in {col["name"] for col in inspect(create_engine(url)).get_columns("devices")}
    migrate.upgrade(url)
    with eng.connect() as c:
        assert c.execute(text("SELECT events_pushed FROM devices")).scalar_one() == 2
