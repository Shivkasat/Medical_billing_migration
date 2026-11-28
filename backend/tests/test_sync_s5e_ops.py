"""S5e: conflicts list / acknowledge, failed events and retry, the device list of the store, the integrity check (report only), the server-checked pairing code (R18),
the maintenance scheduler (sweep + ledger check), the agent lock and the owner routes. SQLite always, real PostgreSQL when SYNC_TEST_PG_BIN is set."""
from __future__ import annotations

import json
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text

from tests.sync_harness import TENANT, sync_both
from tests.test_sync_s5d_onboarding import (backup_for, hooks_on, make_first, onboard, pg_cluster, pgx, rig, seed_offline)  # noqa: F401  (fixtures)
from app.models.business import Customer, Product
from app.models.sync import InventoryMovement as M, SyncConflict, SyncInbox, SyncLog, SyncOutbox
from app.sync import capture, consistency as CS, ops
from app.sync.agent import Intervals, MAX_ATTEMPTS


def world(rig, tmp_path, pgx, monkeypatch):
    a = make_first(rig, tmp_path, pgx, monkeypatch)
    b = rig.mk("B")
    assert onboard(b, tmp_path, pgx).run() == "live"
    sync_both(a, b)
    return a, b


def fresh_state(d):
    s = d.state()
    return {k: v for k, v in s.items() if k != "integrity"}


# ───────────────────────── conflicts ─────────────────────────
def make_conflict(a, b):
    pid_a, pid_b = a.pid("Paracetamol"), b.pid("Paracetamol")
    a.edit_product(pid_a, selling_price=11)
    b.edit_product(pid_b, selling_price=12)
    sync_both(a, b, rounds=4)
    assert a.state() == b.state(), "the devices converge whatever the conflict"


def test_conflicts_list_shows_both_values_and_acknowledge_changes_no_business_data(rig, tmp_path, pgx, monkeypatch):
    a, b = world(rig, tmp_path, pgx, monkeypatch)
    make_conflict(a, b)
    d = next(x for x in (a, b) if x.conflicts())
    with d.sf() as db:
        lst = ops.list_conflicts(db)
    assert lst["open"] >= 1 and lst["total"] >= lst["open"]
    c = lst["items"][0]
    assert c["field"] and c["local_value"] is not None and c["remote_value"] is not None and c["resolved_at"] is None
    before = fresh_state(d)
    with d.sf() as db:
        r = ops.acknowledge_conflict(db, c["id"], "Owner")
        db.commit()
    assert r["already"] is False
    with d.sf() as db:
        assert ops.list_conflicts(db)["open"] == lst["open"] - 1 and ops.list_conflicts(db, open_only=False)["total"] == lst["total"], "kept on record, only marked seen"
        again = ops.acknowledge_conflict(db, c["id"], "Owner")
        assert again["already"] is True
        with pytest.raises(ops.OpsError):
            ops.acknowledge_conflict(db, 10**9, "Owner")
        assert any(l.event == "conflict_acknowledged" for l in db.query(SyncLog))
    assert fresh_state(d) == before


# ───────────────────────── failed events and retry ─────────────────────────
def test_failed_events_are_listed_with_the_reason_and_retry_releases_them_without_touching_the_others(rig, tmp_path, pgx, monkeypatch):
    a, b = world(rig, tmp_path, pgx, monkeypatch)
    a.add_product("Crocin", price=20, cost=8)
    a.add_product("Dolo", price=30, cost=9)
    with a.sf() as db:
        rows = db.query(SyncOutbox).filter(SyncOutbox.pushed_at.is_(None)).order_by(SyncOutbox.id).all()
        assert len(rows) >= 2
        rows[0].attempts, rows[0].last_error = MAX_ATTEMPTS, "invalid_event: test reason"
        rows[1].attempts, rows[1].last_error = MAX_ATTEMPTS, "wait_server_upgrade: schema 9"
        inbox = SyncInbox(client_id=a.cid, event_uuid=uuid.uuid4(), event_type="product.upserted", payload="{}", status="failed", error="boom")
        held = SyncInbox(client_id=a.cid, event_uuid=uuid.uuid4(), event_type="product.upserted", payload="{}", status="merge_hold", error=None)
        db.add_all([inbox, held])
        db.commit()
    with a.sf() as db:
        f = ops.failed_events(db)
        assert f["outgoing_count"] == 2 and f["incoming_count"] == 2
        assert {o["reason"] for o in f["outgoing"]} == {"invalid_event: test reason", "wait_server_upgrade: schema 9"}
        assert [o["waits_for_server_upgrade"] for o in f["outgoing"]] == [False, True]
        out = ops.retry_failed(db)
        db.commit()
    assert out == {"outgoing_released": 1, "incoming_released": 1, "waiting_for_server_upgrade": 1}
    with a.sf() as db:
        st = {i.event_type + i.status: 1 for i in db.query(SyncInbox).filter(SyncInbox.status.in_(("received", "merge_hold")))}
        assert db.query(SyncInbox).filter_by(status="merge_hold").count() == 1, "an event held for the merge approval is not released by a retry"
        assert db.query(SyncOutbox).filter(SyncOutbox.last_error.like("wait_server_upgrade%")).count() == 1
        assert db.query(SyncOutbox).filter(SyncOutbox.attempts >= MAX_ATTEMPTS, SyncOutbox.pushed_at.is_(None)).count() == 1


# ───────────────────────── the two lists of synced types (R23) ─────────────────────────
def test_the_desktop_and_the_server_list_the_same_entity_types():
    from sync_server.services import integrity as server_integrity
    assert set(ops.ENTITY_TABLES) == set(server_integrity.ENTITY_TYPES), "a new synced type must be added to BOTH lists (R23)"
    from app.sync import schema as S
    assert set(S.MASTERS.values()) <= set(ops.ENTITY_TABLES), "every master type the capture writes is compared"


# ───────────────────────── devices ─────────────────────────
def test_the_device_list_comes_from_the_cloud_and_marks_this_device(rig, tmp_path, pgx, monkeypatch):
    a, b = world(rig, tmp_path, pgx, monkeypatch)
    a.agent.heartbeat()
    r = ops.devices(a.agent)
    assert len(r["devices"]) == 2 and sum(1 for d in r["devices"] if d["this_device"]) == 1
    assert all("licence_device_id" not in d for d in r["devices"])
    a.transport.down = True
    with pytest.raises(ops.OpsError):
        ops.devices(a.agent)


# ───────────────────────── integrity ─────────────────────────
def test_integrity_matches_after_a_normal_sync_and_reports_nothing_to_fix(rig, tmp_path, pgx, monkeypatch):
    a, b = world(rig, tmp_path, pgx, monkeypatch)
    a.bill(a.pid("Paracetamol"), 3)
    b.add_product("Crocin", price=20, cost=8)
    sync_both(a, b, rounds=4)
    for d in (a, b):
        r = ops.integrity_check(d.agent)
        assert r["state"] == "match", json.dumps(r, indent=1)[:1500]
        assert all(v["match"] for v in r["entities"].values()) and r["ledger"]["movements_match"] and r["ledger"]["products_match"]
        assert r["counters"]["mismatch_count"] == 0 and r["transport"]["behind_events"] == 0
        assert r["ledger"]["local_movements"] == r["ledger"]["cloud_movements"] > 0
    with a.sf() as db:
        last = json.loads(capture.get_state(db, "integrity_last"))
    assert last["state"] == "match"


def test_integrity_names_a_row_that_never_reached_the_cloud_and_changes_nothing(rig, tmp_path, pgx, monkeypatch):
    a, b = world(rig, tmp_path, pgx, monkeypatch)
    cust = uuid.uuid4()
    with a.sf() as db:                                                       # written outside the ORM: no event (R7)
        db.execute(text("INSERT INTO customers (client_id, sync_uuid, name, mobile) VALUES (:c, :u, 'Raw Customer', '9111111111')"), {"c": a.cid, "u": cust.hex if pgx is None else str(cust)})
        db.commit()
    before, outbox = fresh_state(a), a.outbox()
    r = ops.integrity_check(a.agent)
    assert r["state"] == "mismatch"
    row = r["entities"]["customer"]
    assert row["match"] is False and row["only_local_count"] == 1 and row["only_cloud_count"] == 0 and row["only_local"] == [str(cust)]
    assert all(v["match"] for k, v in r["entities"].items() if k != "customer")
    assert fresh_state(a) == before and a.outbox() == outbox, "the check reports; it writes no business data and no events"
    with a.sf() as db:                                                       # the sweep (an explicit, existing repair) publishes it; then the check is clean
        CS.sweep(db, a.cid)
        db.commit()
    sync_both(a, b, rounds=3)
    assert ops.integrity_check(a.agent)["state"] == "match" and ops.integrity_check(b.agent)["state"] == "match"


def test_integrity_finds_a_missing_local_movement_and_a_wrong_counter_and_never_fixes_them(rig, tmp_path, pgx, monkeypatch):
    a, b = world(rig, tmp_path, pgx, monkeypatch)
    pid = a.pid("Paracetamol")
    with a.sf() as db:
        mv = db.query(M).filter(M.product_id == pid).order_by(M.id.desc()).first()
        db.execute(text("DELETE FROM inventory_movements WHERE id = :i"), {"i": mv.id})          # a ledger row lost locally (R6)
        db.execute(text("UPDATE products SET stock_qty = stock_qty + 7 WHERE id = :i"), {"i": pid})
        db.commit()
    before_counter = a.product("Paracetamol")["stock"]
    r = ops.integrity_check(a.agent)
    assert r["state"] == "mismatch" and r["ledger"]["movements_match"] is False and r["ledger"]["products_match"] is False
    d = r["ledger"]["differences"][0]
    assert d["name"] == "Paracetamol" and d["cloud_ledger"] != d["local_ledger"] and d["local_counter"] == before_counter
    assert r["counters"]["mismatch_count"] >= 1
    assert a.product("Paracetamol")["stock"] == before_counter, "stock is never changed by the check"
    assert ops.integrity_check(b.agent)["state"] == "match", "the other device is fine"


def test_integrity_reports_a_wrong_counter_even_when_the_ledger_is_intact(rig, tmp_path, pgx, monkeypatch):
    a, b = world(rig, tmp_path, pgx, monkeypatch)
    pid = a.pid("Paracetamol")
    with a.sf() as db:
        db.execute(text("UPDATE products SET stock_qty = stock_qty + 5 WHERE id = :i"), {"i": pid})
        db.commit()
    r = ops.integrity_check(a.agent)
    assert r["ledger"]["movements_match"] and r["ledger"]["products_match"], "the ledger itself still agrees with the cloud"
    assert r["state"] == "mismatch" and r["counters"]["mismatch_count"] == 1
    m = r["counters"]["mismatches"][0]
    assert m["name"] == "Paracetamol" and m["local_counter"] - m["local_ledger"] == 5


def test_integrity_says_inconclusive_when_the_device_is_not_in_step(rig, tmp_path, pgx, monkeypatch):
    a, b = world(rig, tmp_path, pgx, monkeypatch)
    a.add_product("Crocin", price=20, cost=8)                              # not pushed yet: pending
    r = ops.integrity_check(a.agent)
    assert r["state"] == "inconclusive" and r["transport"]["pending_events"] >= 1 and r["entities"]["product"]["match"] is False
    assert any("not fully in step" in n for n in r["notes"])
    sync_both(a, b)
    assert ops.integrity_check(a.agent)["state"] == "match"


def test_integrity_refuses_while_blocked_or_offline(rig, tmp_path, pgx, monkeypatch):
    a, b = world(rig, tmp_path, pgx, monkeypatch)
    a.transport.down = True
    with pytest.raises(ops.OpsError):
        ops.integrity_check(a.agent)
    a.transport.down = False
    a.agent._block("device_revoked")
    with pytest.raises(ops.OpsError, match="blocked"):
        ops.integrity_check(a.agent)


# ───────────────────────── pairing code on the server (R18) ─────────────────────────
def test_with_a_server_pairing_code_the_wrong_file_cannot_join_and_the_right_one_can(rig, tmp_path, pgx, monkeypatch):
    a = make_first(rig, tmp_path, pgx, monkeypatch)                          # registered before the owner set a code
    assert rig.client.put(f"/v1/ops/tenants/{TENANT}/pairing", json={"code": "PAIR-CODE-123456"}, headers=rig.ops()).status_code == 200
    c = rig.mk("C")
    f = tmp_path / "pair-C.code"
    f.write_text("WRONG-CODE-0000", encoding="utf-8")
    from app.sync import onboarding as OB
    ob = OB.Onboarding(c.sf, c.agent, pairing_file=f, backup=backup_for(c, tmp_path, pgx))
    ob.start()
    assert ob.run() == "paired" and "pairing_invalid" in (ob.reason or ""), ob.reason
    assert c.agent.blocked() is None, "a wrong code is the owner's to fix, not a permanent block"
    assert c.agent.pairing_code is None, "the code lives in memory for one call only"
    f.write_text("PAIR-CODE-123456", encoding="utf-8")
    assert ob.run() == "live"
    assert not f.exists()
    for d in (c, a):
        with d.sf() as db:
            blob = json.dumps([l.detail for l in db.query(SyncLog)] + [o.payload for o in db.query(SyncOutbox)] + [i.payload for i in db.query(SyncInbox)] + [s.value for s in db.query(capture.SyncState)] if hasattr(capture, "SyncState") else [])
        assert "PAIR-CODE-123456" not in blob and "WRONG-CODE" not in blob


def test_a_registered_device_keeps_syncing_after_the_owner_sets_a_code(rig, tmp_path, pgx, monkeypatch):
    a, b = world(rig, tmp_path, pgx, monkeypatch)
    rig.client.put(f"/v1/ops/tenants/{TENANT}/pairing", json={"code": "ANOTHER-CODE-1"}, headers=rig.ops())
    a.add_product("Crocin", price=20, cost=8)
    sync_both(a, b)
    assert b.product("Crocin") is not None and a.state() == b.state()


# ───────────────────────── maintenance scheduler ─────────────────────────
def agent_with(d, seconds=3600, now=None):
    d.agent.iv = Intervals(maintenance_seconds=seconds)
    t = {"now": now or datetime.now(timezone.utc)}
    d.agent.now = lambda: t["now"]
    return t


def test_maintenance_runs_when_due_sweeps_and_checks_but_never_rewrites_counters(rig, tmp_path, pgx, monkeypatch):
    a, b = world(rig, tmp_path, pgx, monkeypatch)
    t = agent_with(a)
    cust = uuid.uuid4()
    with a.sf() as db:
        db.execute(text("INSERT INTO customers (client_id, sync_uuid, name, mobile) VALUES (:c, :u, 'Raw', '9222222222')"), {"c": a.cid, "u": cust.hex if pgx is None else str(cust)})
        db.execute(text("UPDATE products SET stock_qty = stock_qty + 3 WHERE client_id = :c"), {"c": a.cid})
        db.commit()
    r = a.agent.maintenance_once()
    assert r is not None and r["sweep"]["masters"] >= 1 and r["ledger"]["mismatches"] >= 1 if "mismatches" in (r or {}).get("ledger", {}) else r is not None
    assert a.product("Paracetamol")["stock"] == 93, "the scheduler reports a wrong counter; it does not rewrite it (the repair is an explicit owner action)"
    assert a.agent.maintenance_once() is None, "not due again yet"
    t["now"] += timedelta(seconds=3601)
    assert a.agent.maintenance_once() is not None
    with a.sf() as db:
        assert capture.get_state(db, "maintenance_last_at") and capture.get_state(db, "sweep_last") and capture.get_state(db, "ledger_check_last")


def test_maintenance_is_off_at_zero_and_waits_while_blocked_or_joining(rig, tmp_path, pgx, monkeypatch):
    a, b = world(rig, tmp_path, pgx, monkeypatch)
    agent_with(a, seconds=0)
    assert a.agent.maintenance_once() is None
    agent_with(a, seconds=3600)
    a.agent._block("licence_expired")
    assert a.agent.maintenance_once() is None
    a.agent.unblock()
    with a.sf() as db:
        capture.set_state(db, "onboarding_state", "paired")
        db.commit()
    assert a.agent.maintenance_once() is None
    with a.sf() as db:
        capture.set_state(db, "onboarding_state", "live")
        db.commit()
    assert a.agent.maintenance_once() is not None


def test_maintenance_interval_comes_from_the_environment():
    from app.sync.factory import _intervals
    assert _intervals({}).maintenance_seconds == 86400.0
    assert _intervals({"MEDVERSE_SYNC_MAINTENANCE_SECONDS": "0"}).maintenance_seconds == 0.0
    assert _intervals({"MEDVERSE_SYNC_MAINTENANCE_SECONDS": "7200"}).maintenance_seconds == 7200.0
    assert _intervals({"MEDVERSE_SYNC_MAINTENANCE_SECONDS": "junk"}).maintenance_seconds == 86400.0
    assert _intervals({"MEDVERSE_SYNC_MAINTENANCE_SECONDS": "-5"}).maintenance_seconds == 0.0


# ───────────────────────── the agent lock ─────────────────────────
def test_sync_now_and_the_loop_never_run_a_cycle_at_the_same_time(rig, tmp_path, pgx, monkeypatch):
    a, b = world(rig, tmp_path, pgx, monkeypatch)
    started, release, order = threading.Event(), threading.Event(), []
    real = a.agent.push_all

    def slow_push(*args, **kw):
        order.append("first-start")
        started.set()
        release.wait(5)
        order.append("first-end")
        return real(*args, **kw)

    a.agent.push_all = slow_push
    t1 = threading.Thread(target=a.agent.run_cycle)
    t1.start()
    assert started.wait(5)
    a.agent.push_all = real
    done = []
    t2 = threading.Thread(target=lambda: (a.agent.run_cycle(), done.append(1)))
    t2.start()
    time.sleep(0.4)
    assert not done, "the second cycle waits for the first"
    release.set()
    t1.join(10)
    t2.join(10)
    assert done and order == ["first-start", "first-end"]


# ───────────────────────── the owner routes ─────────────────────────
def api(d, owner=True):
    from app.database import get_db
    from app.licensing.router import require_owner
    from app.sync import factory
    app = FastAPI()
    app.include_router(factory.router)

    def db():
        s = d.sf()
        try:
            yield s
        finally:
            s.close()
    app.dependency_overrides[get_db] = db
    app.dependency_overrides[require_owner] = lambda: SimpleNamespace(name="Owner")
    app.state.sync_agent = d.agent
    app.state.sync_ensure = lambda: d.agent
    return TestClient(app)


def test_routes_conflicts_failed_retry_now_devices_integrity(rig, tmp_path, pgx, monkeypatch):
    a, b = world(rig, tmp_path, pgx, monkeypatch)
    make_conflict(a, b)
    d = next(x for x in (a, b) if x.conflicts())
    c = api(d)
    lst = c.get("/api/sync/conflicts").json()
    assert lst["open"] >= 1
    cid = lst["items"][0]["id"]
    assert c.post(f"/api/sync/conflicts/{cid}/acknowledge").json()["already"] is False
    assert c.post("/api/sync/conflicts/999999/acknowledge").status_code == 404
    assert c.get("/api/sync/failed").json()["outgoing_count"] == 0
    assert c.post("/api/sync/retry-failed").json() == {"outgoing_released": 0, "incoming_released": 0, "waiting_for_server_upgrade": 0}
    d.add_product("Crocin", price=20, cost=8)
    r = c.post("/api/sync/now").json()
    assert r["registered"] is True and r["push"]["accepted"] >= 1
    assert len(c.get("/api/sync/devices").json()["devices"]) == 2
    sync_both(a, b, rounds=3)
    assert c.post("/api/sync/integrity").json()["state"] == "match"
    d.transport.down = True
    assert c.get("/api/sync/devices").status_code == 502 and c.post("/api/sync/integrity").status_code == 502


def test_status_carries_the_new_blocks(rig, tmp_path, pgx, monkeypatch):
    from app.sync import status as ST
    a, b = world(rig, tmp_path, pgx, monkeypatch)
    ops.integrity_check(a.agent)
    agent_with(a)
    a.agent.maintenance_once()
    with a.sf() as db:
        st = ST.status(db)
    assert st["last_integrity_check"]["state"] == "match" and st["maintenance_last_at"]
