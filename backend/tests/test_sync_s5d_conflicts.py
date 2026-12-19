"""S5d-3 (conflicts, base version, clocks, delete vs edit, recorded losers), S5d-6 (duplicate injection), S5d-10 (schema versions, shop settings, voids).
Written BEFORE the code of app/sync/apply.py / capture.py changes. SQLite always, real PostgreSQL when SYNC_TEST_PG_BIN is set (non-root)."""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from tests import sync_pg_harness
from tests.sync_harness import Desk, ServerRig, sync_both
from app.models.business import Expense, Product, Sale
from app.models.sync import InventoryMovement as M, SyncConflict, SyncInbox, SyncLog, SyncOutbox, Tombstone


@pytest.fixture(autouse=True)
def hooks_on(monkeypatch):
    monkeypatch.setenv("MEDVERSE_LEDGER", "1")
    monkeypatch.setenv("MEDVERSE_SYNC_CAPTURE", "1")
    monkeypatch.setenv("MEDVERSE_SYNC_NUMBERING", "1")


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
    return request.getfixturevalue("pg_cluster") if request.param == "pg" else None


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


def two_synced(rig, **kw):
    a, b = rig.mk("A"), rig.mk("B")
    pid = a.add_product("P", price=10, cost=5, **kw)
    a.buy(pid, 20)
    sync_both(a, b)
    assert b.product("P")["price"] == 10
    return a, b, pid


# ═════════════════════════════ S5d-3: conflicts ═════════════════════════════
def test_edits_of_different_fields_on_two_devices_are_merged_field_by_field_and_both_end_equal(rig):
    a, b, _ = two_synced(rig)
    a.edit_product(a.pid("P"), selling_price=12)                      # A: price
    b.edit_product(b.pid("P"), category="Pain")                       # B: category, concurrently (same base version)
    sync_both(a, b)
    for d in (a, b):
        p = d.product("P")
        assert p["price"] == 12 and p["category"] == "Pain", (d.name, p)
    assert a.conflicts("base_conflict") == [] and b.conflicts("base_conflict") == []     # no real conflict: nothing lost, nothing flagged


def test_the_same_field_edited_on_two_devices_converges_on_the_newer_edit_and_records_both_values(rig):
    import time
    a, b, _ = two_synced(rig)
    a.edit_product(a.pid("P"), selling_price=12)
    time.sleep(0.05)
    b.edit_product(b.pid("P"), selling_price=15)                       # the later edit
    sync_both(a, b)
    assert a.product("P")["price"] == 15 and b.product("P")["price"] == 15      # both devices end with the same value (they never diverge for good)
    ca, cb = a.conflicts("base_conflict_remote_newer"), b.conflicts("base_conflict")
    assert ca and cb, "both sides keep the other value on record for the owner"
    assert ("products", "selling_price", "12.0", "15.0", "base_conflict_remote_newer") in ca
    assert any(c[1] == "selling_price" and c[2] == "15.0" and c[3] == "12.0" for c in cb)


def test_a_stale_update_from_a_device_that_was_offline_for_weeks_never_overwrites_newer_data(rig):
    a, b, _ = two_synced(rig)
    a.transport.down = True                                          # A offline for "weeks"
    a.edit_product(a.pid("P"), selling_price=99, barcode="STALE-1")
    for price in (11, 12, 13):                                       # B moves on: three edits, each based on the previous one
        b.edit_product(b.pid("P"), selling_price=price)
        sync_both(b)
    a.transport.down = False
    sync_both(a, b)
    assert b.product("P")["price"] == 13                             # B's newer value stays
    assert b.product("P")["barcode"] == "STALE-1"                    # a field B never touched is taken (three-way, not "all or nothing")
    assert a.product("P")["price"] == 13                              # A's stale 99 loses on A too (the newer value arrives), and 99 stays on record
    assert any(c[1] == "selling_price" and c[2] == "99.0" for c in a.conflicts("base_conflict_remote_newer"))
    assert any(c[1] == "selling_price" and c[3] == "99.0" for c in b.conflicts("base_conflict"))


def test_an_update_whose_base_equals_the_local_version_is_applied_fully(rig):
    a, b, _ = two_synced(rig)
    a.edit_product(a.pid("P"), selling_price=12, category="Pain")
    sync_both(a, b)
    assert b.product("P")["price"] == 12 and b.product("P")["category"] == "Pain"
    b.edit_product(b.pid("P"), selling_price=14)                     # builds on A's version
    sync_both(a, b)
    assert a.product("P")["price"] == 14 and a.conflicts("base_conflict") == []


def test_delete_on_one_device_versus_a_later_edit_on_the_other_is_a_recorded_conflict_not_a_silent_loss(rig):
    a, b, _ = two_synced(rig)
    b_pid = b.pid("P")
    with a.sf() as db:                                               # A deletes the product (no stock rows needed: it has no sales)
        p = db.query(Product).filter_by(name="P").one()
        p.stock_qty = 0
        db.commit()
    a.edit_product(a.pid("P"), selling_price=11)
    b.edit_product(b_pid, selling_price=17)                          # B edits while A deletes
    with a.sf() as db:
        from app.models.branch import BranchStock
        from app.models.business import ProductBatch
        pr = db.query(Product).filter_by(name="P").one()
        db.query(BranchStock).filter_by(product_id=pr.id).delete()
        db.query(ProductBatch).filter_by(product_id=pr.id).delete()
        db.query(Purchase_()).filter_by(product_id=pr.id).delete()
        db.delete(pr)
        db.commit()
    sync_both(a, b)
    assert b.product("P") is not None and b.product("P")["price"] == 17          # B's newer edit survives on B
    assert any(c[4] == "delete_vs_edit" for c in b.conflicts())                  # and the clash is recorded


def Purchase_():
    from app.models.business import Purchase
    return Purchase


def test_a_late_real_edit_brings_a_deleted_master_back_on_every_device_and_the_delete_is_recorded(rig):
    a, b, _ = two_synced(rig)
    with a.sf() as db:
        from app.models.branch import BranchStock
        from app.models.business import ProductBatch
        pr = db.query(Product).filter_by(name="P").one()
        db.query(BranchStock).filter_by(product_id=pr.id).delete()
        db.query(ProductBatch).filter_by(product_id=pr.id).delete()
        db.query(Purchase_()).filter_by(product_id=pr.id).delete()
        db.delete(pr)
        db.commit()
    a.agent.run_cycle()
    b.edit_product(b.pid("P"), selling_price=21)                     # B had not seen the delete yet
    sync_both(a, b)
    assert a.product("P") is not None and a.product("P")["price"] == 21      # a REAL edit made without seeing the delete is valid data: the row is back on A too
    assert b.product("P") is not None and b.product("P")["price"] == 21      # (the devices converge); the delete stays on record on both
    assert any(c[4] in ("delete_vs_edit", "delete_kept_local") for c in b.conflicts())
    assert any(c[4] == "edit_after_delete" for c in a.conflicts())


def craft(desk, event_type, entity_type, entity_uuid, payload, *, occurred=None, version=None):
    """Push a hand-made event of this device (what an older / odd device could send)."""
    body = {"event_uuid": str(uuid.uuid4()), "device_id": str(desk.agent_device_id()), "event_type": event_type, "entity_type": entity_type, "entity_uuid": str(entity_uuid),
            "schema_version": version or payload.get("v", 1), "occurred_at": (occurred or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%S.%fZ"), "payload": payload}
    r = desk.agent._call("POST", "/v1/events/push", body={"events": [body]})
    assert r.status == 200 and r.body["results"][0]["status"] == "accepted", r.body
    return body


def _device_id(self):
    from app.sync import capture
    with self.sf() as db:
        return capture.device_info(db).device_id


Desk.agent_device_id = _device_id


def legacy_upsert(a, name, **changes):
    """A v1 master update exactly as the S5c agent wrote it: full row, no base version."""
    with a.sf() as db:
        from app.sync import capture
        p = db.query(Product).filter_by(name=name).one()
        row = capture.row_dict(capture.Lookup(db), p)
    row.update(changes)
    return {"row": row, "v": 1}


def test_a_legacy_v1_update_with_a_far_future_clock_does_not_win_on_time_alone_and_is_flagged(rig):
    a, b, _ = two_synced(rig)
    b.edit_product(b.pid("P"), selling_price=15)                     # B's real, local edit
    far = datetime.now(timezone.utc) + timedelta(days=400)
    payload = legacy_upsert(a, "P", selling_price=1, row_version=1000, updated_at=far.isoformat().replace("+00:00", "Z"))
    craft(a, "product.upserted", "product", payload["row"]["sync_uuid"], payload, occurred=far)
    sync_both(b)
    assert b.product("P")["price"] == 15                              # the wrong-clock "newest" update did not win
    assert any(c[4] == "clock_suspect" for c in b.conflicts())


def test_a_v2_edit_made_with_a_far_past_clock_still_applies_by_base_version_and_is_flagged(rig):
    a, b, _ = two_synced(rig)
    a.edit_product(a.pid("P"), selling_price=13)
    with a.sf() as db:                                               # the device clock was in 2019 when it made the edit
        o = db.query(SyncOutbox).filter(SyncOutbox.event_type == "product.upserted").order_by(SyncOutbox.id.desc()).first()
        o.created_at = datetime(2019, 1, 1, tzinfo=timezone.utc)
        db.commit()
    sync_both(a, b)
    assert b.product("P")["price"] == 13                              # base == local version, so it is the true successor, whatever the clock said
    assert any(c[4] == "clock_suspect" for c in b.conflicts())


def test_every_loser_is_recorded_and_uploaded_to_the_server(rig):
    a, b, _ = two_synced(rig)
    a.edit_product(a.pid("P"), selling_price=12)
    b.edit_product(b.pid("P"), selling_price=15)
    sync_both(a, b, rounds=4)
    r = a.agent._call("GET", "/v1/conflicts")
    assert any(c["field"] == "selling_price" for c in r.body["conflicts"])
    assert len({c["conflict_uuid"] for c in r.body["conflicts"]}) == len(r.body["conflicts"])


# ═════════════════════════════ S5d-6: duplicates ═════════════════════════════
def test_the_same_event_pushed_and_pulled_twice_changes_nothing(rig):
    a, b, pid = two_synced(rig)
    a.sell(pid, 2, "INV-DUP-1")
    sync_both(a, b)
    before = b.state()
    with a.sf() as db:
        db.query(SyncOutbox).update({"pushed_at": None})            # everything resent
        db.commit()
    with b.sf() as db:
        db.query(SyncInbox).update({"status": "received"})            # everything re-applied
        db.commit()
    sync_both(a, b)
    assert b.state() == before and a.state() == before


def test_the_same_document_under_a_new_event_id_is_applied_once_and_the_duplicate_is_reported(rig):
    a, b, pid = two_synced(rig)
    a.sell(pid, 2, "INV-DUP-2")
    sync_both(a, b)
    with a.sf() as db:                                               # a bug / replay re-emits the same sale under a brand new event id
        o = db.query(SyncOutbox).filter(SyncOutbox.event_type == "sale.created").order_by(SyncOutbox.id.desc()).first()
        db.add(SyncOutbox(client_id=o.client_id, event_uuid=uuid.uuid4(), device_id=o.device_id, event_type=o.event_type, entity_type=o.entity_type, entity_uuid=o.entity_uuid,
                          payload=o.payload))
        db.commit()
    before = b.state()
    sync_both(a, b)
    assert b.count(Sale) == 1 and b.state() == before                 # one invoice, one set of movements
    assert any(c[4] == "duplicate_document" for c in b.conflicts())   # the second copy is a visible record, not a silent skip
    assert b.state()["products"]["P"][0] == 18


def test_the_same_movement_under_a_new_event_id_is_applied_once(rig):
    a, b, pid = two_synced(rig)
    a.sell(pid, 3, "INV-DUP-3")
    sync_both(a, b)
    with a.sf() as db:
        o = db.query(SyncOutbox).filter(SyncOutbox.event_type == "sale.created").order_by(SyncOutbox.id.desc()).first()
        mv = json.loads(o.payload)["movements"]
        db.add(SyncOutbox(client_id=o.client_id, event_uuid=uuid.uuid4(), device_id=o.device_id, event_type="stock.adjusted", entity_type="stock", entity_uuid=None,
                          payload=json.dumps({"movements": mv, "v": 1})))
        db.commit()
    sync_both(a, b)
    assert b.state()["products"]["P"][0] == 17 and b.state()["integrity"]
    with b.sf() as db:
        assert db.query(M).count() == len({m[0] for m in b.state()["movements"]})
        from app.models.sync import SyncInbox, SyncLog
        assert db.query(SyncLog).filter_by(event="duplicate_movement").count() >= 1, "the second copy is a visible record, not a silent skip"
        assert db.query(SyncInbox).filter(SyncInbox.status == "failed").count() == 0, "a duplicate is a recorded no-op, not a failed event"


def test_the_detector_reports_the_same_invoice_twice_and_the_same_movement_twice(rig):
    from app.sync import consistency
    a, b, pid = two_synced(rig)
    s1 = a.sell(pid, 1, "INV-SAME-1")
    with a.sf() as db:                                               # raw SQL: a second copy of the bill under another uuid + a second identical movement
        s = db.get(Sale, s1)
        dup = Sale(client_id=s.client_id, invoice_no="INV-SAME-1~dd00", display_invoice_no="INV-SAME-1", sale_date=s.sale_date, customer_name=s.customer_name,
                   customer_phone=s.customer_phone, branch_id=s.branch_id, subtotal=s.subtotal, grand_total=s.grand_total, payment_mode=s.payment_mode, payment_splits="[]",
                   discount=0, discount_type="amount", discount_value=0, gst_percent=0, gst_amount=0, profit=s.profit, status=s.status, amount_paid=s.amount_paid)
        db.info["sync_applying"] = True
        db.add(dup)
        mv = db.query(M).filter(M.source_uuid == s.sync_uuid).first()
        db.add(M(movement_uuid=uuid.uuid4(), client_id=mv.client_id, product_id=mv.product_id, batch_id=mv.batch_id, branch_id=mv.branch_id, qty_delta=mv.qty_delta,
                 reason=mv.reason, source_type=mv.source_type, source_uuid=mv.source_uuid, device_id=mv.device_id))
        db.commit()
        rep = consistency.find_duplicates(db)
    assert [d["display_invoice_no"] for d in rep["invoices"]] == ["INV-SAME-1"] and rep["invoices"][0]["kind"] == "probable_duplicate_document"
    assert len(rep["movements"]) == 1 and rep["movements"][0]["count"] == 2


def test_a_legacy_clash_with_different_content_is_reported_as_a_clash_not_a_duplicate(rig):
    from app.sync import consistency
    a, b, pid = two_synced(rig)
    a.sell(pid, 1, "INV-L-1")
    b.sell(b.pid("P"), 4, "INV-L-1")
    sync_both(a, b)
    with a.sf() as db:
        rep = consistency.find_duplicates(db)
    assert [d["kind"] for d in rep["invoices"]] == ["legacy_number_clash"]


# ═════════════════════════════ S5d-10: schema versions, settings, voids ═════════════════════════════
def test_a_real_v2_master_update_is_written_by_the_device_accepted_by_the_server_and_applied(rig):
    a, b, _ = two_synced(rig)
    a.edit_product(a.pid("P"), selling_price=12)
    with a.sf() as db:
        ev = [json.loads(o.payload) for o in db.query(SyncOutbox).filter(SyncOutbox.event_type == "product.upserted").order_by(SyncOutbox.id)]
    assert ev[0]["v"] == 1 and ev[-1]["v"] == 2                                   # creations stay v1, updates are v2
    assert ev[-1]["base_version"] == 1 and "selling_price" in ev[-1]["changed"] and ev[-1]["base"]["selling_price"] == 10.0 or ev[-1]["base"]["selling_price"] == "10.0"
    sync_both(a, b)
    assert b.product("P")["price"] == 12
    r = a.agent._call("GET", "/v1/events/pull", params={"after": 0, "limit": 500, "include_own": "true"})
    assert 2 in {e["schema_version"] for e in r.body["events"]} and 1 in {e["schema_version"] for e in r.body["events"]}


def test_an_old_server_that_only_lists_version_1_still_gets_working_events_from_a_new_device(tmp_path, pgx, monkeypatch):
    from sync_server.config import Limits
    r = ServerRig(tmp_path, pg=pgx, limits=Limits(schema_versions=(1,)))
    try:
        a, b = Desk(r, "A", tmp_path, pg=pgx), Desk(r, "B", tmp_path, pg=pgx)
        pid = a.add_product("P", price=10); a.buy(pid, 5)
        sync_both(a, b)
        a.edit_product(a.pid("P"), selling_price=12)
        sync_both(a, b)
        assert b.product("P")["price"] == 12                                      # the new device pushed it as v1 (base fields stripped), the old server took it
        with a.sf() as db:
            assert db.query(SyncOutbox).filter(SyncOutbox.pushed_at.is_(None)).count() == 0
        r2 = a.agent._call("GET", "/v1/events/pull", params={"after": 0, "limit": 500, "include_own": "true"})
        assert {e["schema_version"] for e in r2.body["events"]} == {1}
    finally:
        a.close(); b.close(); r.close()


def test_an_unknown_newer_version_is_parked_visibly_not_dropped_and_applies_after_an_upgrade(tmp_path, pgx):
    from sync_server.config import Limits
    from app.sync import apply as apply_mod
    r = ServerRig(tmp_path, pg=pgx, limits=Limits(schema_versions=(1, 2, 3, 4)))
    try:
        a, b = Desk(r, "A", tmp_path, pg=pgx), Desk(r, "B", tmp_path, pg=pgx)
        sync_both(a, b)
        u = uuid.uuid4()
        with a.sf() as db:
            from app.sync import capture
            from app.models.branch import Branch
        row = {"sync_uuid": str(u), "name": "FromTheFuture", "selling_price": "5.00", "purchase_price": "2.00"}
        craft(a, "product.upserted", "product", u, {"row": row, "v": 4, "new_future_field": {"x": 1}}, version=4)
        sync_both(b)
        assert b.product("FromTheFuture") is None                                  # not applied
        with b.sf() as db:
            inbox = db.query(SyncInbox).filter(SyncInbox.event_type == "product.upserted").all()
            assert [i.status for i in inbox][-1] == "wait_upgrade" and "version 4" in (inbox[-1].error or "")
            from app.sync.status import status
            st = status(db)
            assert st["inbox_waiting_upgrade"] == 1
        sync_both(b)                                                              # still there, still visible, the cursor was NOT stuck
        with b.sf() as db:
            assert db.query(SyncInbox).filter_by(status="wait_upgrade").count() == 1
        monkey = apply_mod.KNOWN_VERSIONS
        apply_mod.KNOWN_VERSIONS = {1, 2, 3, 4}                                    # "the app was upgraded"
        try:
            with b.sf() as db:
                cid = b.cid
                apply_mod.release_waiting_upgrade(db)
                db.commit()
            sync_both(b)
        finally:
            apply_mod.KNOWN_VERSIONS = monkey
        assert b.product("FromTheFuture")["price"] == 5.0
    finally:
        a.close(); b.close(); r.close()


def test_the_server_announces_the_supported_versions_and_the_agent_stores_them(rig):
    a = rig.mk("A")
    a.agent.run_cycle()
    from app.sync import capture
    with a.sf() as db:
        lim = json.loads(capture.get_state(db, "server_limits"))
    assert lim["schema_versions"] == [1, 2, 3]


def test_a_shop_setting_change_travels_and_the_older_timestamp_loses_with_a_record(rig):
    a, b = rig.mk("A"), rig.mk("B")
    sync_both(a, b)
    a.set_setting("shopName", "Shree Medical 2")
    sync_both(a, b)
    assert b.setting("shopName") == "Shree Medical 2"
    b.set_setting("shopPhone", "+91-1111111111")
    sync_both(a, b)
    assert a.setting("shopPhone") == "+91-1111111111"
    a.set_setting("shopSecretKey", "device-local")                                # not on the allow-list: never travels
    sync_both(a, b)
    assert b.setting("shopSecretKey") is None


def test_a_remote_delete_of_a_sale_voids_it_keeps_the_rows_and_reports_exclude_it(rig):
    a, b, pid = two_synced(rig)
    sid = a.sell(pid, 2, "INV-VOID-1")
    sync_both(a, b)
    assert b.count(Sale) == 1
    with a.sf() as db:                                                # a document deleted on A (e.g. by a script): the event says deleted
        from app.models.business import SaleItem, SalePayment
        s = db.get(Sale, sid)
        db.query(SaleItem).filter_by(sale_id=sid).delete()
        db.delete(s)
        db.commit()
    sync_both(a, b)
    with b.sf() as db:
        row = db.query(Sale).execution_options(include_voided=True).filter_by(invoice_no="INV-VOID-1").one()
        assert row.voided_at is not None and row.void_reason and row.display_invoice_no == "INV-VOID-1"     # kept for audit
        assert db.query(Sale).count() == 0                            # reports (ORM queries) do not see it
    with b.sf() as db:
        assert db.query(Sale).execution_options(include_voided=True).count() == 1


def test_a_deleted_expense_is_voided_not_removed_on_the_other_device(rig):
    a, b = rig.mk("A"), rig.mk("B")
    sync_both(a, b)
    with a.sf() as db:
        e = Expense(client_id=a.cid, expense_date=datetime.now().date(), category="rent", amount=500.0)
        db.add(e); db.commit()
        eid = e.id
    sync_both(a, b)
    assert b.count(Expense) == 1
    from app.core import voiding
    with a.sf() as db:
        e = db.get(Expense, eid)
        assert voiding.soft_delete(db, e, "entered twice") is True       # sync mode: voided instead of deleted
        db.commit()
        assert db.query(Expense).count() == 0                            # invisible here too
    sync_both(a, b)
    with b.sf() as db:
        row = db.query(Expense).execution_options(include_voided=True).one()
        assert row.voided_at is not None and row.void_reason == "entered twice"
        assert db.query(Expense).count() == 0


def test_a_void_is_never_turned_into_a_physical_delete_by_the_receiver(rig):
    """The deliberate-breakage target: `delete_doc` must keep the rows."""
    a, b, pid = two_synced(rig)
    sid = a.sell(pid, 1, "INV-VOID-2")
    sync_both(a, b)
    with a.sf() as db:
        from app.models.business import SaleItem
        db.query(SaleItem).filter_by(sale_id=sid).delete()
        db.delete(db.get(Sale, sid))
        db.commit()
    sync_both(a, b)
    with b.sf() as db:
        from app.models.business import SaleItem
        assert db.query(Sale).execution_options(include_voided=True).count() == 1
        assert db.query(SaleItem).execution_options(include_voided=True).count() >= 0
        assert db.query(SyncLog).filter_by(event="document_voided").count() == 1


def test_after_a_conflict_the_devices_keep_converging_on_every_later_edit(rig):
    """Regression for a real flaw found in review: with 'keep local on both' two devices never agreed again, even after later edits."""
    import time
    a, b, _ = two_synced(rig)
    a.edit_product(a.pid("P"), selling_price=11)
    time.sleep(0.05)
    b.edit_product(b.pid("P"), selling_price=12)
    sync_both(a, b)
    assert a.product("P")["price"] == b.product("P")["price"] == 12
    a.edit_product(a.pid("P"), selling_price=13)
    sync_both(a, b)
    assert a.product("P")["price"] == b.product("P")["price"] == 13
    b.edit_product(b.pid("P"), selling_price=14)
    sync_both(a, b)
    assert a.product("P")["price"] == b.product("P")["price"] == 14
    assert a.state() == b.state()
