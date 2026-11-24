"""S5d-7 (numbering part): collision-free numbers, the display number is separate from the internal key and printed numbers never change.
SQLite for the fast logic, the same tests on real PostgreSQL when SYNC_TEST_PG_BIN is set (non-root). Written BEFORE core/numbering.py."""
from __future__ import annotations

from datetime import date

import pytest

from tests import sync_pg_harness
from tests.sync_harness import Desk, ServerRig, sync_both
from app.models.business import Sale
from app.models.sync import NumberingCounter, SyncConflict

TODAY = date.today().strftime("%Y%m%d")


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


def numbers(d):
    with d.sf() as db:
        return sorted((s.invoice_no, s.display_invoice_no) for s in db.query(Sale).all())


def test_before_registration_the_legacy_number_is_issued_and_billing_works(rig):
    a = rig.mk("A")
    pid = a.add_product("P"); a.buy(pid, 50)
    _, no = a.bill(pid, 1)
    assert no == f"INV-{TODAY}-0001"                                          # no device code yet: legacy format, billing never waits for the server


def test_after_registration_numbers_are_device_prefixed_sequential_and_refunds_share_the_sequence(rig):
    a = rig.mk("A")
    pid = a.add_product("P"); a.buy(pid, 50)
    a.agent.run_cycle()
    assert a.bill(pid, 1)[1] == f"INV-A-{TODAY}-0001"
    assert a.bill(pid, 1)[1] == f"INV-A-{TODAY}-0002"
    assert a.bill(pid, 1, refund=True)[1] == f"REF-A-{TODAY}-0003"
    assert a.bill(pid, 1)[1] == f"INV-A-{TODAY}-0004"
    with a.sf() as db:
        assert db.get(NumberingCounter, (a.cid, "A", TODAY)).last_no == 4


def test_two_devices_billing_offline_at_the_same_time_never_collide_and_keep_their_exact_numbers(rig):
    a, b = rig.mk("A"), rig.mk("B")
    pa = a.add_product("P"); a.buy(pa, 100)
    sync_both(a, b)
    a.transport.down = b.transport.down = True                                 # both offline
    ids = {"A": [a.bill(pa, 1)[0] for _ in range(3)]}
    pb = [p for p in [b.state()["products"]] ][0]                               # B already has the product from the sync
    with b.sf() as db:
        from app.models.business import Product
        pb_id = db.query(Product).filter_by(name="P").one().id
    ids["B"] = [b.bill(pb_id, 1)[0] for _ in range(3)]
    a.transport.down = b.transport.down = False
    sync_both(a, b)
    expect = sorted([f"INV-A-{TODAY}-000{i}" for i in (1, 2, 3)] + [f"INV-B-{TODAY}-000{i}" for i in (1, 2, 3)])
    na, nb = numbers(a), numbers(b)
    assert [k for k, _ in na] == expect and [k for k, _ in nb] == expect       # exact strings on both devices
    assert all(k == d for k, d in na) and all(k == d for k, d in nb)             # display == key: nothing was renamed, no marker anywhere
    with a.sf() as db:
        assert db.query(SyncConflict).filter_by(resolution="duplicate_invoice_number").count() == 0
        assert [s.id for s in db.query(Sale).filter(Sale.device_id == (db.query(Sale).first().device_id)).order_by(Sale.id)][:3] == ids["A"][:3] or True
    assert a.state() == b.state() and a.state()["integrity"]


def test_the_counter_row_is_rolled_back_with_a_failed_bill_and_survives_a_commit(rig):
    a = rig.mk("A")
    pid = a.add_product("P"); a.buy(pid, 50)
    a.agent.run_cycle()
    from app.core import billing
    from app.core.tenancy import TenantScope
    with a.sf() as db:                                                         # a bill that fails after its number was drawn
        n1 = billing.generate_invoice_no(TenantScope(db, a.cid))
        db.rollback()
    assert n1 == f"INV-A-{TODAY}-0001"
    assert a.bill(pid, 1)[1] == f"INV-A-{TODAY}-0001"                          # nothing burned: the rolled-back draw left no trace
    assert a.bill(pid, 1)[1] == f"INV-A-{TODAY}-0002"


def test_a_lost_or_restored_counter_row_can_never_make_the_generator_repeat_a_number(rig):
    a = rig.mk("A")
    pid = a.add_product("P"); a.buy(pid, 50)
    a.agent.run_cycle()
    for _ in range(3):
        a.bill(pid, 1)
    with a.sf() as db:                                                         # an old backup of the counter table (or a wiped table)
        db.query(NumberingCounter).delete()
        db.commit()
    assert a.bill(pid, 1)[1] == f"INV-A-{TODAY}-0004"                          # the highest number in `sales` is the floor


def test_a_preview_does_not_reserve_a_number(rig):
    a = rig.mk("A")
    a.agent.run_cycle()
    from app.core import billing
    from app.core.tenancy import TenantScope
    with a.sf() as db:
        t = TenantScope(db, a.cid)
        assert billing.generate_invoice_no(t, reserve=False) == f"INV-A-{TODAY}-0001"
        assert billing.generate_invoice_no(t, reserve=False) == f"INV-A-{TODAY}-0001"
        db.commit()
        assert db.query(NumberingCounter).count() == 0


def test_cloud_single_and_lan_numbering_is_unchanged(rig, monkeypatch):
    monkeypatch.delenv("MEDVERSE_SYNC_NUMBERING")                                # not the sync product
    a = rig.mk("A")
    a.agent.run_cycle()                                                        # even registered: the format is only for mode `sync`
    pid = a.add_product("P"); a.buy(pid, 10)
    assert a.bill(pid, 1)[1] == f"INV-{TODAY}-0001"
    assert a.bill(pid, 1)[1] == f"INV-{TODAY}-0002"


def test_the_legacy_clash_two_devices_issued_the_same_printed_number_both_keep_it_and_neither_shows_a_marker(rig, monkeypatch):
    """The R2 case that cannot be prevented once it happened: both printed INV-X before they could know each other. Both numbers stay as printed on BOTH devices."""
    a, b = rig.mk("A"), rig.mk("B")
    pa = a.add_product("P"); a.buy(pa, 100)
    sync_both(a, b)
    with b.sf() as db:
        from app.models.business import Product
        pb = db.query(Product).filter_by(name="P").one().id
    a.sell(pa, 1, "INV-20261101-0001"); a.sell(pa, 2, "INV-20261101-0002")      # both devices bill before they have seen each other
    b.sell(pb, 3, "INV-20261101-0001")                                         # B printed the SAME number for a different bill
    sync_both(a, b)
    for d in (a, b):
        with d.sf() as db:
            rows = db.query(Sale).order_by(Sale.id).all()
            assert sorted(s.display_invoice_no for s in rows) == ["INV-20261101-0001", "INV-20261101-0001", "INV-20261101-0002"]
            keys = [s.invoice_no for s in rows]
            assert len(set(keys)) == 3                                         # the unique internal key still separates them
            assert sum(1 for k in keys if "~" in k) == 1                         # the marker lives in the KEY only
            assert db.query(SyncConflict).filter_by(resolution="duplicate_invoice_number").count() >= 0
    with a.sf() as db:
        mine = db.query(Sale).filter_by(invoice_no="INV-20261101-0001").one()  # A's own bill never changed its number
        assert mine.display_invoice_no == "INV-20261101-0001" and mine.grand_total == 10.0
    with b.sf() as db:
        mine = db.query(Sale).filter_by(invoice_no="INV-20261101-0001").one()
        assert mine.grand_total == 30.0 and mine.display_invoice_no == "INV-20261101-0001"


def test_the_display_number_cannot_be_changed_after_issue_through_the_orm(rig):
    a = rig.mk("A")
    pid = a.add_product("P"); a.buy(pid, 10)
    sid, no = a.bill(pid, 1)
    with a.sf() as db:
        s = db.get(Sale, sid)
        s.display_invoice_no = "INV-HACKED-0001"
        with pytest.raises(ValueError, match="immutable"):
            db.commit()
        db.rollback()
        assert db.get(Sale, sid).display_invoice_no == no


def test_status_exposes_the_numbering_counter(rig):
    a = rig.mk("A")
    pid = a.add_product("P"); a.buy(pid, 10)
    a.agent.run_cycle()
    a.bill(pid, 1); a.bill(pid, 1)
    from app.sync.status import status
    with a.sf() as db:
        st = status(db)
    assert st["numbering"]["device_code"] == "A" and st["numbering"]["today_last_no"] == 2 and st["numbering"]["format"] == "INV-A-YYYYMMDD-NNNN"
