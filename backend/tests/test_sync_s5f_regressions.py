"""S5f regression tests: one per real bug the simulator found. Each was written BEFORE its fix and failed first (see docs/local-first/history/PROGRESS_HISTORY.md, S5f).
SQLite always, real PostgreSQL 16 when SYNC_TEST_PG_BIN is set (non-root).

S5f-B1  the integrity check said `mismatch` for a store where two devices created the same medicine (identity merge): the cloud knows two product uuids, this device one.
S5f-B2  D4 says 'negative stock after a merge is allowed and reported as a conflict, never clamped': the stock WAS never clamped but nothing was reported.
"""
from __future__ import annotations

import json

import pytest
from sqlalchemy import text

from tests import sync_sim as S
from tests.test_sync_s5d_onboarding import (Crash, backup_for, hooks_on, make_first, onboard, pg_cluster, pgx, rig, seed_offline)  # noqa: F401  (fixtures)
from app.models.sync import InventoryMovement as M
from app.sync import ops


# ───────────────────────── S5f-B1 ─────────────────────────
def test_s5f_b1_integrity_says_match_after_two_devices_created_the_same_medicine(rig, tmp_path, pgx, monkeypatch):
    a, b = S.make_world(rig, tmp_path, pgx, monkeypatch, 2)
    S.offline(a, b)
    a.add_product("Dolo 650", price=30, cost=15, barcode="8900650")
    a.buy(a.pid("Dolo 650"), 10, "D1")
    b.add_product("Dolo 650", price=30, cost=15, barcode="8900650")
    b.buy(b.pid("Dolo 650"), 20, "D2")
    S.online(a, b)
    S.settle(a, b)
    for d in (a, b):
        r = ops.integrity_check(d.agent)
        assert r["state"] == "match", (d.name, json.dumps(r["ledger"])[:900])
        assert r["ledger"]["products_match"] is True and r["ledger"]["difference_count"] == 0


def test_s5f_b1_the_alias_folding_does_not_hide_a_real_difference(rig, tmp_path, pgx, monkeypatch):
    """Negative control: with an aliased product, a local ledger sum that really differs from the cloud (same movement uuids, a changed quantity) is still a mismatch."""
    a, b = S.make_world(rig, tmp_path, pgx, monkeypatch, 2)
    S.offline(a, b)
    a.add_product("Dolo 650", price=30, cost=15, barcode="8900650")
    a.buy(a.pid("Dolo 650"), 10, "D1")
    b.add_product("Dolo 650", price=30, cost=15, barcode="8900650")
    b.buy(b.pid("Dolo 650"), 20, "D2")
    S.online(a, b)
    S.settle(a, b)
    with a.sf() as db:
        pid = a.pid("Dolo 650")
        mid = db.query(M).filter(M.product_id == pid).first().id
        db.execute(text("UPDATE inventory_movements SET qty_delta = qty_delta + 1 WHERE id = :i"), {"i": mid})
        db.commit()
    r = ops.integrity_check(a.agent)
    assert r["state"] == "mismatch" and r["ledger"]["difference_count"] >= 1, json.dumps(r["ledger"])[:900]


# ───────────────────────── S5f-B2 ─────────────────────────
def test_s5f_b2_a_negative_stock_after_a_merge_is_reported_once_as_a_conflict_and_never_clamped(rig, tmp_path, pgx, monkeypatch):
    a, b = S.make_world(rig, tmp_path, pgx, monkeypatch, 2)
    a.add_product("Lastone", price=50, cost=20)
    a.buy(a.pid("Lastone"), 1, "L1")
    S.settle(a, b)
    S.offline(a, b)
    a.bill(a.pid("Lastone"), 1)
    b.bill(b.pid("Lastone"), 1)
    S.online(a, b)
    S.settle(a, b)
    for d in (a, b):
        assert S.stock(d, "Lastone") == -1
        neg = d.conflicts("negative_stock")
        assert len(neg) == 1 and neg[0][0] == "products" and neg[0][1] == "stock_qty" and neg[0][3] == "-1", (d.name, d.conflicts())


# ───────────────────────── S5f-B4 ─────────────────────────
def test_s5f_b4_maintenance_runs_again_when_the_clock_was_set_back_behind_the_last_run(rig, tmp_path, pgx, monkeypatch):
    """The 24 h scheduler compared `now - last_run >= 24 h`. A PC whose clock was 5 days ahead (and ran the job, stamping that future time) and was then corrected had a NEGATIVE gap:
    the job did not run again until the corrected clock passed the stamp (days). A last-run time in the future (more than a few minutes) now counts as due."""
    from datetime import datetime, timedelta, timezone
    a, b = S.make_world(rig, tmp_path, pgx, monkeypatch, 2)
    base = datetime.now(timezone.utc)
    off = {"v": timedelta(0)}
    a.agent.now = lambda: base + off["v"]
    off["v"] = timedelta(days=5)
    assert a.agent.maintenance_once(force=True) is not None                  # stamps t0 + 5 days
    off["v"] = timedelta(hours=25)                                          # the owner corrects the clock
    assert a.agent.maintenance_once() is not None, "a last-run time in the future must not block the job"
    off["v"] = timedelta(hours=25, minutes=5)
    assert a.agent.maintenance_once() is None, "after that run the normal 24 h rule is back"
    off["v"] = timedelta(hours=25, seconds=-30)                              # NTP jitter: a few seconds BEFORE the stamp must not make it run in a loop
    assert a.agent.maintenance_once() is None


def test_s5f_b4_jitter_of_a_few_seconds_does_not_count_as_a_clock_set_back(rig, tmp_path, pgx, monkeypatch):
    from datetime import datetime, timedelta, timezone
    a, b = S.make_world(rig, tmp_path, pgx, monkeypatch, 2)
    base = datetime.now(timezone.utc)
    off = {"v": timedelta(0)}
    a.agent.now = lambda: base + off["v"]
    assert a.agent.maintenance_once(force=True) is not None
    off["v"] = timedelta(seconds=-20)
    assert a.agent.maintenance_once() is None


# ───────────────────────── S5f-B3 ─────────────────────────
from datetime import timedelta  # noqa: E402
from app.models.business import Customer  # noqa: E402


def _cust_add(d, mobile, **kw):
    with d.sf() as db:
        db.add(Customer(client_id=d.cid, name="Asha", mobile=mobile, **kw))
        db.commit()


def _cust_edit(d, mobile, **f):
    with d.sf() as db:
        c = db.query(Customer).filter_by(client_id=d.cid, mobile=mobile).one()
        for k, v in f.items():
            setattr(c, k, v)
        db.commit()


def _cust(d, mobile):
    with d.sf() as db:
        return db.query(Customer).filter_by(client_id=d.cid, mobile=mobile).one().address


@pytest.mark.parametrize("skewed", ["B", "A"])
def test_s5f_b3_a_device_with_a_clock_days_ahead_does_not_split_the_shop_in_two(rig, tmp_path, pgx, monkeypatch, skewed):
    """D16-E: every device ends with the same value. The receiver of a skewed event kept its own value (the event is `clock_suspect`), but the SKEWED device did the mirror image: its own
    local stamp (3 days ahead) looked newer than the other device's real edit, so it kept ITS value. Both kept their own: the devices differed for ever. Now a local stamp more than 24 h
    after the server's `received_at` of the incoming event counts as suspect too, so the real edit wins on both."""
    a, b = S.make_world(rig, tmp_path, pgx, monkeypatch, 2)
    _cust_add(a, "9876500099", address="Old")
    S.settle(a, b)
    S.offline(a, b)
    bad, good = (b, a) if skewed == "B" else (a, b)
    _cust_edit(good, "9876500099", address="REAL")
    with S.clock(timedelta(days=3)):
        _cust_edit(bad, "9876500099", address="FROM THE FUTURE")
    S.online(a, b)
    for d in (a, b):
        d.agent._cool_until = 0.0
    S.settle(a, b, rounds=5)
    assert _cust(a, "9876500099") == _cust(b, "9876500099"), f"the devices differ: A={_cust(a, '9876500099')!r} B={_cust(b, '9876500099')!r}"
    assert _cust(a, "9876500099") == "REAL"
    assert any(c[4] == "clock_suspect" for d in (a, b) for c in d.conflicts())


# ───────────────── S5f guards added after the deliberate-breakage pass (see scripts/s5f_breakages.py) ─────────────────
def test_s5f_b1_a_consistent_local_difference_from_the_cloud_is_still_a_mismatch_for_an_aliased_product(rig, tmp_path, pgx, monkeypatch):
    """The earlier negative control changed a movement but not its counters, so the LOCAL counter check caught it. Here the ledger AND every counter are changed together (the device is
    internally consistent) and only the comparison with the cloud can see it."""
    from app.core import branch_stock as bs
    from app.models.business import Product, ProductBatch
    a, b = S.make_world(rig, tmp_path, pgx, monkeypatch, 2)
    S.offline(a, b)
    a.add_product("Dolo 650", price=30, cost=15, barcode="8900650")
    a.buy(a.pid("Dolo 650"), 10, "D1")
    b.add_product("Dolo 650", price=30, cost=15, barcode="8900650")
    b.buy(b.pid("Dolo 650"), 20, "D2")
    S.online(a, b)
    S.settle(a, b)
    assert ops.integrity_check(a.agent)["state"] == "match"
    with a.sf() as db:
        pid = a.pid("Dolo 650")
        m = db.query(M).filter(M.product_id == pid).order_by(M.id).first()
        m.qty_delta -= 1
        db.get(Product, pid).stock_qty -= 1
        if m.batch_id:
            db.get(ProductBatch, m.batch_id).qty_remaining -= 1
        if m.branch_id:
            row = db.query(bs.BranchStock).filter_by(product_id=pid, branch_id=m.branch_id).one()
            row.qty -= 1
        db.commit()
    assert S.ledger_vs_counters(a) == {}, "precondition: this device is internally consistent"
    r = ops.integrity_check(a.agent)
    assert r["state"] == "mismatch", json.dumps(r["ledger"])[:700]


def test_s5f_b2_a_stock_that_gets_even_more_negative_does_not_add_a_second_conflict(rig, tmp_path, pgx, monkeypatch):
    """One conflict per crossing below zero (not one per later sale): the owner already has the record; the stock figure itself keeps showing the live value."""
    a, b = S.make_world(rig, tmp_path, pgx, monkeypatch, 2)
    a.add_product("Lastone", price=50, cost=20)
    a.buy(a.pid("Lastone"), 1, "L1")
    S.settle(a, b)
    S.offline(a, b)
    a.bill(a.pid("Lastone"), 1)
    b.bill(b.pid("Lastone"), 1)
    S.online(a, b)
    S.settle(a, b)
    assert [len(d.conflicts("negative_stock")) for d in (a, b)] == [1, 1]
    b.bill(b.pid("Lastone"), 1)                                           # one more unit sold while the stock is already negative
    S.settle(a, b)
    for d in (a, b):
        assert S.stock(d, "Lastone") == -2
        assert len(d.conflicts("negative_stock")) == 1, (d.name, d.conflicts())
