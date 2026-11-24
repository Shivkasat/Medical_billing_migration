"""S5d-9 (sweep finds rows written outside the ORM, ledger-vs-counters check, parked repair), S5d-1 (retry / back-off: server down, 5xx, 503 busy, 429, slow,
token refresh failing; billing continues), S5d-8 (offline billing all through). SQLite always, real PostgreSQL when SYNC_TEST_PG_BIN is set."""
from __future__ import annotations

import json
import uuid
from datetime import date, datetime, timezone

import pytest
from sqlalchemy import insert, text

from tests.sync_harness import sync_both
from tests.test_sync_s5d_onboarding import (backup_for, hooks_on, make_first, onboard, pg_cluster, pgx, rig, seed_offline)  # noqa: F401  (fixtures)
from app.models.business import Customer, Expense, Product, Sale
from app.models.sync import SyncInbox, SyncLog, SyncOutbox
from app.sync import capture, consistency as CS
from app.sync import status as ST
from app.sync.transport import Reply, TransportError


def world(rig, tmp_path, pgx, monkeypatch):
    a = make_first(rig, tmp_path, pgx, monkeypatch)
    b = rig.mk("B")
    assert onboard(b, tmp_path, pgx).run() == "live"
    sync_both(a, b)
    return a, b


# ───────────────────────── S5d-9: the sweep ─────────────────────────
def test_sweep_finds_rows_written_outside_the_orm_publishes_them_once_and_fills_the_display_number(rig, tmp_path, pgx, monkeypatch):
    a, b = world(rig, tmp_path, pgx, monkeypatch)
    cust = uuid.uuid4()
    with a.sf() as db:
        db.execute(text("INSERT INTO customers (client_id, sync_uuid, name, mobile) VALUES (:c, :u, 'Raw Customer', '9111111111')"), {"c": a.cid, "u": cust.hex if pgx is None else str(cust)})
        db.execute(insert(Expense.__table__).values(client_id=a.cid, branch_id=a.main, expense_date=date.today(), category="Rent", amount=500.0, sync_uuid=uuid.uuid4(), device_id=None))
        db.execute(insert(Sale.__table__).values(client_id=a.cid, branch_id=a.main, invoice_no="RAW-1", sale_date=datetime.now(timezone.utc), customer_name="Raw", subtotal=10, discount=0,
                                                 discount_type="amount", discount_value=0, gst_percent=0, gst_amount=0, grand_total=10, payment_mode="Cash", payment_splits="[]",
                                                 profit=1, status="paid", amount_paid=10, sync_uuid=uuid.uuid4()))
        db.commit()
    with a.sf() as db:
        assert db.query(Sale).filter_by(invoice_no="RAW-1").one().display_invoice_no is None, "raw SQL skipped the ORM default"
        db.commit()
    with a.sf() as db:
        found = CS.sweep(db, a.cid)
        db.commit()
    assert found["masters"] >= 1 and found["documents"] >= 2 and found["display_numbers_filled"] == 1
    with a.sf() as db:
        again = CS.sweep(db, a.cid)
        db.commit()
    assert again["masters"] == 0 and again["documents"] == 0 and again["display_numbers_filled"] == 0, "a second sweep finds nothing new (deterministic ids, covered rows)"
    sync_both(a, b, rounds=3)
    with b.sf() as db:
        assert db.query(Customer).filter_by(name="Raw Customer").count() == 1
        assert db.query(Expense).filter_by(category="Rent").count() == 1
        assert db.query(Sale).filter_by(display_invoice_no="RAW-1").count() == 1
    assert a.state()["sales"].keys() == b.state()["sales"].keys()


def test_sweep_does_not_republish_what_came_from_the_server(rig, tmp_path, pgx, monkeypatch):
    a, b = world(rig, tmp_path, pgx, monkeypatch)
    before = len(b.outbox())
    with b.sf() as db:
        found = CS.sweep(db, b.cid)
        db.commit()
    assert found["documents"] == 0 and found["movements"] == 0
    with b.sf() as db:
        assert db.query(SyncOutbox).filter(SyncOutbox.event_type.like("sale.%")).count() == 0, "documents of A are not re-announced by B"


def test_sweep_exports_raw_ledger_rows(rig, tmp_path, pgx, monkeypatch):
    a, b = world(rig, tmp_path, pgx, monkeypatch)
    pid = a.pid("Paracetamol")
    with a.sf() as db:
        prod = db.get(Product, pid)
        db.execute(text("INSERT INTO inventory_movements (movement_uuid, client_id, product_id, branch_id, qty_delta, reason, created_at) VALUES (:m, :c, :p, :b, 7, 'adjustment', :t)"),
                   {"m": uuid.uuid4().hex if pgx is None else str(uuid.uuid4()), "c": a.cid, "p": pid, "b": a.main, "t": datetime.now(timezone.utc).isoformat(sep=" ")})
        db.commit()
    with a.sf() as db:
        found = CS.sweep(db, a.cid)
        db.commit()
    assert found["movements"] == 1
    sync_both(a, b, rounds=3)
    with a.sf() as db:
        CS.ledger_check(db, a.cid, fix=True)
        db.commit()
    assert a.product("Paracetamol")["stock"] == b.product("Paracetamol")["stock"] == 97


# ───────────────────────── R6: ledger vs counters ─────────────────────────
def test_ledger_check_reports_a_counter_that_disagrees_and_fix_rebuilds_from_the_ledger(rig, tmp_path, pgx, monkeypatch):
    a, b = world(rig, tmp_path, pgx, monkeypatch)
    with a.sf() as db:
        assert CS.ledger_check(db, a.cid)["mismatches"] == 0
        db.execute(text("UPDATE products SET stock_qty = 999 WHERE name = 'Paracetamol'"))
        db.commit()
    with a.sf() as db:
        r = CS.ledger_check(db, a.cid)
        db.commit()
    assert r["mismatches"] >= 1 and r["items"][0]["counter_value"] == 999 and r["items"][0]["ledger"] == 90 and not r["fixed"]
    assert a.product("Paracetamol")["stock"] == 999, "a report alone changes nothing"
    with a.sf() as db:
        assert db.query(SyncLog).filter_by(event="ledger_mismatch").count() >= 1
        r = CS.ledger_check(db, a.cid, fix=True)
        db.commit()
    assert r["fixed"] and a.product("Paracetamol")["stock"] == 90
    with a.sf() as db:
        assert CS.ledger_check(db, a.cid)["mismatches"] == 0


# ───────────────────────── R8: parked events ─────────────────────────
def test_a_failed_event_is_retried_by_the_repair_and_stays_listed_until_it_works(rig, tmp_path, pgx, monkeypatch):
    a, b = world(rig, tmp_path, pgx, monkeypatch)
    with a.sf() as db:
        from app.models.business import Expense as E
        db.add(E(client_id=a.cid, branch_id=a.main, expense_date=date.today(), category="Tea", amount=40.0))
        db.commit()
    from app.sync import apply as AP
    real = AP.Applier.apply
    state = {"boom": True}

    def flaky(self, ev):
        if ev["event_type"].startswith("expense.") and state["boom"]:
            raise RuntimeError("disk hiccup")
        return real(self, ev)
    monkeypatch.setattr(AP.Applier, "apply", flaky)
    a.agent.run_cycle()
    b.agent.run_cycle()
    with b.sf() as db:
        assert db.query(SyncInbox).filter_by(status="failed").count() == 1
        st = ST.status(db)
        assert st["inbox_failed"] == 1 and st["inbox_stuck"][0]["reason"].startswith("RuntimeError")
        db.commit()
        assert db.query(Expense).count() == 0
    state["boom"] = False
    with b.sf() as db:
        r = CS.repair_parked(db, b.cid)
        db.commit()
    assert r["retried"] == 1 and r["still_stuck"] == []
    with b.sf() as db:
        assert db.query(Expense).filter_by(category="Tea").count() == 1


# ───────────────────────── richer status ─────────────────────────
def test_status_shows_onboarding_numbering_conflicts_limits_and_checks(rig, tmp_path, pgx, monkeypatch):
    a, b = world(rig, tmp_path, pgx, monkeypatch)
    a.agent.heartbeat()
    with a.sf() as db:
        CS.sweep(db, a.cid)
        CS.ledger_check(db, a.cid)
        st = ST.status(db)
        db.commit()
    for k in ("onboarding_state", "onboarding_role", "merge", "recovery", "conflicts_open", "conflicts_by_resolution", "inbox_stuck", "inbox_waiting_upgrade", "numbering",
              "last_sweep", "last_ledger_check", "server_limits", "duplicates_detected", "clock_suspect_events", "parked", "pending_events"):
        assert k in st, k
    assert st["onboarding_state"] == "live" and st["server_limits"]["rate"]["device_events_per_minute"] == 6000
    assert json.dumps(st)                         # serialisable
    assert "PAIR-CODE" not in json.dumps(st)


# ───────────────────────── S5d-1: retry / back-off ─────────────────────────
class Scripted:
    """Wraps the in-process transport: the first calls to /v1/events/push (or all calls) answer as scripted."""

    def __init__(self, inner):
        self.inner, self.script, self.calls = inner, [], 0

    def request(self, method, path, token, **kw):
        self.calls += 1
        if self.script and path == "/v1/events/push":
            item = self.script.pop(0)
            if item == "down":
                raise TransportError("offline")
            if item == "slow":
                raise TransportError("timed out")
            if isinstance(item, tuple):
                status, body = item
                return Reply(status, body)
        return self.inner.request(method, path, token, **kw)


def drive(a, clock, steps=12):
    for _ in range(steps):
        clock["t"] += 400                                   # beyond any back-off
        a.agent.push_all()


@pytest.mark.parametrize("script", [["down"], [(500, {"error": {"code": "internal", "message": "x", "details": {}}})], [(503, {"error": {"code": "busy", "message": "x", "details": {"retry_after": 7}}})],
                                    [(429, {"error": {"code": "rate_limited", "message": "x", "details": {"retry_after": 30, "scope": "device"}}})], ["slow", "slow"], [(502, None), (504, None)]])
def test_server_trouble_backs_off_keeps_the_outbox_and_billing_continues(rig, tmp_path, pgx, monkeypatch, script):
    a, b = world(rig, tmp_path, pgx, monkeypatch)
    clock = {"t": 1000.0}
    a.agent.mono = lambda: clock["t"]
    sc = Scripted(a.agent.transport)
    sc.script = list(script)
    a.agent.transport = sc
    a.bill(a.pid("Paracetamol"), 1)
    r = a.agent.push_once()
    assert r["ok"] is False and r["accepted"] == 0
    calls = sc.calls
    r = a.agent.push_once()                                  # immediately again: cooling down, the server is NOT called
    assert r["ok"] is False and sc.calls == calls and "cooling" in a.agent.last_error
    sid, no = a.bill(a.pid("Paracetamol"), 1)                # billing is untouched
    assert no and a.count(Sale) == 3
    ra = [i for i in script if isinstance(i, tuple) and isinstance(i[1], dict) and i[1]["error"]["details"].get("retry_after")]
    if ra:
        assert a.agent._cool_until - clock["t"] >= min(ra[0][1]["error"]["details"]["retry_after"], 3600) - 1
    drive(a, clock)
    sync_both(a, b, rounds=2)
    assert a.state() == b.state() and len(b.state()["sales"]) == 3
    assert all(row[2] for row in a.outbox()), "everything was delivered in the end, nothing duplicated"


def test_the_backoff_grows_and_is_capped_and_resets_after_a_success(rig, tmp_path, pgx, monkeypatch):
    a, b = world(rig, tmp_path, pgx, monkeypatch)
    clock = {"t": 0.0}
    a.agent.mono = lambda: clock["t"]
    a.transport.down = True
    waits = []
    for _ in range(10):
        a.agent.heartbeat()
        waits.append(round(a.agent._cool_until - clock["t"]))
        clock["t"] = a.agent._cool_until + 0.1
    assert waits[:4] == [2, 4, 8, 16] and max(waits) == int(a.agent.iv.max_backoff_seconds)
    a.transport.down = False
    assert a.agent.heartbeat() is True
    assert a.agent._cool_n == 0


def test_a_failing_token_refresh_never_blocks_billing_and_resumes(rig, tmp_path, pgx, monkeypatch):
    a, b = world(rig, tmp_path, pgx, monkeypatch)
    ok = a.agent.tokens.provider
    a.agent.tokens.forget()
    a.agent.tokens.provider = lambda: (None, 0, "unreachable")
    a.bill(a.pid("Paracetamol"), 1)
    assert a.agent.run_cycle()["push"]["accepted"] == 0
    assert "no sync token" in a.agent.last_error and a.agent.blocked() is None
    a.bill(a.pid("Paracetamol"), 1)
    a.agent.tokens.provider = ok
    sync_both(a, b, rounds=2)
    assert a.state() == b.state() and len(b.state()["sales"]) == 3


# ───────────────────────── S5d-8: offline all through ─────────────────────────
@pytest.mark.parametrize("what", ["no_internet", "sync_server_down", "licence_server_down", "sync_server_restarting"])
def test_billing_never_stops_and_everything_arrives_later(rig, tmp_path, pgx, monkeypatch, what):
    a, b = world(rig, tmp_path, pgx, monkeypatch)
    ok = a.agent.tokens.provider
    a.agent.tokens.forget()
    if what in ("no_internet", "sync_server_down"):
        a.transport.down = True
    if what == "licence_server_down":
        a.agent.tokens.provider = lambda: (None, 0, "unreachable")
    if what == "sync_server_restarting":
        a.agent.transport = Scripted(a.agent.transport)
        a.agent.transport.script = [(503, {"error": {"code": "busy", "message": "restarting", "details": {}}})] * 3
    numbers = [a.bill(a.pid("Paracetamol"), 1)[1] for _ in range(3)]
    with a.sf() as db:
        printed = sorted(s.display_invoice_no for s in db.query(Sale))
    assert len(set(numbers)) == 3
    clock = {"t": 0.0}
    a.agent.mono = lambda: clock["t"]
    a.agent.run_cycle()
    a.transport.down = False
    a.agent.tokens.provider = ok
    for _ in range(8):
        clock["t"] += 400
        a.agent.run_cycle()
    sync_both(a, b, rounds=2)
    with b.sf() as db:
        assert sorted(s.display_invoice_no for s in db.query(Sale)) == printed, "the printed numbers are identical on both devices"
    assert a.state() == b.state() and a.state()["integrity"]


# ───────────────────────── S5d-2: crash in normal sync (the new paths) ─────────────────────────
class Crash(BaseException):
    pass


@pytest.mark.parametrize("nth", [1, 2, 3])
def test_a_crash_in_the_middle_of_applying_a_pulled_page_loses_nothing_and_duplicates_nothing(rig, tmp_path, pgx, monkeypatch, nth):
    a, b = world(rig, tmp_path, pgx, monkeypatch)
    for _ in range(3):
        a.bill(a.pid("Paracetamol"), 1)
    a.agent.push_all()
    from app.sync import apply as AP
    real, n = AP.Applier.apply, {"i": 0}

    def dying(self, ev):
        n["i"] += 1
        if n["i"] == nth:
            raise Crash("power cut while applying")
        return real(self, ev)
    monkeypatch.setattr(AP.Applier, "apply", dying)
    with pytest.raises(Crash):
        b.agent.pull_once()
    monkeypatch.setattr(AP.Applier, "apply", real)
    sync_both(a, b, rounds=2)                                     # the page was not committed: it is fetched and applied again
    assert a.state() == b.state() and len(b.state()["sales"]) == 4
    with b.sf() as db:
        from app.models.sync import InventoryMovement as M
        movs = [str(m.movement_uuid) for m in db.query(M)]
        assert len(movs) == len(set(movs))


def test_a_crash_in_the_middle_of_the_sweep_publishes_each_row_once_on_the_second_run(rig, tmp_path, pgx, monkeypatch):
    a, b = world(rig, tmp_path, pgx, monkeypatch)
    with a.sf() as db:
        for i in range(5):
            db.execute(insert(Expense.__table__).values(client_id=a.cid, branch_id=a.main, expense_date=date.today(), category=f"Raw{i}", amount=10.0 + i, sync_uuid=uuid.uuid4(), device_id=None))
        db.commit()
    real = CS.snapshot._add
    n = {"i": 0}

    def dying(*args, **kw):
        n["i"] += 1
        if n["i"] == 3:
            raise Crash("crash mid-sweep")
        return real(*args, **kw)
    monkeypatch.setattr(CS.snapshot, "_add", dying)
    with a.sf() as db:
        with pytest.raises(Crash):
            CS.sweep(db, a.cid)
        db.rollback()
    monkeypatch.setattr(CS.snapshot, "_add", real)
    with a.sf() as db:
        CS.sweep(db, a.cid)
        db.commit()
    sync_both(a, b, rounds=2)
    with b.sf() as db:
        assert sorted(e.category for e in db.query(Expense)) == [f"Raw{i}" for i in range(5)]
