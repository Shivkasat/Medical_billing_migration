"""C-5: tenant A can never read or write tenant B. The tenant id comes ONLY from the verified token (body, query and headers are ignored).
Every test here runs on SQLite and on real PostgreSQL."""
from __future__ import annotations

import re
import uuid

import pytest
from sqlalchemy import event as sa_event
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from sync_server.models import AuditLog, Conflict, Device, Event, SyncPolicy, Tenant

A, B = "CL-AAAA0001", "CL-BBBB0002"


def conflict(**over):
    c = {"conflict_uuid": str(uuid.uuid4()), "entity_type": "product", "entity_uuid": str(uuid.uuid4()), "field": "mrp", "local_value": "10", "remote_value": "12", "detected_at": "2026-11-21T09:00:00Z"}
    c.update(over)
    return c


def count(env, model, tenant):
    with Session(env.engine) as s:
        return s.execute(select(func.count()).select_from(model).where(model.tenant_id == tenant)).scalar_one()


def test_b_cannot_read_what_a_wrote_and_has_its_own_sequence(env):
    a, b = env.device(A), env.device(B)
    a.push([a.event("sale.created", {"secret": "A-ONLY"}) for _ in range(5)])
    assert b.pull().json() == {"events": [], "next_cursor": 0, "has_more": False, "last_seq": 0}
    assert "A-ONLY" not in b.pull(0, include_own="true").text
    rb = b.push([b.event("sale.created", {"mine": 1})]).json()
    assert rb["results"][0]["seq"] == 1 and rb["last_seq"] == 1                                  # B's log starts at 1 whatever A did
    assert [e["payload"] for e in b.pull(0, include_own="true").json()["events"]] == [{"mine": 1}]
    assert a.pull(0, include_own="true").json()["last_seq"] == 5
    assert b.pull(5).status_code == 409                                                           # A's cursor value means nothing in B's log: refused, not answered from A's data


def test_event_uuids_are_scoped_per_tenant_and_nothing_leaks_through_the_duplicate_check(env):
    a, b = env.device(A), env.device(B)
    e = a.event()
    a.push([e])
    mine = dict(e, device_id=str(b.device_id), payload={"other": "content"})                   # B uses the SAME event_uuid as A, with other content
    r = b.push([mine]).json()
    assert r["results"][0]["status"] == "accepted"                                                # not "duplicate", not "event_uuid_reused": B cannot even learn that A has that id
    assert count(env, Event, A) == 1 and count(env, Event, B) == 1


def test_the_same_licence_device_and_device_ids_may_exist_in_two_stores_independently(env):
    lic, dev = uuid.uuid4(), uuid.uuid4()
    a = env.device(A, licence_device_id=lic, device_id=dev)
    b = env.device(B, licence_device_id=lic, device_id=dev)
    assert (a.code, b.code) == ("A", "A")                                                         # each store numbers its own devices
    env.client.post(f"/v1/ops/tenants/{A}/licence-devices/{lic}/status", json={"status": "revoked"}, headers=env.ops("licence-service"))
    assert a.push([a.event()]).status_code == 403 and b.push([b.event()]).status_code == 200      # revoking in A does not touch B


def test_tenant_id_in_body_query_and_headers_is_ignored_on_every_endpoint(env):
    a, b = env.device(A), env.device(B)
    a.push([a.event(payload={"secret": "A-ONLY"})])
    hdr = {**b.headers, "X-Tenant-Id": A, "X-Tenant": A, "Tenant-Id": A, "X-Forwarded-Tenant": A}
    # push: B's event carries tenant_id A in the envelope, the payload and the body
    ev = b.event(payload={"tenant_id": A, "client_code": A})
    ev["tenant_id"] = A
    r = env.client.post(f"/v1/events/push?tenant_id={A}", json={"tenant_id": A, "events": [ev]}, headers=hdr)
    assert r.status_code == 200 and r.json()["results"][0]["seq"] == 1                            # B's first event: seq 1 of B's log
    assert count(env, Event, A) == 1 and count(env, Event, B) == 1
    with Session(env.engine) as s:
        assert s.execute(select(Event.tenant_id).where(Event.event_uuid == uuid.UUID(ev["event_uuid"]))).scalar_one() == B
    # pull
    r = env.client.get(f"/v1/events/pull?tenant_id={A}&after=0", headers=hdr)
    assert r.status_code == 200 and "A-ONLY" not in r.text and r.json()["last_seq"] == 1 and r.json()["events"] == []
    # heartbeat / policy / conflicts / register
    hb = env.client.post(f"/v1/devices/heartbeat?tenant_id={A}", json={"tenant_id": A}, headers=hdr).json()
    assert hb["last_seq"] == 1 and hb["device_code"] == "A"
    assert env.client.get(f"/v1/policy?tenant_id={A}", headers=hdr).status_code == 200
    c = conflict()
    assert env.client.post(f"/v1/conflicts?tenant_id={A}", json={"tenant_id": A, "conflicts": [dict(c, tenant_id=A)]}, headers=hdr).status_code == 200
    assert count(env, Conflict, A) == 0 and count(env, Conflict, B) == 1
    c2 = env.device(B, register=False)
    rr = env.client.post("/v1/devices/register", json={"tenant_id": A, "device_id": str(c2.device_id)}, headers={**c2.headers, "X-Tenant-Id": A})
    assert rr.status_code == 200 and rr.json()["tenant_id"] == B and count(env, Device, A) == 1 and count(env, Device, B) == 2


def test_conflicts_are_private_to_their_store_and_idempotent(env):
    a, b = env.device(A), env.device(B)
    c = conflict(local_value="A-SECRET")
    first = env.client.post("/v1/conflicts", json={"conflicts": [c, c]}, headers=a.headers).json()
    assert [x["status"] for x in first["results"]] == ["accepted", "duplicate"]
    assert env.client.post("/v1/conflicts", json={"conflicts": [c]}, headers=a.headers).json()["results"][0]["status"] == "duplicate"
    assert env.client.get("/v1/conflicts", headers=b.headers).json() == {"conflicts": []}          # B sees nothing of A
    mine = env.client.post("/v1/conflicts", json={"conflicts": [c]}, headers=b.headers).json()    # same conflict_uuid in B is B's own record
    assert mine["results"][0]["status"] == "accepted"
    got_a = env.client.get("/v1/conflicts", headers=a.headers).json()["conflicts"]
    got_b = env.client.get("/v1/conflicts", headers=b.headers).json()["conflicts"]
    assert len(got_a) == 1 and len(got_b) == 1 and got_a[0]["device_id"] == str(a.device_id) and got_b[0]["device_id"] == str(b.device_id)
    resolved = dict(c, resolved_at="2026-11-21T09:30:00Z", resolution="remote")
    assert env.client.post("/v1/conflicts", json={"conflicts": [resolved]}, headers=a.headers).json()["results"][0]["status"] == "updated"
    assert env.client.get("/v1/conflicts", headers=a.headers).json()["conflicts"][0]["resolution"] == "remote"
    assert env.client.get("/v1/conflicts", headers=b.headers).json()["conflicts"][0]["resolution"] is None


def test_a_device_cannot_change_another_devices_conflict_even_inside_its_own_store(env):
    a1, a2 = env.device(A), env.device(A)
    c = conflict()
    env.client.post("/v1/conflicts", json={"conflicts": [c]}, headers=a1.headers)
    r = env.client.post("/v1/conflicts", json={"conflicts": [dict(c, resolved_at="2026-11-21T09:30:00Z", resolution="local")]}, headers=a2.headers).json()
    assert r["results"][0]["code"] == "device_mismatch"


def test_policy_is_per_store(env):
    a, b = env.device(A), env.device(B)
    env.client.put(f"/v1/ops/tenants/{A}/policy", json={"entities": {"sales": False}}, headers=env.ops())
    assert env.client.get("/v1/policy", headers=a.headers).json()["entities"]["sales"]["enabled"] is False
    assert env.client.get("/v1/policy", headers=b.headers).json()["entities"]["sales"]["enabled"] is True
    assert count(env, SyncPolicy, B) == 0


def test_a_token_of_one_store_with_the_device_of_another_is_a_stranger(env):
    """Token says tenant B but names A's licence device id: B has no such device registered, so it is refused (never resolved inside A)."""
    a = env.device(A)
    forged = env.sync_token(B, a.licence_device_id)
    r = env.client.get("/v1/events/pull", headers={"Authorization": "Bearer " + forged})
    assert r.status_code == 403 and r.json()["error"]["code"] == "device_not_registered"
    r = env.client.post("/v1/events/push", json={"events": [a.event()]}, headers={"Authorization": "Bearer " + forged})
    assert r.status_code == 403 and count(env, Event, A) == 0 and count(env, Event, B) == 0


def test_every_statement_a_device_request_runs_is_scoped_to_its_own_tenant(env):
    """Property test on the SQL itself: record every statement while B uses every device endpoint with A's data present. Any statement on a tenant table must filter or
    insert by tenant_id, and A's tenant id must never appear among any bound parameter."""
    a, b = env.device(A), env.device(B)
    a.push([a.event() for _ in range(3)])
    env.client.post("/v1/conflicts", json={"conflicts": [conflict()]}, headers=a.headers)
    log: list[tuple[str, object]] = []

    def grab(conn, cursor, statement, parameters, context, executemany):
        log.append((statement, parameters))
    sa_event.listen(env.engine, "before_cursor_execute", grab)
    try:
        b.push([b.event(), b.event()])
        b.pull(0, include_own="true")
        b.pull(0)
        env.client.post("/v1/devices/heartbeat", json={"pending_events": 1}, headers=b.headers)
        env.client.get("/v1/policy", headers=b.headers)
        env.client.post("/v1/conflicts", json={"conflicts": [conflict()]}, headers=b.headers)
        env.client.get("/v1/conflicts", headers=b.headers)
        env.client.post("/v1/devices/register", json={"device_id": str(b.device_id)}, headers=b.headers)
    finally:
        sa_event.remove(env.engine, "before_cursor_execute", grab)
    tenant_tables = re.compile(r"\b(FROM|INTO|UPDATE|JOIN)\s+(events|conflicts|devices|sync_policy|tenants)\b", re.I)
    checked = 0
    for statement, params in log:
        flat = repr(params)
        assert A not in flat, ("tenant A's id reached the database during a request of tenant B", statement)
        if tenant_tables.search(statement) and not statement.lstrip().upper().startswith(("PRAGMA", "BEGIN", "COMMIT", "ROLLBACK")):
            assert "tenant_id" in statement, ("statement without a tenant filter", statement)
            assert B in flat, ("tenant B's id is not bound in", statement)
            checked += 1
    assert checked >= 12                                                                           # the property was really exercised


def test_audit_entries_belong_to_the_tenant_they_describe(env):
    a, b = env.device(A), env.device(B)
    with Session(env.engine) as s:
        rows = s.execute(select(AuditLog.tenant_id, AuditLog.actor, AuditLog.action)).all()
    assert sorted((t, act) for t, _, act in rows) == [(A, "device_registered"), (B, "device_registered")]
    assert {t: actor for t, actor, _ in rows} == {A: f"device:{a.licence_device_id}", B: f"device:{b.licence_device_id}"}
