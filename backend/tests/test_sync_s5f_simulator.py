"""S5f: the two- and three-database simulator. Each scenario is a named test with a recorded result (see tests/sync_sim.py for the five assertions every scenario ends with).
SQLite always; the SAME tests on real PostgreSQL 16 when SYNC_TEST_PG_BIN is set (non-root). Scenarios 3 (interrupted sync) and 9, 10 live in this file too (marked S5f-3 ...).

S5f-1 both devices bill offline | S5f-2 duplicate delivery | S5f-3 interrupted sync | S5f-4 both sell the last unit | S5f-5 same customer | S5f-6 same medicine
S5f-7 refunds across devices | S5f-8 tenant isolation | S5f-9 large backlog | S5f-10 clock skew
"""
from __future__ import annotations

import time
from datetime import date, datetime, timedelta, timezone

import pytest

from tests import sync_sim as S
from tests.sync_harness import sync_both
from tests.test_sync_s5d_onboarding import (Crash, backup_for, hooks_on, make_first, onboard, pg_cluster, pgx, rig, seed_offline)  # noqa: F401  (fixtures)
from app.models.business import Customer, Product, Sale, SaleItem
from app.models.sync import InventoryMovement as M, SyncInbox, SyncOutbox


def world(rig, tmp_path, pgx, monkeypatch, n=2):
    return S.make_world(rig, tmp_path, pgx, monkeypatch, n)


# ═════════════════ S5f-1 both devices bill offline, reconnect, converge ═════════════════
def test_s5f_1_both_devices_bill_offline_then_reconnect_and_converge(rig, tmp_path, pgx, monkeypatch):
    t0 = time.time()
    a, b = world(rig, tmp_path, pgx, monkeypatch)
    start = S.stock(a, "Paracetamol")
    pid_a, pid_b = a.pid("Paracetamol"), b.pid("Paracetamol")
    S.offline(a, b)
    nums = []
    for i in range(6):                                                   # both bill the same medicine, the same day, offline: cash, split and due
        nums.append(a.bill(pid_a, 2, mode=("cash", "split", "due")[i % 3])[1])
        nums.append(b.bill(pid_b, 3, mode=("due", "cash", "split")[i % 3])[1])
    assert all(a.outbox()[i][2] is False for i in range(len(a.outbox()) - 6, len(a.outbox()))), "nothing could be pushed while offline"
    assert len(set(nums)) == 12, f"printed numbers clash across devices: {sorted(nums)}"
    assert S.stock(a, "Paracetamol") == start - 12 and S.stock(b, "Paracetamol") == start - 18, "each device only knows its own bills until it reconnects"
    S.online(a, b)
    S.settle(a, b)
    assert S.stock(a, "Paracetamol") == start - 12 - 18 == S.stock(b, "Paracetamol")
    assert S.printed_numbers(a) == S.printed_numbers(b)
    assert len([n for n in S.printed_numbers(a) if n.startswith("INV-A-")]) >= 6 and len([n for n in S.printed_numbers(a) if n.startswith("INV-B-")]) == 6
    S.check_all(rig, [a, b], "S5f-1 both bill offline, reconnect, converge", pgx=pgx, started=t0)


def test_s5f_1b_three_devices_bill_offline_at_once(rig, tmp_path, pgx, monkeypatch):
    t0 = time.time()
    a, b, c = world(rig, tmp_path, pgx, monkeypatch, 3)
    start = S.stock(a, "Paracetamol")
    S.offline(a, b, c)
    for d, q in ((a, 1), (b, 2), (c, 3)):
        for _ in range(4):
            d.bill(d.pid("Paracetamol"), q)
    S.online(a, b, c)
    S.settle(a, b, c, rounds=5)
    assert S.stock(c, "Paracetamol") == start - 4 * (1 + 2 + 3)
    S.check_all(rig, [a, b, c], "S5f-1b three devices bill offline at once", pgx=pgx, started=t0)


# ═════════════════ S5f-2 duplicate delivery ═════════════════
class Twice:
    """A transport that delivers every request TWICE (the same batch twice, the same page twice); the agent sees the second answer."""

    def __init__(self, inner, paths=("/v1/events/push", "/v1/events/pull")):
        self.inner, self.paths, self.sent = inner, paths, 0

    def __getattr__(self, k):
        return getattr(self.inner, k)

    def request(self, method, path, token, **kw):
        r = self.inner.request(method, path, token, **kw)
        if path in self.paths:
            self.sent += 1
            r = self.inner.request(method, path, token, **kw)
        return r


def test_s5f_2_the_same_batch_twice_and_the_same_page_twice_change_nothing(rig, tmp_path, pgx, monkeypatch):
    t0 = time.time()
    a, b = world(rig, tmp_path, pgx, monkeypatch)
    a.transport = Twice(a.transport)
    b.transport = Twice(b.transport)
    a.agent.transport = a.transport                                      # the agent holds its transport
    b.agent.transport = b.transport
    start = S.stock(a, "Paracetamol")
    for i in range(3):
        a.bill(a.pid("Paracetamol"), 2)
        b.bill(b.pid("Paracetamol"), 1)
    S.settle(a, b)
    assert a.transport.sent > 0 and b.transport.sent > 0, "the doubled transport was really used"
    assert S.stock(a, "Paracetamol") == start - 9 == S.stock(b, "Paracetamol")
    assert a.count(Sale) == b.count(Sale) and a.count(M) == b.count(M)
    # the same PAGE twice: rewind B's pull cursor so everything already applied is delivered again
    from app.models.sync import SyncState
    with b.sf() as db:
        row = db.get(SyncState, "pull_cursor")
        before_cursor = row.value if row else None
        if row is not None:
            row.value = "0"
            db.commit()
    movements_before, sales_before = b.count(M), b.count(Sale)
    S.settle(a, b)
    assert b.count(M) == movements_before and b.count(Sale) == sales_before, "a page delivered a second time created nothing"
    S.check_all(rig, [a, b], "S5f-2 duplicate delivery (batch twice, page twice, cursor rewound)", pgx=pgx, started=t0)


# ═════════════════ S5f-4 both sell the last unit ═════════════════
def _last_unit_world(rig, tmp_path, pgx, monkeypatch, n=2):
    desks = world(rig, tmp_path, pgx, monkeypatch, n)
    a = desks[0]
    a.add_product("Lastone", price=50, cost=20)
    a.buy(a.pid("Lastone"), 1, "L1")
    S.settle(*desks)
    for d in desks:
        assert S.stock(d, "Lastone") == 1
    return desks


def test_s5f_4_both_sell_the_last_unit_both_bills_stand_stock_is_minus_one_everywhere_and_the_owner_is_told(rig, tmp_path, pgx, monkeypatch):
    """D4: 'Negative stock after a merge is allowed and reported as a conflict, never clamped.' D15.1: no silent loss (both printed bills stay).
    EXACT outcome: both sales exist on both devices; products.stock_qty, the batch and the branch counter are all -1 (= the ledger sum) on every device; each device has ONE
    open `negative_stock` conflict for the product (so the owner sees it); nothing is clamped to 0; pulling the same events again adds no second conflict."""
    t0 = time.time()
    a, b = _last_unit_world(rig, tmp_path, pgx, monkeypatch)
    S.offline(a, b)
    na = a.bill(a.pid("Lastone"), 1)[1]
    nb = b.bill(b.pid("Lastone"), 1)[1]
    assert S.stock(a, "Lastone") == 0 and S.stock(b, "Lastone") == 0, "each device legitimately sold its last unit"
    S.online(a, b)
    S.settle(a, b)
    for d in (a, b):
        assert S.stock(d, "Lastone") == -1, f"{d.name}: the stock is not clamped"
        assert {na, nb} <= set(S.printed_numbers(d)), "both printed bills stand"
        assert S.ledger_vs_counters(d) == {}
        neg = [c for c in S.conflicts_of(d, "negative_stock")]
        assert len(neg) == 1, f"{d.name}: the owner must see exactly one negative_stock conflict, got {S.conflicts_of(d)}"
        assert neg[0][0] == "products" and neg[0][1] == "stock_qty" and neg[0][3] == "-1"
    n_before = [len(S.conflicts_of(d, "negative_stock")) for d in (a, b)]
    from app.models.sync import SyncState
    with b.sf() as db:
        row = db.get(SyncState, "pull_cursor")
        if row is not None:
            row.value = "0"
            db.commit()
    S.settle(a, b)
    assert [len(S.conflicts_of(d, "negative_stock")) for d in (a, b)] == n_before, "the same events again do not add a second conflict"
    S.check_all(rig, [a, b], "S5f-4 both sell the last unit (stock -1, both bills stand, conflict recorded)", pgx=pgx, started=t0)


def test_s5f_4b_the_negative_stock_is_repaired_by_a_purchase_and_the_record_stays(rig, tmp_path, pgx, monkeypatch):
    a, b = _last_unit_world(rig, tmp_path, pgx, monkeypatch)
    S.offline(a, b)
    a.bill(a.pid("Lastone"), 1)
    b.bill(b.pid("Lastone"), 1)
    S.online(a, b)
    S.settle(a, b)
    b.buy(b.pid("Lastone"), 5, "L2")
    S.settle(a, b)
    for d in (a, b):
        assert S.stock(d, "Lastone") == 4
        assert len(S.conflicts_of(d, "negative_stock")) == 1, "the record of what happened is never deleted (D15.6)"
    S.check_all(rig, [a, b], "S5f-4b negative stock repaired by a purchase", pgx=pgx)


def test_s5f_4c_three_devices_sell_the_last_unit(rig, tmp_path, pgx, monkeypatch):
    a, b, c = _last_unit_world(rig, tmp_path, pgx, monkeypatch, 3)
    S.offline(a, b, c)
    for d in (a, b, c):
        d.bill(d.pid("Lastone"), 1)
    S.online(a, b, c)
    S.settle(a, b, c, rounds=5)
    for d in (a, b, c):
        assert S.stock(d, "Lastone") == -2
        assert len(S.conflicts_of(d, "negative_stock")) >= 1
    S.check_all(rig, [a, b, c], "S5f-4c three devices sell the last unit (stock -2)", pgx=pgx)


# ═════════════════ S5f-5 both change the same customer ═════════════════
def _add_customer(d, name, mobile, **kw):
    with d.sf() as db:
        db.add(Customer(client_id=d.cid, name=name, mobile=mobile, **kw))
        db.commit()


def _edit_customer(d, mobile, **fields):
    with d.sf() as db:
        c = db.query(Customer).filter_by(client_id=d.cid, mobile=mobile).one()
        for k, v in fields.items():
            setattr(c, k, v)
        db.commit()


def _customer(d, mobile):
    with d.sf() as db:
        c = db.query(Customer).filter_by(client_id=d.cid, mobile=mobile).one()
        return {"name": c.name, "address": c.address, "notes": c.notes}


def test_s5f_5_two_devices_change_different_fields_of_the_same_customer_both_changes_survive(rig, tmp_path, pgx, monkeypatch):
    t0 = time.time()
    a, b = world(rig, tmp_path, pgx, monkeypatch)
    _add_customer(a, "Asha", "9876500001", address="Old street")
    S.settle(a, b)
    S.offline(a, b)
    _edit_customer(a, "9876500001", address="New street 5")
    _edit_customer(b, "9876500001", notes="Allergic to penicillin (owner note)")
    S.online(a, b)
    S.settle(a, b)
    for d in (a, b):
        assert _customer(d, "9876500001") == {"name": "Asha", "address": "New street 5", "notes": "Allergic to penicillin (owner note)"}, d.name
        assert d.conflicts("base_conflict") == [] and d.conflicts("base_conflict_remote_newer") == [], "different fields: no real conflict"
    S.check_all(rig, [a, b], "S5f-5a same customer, different fields", pgx=pgx, started=t0)


def test_s5f_5_two_devices_change_the_same_field_of_the_same_customer_they_converge_and_both_values_are_kept_on_record(rig, tmp_path, pgx, monkeypatch):
    t0 = time.time()
    a, b = world(rig, tmp_path, pgx, monkeypatch)
    _add_customer(a, "Asha", "9876500002", address="Old street")
    S.settle(a, b)
    S.offline(a, b)
    _edit_customer(a, "9876500002", address="Street A")
    time.sleep(0.05)
    _edit_customer(b, "9876500002", address="Street B")                  # the later edit
    S.online(a, b)
    S.settle(a, b)
    assert _customer(a, "9876500002") == _customer(b, "9876500002"), "the devices never stay apart"
    assert _customer(a, "9876500002")["address"] == "Street B", "the newer edit is used"
    values = {c[2] for d in (a, b) for c in d.conflicts() if c[1] == "address"} | {c[3] for d in (a, b) for c in d.conflicts() if c[1] == "address"}
    assert {"Street A", "Street B"} <= values, f"both values are on record for the owner: {a.conflicts()} {b.conflicts()}"
    S.check_all(rig, [a, b], "S5f-5b same customer, same field", pgx=pgx, started=t0)


def test_s5f_5_the_same_customer_created_on_both_devices_is_one_customer(rig, tmp_path, pgx, monkeypatch):
    a, b = world(rig, tmp_path, pgx, monkeypatch)
    S.offline(a, b)
    _add_customer(a, "Ravi", "9876500003", address="Lane 1")
    _add_customer(b, "Ravi K", "9876500003", notes="Regular")
    S.online(a, b)
    S.settle(a, b)
    assert a.count(Customer) == b.count(Customer) == 1, "same mobile = the same customer (business key), not two"
    S.check_all(rig, [a, b], "S5f-5c same customer created on both devices", pgx=pgx)


# ═════════════════ S5f-6 both create the same medicine ═════════════════
def test_s5f_6_the_same_medicine_created_on_both_devices_with_the_same_barcode_is_one_medicine_and_the_stock_adds_up(rig, tmp_path, pgx, monkeypatch):
    t0 = time.time()
    a, b = world(rig, tmp_path, pgx, monkeypatch)
    S.offline(a, b)
    a.add_product("Dolo 650", price=30, cost=15, barcode="8900650")
    a.buy(a.pid("Dolo 650"), 10, "D1")
    b.add_product("Dolo 650", price=30, cost=15, barcode="8900650")
    b.buy(b.pid("Dolo 650"), 20, "D2")
    a.bill(a.pid("Dolo 650"), 3)
    b.bill(b.pid("Dolo 650"), 4)
    S.online(a, b)
    S.settle(a, b)
    for d in (a, b):
        with d.sf() as db:
            assert db.query(Product).filter_by(name="Dolo 650").count() == 1, f"{d.name}: one medicine, not two"
        assert S.stock(d, "Dolo 650") == 10 + 20 - 3 - 4
    S.check_all(rig, [a, b], "S5f-6a same medicine, same barcode (identity merge)", pgx=pgx, started=t0)


def test_s5f_6_the_same_medicine_without_barcode_matches_by_name_and_a_different_barcode_is_never_merged(rig, tmp_path, pgx, monkeypatch):
    a, b = world(rig, tmp_path, pgx, monkeypatch)
    S.offline(a, b)
    a.add_product("Cetrizine", price=12, cost=6)
    b.add_product("Cetrizine", price=12, cost=6)
    a.add_product("Crocin", price=20, cost=8, barcode="111")
    b.add_product("Crocin", price=20, cost=8, barcode="222")           # same name, DIFFERENT barcode: a risk, not a match (D16)
    a.buy(a.pid("Cetrizine"), 5, "Z1")
    b.buy(b.pid("Cetrizine"), 7, "Z2")
    S.online(a, b)
    S.settle(a, b)
    for d in (a, b):
        with d.sf() as db:
            assert db.query(Product).filter_by(name="Cetrizine").count() == 1
            assert sorted(p.barcode for p in db.query(Product).filter_by(name="Crocin")) == ["111", "222"], f"{d.name}: nothing merged, nothing lost"
        assert S.stock(d, "Cetrizine") == 12
    S.check_all(rig, [a, b], "S5f-6b same name no barcode merges; different barcode stays two", pgx=pgx)


# ═════════════════ S5f-7 refunds across devices ═════════════════
def test_s5f_7_a_refund_on_b_of_a_sale_made_on_a_online(rig, tmp_path, pgx, monkeypatch):
    t0 = time.time()
    a, b = world(rig, tmp_path, pgx, monkeypatch)
    start = S.stock(a, "Paracetamol")
    sid, no = a.bill(a.pid("Paracetamol"), 5)
    S.settle(a, b)
    assert S.stock(b, "Paracetamol") == start - 5
    r = S.refund(b, S.sale_id_by_printed(b, no), qty=2)
    assert r["success"] and r["invoice_no"].startswith("REF-B-"), r
    S.settle(a, b)
    for d in (a, b):
        assert S.stock(d, "Paracetamol") == start - 3
    S.check_all(rig, [a, b], "S5f-7a refund on B of a sale made on A (online)", pgx=pgx, started=t0)


def test_s5f_7_a_refund_on_b_of_a_sale_made_on_a_offline_and_a_second_sale_meanwhile(rig, tmp_path, pgx, monkeypatch):
    t0 = time.time()
    a, b = world(rig, tmp_path, pgx, monkeypatch)
    start = S.stock(a, "Paracetamol")
    _, no = a.bill(a.pid("Paracetamol"), 6)
    S.settle(a, b)
    S.offline(a, b)
    S.refund(b, S.sale_id_by_printed(b, no), qty=4)
    a.bill(a.pid("Paracetamol"), 1)
    b.bill(b.pid("Paracetamol"), 2)
    S.online(a, b)
    S.settle(a, b)
    for d in (a, b):
        assert S.stock(d, "Paracetamol") == start - 6 + 4 - 1 - 2
        refs = [n for n in S.printed_numbers(d) if n.startswith("REF-")]
        assert len(refs) == 1 and refs[0].startswith("REF-B-")
    S.check_all(rig, [a, b], "S5f-7b refund on B of A's sale, offline, with other bills", pgx=pgx, started=t0)


def test_s5f_7_both_devices_refund_the_same_sale_offline_both_refunds_stand_and_the_state_is_consistent(rig, tmp_path, pgx, monkeypatch):
    """The refund route has NO guard against refunding a sale twice (kept 1:1 with Flask, documented in routers/refunds.py), so two offline cashiers can both refund the same
    sale. What must hold: nothing is lost (both printed REF bills exist), every device agrees, ledger == counters. That the quantity back in stock is then MORE than was sold is
    the same behaviour as two refunds on ONE device; whether sync should flag it is decision D18 (proposed), not changed here."""
    a, b = world(rig, tmp_path, pgx, monkeypatch)
    start = S.stock(a, "Paracetamol")
    _, no = a.bill(a.pid("Paracetamol"), 3)
    S.settle(a, b)
    S.offline(a, b)
    S.refund(a, S.sale_id_by_printed(a, no))
    S.refund(b, S.sale_id_by_printed(b, no))
    S.online(a, b)
    S.settle(a, b)
    for d in (a, b):
        assert len([n for n in S.printed_numbers(d) if n.startswith("REF-")]) == 2
        assert S.stock(d, "Paracetamol") == start - 3 + 3 + 3
    S.check_all(rig, [a, b], "S5f-7c both devices refund the same sale offline", pgx=pgx)


# ═════════════════ S5f-3 interrupted sync (three devices, a different crash on each) ═════════════════
from tests.test_sync_s5e_crash import crash_at, restart  # noqa: E402


def _work(d, n=3):
    for i in range(n):
        d.bill(d.pid("Paracetamol"), 1 + i % 2, mode=("cash", "split", "due")[i % 3])


@pytest.mark.parametrize("point", ["push:before_send", "push:after_reply", "push:before_mark"])
def test_s5f_3_a_device_dies_during_its_push_while_two_others_work(rig, tmp_path, pgx, monkeypatch, point):
    t0 = time.time()
    a, b, c = world(rig, tmp_path, pgx, monkeypatch, 3)
    for d in (a, b, c):
        _work(d)
    crash_at(a.agent, point)
    with pytest.raises(Crash):
        a.agent.push_all()
    restart(a, rig)
    S.check_all(rig, [a, b, c], f"S5f-3 interrupted sync: A dies at {point}, B and C also billed", pgx=pgx, started=t0)


@pytest.mark.parametrize("point", ["pull:after_fetch", "pull:after_store", "pull:after_apply", "pull:before_commit"])
def test_s5f_3_a_device_dies_while_pulling_the_work_of_two_others(rig, tmp_path, pgx, monkeypatch, point):
    t0 = time.time()
    a, b, c = world(rig, tmp_path, pgx, monkeypatch, 3)
    _work(a)
    _work(b)
    a.agent.push_all()
    b.agent.push_all()
    crash_at(c.agent, point)
    with pytest.raises(Crash):
        c.agent.pull_once()
    restart(c, rig)
    S.check_all(rig, [a, b, c], f"S5f-3 interrupted sync: C dies at {point} pulling A's and B's bills", pgx=pgx, started=t0)


def test_s5f_3_the_answer_is_lost_after_the_server_stored_the_batch_and_the_network_flaps(rig, tmp_path, pgx, monkeypatch):
    t0 = time.time()
    a, b = world(rig, tmp_path, pgx, monkeypatch)
    _work(a, 5)
    _work(b, 5)
    a.transport.fail_after_server = 2                                   # two batches stored by the server, both answers lost
    a.agent.batch_events = 3
    a.agent.push_all()
    S.offline(b)
    b.agent.run_cycle()                                                 # B is offline in the middle
    S.online(b)
    a.agent._cool_until = 0.0
    S.check_all(rig, [a, b], "S5f-3 interrupted sync: lost answers and a flapping link", pgx=pgx, started=t0)


# ═════════════════ S5f-8 tenant isolation, two stores on ONE server ═════════════════
T2 = "CL-STORE0002"


def _second_store(rig, tmp_path, pgx, monkeypatch):
    from app.sync.agent import TokenCache
    xs = []
    for name in ("X", "Y"):
        d = rig.mk(name)
        d.agent.tokens = TokenCache(lambda d=d: (rig.token(d.licence_device_id, tenant=T2), 3600, "ok"))
        xs.append(d)
    x, y = xs
    seed_offline(monkeypatch, lambda: (x.add_product("Paracetamol", price=99, cost=50, barcode="8901"), x.buy(x.pid("Paracetamol"), 7, "S2B1"), x.add_product("Ointment", price=5, cost=2)))
    assert onboard(x, tmp_path, pgx).run() == "live"
    x.agent.push_all()
    assert onboard(y, tmp_path, pgx).run() == "live"
    S.settle(x, y)
    return x, y


def test_s5f_8_two_stores_on_one_server_nothing_crosses_and_each_integrity_summary_sees_only_its_own_store(rig, tmp_path, pgx, monkeypatch):
    from sync_server.models import Event
    from app.sync import ops
    t0 = time.time()
    a, b = world(rig, tmp_path, pgx, monkeypatch)
    x, y = _second_store(rig, tmp_path, pgx, monkeypatch)                # the SAME medicine name + barcode in both shops, different stock and price
    S.offline(a, b, x, y)
    for d in (a, b):
        d.bill(d.pid("Paracetamol"), 2)
    for d in (x, y):
        d.bill(d.pid("Paracetamol"), 1)
    x.add_product("Store2Only", price=1, cost=1)
    S.online(a, b, x, y)
    S.settle(a, b, x, y, rounds=5)
    # nothing crossed: data
    for d in (a, b):
        assert d.product("Paracetamol")["stock"] == 100 - 10 - 4 and d.product("Paracetamol")["price"] == 10
        with d.sf() as db:
            assert db.query(Product).filter_by(name="Ointment").count() == 0 and db.query(Product).filter_by(name="Store2Only").count() == 0
    for d in (x, y):
        assert d.product("Paracetamol")["stock"] == 7 - 2 and d.product("Paracetamol")["price"] == 99, "the other shop's Paracetamol never merged into this one"
    # nothing crossed: the server log, per tenant
    s1, s2 = set(map(str, S.server_events_of(rig, "CL-STORE0001"))), set(map(str, S.server_events_of(rig, T2)))
    assert s1 and s2 and not (s1 & s2)
    with a.sf() as da, b.sf() as db_, x.sf() as dx, y.sf() as dy:
        w1 = {str(o.event_uuid) for s in (da, db_) for o in s.query(SyncOutbox)}
        w2 = {str(o.event_uuid) for s in (dx, dy) for o in s.query(SyncOutbox)}
    assert w1 == s1 and w2 == s2
    # the integrity summary of one store never sees the other store (the cloud side, as each device asks for it)
    expected_qty = {"CL-STORE0001": 100 - 10 - 4, T2: 7 - 2}                  # the exact stock of each shop's Paracetamol (the only product with stock in store 1)
    for d, mine, other in ((a, "CL-STORE0001", T2), (x, T2, "CL-STORE0001")):
        srv = ops.cloud_get(d.agent, "/v1/integrity/summary")
        with rig.engine.connect() as c:
            from sqlalchemy import func, select
            n_mine = c.execute(select(func.count()).select_from(Event).where(Event.tenant_id == mine)).scalar_one()
            n_other = c.execute(select(func.count()).select_from(Event).where(Event.tenant_id == other)).scalar_one()
        assert n_other > 0 and n_mine > 0
        assert srv["last_seq"] == n_mine, f"{d.name}: the cloud summary counts {srv['last_seq']} events, this store has {n_mine} (the other store has {n_other}: they must not be added)"
        assert srv["last_seq"] != n_mine + n_other
    r_a, r_x = ops.integrity_check(a.agent), ops.integrity_check(x.agent)
    assert r_a["state"] == "match" and r_x["state"] == "match"
    assert r_a["ledger"]["cloud_qty_total"] == r_a["ledger"]["local_qty_total"] and r_x["ledger"]["cloud_qty_total"] == r_x["ledger"]["local_qty_total"]
    assert r_a["ledger"]["cloud_qty_total"] == expected_qty["CL-STORE0001"] and r_x["ledger"]["cloud_qty_total"] == expected_qty[T2], "each cloud ledger total is exactly its own shop's stock"
    # a device token of store 1 cannot read store 2 through the owner routes
    rr = rig.client.get(f"/v1/ops/tenants/{T2}/devices/status", headers={"Authorization": "Bearer " + rig.token(a.licence_device_id)})
    assert rr.status_code in (401, 403), rr.status_code
    assert len(ops.devices(a.agent)["devices"]) == 2
    assert len(ops.devices(x.agent)["devices"]) == 2
    S.check_all(rig, [a, b], "S5f-8 tenant isolation: store 1 (A, B)", pgx=pgx, started=t0, tenant="CL-STORE0001")
    S.check_all(rig, [x, y], "S5f-8 tenant isolation: store 2 (X, Y)", pgx=pgx, tenant=T2)


# ═════════════════ S5f-9 large backlog ═════════════════
BACKLOG = int(__import__("os").environ.get("S5F_BACKLOG", "20000"))


@pytest.fixture
def rig_unlimited(tmp_path, pgx):
    from tests.sync_harness import Desk, ServerRig
    from sync_server.config import Limits
    r = ServerRig(tmp_path, pg=pgx, limits=Limits(rate_device_per_min=0, rate_tenant_per_min=0))
    desks = []

    def mk(name):
        d = Desk(r, name, tmp_path, pg=pgx)
        desks.append(d)
        return d
    r.mk, r.pgx = mk, pgx
    yield r
    for d in desks:
        d.close()
    r.close()


def _backlog(d, n):
    """n sales (one line each) written through the ORM with the outbox hook ON: n real `sale.created` events (each with its ledger movement) in big transactions."""
    from datetime import datetime, timezone
    from app.core import branch_stock as bs
    from app.models.business import ProductBatch
    with d.sf() as db:
        prod = db.query(Product).filter(Product.client_id == d.cid, Product.name == "Paracetamol").one()
        for i in range(n):
            total = round(prod.selling_price * 1, 2)
            sale = Sale(client_id=d.cid, invoice_no=f"INV-{d.name}-BULK-{i + 1:06d}", sale_date=datetime.now(timezone.utc), customer_name="Walk-in", branch_id=d.main, subtotal=total, discount=0,
                        discount_type="amount", discount_value=0, gst_percent=0, gst_amount=0, grand_total=total, payment_mode="Cash", payment_splits="[]", profit=round((prod.selling_price - prod.purchase_price) * 1, 2), status="paid", amount_paid=total)
            db.add(sale)
            db.flush()
            db.add(SaleItem(client_id=d.cid, sale_id=sale.id, product_id=prod.id, product_name=prod.name, quantity=1, unit_price=prod.selling_price, purchase_price=prod.purchase_price,
                            total_price=total, batch_no="B1"))
            bs.change(db, d.cid, prod, d.main, -1)
            if (i + 1) % 1000 == 0:
                db.commit()
        db.commit()


def test_s5f_9_a_device_offline_for_a_long_time_pushes_a_large_backlog_and_the_others_catch_up(rig_unlimited, tmp_path, pgx, monkeypatch):
    import json as _json
    import os
    from app.sync import ops
    rig = rig_unlimited
    t0 = time.time()
    a, b, c = S.make_world(rig, tmp_path, pgx, monkeypatch, 3)
    a.transport.down = True
    t = time.time()
    _backlog(a, BACKLOG)
    t_gen = time.time() - t
    with a.sf() as db:
        waiting = db.query(SyncOutbox).filter(SyncOutbox.pushed_at.is_(None)).count()
    assert waiting >= BACKLOG, f"the backlog is in the outbox ({waiting})"
    a.transport.down = False
    t = time.time()
    while True:
        r = a.agent.push_once()
        assert r["ok"], r
        if not r["more"]:
            break
    t_push = time.time() - t
    t = time.time()
    for d in (b, c):
        while True:
            r = d.agent.pull_once()
            assert r["ok"], r
            if not r["more"]:
                break
    t_pull = time.time() - t                                                   # two devices, one after the other
    t = time.time()
    rep = ops.integrity_check(b.agent)
    t_int = time.time() - t
    assert rep["state"] == "match", _json.dumps(rep)[:800]
    assert b.product("Paracetamol")["stock"] == a.product("Paracetamol")["stock"]
    row = S.check_all(rig, [a, b, c], f"S5f-9 large backlog ({BACKLOG} events from one device)", pgx=pgx, started=t0,
                      note=f"generate {t_gen:.1f}s, push {t_push:.1f}s, pull (B then C) {t_pull:.1f}s, integrity summary {t_int:.1f}s")
    row["timings"] = {"events": BACKLOG, "generate_s": round(t_gen, 1), "push_s": round(t_push, 1), "pull_two_devices_s": round(t_pull, 1), "integrity_summary_s": round(t_int, 1)}
    print("BACKLOG", row["timings"])


# ═════════════════ S5f-10 clock skew ═════════════════
H = timedelta(hours=1)


def test_s5f_10_a_clock_hours_ahead_and_hours_behind_numbers_stay_unique_and_everything_converges(rig, tmp_path, pgx, monkeypatch):
    t0 = time.time()
    a, b, c = world(rig, tmp_path, pgx, monkeypatch, 3)
    start = S.stock(a, "Paracetamol")
    S.offline(a, b, c)
    for _ in range(3):
        a.bill(a.pid("Paracetamol"), 1)
        with S.clock(+6 * H):                                           # B: six hours ahead (a date that can be tomorrow's)
            b.bill(b.pid("Paracetamol"), 1)
        with S.clock(-5 * H):                                           # C: five hours behind (a date that can be yesterday's)
            c.bill(c.pid("Paracetamol"), 1)
    S.online(a, b, c)
    with S.clock(+6 * H):
        b.agent._cool_until = 0.0
        b.agent.run_cycle()
    with S.clock(-5 * H):
        c.agent._cool_until = 0.0
        c.agent.run_cycle()
    S.settle(a, b, c, rounds=5)
    for d in (a, b, c):
        nums = S.printed_numbers(d)
        assert len(nums) == len(set(nums))
        assert S.stock(d, "Paracetamol") == start - 9
        assert {n.split("-")[1] for n in nums if n.startswith("INV-")} >= {"A", "B", "C"}
    S.check_all(rig, [a, b, c], "S5f-10a clocks +6 h and -5 h: numbering, ordering, convergence", pgx=pgx, started=t0)


def test_s5f_10_the_same_field_edited_with_a_clock_hours_ahead_still_converges_and_both_values_are_kept(rig, tmp_path, pgx, monkeypatch):
    """Within 24 h nothing flags the clock (R19 / D16 'a clock wrong by less than 24 h can pick the wrong winner'): B's EARLIER edit carries a time six hours ahead and wins on every device.
    What is guaranteed (and tested): both devices end with the same value, and both values are on record for the owner."""
    a, b = world(rig, tmp_path, pgx, monkeypatch)
    _add_customer(a, "Asha", "9876500010", address="Old")
    S.settle(a, b)
    S.offline(a, b)
    with S.clock(+6 * H):
        _edit_customer(b, "9876500010", address="B (earlier in real time)")
    time.sleep(0.05)
    _edit_customer(a, "9876500010", address="A (later in real time)")
    S.online(a, b)
    S.settle(a, b)
    assert _customer(a, "9876500010") == _customer(b, "9876500010")
    vals = {c[2] for d in (a, b) for c in d.conflicts() if c[1] == "address"} | {c[3] for d in (a, b) for c in d.conflicts() if c[1] == "address"}
    assert {"A (later in real time)", "B (earlier in real time)"} <= vals
    S.check_all(rig, [a, b], "S5f-10b same field, clock 6 h ahead (converges; both values on record)", pgx=pgx)


def test_s5f_10_a_clock_three_days_ahead_is_flagged_and_never_wins_a_conflict_on_time_alone(rig, tmp_path, pgx, monkeypatch):
    a, b = world(rig, tmp_path, pgx, monkeypatch)
    _add_customer(a, "Asha", "9876500011", address="Old")
    S.settle(a, b)
    S.offline(a, b)
    _edit_customer(a, "9876500011", address="A real")
    with S.clock(timedelta(days=3)):
        _edit_customer(b, "9876500011", address="B from the future")
    S.online(a, b)
    with S.clock(timedelta(days=3)):
        b.agent._cool_until = 0.0
        b.agent.run_cycle()
    S.settle(a, b)
    assert _customer(a, "9876500011") == _customer(b, "9876500011")
    assert any(c[4] == "clock_suspect" for d in (a, b) for c in d.conflicts()), "the skewed event is flagged for the owner"
    assert _customer(a, "9876500011")["address"] == "A real", "a clock three days ahead does not win on time alone"
    S.check_all(rig, [a, b], "S5f-10c clock 3 days ahead: flagged, never wins alone", pgx=pgx)


def test_s5f_10_the_clock_jumps_back_after_a_wrong_forward_jump_numbers_never_repeat(rig, tmp_path, pgx, monkeypatch):
    a, b = world(rig, tmp_path, pgx, monkeypatch)
    S.offline(a, b)
    first = a.bill(a.pid("Paracetamol"), 1)[1]
    with S.clock(timedelta(days=2)):
        second = a.bill(a.pid("Paracetamol"), 1)[1]
    with S.clock(-timedelta(days=1)):
        third = a.bill(a.pid("Paracetamol"), 1)[1]
    back = a.bill(a.pid("Paracetamol"), 1)[1]
    assert len({first, second, third, back}) == 4, (first, second, third, back)
    S.online(a, b)
    S.check_all(rig, [a, b], "S5f-10d clock jumps forward 2 days, back 3, numbers never repeat", pgx=pgx)


def test_s5f_10_the_24h_maintenance_interval_survives_a_clock_that_was_wrong(rig, tmp_path, pgx, monkeypatch):
    """The scheduler runs when `now - last run >= 24 h`. A PC whose clock was set days ahead (and ran the job) and was then corrected has `last run` in the FUTURE: the difference is
    negative and the job must NOT wait days for the clock to catch up."""
    from app.sync.agent import Intervals
    a, b = world(rig, tmp_path, pgx, monkeypatch)
    a.agent.iv = Intervals(maintenance_seconds=86400)
    off = {"v": timedelta(0)}
    base = datetime.now(timezone.utc)
    a.agent.now = lambda: base + off["v"] + (datetime.now(timezone.utc) - base) * 0              # a controllable clock (fixed instants, no drift)
    def at(**kw):
        off["v"] = timedelta(**kw)
        return a.agent.maintenance_once()
    assert at() is not None or a.agent.maintenance_once(force=True) is not None               # first run at t0 (stamp = t0)
    assert at() is None, "not due right after a run"
    assert at(hours=23, minutes=50) is None, "23 h 50 min after t0: not due"
    assert at(hours=24, minutes=10) is not None, "24 h 10 min after t0: due (stamp = t0 + 24h10)"
    assert at(hours=24, minutes=40) is None, "30 min after the last run: not due"
    assert at(days=5) is not None, "the clock is set 5 days ahead: 4 d 23 h after the last run: due (stamp = t0 + 5 d)"
    assert at(days=5, hours=1) is None, "1 h after that run: not due"
    # the owner corrects the clock: now it is t0 + 25 h, BEFORE the stored last-run time (t0 + 5 d). The job must not wait ~4 days for the clock to catch up.
    assert at(hours=25) is not None, "last run is in the FUTURE (clock set back): the job must run again"
    assert at(hours=25, minutes=5) is None, "and once it has run at the corrected clock the normal 24 h rule applies again"
    assert at(hours=49) is not None, "24 h later at the corrected clock: due"
    S.check_all(rig, [a, b], "S5f-10e maintenance interval with a clock that was wrong", pgx=pgx)


def test_zz_print_the_scenario_table():
    S.print_table()
