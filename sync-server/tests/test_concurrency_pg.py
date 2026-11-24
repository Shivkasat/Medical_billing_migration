"""Real PostgreSQL: the pull cursor is monotonic and gapless for readers while several writers push at the same time; lock timeout becomes 503, not a hang."""
from __future__ import annotations

import threading
import time
import uuid

import psycopg2
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from sync_server.models import Event, Tenant

pytestmark = pytest.mark.pg


def _client(env):
    return TestClient(env.app, raise_server_exceptions=False)


def test_two_writers_and_a_reader_the_cursor_is_monotonic_and_no_event_is_skipped_or_seen_twice(env_pg):
    env = env_pg
    w1, w2, reader = env.device(), env.device(), env.device()
    batches, size = 25, 20
    stop = threading.Event()
    errors: list[str] = []
    seen: list[int] = []
    cursors: list[int] = []

    def writer(d):
        try:
            with _client(env) as c:
                for i in range(batches):
                    r = c.post("/v1/events/push", json={"events": [d.event("sale.created", {"w": d.code, "i": i, "k": k}) for k in range(size)]}, headers=d.headers)
                    if r.status_code != 200 or r.json()["accepted"] != size:
                        errors.append(f"push {r.status_code} {r.text[:200]}")
        except Exception as exc:                                                           # noqa: BLE001
            errors.append(repr(exc))

    def read():
        cur = 0
        try:
            with _client(env) as c:
                while True:
                    done = stop.is_set()
                    body = c.get("/v1/events/pull", params={"after": cur, "limit": 37}, headers=reader.headers).json()
                    if "events" not in body:
                        errors.append(str(body))
                        return
                    seen.extend(e["seq"] for e in body["events"])
                    if body["next_cursor"] < cur:
                        errors.append("cursor went backwards")
                    cur = body["next_cursor"]
                    cursors.append(cur)
                    if done and not body["has_more"]:
                        return
        except Exception as exc:                                                           # noqa: BLE001
            errors.append(repr(exc))

    rt = threading.Thread(target=read)
    wts = [threading.Thread(target=writer, args=(d,)) for d in (w1, w2)]
    rt.start()
    [t.start() for t in wts]
    [t.join(180) for t in wts]
    stop.set()
    rt.join(120)
    assert not errors, errors[:3]
    total = 2 * batches * size
    assert seen == list(range(1, total + 1)), "the reader skipped or repeated a sequence number"       # exactly 1..N once each, in order
    assert cursors == sorted(cursors)
    with Session(env.engine) as s:
        assert s.get(Tenant, w1.tenant).last_seq == total
        assert s.execute(select(func.count(), func.count(func.distinct(Event.seq)), func.count(func.distinct(Event.event_uuid))).where(Event.tenant_id == w1.tenant)).one() == (total, total, total)
    # every writer's own events stayed in its own push order
    for d in (w1, w2):
        own = [e["payload"]["i"] * size + e["payload"]["k"] for e in d.pull_all(include_own="true")[0] if e["device_id"] == str(d.device_id)]
        assert own == sorted(own)


def test_the_same_batch_pushed_by_two_threads_at_once_is_stored_exactly_once(env_pg):
    env = env_pg
    a = env.device()
    evs = [a.event("sale.created", {"n": i}) for i in range(100)]
    out: list = []

    def go():
        with _client(env) as c:
            out.append(c.post("/v1/events/push", json={"events": evs}, headers=a.headers).json())
    ts = [threading.Thread(target=go) for _ in range(4)]
    [t.start() for t in ts]
    [t.join(120) for t in ts]
    assert sorted(r["accepted"] for r in out) == [0, 0, 0, 100] and sorted(r["duplicates"] for r in out) == [0, 100, 100, 100]
    got, _ = a.pull_all(include_own="true")
    assert [e["seq"] for e in got] == list(range(1, 101)) and len({e["event_uuid"] for e in got}) == 100


def test_writers_of_different_stores_do_not_block_each_other_and_each_log_is_gapless(env_pg):
    env = env_pg
    devs = [env.device(f"CL-STORE{i:04d}") for i in range(4)]
    errors: list = []

    def go(d):
        with _client(env) as c:
            for _ in range(15):
                r = c.post("/v1/events/push", json={"events": [d.event() for _ in range(10)]}, headers=d.headers)
                if r.status_code != 200:
                    errors.append(r.text)
    ts = [threading.Thread(target=go, args=(d,)) for d in devs]
    [t.start() for t in ts]
    [t.join(120) for t in ts]
    assert not errors
    for d in devs:
        with Session(env.engine) as s:
            assert [x for (x,) in s.execute(select(Event.seq).where(Event.tenant_id == d.tenant).order_by(Event.seq))] == list(range(1, 151))


def test_a_push_that_waits_too_long_for_the_store_lock_answers_503_busy_instead_of_hanging(env_pg):
    env = env_pg
    a = env.device()
    holder = psycopg2.connect(host="127.0.0.1", port=env.pg.port, user="sync_admin", dbname=env.db_name)
    try:
        cur = holder.cursor()
        cur.execute("SELECT 1 FROM tenants WHERE tenant_id = %s FOR UPDATE", (a.tenant,))           # another transaction holds the store's log lock
        t0 = time.monotonic()
        r = a.push([a.event()])
        waited = time.monotonic() - t0
        assert r.status_code == 503 and r.json()["error"]["code"] == "busy"
        assert 2 < waited < 20                                                                      # lock_timeout of this test app is 3 s: it failed, it did not hang
        assert a.pull().status_code == 200                                                          # readers are never blocked by the writer lock
    finally:
        holder.rollback()
        holder.close()
    assert a.push([a.event()]).status_code == 200                                                    # and it works again once the lock is gone


def test_a_crash_before_commit_on_real_postgres_leaves_no_rows_and_no_hole(env_pg, monkeypatch):
    env = env_pg
    a = env.device()
    a.push([a.event()])
    from sync_server.services import events as svc
    real = svc.insert

    def boom(*args, **kw):
        real(*args, **kw)
        raise RuntimeError("crash")
    monkeypatch.setattr(svc, "insert", boom)
    evs = [a.event() for _ in range(5)]
    assert a.push(evs).status_code == 500
    monkeypatch.setattr(svc, "insert", real)
    with Session(env.engine) as s:
        assert s.execute(select(func.count()).select_from(Event)).scalar_one() == 1 and s.get(Tenant, a.tenant).last_seq == 1
    assert [x["seq"] for x in a.push(evs).json()["results"]] == [2, 3, 4, 5, 6]


def test_a_pull_never_returns_events_committed_after_it_looked_at_the_end_of_the_log(env_pg):
    """Deterministic version of the race: while a pull is running, another push commits. The page must stop at the end of the log as the pull saw it, so the
    cursor it returns is never below an event it delivered (otherwise that event would be delivered twice, and with another bug, skipped)."""
    from sqlalchemy import event as sa_event
    from datetime import datetime, timezone
    env = env_pg
    a, b = env.device(), env.device()
    a.push([a.event() for _ in range(3)])
    fired = []

    def late_push(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().startswith("SELECT tenants.last_seq") and not fired:           # the pull's own read of the log end (not the full-row load of authentication)
            fired.append(1)
            with Session(env.engine) as s2:                                      # another connection: a push that commits right now
                t = s2.get(Tenant, a.tenant)
                now = datetime.now(timezone.utc)
                for n in (4, 5):
                    s2.add(Event(tenant_id=a.tenant, seq=n, event_uuid=uuid.uuid4(), device_id=a.device_id, device_code="A", event_type="sale.created", entity_group="sales",
                                 category="synced-ledger", schema_version=1, occurred_at=now, received_at=now, payload={}, payload_hash="x" * 64, size_bytes=2))
                t.last_seq = 5
                s2.commit()
    sa_event.listen(env.engine, "after_cursor_execute", late_push)
    try:
        page = b.pull(0).json()
    finally:
        sa_event.remove(env.engine, "after_cursor_execute", late_push)
    assert fired and page["last_seq"] == 3
    assert [e["seq"] for e in page["events"]] == [1, 2, 3] and page["next_cursor"] == 3
    assert [e["seq"] for e in b.pull(3).json()["events"]] == [4, 5]
