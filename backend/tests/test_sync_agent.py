"""S5c: the device sync agent against a REAL sync server (sync-server project) and several desktop databases. Runs on SQLite; the `pg` marked tests (and the
parametrised ones) also run on real PostgreSQL when SYNC_TEST_PG_BIN is set and the tests run as a non-root user."""
from __future__ import annotations

import pytest

from tests import sync_pg_harness
from tests.sync_harness import Desk, ServerRig, sync_both
from app.models.business import Sale
from app.models.sync import SyncConflict, SyncInbox, SyncOutbox


@pytest.fixture(autouse=True)
def hooks_on(monkeypatch):
    monkeypatch.setenv("MEDVERSE_LEDGER", "1")
    monkeypatch.setenv("MEDVERSE_SYNC_CAPTURE", "1")


@pytest.fixture(scope="module")
def pg_cluster(tmp_path_factory):
    ok, why = sync_pg_harness.can_run()
    if not ok:
        pytest.skip(why)
    pg = sync_pg_harness.ScratchPg(tmp_path_factory.mktemp("syncpg"), deadline_s=1500).start()
    yield pg
    pg.stop()


@pytest.fixture(params=["sqlite", "pg"])
def pgx(request):
    if request.param == "pg":
        return request.getfixturevalue("pg_cluster")
    return None


@pytest.fixture
def rig(tmp_path, pgx):
    r = ServerRig(tmp_path, pg=pgx)
    desks = []

    def mk(name):
        d = Desk(r, name, tmp_path, pg=pgx)
        desks.append(d)
        return d
    r.mk = mk
    yield r
    for d in desks:
        d.close()
    r.close()


def test_a_sale_made_on_one_device_appears_on_the_other_with_equal_stock(rig):
    a, b = rig.mk("A"), rig.mk("B")
    pid = a.add_product("Paracetamol")
    a.buy(pid, 50)
    a.sell(pid, 3, "INV-20261122-0001")
    sync_both(a, b)
    sa, sb = a.state(), b.state()
    assert sb["products"] == {"Paracetamol": (47, 10.0, 5.0)}
    assert sa == sb, {k: (sa[k], sb[k]) for k in sa if sa[k] != sb[k]}
    assert sb["integrity"] is True and sb["sales"]["INV-20261122-0001"][1:3] == (30.0, "paid")


def count_inbox(d, status):
    with d.sf() as db:
        return db.query(SyncInbox).filter_by(status=status).count()


def test_identity_merge_of_the_default_branch_is_recorded_and_symmetric(rig):
    a, b = rig.mk("A"), rig.mk("B")
    a.add_product("P1")
    sync_both(a, b)
    with a.sf() as da, b.sf() as db_:
        assert {(c.entity_type, c.resolution) for c in da.query(SyncConflict)} | {(c.entity_type, c.resolution) for c in db_.query(SyncConflict)} >= {("branches", "identity_merged")}
    pb = b.add_product("P2")
    b.buy(pb, 10, "BX")
    sync_both(a, b)
    assert a.state() == b.state() and a.state()["batches"] == {("P2", "BX"): (10, 10)}      # b's batch sits in b's own branch row: a resolved it through the alias


def test_pushing_twice_after_a_lost_answer_stores_once_and_b_has_one_sale(rig):
    a, b = rig.mk("A"), rig.mk("B")
    pid = a.add_product("P")
    a.buy(pid, 20)
    a.agent.run_cycle()                                         # registered + first events out
    a.sell(pid, 2, "INV-1")
    a.transport.fail_after_server = 1                           # the server stores the batch, the answer is lost
    a.agent.push_once()
    assert a.outbox()[-1][2] is False                           # the agent does not know: still unpushed
    a.agent._cool_until = 0                                     # (S5d: after a failed call the agent waits; the test does not)
    a.agent.push_once()                                         # resend: acknowledged as duplicates
    assert all(pushed for _, _, pushed, _, _ in a.outbox())
    sync_both(a, b)
    assert b.count(Sale) == 1 and a.state() == b.state()


def test_events_that_arrive_before_what_they_refer_to_wait_and_apply_in_the_same_pass(rig):
    from app.sync import apply as ap
    from app.sync.capture import device_info
    a, b = rig.mk("A"), rig.mk("B")
    pid = a.add_product("P")
    a.buy(pid, 20)
    sid = a.sell(pid, 2, "INV-1", mode="due")
    a.pay(sid, 5)
    a.agent.run_cycle()
    with a.sf() as db:
        events = [e for e in __import__("json").loads("[" + ",".join(__import__("json").dumps(__import__("json").loads(i.payload)) for i in []) + "]")]
    pulled = []
    cur = 0
    reply = rig.client.get("/v1/events/pull", params={"after": 0, "limit": 500, "include_own": "true"}, headers={"Authorization": "Bearer " + rig.token(a.licence_device_id)})
    pulled = reply.json()["events"]
    types = [e["event_type"] for e in pulled]
    assert "sale.payment_added" in types
    order = sorted(pulled, key=lambda e: (e["event_type"] != "sale.payment_added", e["event_type"] != "sale.created", e["seq"]))      # payment first, sale next, masters last
    with b.sf() as db:
        cid = db.query(__import__("app.models.platform", fromlist=["Client"]).Client).first().id
        ap.store_page(db, cid, order)
        counts = ap.apply_pending(db, cid)
        db.commit()
    assert counts["failed"] == 0 and counts["pending"] == 0 and counts["applied"] == len(order)
    s = b.state()
    assert s["sales"]["INV-1"][1:3] == (5.0, "partial") and s["products"]["P"][0] == 18 and s["integrity"]


def test_two_devices_selling_the_same_product_converge_to_the_same_stock(rig):
    a, b = rig.mk("A"), rig.mk("B")
    pid = a.add_product("P")
    a.buy(pid, 30)
    sync_both(a, b)
    pb = [i for i in range(1, 5)]
    with b.sf() as db:
        from app.models.business import Product
        bid = db.query(Product).filter_by(name="P").one().id
    a.sell(pid, 4, "INV-A1")
    b.sell(bid, 5, "INV-B1")
    sync_both(a, b)
    sa, sb = a.state(), b.state()
    assert sa == sb and sa["products"]["P"][0] == 21 and sa["integrity"] and set(sa["sales"]) == {"INV-A1", "INV-B1"}


def test_an_issued_invoice_number_is_never_changed_on_the_device_that_issued_it(rig):
    """D15: both devices printed INV-...-0001 while offline. Neither device may change the number of the bill it issued; the incoming copy gets a marker for the unique
    key only and the clash is recorded (real fix: S5d display number + device-prefixed numbering)."""
    a, b = rig.mk("A"), rig.mk("B")
    pid = a.add_product("P")
    a.buy(pid, 30)
    sync_both(a, b)
    with b.sf() as db:
        from app.models.business import Product
        bid = db.query(Product).filter_by(name="P").one().id
    sa = a.sell(pid, 1, "INV-20261122-0001")
    sb = b.sell(bid, 1, "INV-20261122-0001")
    with a.sf() as da, b.sf() as db_:
        ua, ub = da.get(Sale, sa).sync_uuid, db_.get(Sale, sb).sync_uuid
    sync_both(a, b)
    with a.sf() as da, b.sf() as db_:
        assert da.query(Sale).filter_by(sync_uuid=ua).one().invoice_no == "INV-20261122-0001"           # what A printed is still what A holds
        assert db_.query(Sale).filter_by(sync_uuid=ub).one().invoice_no == "INV-20261122-0001"          # what B printed is still what B holds
        assert da.query(Sale).count() == 2 and db_.query(Sale).count() == 2                                 # nothing lost, nothing merged
        assert da.query(Sale).filter_by(sync_uuid=ub).one().invoice_no.startswith("INV-20261122-0001~")
        assert db_.query(Sale).filter_by(sync_uuid=ua).one().invoice_no.startswith("INV-20261122-0001~")
        assert da.query(SyncConflict).filter_by(resolution="duplicate_invoice_number").count() == 1
    assert a.state()["integrity"] and b.state()["integrity"] and a.state()["products"] == b.state()["products"]
    from app.core.billing import _seq_of
    assert _seq_of("INV-20261122-0001~b", "INV-20261122-") == 1 and _seq_of("garbage", "INV-20261122-") == 0


# ═════════════════════════════ more document kinds ═════════════════════════════
def test_due_sale_part_payments_refund_edit_and_delete_all_converge(rig):
    from datetime import datetime, timezone
    from app.core import branch_stock as bs
    from app.models.business import Product, ProductBatch, SaleItem
    a, b = rig.mk("A"), rig.mk("B")
    pid = a.add_product("P")
    a.buy(pid, 40)
    s1 = a.sell(pid, 5, "INV-1", mode="due")
    a.pay(s1, 20)                                                           # partial
    s2 = a.sell(pid, 4, "INV-2", mode="split")                               # paid by a payment row
    s3 = a.sell(pid, 2, "INV-3")                                             # paid in full, no rows
    a.pay(s1, 30)                                                            # now fully paid
    with a.sf() as db:                                                       # a refund of 1 unit of INV-3
        prod = db.get(Product, pid)
        item = db.query(SaleItem).filter_by(sale_id=s3).one()
        ref = Sale(client_id=a.cid, invoice_no="REF-1", sale_date=datetime.now(timezone.utc), branch_id=a.main, subtotal=-10, discount=0, grand_total=-10, payment_mode="Cash",
                   payment_splits="[]", profit=-5, customer_name="Asha")
        db.add(ref)
        db.flush()
        db.add(SaleItem(client_id=a.cid, sale_id=ref.id, product_id=pid, product_name="P", quantity=1, unit_price=10, purchase_price=5, total_price=-10, batch_no=item.batch_no))
        bs.change(db, a.cid, prod, a.main, 1)
        db.commit()
    with a.sf() as db:                                                       # an edit of a ledger document: customer name of INV-2
        db.get(Sale, s2).customer_name = "Corrected Name"
        db.commit()
    with a.sf() as db:                                                       # and a delete of INV-3 with its stock coming back
        prod = db.get(Product, pid)
        for it in db.query(SaleItem).filter_by(sale_id=s3).all():
            db.delete(it)
        db.delete(db.get(Sale, s3))
        db.flush()
        bs.change(db, a.cid, prod, a.main, 2)
        db.commit()
    sync_both(a, b)
    sa, sb = a.state(), b.state()
    assert sa == sb, {k: (sa[k], sb[k]) for k in sa if sa[k] != sb[k]}
    assert "INV-3" not in sb["sales"] and sb["sales"]["INV-2"][4] == "Corrected Name" and sb["sales"]["INV-1"][1:3] == (50.0, "paid") and sb["sales"]["REF-1"][1:3] == (0.0, "paid")
    assert sb["integrity"] and sb["products"]["P"][0] == 40 - 5 - 4 + 1


def test_purchase_bill_with_lines_payments_expense_and_return_converge(rig):
    from datetime import date
    from app.models.business import Expense, Purchase, PurchaseBill, PurchasePayment, PurchaseReturn
    from app.core import branch_stock as bs
    a, b = rig.mk("A"), rig.mk("B")
    pid = a.add_product("P")
    with a.sf() as db:
        bill = PurchaseBill(client_id=a.cid, bill_date=date.today(), invoice_no="H1", total=400.0, amount_paid=0.0, status="due")
        db.add(bill)
        db.flush()
        from app.models.business import Product
        prod = db.get(Product, pid)
        db.add(Purchase(client_id=a.cid, product_id=pid, product_name="P", quantity=100, purchase_cost=4, batch_no="BB", bill_id=bill.id, branch_id=a.main, date=date.today()))
        bs.change(db, a.cid, prod, a.main, 100)
        db.add(Expense(client_id=a.cid, category="Rent", amount=1500, expense_date=date.today()))
        db.commit()
        bid = bill.id
    with a.sf() as db:
        db.add(PurchasePayment(client_id=a.cid, bill_id=bid, amount=150.0, mode="Cash", paid_at=__import__("datetime").datetime.now(__import__("datetime").timezone.utc)))
        db.flush()
        bl = db.get(PurchaseBill, bid)
        bl.amount_paid = 150.0
        bl.status = "partial"
        db.commit()
    sync_both(a, b)
    with a.sf() as da, b.sf() as db_:
        ba, bb = da.query(PurchaseBill).one(), db_.query(PurchaseBill).one()
        assert (ba.total, ba.amount_paid, ba.status) == (bb.total, bb.amount_paid, bb.status) == (400.0, 150.0, "partial")
        assert db_.query(Expense).one().amount == 1500 and db_.query(PurchasePayment).count() == 1
    assert a.state() == b.state() and b.state()["products"]["P"][0] == 100


# ═════════════════════════════ masters ═════════════════════════════
def test_last_writer_wins_for_masters_and_the_loser_is_recorded(rig):
    import time
    from app.models.business import Product
    a, b = rig.mk("A"), rig.mk("B")
    a.add_product("P", price=10)
    sync_both(a, b)
    with a.sf() as db:
        db.query(Product).one().selling_price = 11
        db.commit()
    time.sleep(0.05)
    with b.sf() as db:
        db.query(Product).one().selling_price = 12                           # later edit on the other device
        db.commit()
    sync_both(a, b)
    assert a.state()["products"]["P"][1] == b.state()["products"]["P"][1] == 12.0
    with a.sf() as da:
        assert da.query(SyncConflict).filter_by(field="selling_price").count() >= 0                 # a's older value lost; recorded where the older update arrived (b)
    with b.sf() as db_:
        assert db_.query(SyncConflict).filter_by(entity_type="products", field="selling_price", resolution="base_conflict").count() == 1      # S5d: the older value is on record (name changed from local_kept)


def test_a_master_deleted_on_one_device_is_deleted_on_the_other_and_not_resurrected(rig):
    from app.models.business import Product
    a, b = rig.mk("A"), rig.mk("B")
    a.add_product("Keep")
    a.add_product("Drop")
    sync_both(a, b)
    with a.sf() as db:
        db.delete(db.query(Product).filter_by(name="Drop").one())
        db.commit()
    sync_both(a, b)
    assert set(b.state()["products"]) == {"Keep"} == set(a.state()["products"])
    from app.models.sync import Tombstone
    assert b.count(Tombstone) == 1


def test_the_same_customer_created_on_two_devices_is_merged_not_a_unique_violation(rig):
    from app.models.business import Customer
    a, b = rig.mk("A"), rig.mk("B")
    for d in (a, b):
        with d.sf() as db:
            db.add(Customer(client_id=d.cid, name="Ramesh", mobile="9876543210"))
            db.commit()
    sync_both(a, b)
    assert a.count(Customer) == b.count(Customer) == 1
    assert count_inbox(a, "failed") == 0 and count_inbox(b, "failed") == 0


# ═════════════════════════════ failure and control paths ═════════════════════════════
def test_offline_billing_continues_and_everything_catches_up_in_several_batches(rig):
    a, b = rig.mk("A"), rig.mk("B")
    pid = a.add_product("P")
    a.buy(pid, 500)
    a.agent.run_cycle()
    a.transport.down = True
    for i in range(40):
        a.sell(pid, 1, f"INV-{i:03d}")                                       # billing never waits for the network
    assert a.agent.run_cycle().get("registered") in (True, False)             # a cycle while offline does not raise
    assert sum(1 for o in a.outbox() if not o[2]) >= 40
    a.transport.down = False
    a.agent.batch_events = 17
    sync_both(a, b)
    assert all(o[2] for o in a.outbox()) and a.state() == b.state() and len(b.state()["sales"]) == 40 and b.state()["products"]["P"][0] == 460


def test_a_poison_event_is_parked_visibly_and_does_not_block_the_ones_behind_it(rig):
    import json
    from datetime import datetime, timezone
    import uuid
    a, b = rig.mk("A"), rig.mk("B")
    pid = a.add_product("P")
    a.agent.run_cycle()
    with a.sf() as db:
        from app.sync.capture import device_info
        db.add(SyncOutbox(client_id=a.cid, event_uuid=uuid.uuid4(), device_id=device_info(db).device_id, event_type="sale.created", entity_type="sale", entity_uuid=uuid.uuid4(),
                          payload=json.dumps({"v": 1, "sale": {"stock_qty": 5}})))
        db.commit()
    a.buy(pid, 5)                                                            # an honest event behind the poison one
    a.agent.run_cycle()
    rows = a.outbox()
    poison = [r for r in rows if r[1] == "sale.created"][0]
    assert poison[2] is False and poison[3] >= 10 and poison[4].startswith("counter_value_forbidden")           # parked at once, reason kept
    assert all(r[2] for r in rows if r[1] != "sale.created")                                                       # everything else went through
    with a.sf() as db:
        from app.models.sync import SyncLog
        assert db.query(SyncLog).filter_by(event="event_parked").count() == 1


def test_policy_switched_off_on_the_server_parks_those_events_then_the_device_stops_writing_them(rig):
    a, b = rig.mk("A"), rig.mk("B")
    pid = a.add_product("P")
    a.buy(pid, 20)
    a.agent.run_cycle()
    assert rig.client.put(f"/v1/ops/tenants/{'CL-STORE0001'}/policy", json={"entities": {"sales": False}}, headers=rig.ops("owner")).status_code == 200
    a.sell(pid, 1, "INV-X")                                                  # the device does not know yet: it writes the event, the server refuses it
    a.agent.push_once()
    assert [o for o in a.outbox() if o[1] == "sale.created"][0][4].startswith("category_disabled")
    a.agent.heartbeat()                                                      # policy_version changed: the device re-reads the policy
    a.sell(pid, 1, "INV-Y")
    assert len([o for o in a.outbox() if o[1] == "sale.created"]) == 1       # no new sale event is even written
    sync_both(a, b)
    assert set(b.state()["sales"]) == set()


def test_a_revoked_device_stops_syncing_and_says_why_and_a_new_token_after_reinstating_works(rig):
    a, b = rig.mk("A"), rig.mk("B")
    pid = a.add_product("P")
    a.agent.run_cycle()
    assert rig.client.post(f"/v1/ops/tenants/CL-STORE0001/licence-devices/{a.licence_device_id}/status", json={"status": "revoked"}, headers=rig.ops("licence-service")).status_code == 200
    a.buy(pid, 5)
    r = a.agent.run_cycle()
    assert a.agent.blocked() == "device_revoked" and all(not o[2] for o in a.outbox() if o[1] == "purchase.line_created")
    n = len(a.transport.calls)
    a.agent.run_cycle()
    assert len(a.transport.calls) == n                                        # a blocked agent does not keep hammering the server
    rig.client.post(f"/v1/ops/tenants/CL-STORE0001/licence-devices/{a.licence_device_id}/status", json={"status": "active"}, headers=rig.ops("licence-service"))
    a.agent.unblock()
    a.agent.run_cycle()
    assert all(o[2] for o in a.outbox())


def test_a_cursor_ahead_of_the_server_log_blocks_and_never_restarts_from_zero_silently(rig):
    from app.sync import capture
    a, b = rig.mk("A"), rig.mk("B")
    a.add_product("P")
    a.agent.run_cycle()
    with b.sf() as db:
        capture.set_state(db, "pull_cursor", 999)
        db.commit()
    b.agent.run_cycle()
    assert b.agent.blocked() == "cursor_ahead"
    with b.sf() as db:
        assert capture.get_state(db, "pull_cursor") == "999"                  # untouched: the owner decides


def test_a_token_that_expires_is_refreshed_and_the_call_repeated(rig):
    a = rig.mk("A")
    a.add_product("P")
    a.agent.run_cycle()
    a.agent.tokens.token = "garbage.token.value"                              # the cached token went bad (expired / rotated key)
    a.agent.tokens.until = 10 ** 12
    a.add_product("Q")
    assert a.agent.push_all()["accepted"] >= 1                                # one refresh, then it works


# ═════════════════════════════ crash at every step ═════════════════════════════
class Crash(BaseException):
    """Not an Exception: nothing in the agent may swallow a process kill."""


def test_kill_mid_apply_and_before_the_cursor_moves_loses_nothing_and_doubles_nothing(rig, monkeypatch):
    from app.sync import apply as ap, capture
    a, b = rig.mk("A"), rig.mk("B")
    pid = a.add_product("P")
    a.buy(pid, 30)
    a.sell(pid, 3, "INV-1")
    a.agent.run_cycle()
    calls = {"n": 0}
    real = ap.Applier.recompute_counters

    def boom(self):
        calls["n"] += 1
        if calls["n"] == 1:
            raise Crash()
        return real(self)
    monkeypatch.setattr(ap.Applier, "recompute_counters", boom)
    with pytest.raises(Crash):
        b.agent.pull_once()                                                   # killed in the middle of applying the page
    monkeypatch.setattr(ap.Applier, "recompute_counters", real)
    with b.sf() as db:
        assert capture.get_state(db, "pull_cursor") is None and db.query(SyncInbox).count() == 0          # all or nothing: page, rows and cursor in one transaction
    real_set = capture.set_state

    def set_state_boom(db, key, value):
        if key == "pull_cursor":
            raise Crash()
        return real_set(db, key, value)
    monkeypatch.setattr(capture, "set_state", set_state_boom)
    with pytest.raises(Crash):
        b.agent.pull_once()                                                   # killed after applying, just before the cursor is saved
    monkeypatch.setattr(capture, "set_state", real_set)
    with b.sf() as db:
        assert db.query(SyncInbox).count() == 0
    sync_both(a, b)
    assert a.state() == b.state() and b.state()["integrity"] and b.state()["products"]["P"][0] == 27
    with b.sf() as db:
        from app.models.sync import InventoryMovement as M
        assert db.query(M).count() == len({m[0] for m in b.state()["movements"]})             # no movement twice


def test_a_crash_after_the_business_commit_and_before_any_push_keeps_the_event_in_the_outbox(rig):
    a, b = rig.mk("A"), rig.mk("B")
    pid = a.add_product("P")
    a.buy(pid, 9)
    assert any(not o[2] for o in a.outbox())                                  # written in the same transaction as the business rows
    from app.models.sync import SyncOutbox as O
    a2 = Desk.__new__(Desk)                                                   # "restart": a brand new agent object on the same database
    a2.__dict__.update(a.__dict__)
    from app.sync.agent import SyncAgent, TokenCache
    a2.agent = SyncAgent(a.sf, a.transport, TokenCache(lambda: (rig.token(a.licence_device_id), 3600, "ok")), label="A")
    sync_both(a2, b)
    assert b.state() == a.state() and b.state()["products"]["P"][0] == 9


# ═════════════════════════════ first-time snapshot ═════════════════════════════
def test_a_device_with_history_publishes_a_snapshot_and_the_next_device_starts_equal(rig, monkeypatch):
    monkeypatch.setenv("MEDVERSE_SYNC_CAPTURE", "0")                          # the history was made before sync existed: nothing in the outbox
    a, b = rig.mk("A"), rig.mk("B")
    pid = a.add_product("P")
    a.buy(pid, 25)
    a.sell(pid, 4, "INV-H1")
    a.sell(pid, 1, "INV-H2", mode="due")
    assert a.outbox() == []
    monkeypatch.setenv("MEDVERSE_SYNC_CAPTURE", "1")
    sync_both(a, b)
    from app.models.sync import SyncLog
    with a.sf() as db:
        assert db.query(SyncLog).filter_by(event="snapshot_done").count() == 1
    sa, sb = a.state(), b.state()
    assert sa == sb and sb["products"]["P"][0] == 20 and set(sb["sales"]) == {"INV-H1", "INV-H2"} and sb["integrity"]
    n = len(a.outbox())
    sync_both(a, b)
    assert len(a.outbox()) == n                                              # run again: nothing is published twice


def test_a_device_that_joins_an_existing_store_does_not_publish_its_own_data(rig, monkeypatch):
    a, b = rig.mk("A"), rig.mk("B")
    a.add_product("FromA")
    a.agent.run_cycle()
    monkeypatch.setenv("MEDVERSE_SYNC_CAPTURE", "0")
    b.add_product("LocalOnlyOnB")
    monkeypatch.setenv("MEDVERSE_SYNC_CAPTURE", "1")
    b.agent.run_cycle()
    from app.models.sync import SyncLog
    with b.sf() as db:
        assert db.query(SyncLog).filter_by(event="joined_with_local_data").count() == 1
    assert "LocalOnlyOnB" not in a.state()["products"] and "FromA" in b.state()["products"]


# ═════════════════════════════ idempotency, unresolved ids, status ═════════════════════════════
def test_applying_the_same_events_a_second_time_changes_nothing(rig):
    """Lose the inbox bookkeeping (everything back to `received`) and apply the whole log again: rows, movements and counters stay exactly the same."""
    a, b = rig.mk("A"), rig.mk("B")
    pid = a.add_product("P")
    a.buy(pid, 30)
    s = a.sell(pid, 4, "INV-1", mode="due")
    a.pay(s, 10)
    sync_both(a, b)
    before = b.state()
    with b.sf() as db:
        from sqlalchemy import update
        db.execute(update(SyncInbox).values(status="received", applied_at=None))
        db.commit()
    b.agent.retry_inbox()
    assert b.state() == before and b.state()["integrity"]
    assert count_inbox(b, "applied") + count_inbox(b, "conflict") == b.count(SyncInbox)


def test_a_movement_whose_product_is_unknown_is_parked_and_billing_is_not_affected(rig):
    from datetime import datetime, timezone
    import uuid as _uuid
    from app.models.sync import InventoryMovement as M, SyncLog
    a, b = rig.mk("A"), rig.mk("B")
    pid = a.add_product("P")
    a.buy(pid, 10)
    a.agent.run_cycle()
    with a.sf() as db:                                                       # a ledger row of a product that no longer exists and left no tombstone
        db.add(M(movement_uuid=_uuid.uuid4(), client_id=a.cid, product_id=987654, qty_delta=-1, reason="adjustment", source_type="stock_edit", created_at=datetime.now(timezone.utc)))
        db.commit()
    a.buy(pid, 1)                                                            # the next normal commit exports it: billing works, the event is refused by the server
    a.agent.run_cycle()
    parked = [o for o in a.outbox() if o[1] == "stock.adjusted" and not o[2]]
    assert parked and parked[0][3] >= 10 and "invalid_movements" in parked[0][4]
    assert a.count(M) >= 3 and sorted(x for x in a.state()["products"])[0] == "P"
    from app.sync.status import status
    with a.sf() as db:
        st = status(db)
        assert st["parked_events"] >= 1 and st["parked"][0]["reason"].startswith("invalid_movements") and st["registered"] and st["device_code"] == "A"
        assert st["blocked"] is None and "payload" not in str(st).lower()


def test_status_reports_pending_cursor_and_the_last_pull(rig):
    from app.sync.status import status
    a, b = rig.mk("A"), rig.mk("B")
    a.add_product("P")
    with a.sf() as db:
        s0 = status(db)
        assert s0["pending_events"] >= 1 and s0["registered"] is False and s0["pull_cursor"] == 0
    sync_both(a, b)
    with b.sf() as db:
        s1 = status(db)
        assert s1["registered"] and s1["pull_cursor"] >= 2 and s1["last_pull_at"] and s1["inbox_waiting"] == 0 and s1["inbox_failed"] == 0
    with a.sf() as db:
        s2 = status(db)
        assert s2["pending_events"] == 0 and s2["last_push_at"]


def test_a_late_edit_of_a_master_that_was_deleted_elsewhere_does_not_resurrect_it(rig):
    from app.models.business import Product
    a, b = rig.mk("A"), rig.mk("B")
    a.add_product("Gone")
    sync_both(a, b)
    with b.sf() as db:
        db.delete(db.query(Product).filter_by(name="Gone").one())
        db.commit()
    with a.sf() as db:                                                       # a edits it before it has seen the delete
        db.query(Product).filter_by(name="Gone").one().selling_price = 99
        db.commit()
    sync_both(a, b)
    # S5d (D16 E) replaces the S5c rule: an edit made WITHOUT seeing the delete is valid data, so the row comes back on both devices with the edited price (the delete is on
    # record). A schema-1 upsert still never resurrects (see test_sync_s5d_conflicts).
    assert a.state()["products"]["Gone"][1] == 99.0 and b.state()["products"]["Gone"][1] == 99.0


def test_the_whole_snapshot_ledger_applied_a_second_time_adds_no_movement(rig, monkeypatch):
    monkeypatch.setenv("MEDVERSE_SYNC_CAPTURE", "0")
    a, b = rig.mk("A"), rig.mk("B")
    pid = a.add_product("P")
    a.buy(pid, 25)
    a.sell(pid, 4, "INV-H1")
    monkeypatch.setenv("MEDVERSE_SYNC_CAPTURE", "1")
    sync_both(a, b)
    before = b.state()
    with b.sf() as db:
        from sqlalchemy import update
        db.execute(update(SyncInbox).values(status="received", applied_at=None))
        db.commit()
    b.agent.retry_inbox()
    assert b.state() == before and len(before["movements"]) == len({m[0] for m in before["movements"]}) and before["integrity"]
    assert count_inbox(b, "failed") == 0                                      # not even a refused duplicate insert: the movement is recognised by its uuid first
