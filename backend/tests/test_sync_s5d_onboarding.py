"""S5d-2 (crash at every onboarding step), S5d-5 (join with local data: business-key matching, report, approval, no duplicates, stock = merged ledger, rollback to the
pre-join backup), S5d-7 (printed numbers unchanged by a merge), S5d-8 (offline / server down during onboarding). SQLite always, real PostgreSQL when SYNC_TEST_PG_BIN is set."""
from __future__ import annotations

import json
import os

import pytest

from tests import sync_pg_harness
from tests.sync_harness import Desk, ServerRig, sync_both
from app.models.branch import Branch
from app.models.business import Product, Sale
from app.models.sync import InventoryMovement as M, SyncInbox, SyncMerge, SyncOutbox
from app.sync import capture, merge as MG, onboarding as OB


class Crash(BaseException):
    """Not an Exception: nothing in the code under test may swallow it (the process 'dies' here)."""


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
    pg = sync_pg_harness.ScratchPg(tmp_path_factory.mktemp("syncpg"), deadline_s=float(os.environ.get("SYNC_TEST_PG_DEADLINE", "1500"))).start()      # S5f: the 20,000-event scenario needs longer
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
    r.pgx = pgx
    yield r
    for d in desks:
        d.close()
    r.close()


def seed_offline(monkeypatch, fn):
    """Business data made BEFORE sync existed (no outbox rows): the real situation of a joiner with data."""
    monkeypatch.setenv("MEDVERSE_SYNC_CAPTURE", "0")
    try:
        return fn()
    finally:
        monkeypatch.setenv("MEDVERSE_SYNC_CAPTURE", "1")


def backup_for(d: Desk, tmp_path, pgx):
    if pgx is None:
        return OB.SqliteBackup(d.engine, tmp_path / f"bk-{d.name}")
    return sync_pg_harness.PgBackup(pgx.url(d.db_name), sync_pg_harness.pg_bin(), tmp_path / f"bk-{d.name}")


def onboard(d: Desk, tmp_path, pgx, code=True, hook=None) -> OB.Onboarding:
    f = tmp_path / f"pair-{d.name}.code"
    if code:
        f.write_text("PAIR-CODE-123456", encoding="utf-8")
    ob = OB.Onboarding(d.sf, d.agent, pairing_file=f, backup=backup_for(d, tmp_path, pgx))
    if hook:
        ob.hook = hook
    ob.start()
    return ob


def make_first(rig, tmp_path, pgx, monkeypatch):
    a = rig.mk("A")
    seed_offline(monkeypatch, lambda: (a.add_product("Paracetamol", price=10, cost=5, barcode="8901"), a.buy(a.pid("Paracetamol"), 100, "B1"),
                                       a.sell(a.pid("Paracetamol"), 10, "A-1")))
    ob = onboard(a, tmp_path, pgx)
    assert ob.run() == "live"
    a.agent.push_all()
    return a


def make_joiner(rig, tmp_path, pgx, monkeypatch, price=10, name="B"):
    b = rig.mk(name)

    def seed():
        b.add_product("Paracetamol", price=price, cost=5, barcode="8901")
        b.add_product("Crocin", price=20, cost=8)
        b.buy(b.pid("Paracetamol"), 50, "B1")
        b.buy(b.pid("Crocin"), 20, "C1")
    seed_offline(monkeypatch, seed)
    seed_offline(monkeypatch, lambda: b.sell(b.pid("Paracetamol"), 5, "B-1"))
    return b


# ───────────────────────────── roles ─────────────────────────────
def test_the_first_device_with_data_publishes_a_snapshot_and_a_new_empty_device_pulls_it(rig, tmp_path, pgx, monkeypatch):
    a = make_first(rig, tmp_path, pgx, monkeypatch)
    assert OB.Onboarding(a.sf, a.agent).role() == "first_with_data"
    assert not (tmp_path / "pair-A.code").exists(), "the pairing file is consumed after registration"
    c = rig.mk("C")
    ob = onboard(c, tmp_path, pgx)
    assert ob.run() == "live" and ob.role() == "joiner_empty"
    assert c.state() == a.state()
    assert c.count(Sale) == 1 and c.product("Paracetamol")["stock"] == 90


def test_without_a_pairing_code_the_flow_waits_and_says_why(rig, tmp_path, pgx):
    d = rig.mk("A")
    ob = onboard(d, tmp_path, pgx, code=False)
    assert ob.run() == "unpaired" and "pairing code" in ob.reason
    (tmp_path / "pair-A.code").write_text("x y", encoding="utf-8")
    assert ob.run() == "unpaired" and "not valid" in ob.reason


def test_the_pairing_code_is_never_logged_or_stored(rig, tmp_path, pgx, monkeypatch):
    make_first(rig, tmp_path, pgx, monkeypatch)
    a = rig.mk("Z")
    with a.sf() as db:
        from app.models.sync import SyncLog, SyncState
        blob = json.dumps([r.detail for r in db.query(SyncLog)] + [r.value for r in db.query(SyncState)])
    assert "PAIR-CODE" not in blob


# ───────────────────────────── S5d-8: offline during onboarding ─────────────────────────────
def test_onboarding_survives_the_server_being_down_and_billing_continues(rig, tmp_path, pgx, monkeypatch):
    a = rig.mk("A")
    seed_offline(monkeypatch, lambda: (a.add_product("Paracetamol"), a.buy(a.pid("Paracetamol"), 10, "B1")))
    ob = onboard(a, tmp_path, pgx)
    a.transport.down = True
    assert ob.run() == "paired" and ob.reason
    sid, no = a.bill(a.pid("Paracetamol"), 1)                      # billing never waits for sync
    assert no and a.count(Sale) == 1
    a.transport.down = False
    a.agent._cool_until = 0
    assert ob.run() == "live"
    a.agent.push_all()
    assert a.count(Sale) == 1 and a.product("Paracetamol")["stock"] == 9


# ───────────────────────────── S5d-5: join with data ─────────────────────────────
def test_the_joiner_with_data_stops_at_a_report_and_changes_nothing_until_the_owner_approves(rig, tmp_path, pgx, monkeypatch):
    a = make_first(rig, tmp_path, pgx, monkeypatch)
    b = make_joiner(rig, tmp_path, pgx, monkeypatch)
    ob = onboard(b, tmp_path, pgx)
    assert ob.run() == "merge_pending" and ob.role() == "joiner_with_data"
    assert "owner to approve" in ob.reason
    with b.sf() as db:
        assert db.query(Product).count() == 2, "nothing from the server was applied"
        assert db.query(SyncOutbox).filter(SyncOutbox.event_type != "branch.upserted").count() == 0, "nothing of the local data was published"
        assert db.query(SyncInbox).filter(SyncInbox.status == "merge_hold").count() > 0
        m = MG.describe(MG.current(db))
    assert m["state"] == "reported" and m["backup_ref"]
    r = m["report"]
    assert r["tables"]["products"]["matches"] == 1 and r["tables"]["products"]["local_only"] == 1
    assert r["tables"]["branches"]["matches"] == 1
    assert "SUM of both ledgers" in r["stock"]["after_approval"]
    assert r["documents"]["local_sales"] == 1
    assert ob.run() == "merge_pending"                              # still waiting: no approval, no progress


def test_after_approval_no_duplicate_master_document_or_movement_and_stock_is_the_merged_ledger(rig, tmp_path, pgx, monkeypatch):
    a = make_first(rig, tmp_path, pgx, monkeypatch)
    b = make_joiner(rig, tmp_path, pgx, monkeypatch)
    ob = onboard(b, tmp_path, pgx)
    ob.run()
    ob.approve_merge("owner")
    assert ob.run() == "live"
    sync_both(a, b, rounds=3)
    for d in (a, b):
        with d.sf() as db:
            assert sorted(p.name for p in db.query(Product)) == ["Crocin", "Paracetamol"], d.name
            assert db.query(Sale).count() == 2
            movs = [str(m.movement_uuid) for m in db.query(M)]
            assert len(movs) == len(set(movs))
    assert a.state() == b.state()
    assert a.product("Paracetamol")["stock"] == 100 - 10 + 50 - 5 == b.product("Paracetamol")["stock"]
    assert a.state()["integrity"] and b.state()["integrity"]
    with b.sf() as db:
        assert db.query(SyncMerge).one().state == "published"


def test_the_joiner_keeps_its_printed_invoice_numbers(rig, tmp_path, pgx, monkeypatch):
    a = make_first(rig, tmp_path, pgx, monkeypatch)
    b = make_joiner(rig, tmp_path, pgx, monkeypatch)
    ob = onboard(b, tmp_path, pgx)
    ob.run()
    ob.approve_merge("owner")
    ob.run()
    sync_both(a, b, rounds=3)
    for d in (a, b):
        with d.sf() as db:
            assert sorted(s.display_invoice_no for s in db.query(Sale)) == ["A-1", "B-1"], d.name


def test_a_value_conflict_between_matched_masters_is_reported_and_kept_on_record(rig, tmp_path, pgx, monkeypatch):
    make_first(rig, tmp_path, pgx, monkeypatch)
    b = make_joiner(rig, tmp_path, pgx, monkeypatch, price=12)
    ob = onboard(b, tmp_path, pgx)
    ob.run()
    with b.sf() as db:
        r = MG.describe(MG.current(db))["report"]
    assert r["tables"]["products"]["conflicts"] == 1 and r["needs_owner"]
    c = r["conflicts"][0]
    assert any(x["field"] == "selling_price" and x["local"] in ("12", "12.0") and x["server"] in ("10", "10.0") for x in c["differs"])
    ob.approve_merge("owner")
    ob.run()
    assert any(row[0] in ("products", "product") for row in b.conflicts()), "the losing value is on record (nothing silently overwritten)"


def test_same_name_with_a_different_barcode_is_risky_and_not_merged(rig, tmp_path, pgx, monkeypatch):
    a = rig.mk("A")
    seed_offline(monkeypatch, lambda: a.add_product("Dolo", price=30, barcode="111"))
    assert onboard(a, tmp_path, pgx).run() == "live"
    a.agent.push_all()
    b = rig.mk("B")
    seed_offline(monkeypatch, lambda: b.add_product("Dolo", price=30, barcode="222"))
    ob = onboard(b, tmp_path, pgx)
    ob.run()
    with b.sf() as db:
        r = MG.describe(MG.current(db))["report"]
    assert r["tables"]["products"]["risky"] >= 1 and any(x["kind"] == "same_name_different_barcode" for x in r["risky"])
    ob.approve_merge("owner")
    ob.run()
    with b.sf() as db:
        assert db.query(Product).filter_by(name="Dolo").count() == 2, "kept as two products, the owner decides"


def test_a_cancelled_report_changes_nothing_and_a_new_report_is_made(rig, tmp_path, pgx, monkeypatch):
    make_first(rig, tmp_path, pgx, monkeypatch)
    b = make_joiner(rig, tmp_path, pgx, monkeypatch)
    ob = onboard(b, tmp_path, pgx)
    ob.run()
    with b.sf() as db:
        MG.cancel(db, MG.current(db).id, "owner")
        db.commit()
    assert ob.run() == "merge_pending"
    with b.sf() as db:
        assert db.query(SyncMerge).count() == 2 and MG.current(db).state == "reported"
        assert db.query(Product).count() == 2


def test_merge_cannot_run_without_approval(rig, tmp_path, pgx, monkeypatch):
    make_first(rig, tmp_path, pgx, monkeypatch)
    b = make_joiner(rig, tmp_path, pgx, monkeypatch)
    ob = onboard(b, tmp_path, pgx)
    ob.run()
    with b.sf() as db:
        with pytest.raises(MG.MergeError):
            MG.execute(db, MG.current(db).id)


def test_the_prejoin_backup_is_mandatory_and_a_failing_backup_stops_everything(rig, tmp_path, pgx, monkeypatch):
    make_first(rig, tmp_path, pgx, monkeypatch)
    b = make_joiner(rig, tmp_path, pgx, monkeypatch)

    class Broken:
        def backup(self, label="x"):
            raise OB.OnboardingError("disk full")
    ob = onboard(b, tmp_path, pgx)
    ob.backup = Broken()
    assert ob.run() == "role_decided" and "backup_failed" in ob.reason and "disk full" in ob.reason
    with b.sf() as db:
        assert db.query(SyncInbox).count() == 0 and db.query(SyncOutbox).filter(SyncOutbox.event_type != "branch.upserted").count() == 0


def test_rollback_restores_the_device_to_the_prejoin_backup(rig, tmp_path, pgx, monkeypatch):
    make_first(rig, tmp_path, pgx, monkeypatch)
    b = make_joiner(rig, tmp_path, pgx, monkeypatch)
    ob = onboard(b, tmp_path, pgx)
    ob.run()
    ob.approve_merge("owner")
    assert ob.run() == "live"
    with b.sf() as db:
        assert db.query(Sale).count() == 2
    if rig.pgx is not None:
        b.engine.dispose()
    out = ob.rollback()
    assert out["restored"]
    with b.sf() as db:
        assert db.query(Sale).count() == 1 and db.query(Product).count() == 2
        assert db.query(SyncInbox).count() == 0
        assert [s.display_invoice_no for s in db.query(Sale)] == ["B-1"]
    assert b.product("Paracetamol")["stock"] == 45


def test_a_backup_that_was_tampered_with_is_not_restored(rig, tmp_path, pgx, monkeypatch):
    make_first(rig, tmp_path, pgx, monkeypatch)
    b = make_joiner(rig, tmp_path, pgx, monkeypatch)
    ob = onboard(b, tmp_path, pgx)
    ob.run()
    with b.sf() as db:
        info = json.loads(capture.get_state(db, "prejoin_backup"))
    with open(info["path"], "ab") as f:
        f.write(b"tamper")
    with pytest.raises(OB.OnboardingError):
        ob.rollback()


# ───────────────────────────── S5d-2: crash at every point ─────────────────────────────
POINTS_JOINER = ["after_pairing_read", "after_register_before_state", "before_role_saved", "before_backup", "after_backup", "after_pull_page",
                 "merge_before_release", "merge_released", "merge_applied", "merge_stock_rebuilt", "merge_published"]


@pytest.mark.parametrize("point", POINTS_JOINER)
def test_a_crash_at_every_onboarding_point_resumes_without_loss_or_duplicates(rig, tmp_path, pgx, monkeypatch, point):
    a = make_first(rig, tmp_path, pgx, monkeypatch)
    b = make_joiner(rig, tmp_path, pgx, monkeypatch)
    fired = {"n": 0}

    def hook(p):
        if p == point and not fired["n"]:
            fired["n"] += 1
            raise Crash(p)
    ob = onboard(b, tmp_path, pgx, hook=hook)
    try:
        for _ in range(3):
            st = ob.run()
            if st == "merge_pending":
                ob.approve_merge("owner")
    except Crash:
        pass
    assert fired["n"] == 1, f"the crash point {point} was never reached"
    ob2 = OB.Onboarding(b.sf, b.agent, pairing_file=tmp_path / "pair-B.code", backup=backup_for(b, tmp_path, pgx))      # a new process
    for _ in range(4):
        st = ob2.run()
        if st == "merge_pending":
            try:
                ob2.approve_merge("owner")
            except MG.MergeError:
                pass
    assert ob2.state() == "live"
    sync_both(a, b, rounds=3)
    for d in (a, b):
        with d.sf() as db:
            assert sorted(p.name for p in db.query(Product)) == ["Crocin", "Paracetamol"]
            assert db.query(Sale).count() == 2
            movs = [str(m.movement_uuid) for m in db.query(M)]
            assert len(movs) == len(set(movs))
    assert a.state() == b.state()
    assert b.product("Paracetamol")["stock"] == 135


@pytest.mark.parametrize("point", ["after_pairing_read", "after_register_before_state", "before_role_saved", "before_backup", "after_backup", "after_snapshot"])
def test_a_crash_while_the_first_device_onboards_resumes(rig, tmp_path, pgx, monkeypatch, point):
    a = rig.mk("A")
    seed_offline(monkeypatch, lambda: (a.add_product("Paracetamol"), a.buy(a.pid("Paracetamol"), 100, "B1"), a.sell(a.pid("Paracetamol"), 10, "A-1")))
    fired = {"n": 0}

    def hook(p):
        if p == point and not fired["n"]:
            fired["n"] += 1
            raise Crash(p)
    ob = onboard(a, tmp_path, pgx, hook=hook)
    with pytest.raises(Crash):
        ob.run()
    ob2 = OB.Onboarding(a.sf, a.agent, pairing_file=tmp_path / "pair-A.code", backup=backup_for(a, tmp_path, pgx))
    assert ob2.run() == "live"
    a.agent.push_all()
    c = rig.mk("C")
    assert onboard(c, tmp_path, pgx).run() == "live"
    assert c.state() == a.state()


def test_stock_counters_after_a_merge_are_rebuilt_from_the_merged_ledger_even_if_a_local_counter_was_wrong(rig, tmp_path, pgx, monkeypatch):
    make_first(rig, tmp_path, pgx, monkeypatch)
    b = make_joiner(rig, tmp_path, pgx, monkeypatch)
    from sqlalchemy import text
    with b.sf() as db:
        db.execute(text("UPDATE products SET stock_qty = stock_qty + 7 WHERE name = 'Crocin'"))     # a counter that disagrees with the ledger (raw SQL, an old bug)
        db.commit()
    ob = onboard(b, tmp_path, pgx)
    ob.run()
    ob.approve_merge("owner")
    assert ob.run() == "live"
    assert b.product("Crocin")["stock"] == 20, "the ledger says 20: the merge rebuilds the counters from it"
