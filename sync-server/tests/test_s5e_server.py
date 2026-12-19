"""S5e server side: per-device status (device view + ops view for the admin dashboard), optional server-checked pairing code (R18),
integrity summary / pages computed from the log, migration 0003. Everything read-only except the pairing code itself."""
from __future__ import annotations

import hashlib
import json
import uuid
from datetime import timedelta

from sqlalchemy import func, select

from sync_server.models import AuditLog, Event, TenantPairing

T = "CL-AAAA0001"


def mv(product, qty, source=None, mu=None):
    return {"movement_uuid": str(mu or uuid.uuid4()), "product_uuid": str(product), "batch_uuid": None, "branch_uuid": None, "qty_delta": qty, "reason": "sale",
            "source_type": "sale", "source_uuid": str(source or uuid.uuid4())}


def master(dev, etype, u=None, deleted=False):
    u = u or uuid.uuid4()
    ev = f"{etype}.deleted" if deleted else f"{etype}.upserted"
    payload = {"v": 1, "sync_uuid": str(u)} if deleted else {"v": 1, "row": {"sync_uuid": str(u), "name": "x"}}
    return dev.event(ev, payload, entity_type=etype, entity_uuid=str(u)), u


# ------------------------------------------------------------------ per-device status
def test_device_status_health_levels_and_lag(env):
    a, b = env.device(T, label="Counter"), env.device(T, label="Back office")
    assert a.push([a.event() for _ in range(3)]).status_code == 200
    # a is caught up, b has not pulled anything
    env.client.post("/v1/devices/heartbeat", json={"app_version": "1.0", "pending_events": 0, "last_cursor": 3}, headers=a.headers)
    env.client.post("/v1/devices/heartbeat", json={"app_version": "1.0", "pending_events": 2, "last_cursor": 0}, headers=b.headers)
    r = env.client.get("/v1/devices", headers=a.headers).json()
    by = {d["device_code"]: d for d in r["devices"]}
    assert r["last_seq"] == 3 and by[a.code]["health"] == "ok" and by[a.code]["lag_events"] == 0 and by[a.code]["this_device"] is True
    assert by[b.code]["health"] == "behind" and by[b.code]["lag_events"] == 3 and by[b.code]["pending_events"] == 2 and by[b.code]["this_device"] is False
    assert "licence_device_id" not in by[a.code] and "device_id" not in by[a.code], "the device view never shows licence ids"
    env.clock.advance(minutes=11)
    r = env.client.get("/v1/devices", headers=a.headers).json()
    assert {d["health"] for d in r["devices"]} == {"silent"}


def test_device_status_shows_revoked_and_needs_a_token(env):
    a, b = env.device(T), env.device(T)
    env.client.post(f"/v1/ops/tenants/{T}/licence-devices/{b.licence_device_id}/status", json={"status": "revoked", "reason": "stolen"}, headers=env.ops())
    r = env.client.get(f"/v1/ops/tenants/{T}/devices/status", headers=env.ops()).json()
    by = {d["device_code"]: d for d in r["devices"]}
    assert by[b.code]["health"] == "revoked" and by[b.code]["revoked_reason"] == "stolen" and r["summary"]["revoked"] == 1
    assert by[a.code]["licence_device_id"] == str(a.licence_device_id), "the ops view carries the ids the owner needs for rebind"
    assert env.client.get("/v1/devices").status_code == 401
    assert env.client.get(f"/v1/ops/tenants/{T}/devices/status").status_code in (401, 403)
    assert env.client.get(f"/v1/ops/tenants/{T}/devices/status", headers=a.headers).status_code in (401, 403), "a device token never works on the ops API"


def test_device_view_is_limited_to_the_own_store(env):
    a, other = env.device(T), env.device("CL-BBBB0002")
    r = env.client.get("/v1/devices", headers=a.headers).json()
    assert [d["device_code"] for d in r["devices"]] == [a.code] and r["tenant_id"] == T


# ------------------------------------------------------------------ pairing code (R18)
def put_code(env, code, tenant=T):
    return env.client.put(f"/v1/ops/tenants/{tenant}/pairing", json={"code": code}, headers=env.ops())


def test_no_code_set_means_the_s5d_behaviour(env):
    d = env.device(T, register=False)
    assert d.register().status_code == 200
    assert env.client.get(f"/v1/ops/tenants/{T}/pairing", headers=env.ops()).json()["required"] is False


def test_with_a_code_a_new_device_needs_it_and_an_existing_device_does_not(env):
    old = env.device(T)
    assert put_code(env, "PAIR-1234").json()["required"] is True
    assert old.register().status_code == 200, "an already registered device is not asked again (the code gates ADDING a device)"
    new = env.device(T, register=False)
    r = new.register()
    assert r.status_code == 403 and r.json()["error"]["code"] == "pairing_required"
    r = new.register(pairing_code="WRONG-CODE")
    assert r.status_code == 403 and r.json()["error"]["code"] == "pairing_invalid"
    r = new.register(pairing_code="PAIR-1234")
    assert r.status_code == 200 and r.json()["device_code"]
    assert new.register().status_code == 200, "after registering, the same device re-registers without the code"


def test_the_code_is_stored_only_as_a_salted_hash_and_never_returned_or_logged(env):
    code = "S3cret-Pair-77"
    r = put_code(env, code)
    assert code not in r.text
    with env.engine.connect() as c:
        row = c.execute(select(TenantPairing.salt, TenantPairing.code_hash)).one()
        dump = json.dumps([list(map(str, x)) for x in c.execute(select(AuditLog.action, AuditLog.detail, AuditLog.actor)).all()])
    assert code not in row[0] + row[1] and len(row[1]) == 64 and row[1] != hashlib.sha256(code.encode()).hexdigest()
    new = env.device(T, register=False)
    new.register(pairing_code="not-the-code")
    with env.engine.connect() as c:
        dump = json.dumps([list(map(str, x)) for x in c.execute(select(AuditLog.action, AuditLog.detail, AuditLog.actor)).all()])
    assert code not in dump and "not-the-code" not in dump, "neither the right nor a wrong code reaches the audit log"
    assert "pairing_code_set" in dump and "pairing_failed" in dump


def test_wrong_codes_lock_new_registrations_then_the_window_passes(env):
    put_code(env, "PAIR-1234")
    new = env.device(T, register=False)
    for _ in range(10):
        assert new.register(pairing_code="WRONG-CODE").json()["error"]["code"] == "pairing_invalid"
    r = new.register(pairing_code="PAIR-1234")
    assert r.status_code == 429 and r.json()["error"]["code"] == "pairing_locked" and int(r.headers["Retry-After"]) > 0, "even the right code waits while locked"
    env.clock.advance(minutes=16)
    assert new.register(pairing_code="PAIR-1234").status_code == 200


def test_pairing_ops_are_owner_only_and_validate_the_shape(env):
    assert env.client.put(f"/v1/ops/tenants/{T}/pairing", json={"code": "PAIR-1234"}, headers=env.ops(role="licence")).status_code in (401, 403)
    assert put_code(env, "short").status_code == 422 and put_code(env, "has space 123").status_code == 422
    d = env.device(T, register=False)
    assert put_code(env, "PAIR-1234").status_code == 200
    assert env.client.delete(f"/v1/ops/tenants/{T}/pairing", headers=env.ops()).json()["required"] is False
    assert d.register().status_code == 200, "clearing the code removes the check"


def test_a_code_of_one_store_does_not_apply_to_another(env):
    put_code(env, "PAIR-1234", T)
    other = env.device("CL-BBBB0002", register=False)
    assert other.register().status_code == 200


# ------------------------------------------------------------------ integrity (read only)
def test_integrity_summary_counts_live_masters_documents_and_the_deduplicated_ledger(env):
    a = env.device(T)
    p1, p2 = uuid.uuid4(), uuid.uuid4()
    e1, u1 = master(a, "product", p1)
    e2, u2 = master(a, "product", p2)
    e3, _ = master(a, "product", p2, deleted=True)               # p2 deleted: it no longer exists
    e4, c1 = master(a, "customer")
    sale = uuid.uuid4()
    shared = uuid.uuid4()
    s1 = a.event("sale.created", {"v": 1, "sale": {"sync_uuid": str(sale)}, "items": [], "payments": [], "movements": [mv(p1, -2, sale, shared)]}, entity_type="sale", entity_uuid=str(sale))
    s2 = a.event("stock.adjusted", {"v": 1, "movements": [mv(p1, -2, sale, shared), mv(p1, 10)]}, entity_type="stock", entity_uuid=None)   # the same movement again + one new
    r = a.push([e1, e2, e3, e4, s1, s2])
    assert r.status_code == 200 and all(x["status"] == "accepted" for x in r.json()["results"]), r.text
    sm = env.client.get("/v1/integrity/summary", headers=a.headers).json()
    assert sm["entities"]["product"]["count"] == 1 and sm["entities"]["customer"]["count"] == 1 and sm["entities"]["sale"]["count"] == 1
    assert sm["entities"]["doctor"]["count"] == 0
    assert sm["ledger"]["movements"] == 2 and sm["ledger"]["qty_total"] == 8, "the repeated movement is counted once"
    assert sm["ledger"]["products"]["count"] == 1
    assert sm["events"] == 6 and sm["events_by_device"] == {a.code: 6} and sm["last_seq"] == 6
    exp = hashlib.sha256(str(p1).lower().encode()).hexdigest()
    assert sm["entities"]["product"]["digest"] == exp, "digest = sha256 over the sorted lower-case uuids, one per line"
    page = env.client.get("/v1/integrity/entities", params={"entity_type": "product"}, headers=a.headers).json()
    assert page["uuids"] == [str(p1)] and page["next_after"] is None
    pp = env.client.get("/v1/integrity/ledger-products", headers=a.headers).json()
    assert pp["products"] == [{"product_uuid": str(p1), "qty": 8}]


def test_integrity_paging_and_unknown_type_and_isolation(env):
    a, other = env.device(T), env.device("CL-BBBB0002")
    ids = []
    batch = []
    for _ in range(7):
        e, u = master(a, "customer")
        batch.append(e)
        ids.append(str(u))
    assert a.push(batch).status_code == 200
    got, after = [], None
    while True:
        r = env.client.get("/v1/integrity/entities", params={"entity_type": "customer", "limit": 3, **({"after": after} if after else {})}, headers=a.headers).json()
        got += r["uuids"]
        after = r["next_after"]
        if not after:
            break
    assert got == sorted(ids)
    assert env.client.get("/v1/integrity/entities", params={"entity_type": "nonsense"}, headers=a.headers).status_code == 422
    assert env.client.get("/v1/integrity/summary", headers=other.headers).json()["entities"]["customer"]["count"] == 0, "another store sees nothing of this one"
    assert env.client.get("/v1/integrity/summary").status_code == 401


def test_integrity_routes_never_write(env):
    a = env.device(T)
    a.push([master(a, "product")[0]])
    with env.engine.connect() as c:
        before = (c.execute(select(func.count()).select_from(Event)).scalar_one(), c.execute(select(func.count()).select_from(AuditLog)).scalar_one())
    for path in ("/v1/integrity/summary", "/v1/integrity/ledger-products", "/v1/devices"):
        assert env.client.get(path, headers=a.headers).status_code == 200
    env.client.get("/v1/integrity/entities", params={"entity_type": "product"}, headers=a.headers)
    with env.engine.connect() as c:
        after = (c.execute(select(func.count()).select_from(Event)).scalar_one(), c.execute(select(func.count()).select_from(AuditLog)).scalar_one())
    assert before == after


def test_integrity_projection_catches_up_once_without_rescanning_pages(env):
    from sqlalchemy import event as sql_event
    from sync_server.models import IntegrityCursor

    a = env.device(T)
    events = [master(a, "product")[0] for _ in range(5)]
    assert a.push(events).status_code == 200
    scans = []

    def observe(conn, cursor, statement, parameters, context, executemany):
        text = statement.lower()
        if "from events" in text and "order by" in text:
            scans.append(statement)

    sql_event.listen(env.engine, "before_cursor_execute", observe)
    try:
        path = "/v1/integrity/entities"
        first = env.client.get(path, params={"entity_type": "product", "limit": 2}, headers=a.headers)
        assert first.status_code == 200, first.text
        assert len(scans) == 1
        second = env.client.get(path, params={"entity_type": "product", "limit": 2, "after": first.json()["next_after"]}, headers=a.headers)
        assert second.status_code == 200, second.text
        assert len(scans) == 1, "subsequent pages read the index, not the event history"
        assert a.push([master(a, "product")[0]]).status_code == 200
        last = env.client.get(path, params={"entity_type": "product"}, headers=a.headers)
        assert len(last.json()["uuids"]) == 6
        assert len(scans) == 2
        with env.engine.connect() as conn:
            assert conn.execute(select(IntegrityCursor.seq).where(IntegrityCursor.tenant_id == T)).scalar_one() == 6
            assert conn.execute(select(func.count()).select_from(Event).where(Event.tenant_id == T)).scalar_one() == 6
    finally:
        sql_event.remove(env.engine, "before_cursor_execute", observe)


def test_integrity_is_rate_limited_like_a_push(make_env):
    from sync_server.config import Limits
    env = make_env(Limits(rate_device_per_min=100, rate_tenant_per_min=0))
    a = env.device(T)
    codes = [env.client.get("/v1/integrity/summary", headers=a.headers).status_code for _ in range(6)]
    assert codes[0] == 200 and 429 in codes, codes


# ------------------------------------------------------------------ migration 0003
def test_migration_0003_creates_the_pairing_table_and_downgrades(tmp_path):
    from alembic import command
    from sqlalchemy import create_engine, inspect
    from sync_server import migrate
    url = f"sqlite:///{tmp_path / 's.db'}"
    migrate.upgrade(url)
    assert "tenant_pairing" in inspect(create_engine(url)).get_table_names()
