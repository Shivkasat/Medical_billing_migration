"""S5e crash matrix, part 1 (in the test process): the agent 'dies' (a BaseException nothing can swallow) at every named point of push, pull and maintenance;
a NEW agent on the same databases (= a restart) must leave consistent data and finish the work. Part 2 (real kill -9 of a child process) is test_sync_s5e_kill.py.

After every case: both desks converge (identical canonical state, ledger integrity), the server holds each event exactly once, nothing stays unpushed or unapplied,
the ledger check finds no mismatch and the integrity check says `match`. The CRASH POINTS table at the end prints the matrix of the run."""
from __future__ import annotations

import json
import uuid
from datetime import date

import pytest
from sqlalchemy import func, select

from tests.sync_harness import TENANT, sync_both
from tests.test_sync_s5d_onboarding import (Crash, backup_for, hooks_on, make_first, onboard, pg_cluster, pgx, rig, seed_offline)  # noqa: F401  (fixtures)
from app.models.business import Customer, Product, Sale
from app.models.sync import SyncInbox, SyncOutbox
from app.sync import capture, consistency as CS, ops
from app.sync.agent import Intervals, SyncAgent, TokenCache

MATRIX: list[tuple[str, str, str]] = []          # (point, who, result) printed at the end of the module


def world(rig, tmp_path, pgx, monkeypatch):
    a = make_first(rig, tmp_path, pgx, monkeypatch)
    b = rig.mk("B")
    assert onboard(b, tmp_path, pgx).run() == "live"
    sync_both(a, b)
    return a, b


def restart(d, rig):
    """A new process: a new agent object on the same database (nothing in memory survives)."""
    d.agent = SyncAgent(d.sf, d.transport, TokenCache(lambda: (rig.token(d.licence_device_id), 3600, "ok")), app_version="test", label=d.name)
    return d.agent


def server_events(rig):
    from sync_server.models import Event
    with rig.engine.connect() as c:
        rows = c.execute(select(Event.event_uuid)).scalars().all()
    return rows


def crash_at(agent, point, after=1):
    n = {"k": 0}

    def hook(p):
        if p == point:
            n["k"] += 1
            if n["k"] == after:
                raise Crash(point)
    agent.hook = hook


def assert_consistent(rig, a, b):
    sync_both(a, b, rounds=4)
    assert a.state() == b.state(), "both desks hold the same data"
    for d in (a, b):
        assert d.state()["integrity"] is True
        with d.sf() as db:
            assert db.query(SyncOutbox).filter(SyncOutbox.pushed_at.is_(None)).count() == 0, "nothing is left unpushed"
            assert db.query(SyncInbox).filter(SyncInbox.status.notin_(("applied", "conflict"))).count() == 0, "nothing is left unapplied"
            assert CS.ledger_check(db, d.cid)["mismatches"] == 0
        r = ops.integrity_check(d.agent)
        assert r["state"] == "match", (d.name, json.dumps(r)[:1200])
    ev = server_events(rig)
    assert len(ev) == len(set(ev)), "the server holds every event once"
    with a.sf() as da, b.sf() as db_:
        pushed = {str(o.event_uuid) for s in (da, db_) for o in s.query(SyncOutbox)}
    assert {str(u) for u in ev} == pushed, "the server log = exactly the events the devices wrote (none lost, none doubled)"


def some_work(a):
    pid = a.pid("Paracetamol")
    a.add_product("Crocin", price=20, cost=8)
    a.buy(a.pid("Crocin"), 30, "C1")
    a.bill(pid, 4)
    a.bill(a.pid("Crocin"), 2, mode="split")


# ───────────────────────── push ─────────────────────────
@pytest.mark.parametrize("point", ["push:before_send", "push:after_reply", "push:before_mark"])
def test_a_crash_during_push_loses_nothing_and_doubles_nothing(rig, tmp_path, pgx, monkeypatch, point):
    a, b = world(rig, tmp_path, pgx, monkeypatch)
    some_work(a)
    crash_at(a.agent, point)
    with pytest.raises(Crash):
        a.agent.push_all()
    if point == "push:before_send":
        assert not any(pushed for _, _, pushed, _, _ in a.outbox()[-1:]), "nothing was sent, nothing is marked"
    else:
        assert len(server_events(rig)) > 0
    restart(a, rig)
    assert_consistent(rig, a, b)
    MATRIX.append((point, "A", "consistent after restart"))


def test_a_crash_between_two_batches_resumes_with_the_rest(rig, tmp_path, pgx, monkeypatch):
    a, b = world(rig, tmp_path, pgx, monkeypatch)
    some_work(a)
    a.agent.batch_events = 2
    crash_at(a.agent, "push:before_send", after=3)               # two batches are through, the third never leaves
    with pytest.raises(Crash):
        a.agent.push_all()
    with a.sf() as db:
        left = db.query(SyncOutbox).filter(SyncOutbox.pushed_at.is_(None)).count()
        assert 0 < left < len(a.outbox())
    restart(a, rig)
    assert_consistent(rig, a, b)
    MATRIX.append(("push: between batches", "A", "consistent after restart"))


def test_the_answer_is_lost_after_the_server_stored_the_batch(rig, tmp_path, pgx, monkeypatch):
    a, b = world(rig, tmp_path, pgx, monkeypatch)
    some_work(a)
    a.transport.fail_after_server = 1                          # the server stored the batch; the device never saw the answer
    a.agent.push_all()
    assert any(not pushed for _, _, pushed, _, _ in a.outbox())
    a.agent._cool_until = 0.0
    assert_consistent(rig, a, b)
    MATRIX.append(("push: answer lost", "A", "consistent (resend acknowledged as duplicate)"))


# ───────────────────────── pull and apply ─────────────────────────
@pytest.mark.parametrize("point", ["pull:after_fetch", "pull:after_store", "pull:after_apply", "pull:before_commit"])
def test_a_crash_during_pull_leaves_the_database_as_it_was_and_the_restart_applies_the_page(rig, tmp_path, pgx, monkeypatch, point):
    a, b = world(rig, tmp_path, pgx, monkeypatch)
    some_work(a)
    a.agent.push_all()
    with b.sf() as db:
        cursor0 = int(capture.get_state(db, "pull_cursor", 0) or 0)
        n_products, n_inbox = db.query(Product).count(), db.query(SyncInbox).count()
    state0 = b.state()
    crash_at(b.agent, point)
    with pytest.raises(Crash):
        b.agent.pull_once()
    with b.sf() as db:
        assert int(capture.get_state(db, "pull_cursor", 0) or 0) == cursor0, "the cursor moves only with the page it belongs to"
        assert db.query(Product).count() == n_products and db.query(SyncInbox).count() == n_inbox, "nothing of the page is half applied"
    assert b.state() == state0
    restart(b, rig)
    assert_consistent(rig, a, b)
    MATRIX.append((point, "B", "page rolled back as a whole; restart applied it"))


def test_a_crash_in_the_middle_of_applying_a_page_rolls_the_whole_page_back(rig, tmp_path, pgx, monkeypatch):
    from app.sync import apply as AP
    a, b = world(rig, tmp_path, pgx, monkeypatch)
    some_work(a)
    a.agent.push_all()
    state0 = b.state()
    seen = {"n": 0}
    orig = AP.Applier.apply

    def dying(self, ev):
        seen["n"] += 1
        if seen["n"] == 3:
            raise Crash("apply event 3")
        return orig(self, ev)
    monkeypatch.setattr(AP.Applier, "apply", dying)
    with pytest.raises(Crash):
        b.agent.pull_once()
    monkeypatch.setattr(AP.Applier, "apply", orig)
    assert b.state() == state0, "events 1 and 2 of the page are not kept without events 3.."
    restart(b, rig)
    assert_consistent(rig, a, b)
    MATRIX.append(("apply: event 3 of the page", "B", "page rolled back as a whole; restart applied it"))


def test_a_crash_after_the_page_but_before_the_next_cycle_step(rig, tmp_path, pgx, monkeypatch):
    a, b = world(rig, tmp_path, pgx, monkeypatch)
    some_work(a)
    a.agent.push_all()
    b.agent.pull_once()
    crash_at(b.agent, "pull:after_fetch", after=1)             # the second pull dies before storing anything
    with pytest.raises(Crash):
        b.agent.pull_once()
    restart(b, rig)
    assert_consistent(rig, a, b)
    MATRIX.append(("pull: second page", "B", "consistent after restart"))


# ───────────────────────── maintenance ─────────────────────────
def test_a_crash_inside_the_maintenance_run_repeats_with_the_same_event_ids(rig, tmp_path, pgx, monkeypatch):
    from sqlalchemy import text
    a, b = world(rig, tmp_path, pgx, monkeypatch)
    cust = uuid.uuid4()
    with a.sf() as db:
        db.execute(text("INSERT INTO customers (client_id, sync_uuid, name, mobile) VALUES (:c, :u, 'Raw', '9222222222')"), {"c": a.cid, "u": cust.hex if pgx is None else str(cust)})
        db.commit()
    a.agent.iv = Intervals(maintenance_seconds=3600)
    crash_at(a.agent, "maintenance:after_sweep")
    with pytest.raises(Crash):
        a.agent.maintenance_once()
    with a.sf() as db:
        assert capture.get_state(db, "maintenance_last_at") is None, "an interrupted run does not count as done"
        assert db.query(SyncOutbox).filter(SyncOutbox.entity_uuid == cust).count() == 0, "the sweep's events were in the interrupted transaction"
    restart(a, rig)
    a.agent.iv = Intervals(maintenance_seconds=3600)
    assert a.agent.maintenance_once() is not None
    with a.sf() as db:
        assert db.query(SyncOutbox).filter(SyncOutbox.entity_uuid == cust).count() == 1
    sync_both(a, b, rounds=3)
    with b.sf() as db:
        assert db.query(Customer).filter_by(name="Raw").count() == 1
    assert_consistent(rig, a, b)
    MATRIX.append(("maintenance: after sweep", "A", "run repeated; the customer published once"))


# ───────────────────────── two devices crash in turn ─────────────────────────
def test_both_devices_crash_in_turn_and_still_converge(rig, tmp_path, pgx, monkeypatch):
    a, b = world(rig, tmp_path, pgx, monkeypatch)
    some_work(a)
    b.add_product("Dolo", price=30, cost=9)
    b.buy(b.pid("Dolo"), 12, "D1")
    crash_at(a.agent, "push:after_reply")
    with pytest.raises(Crash):
        a.agent.push_all()
    crash_at(b.agent, "push:before_mark")
    with pytest.raises(Crash):
        b.agent.push_all()
    restart(a, rig)
    restart(b, rig)
    crash_at(a.agent, "pull:before_commit")
    with pytest.raises(Crash):
        a.agent.pull_all()
    restart(a, rig)
    assert_consistent(rig, a, b)
    MATRIX.append(("A push + B push + A pull", "A, B", "converged after three crashes"))


def test_zz_print_the_matrix():
    print("\nCRASH MATRIX (in-process, SQLite):")
    for row in MATRIX:
        print("  %-34s %-5s %s" % row)
