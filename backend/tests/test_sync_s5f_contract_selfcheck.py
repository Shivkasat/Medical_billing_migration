"""S5f: the simulator's own contract must not be vacuous. Each test CORRUPTS one thing behind the sync layer's back and asserts that `check_all` (the five assertions every scenario ends with)
notices. If one of these stops failing-as-expected, a scenario could pass while the system is wrong. SQLite and PostgreSQL."""
from __future__ import annotations

import pytest
from sqlalchemy import delete, text, update

from tests import sync_sim as S
from tests.test_sync_s5d_onboarding import (Crash, backup_for, hooks_on, make_first, onboard, pg_cluster, pgx, rig, seed_offline)  # noqa: F401  (fixtures)
from app.models.sync import SyncOutbox


@pytest.fixture
def pair(rig, tmp_path, pgx, monkeypatch):
    a, b = S.make_world(rig, tmp_path, pgx, monkeypatch, 2)
    a.bill(a.pid("Paracetamol"), 2)
    S.settle(a, b)
    S.check_all(rig, [a, b], "selfcheck baseline (must pass untouched)", pgx=pgx)
    S.RESULTS.pop()                                                       # not a scenario: keep it out of the table
    return rig, a, b, pgx


def test_the_contract_sees_two_devices_holding_different_data(pair):
    rig, a, b, pgx = pair
    with a.sf() as db:
        db.execute(text("UPDATE sales SET customer_name = 'Tampered'"))
        db.commit()
    with pytest.raises(AssertionError, match="different data"):
        S.check_all(rig, [a, b], "tampered data", pgx=pgx)


def test_the_contract_sees_a_ledger_that_does_not_match_the_counters_even_when_every_device_is_wrong_in_the_same_way(pair):
    rig, a, b, pgx = pair
    for d in (a, b):                                                      # the SAME wrong counter everywhere: the devices agree with each other, only the ledger sum disagrees
        with d.sf() as db:
            db.execute(text("UPDATE products SET stock_qty = stock_qty + 1"))
            db.commit()
    with pytest.raises(AssertionError, match="ledger sum != counters"):
        S.check_all(rig, [a, b], "tampered counters", pgx=pgx)


def test_the_contract_sees_an_unpushed_event(pair, monkeypatch):
    rig, a, b, pgx = pair
    with a.sf() as db:
        db.execute(update(SyncOutbox).where(SyncOutbox.id == db.query(SyncOutbox.id).order_by(SyncOutbox.id.desc()).limit(1).scalar_subquery()).values(pushed_at=None))
        db.commit()
    monkeypatch.setattr(S, "settle", lambda *d, **k: None)               # do not let the agent push it again
    with pytest.raises(AssertionError, match="unpushed"):
        S.check_all(rig, [a, b], "unpushed event", pgx=pgx)


def test_the_contract_sees_an_event_the_server_lost(pair, monkeypatch):
    from sync_server.models import Event
    rig, a, b, pgx = pair
    with rig.engine.begin() as c:
        seq = c.execute(text("SELECT max(seq) FROM events")).scalar_one()
        c.execute(delete(Event).where(Event.seq == seq))
    monkeypatch.setattr(S, "settle", lambda *d, **k: None)
    with pytest.raises(AssertionError, match="server log != what the devices wrote"):
        S.check_all(rig, [a, b], "server lost an event", pgx=pgx)


def test_the_contract_sees_an_integrity_mismatch(pair, monkeypatch):
    """The cloud ledger is changed behind everyone's back (a movement of the server log edited), so every local check is fine but the integrity check must say mismatch."""
    from app.sync import ops
    rig, a, b, pgx = pair
    with rig.engine.connect() as c:
        row = c.execute(text("SELECT seq, payload FROM events WHERE event_type LIKE 'sale.%' ORDER BY seq DESC LIMIT 1")).first()
    assert row is not None
    # tamper the local ledger AND its counter on A so that A is internally consistent but differs from the cloud
    with a.sf() as db:
        from app.models.sync import InventoryMovement as M
        mid = db.query(M).order_by(M.id.desc()).first().id
        db.execute(text("UPDATE inventory_movements SET qty_delta = qty_delta - 1 WHERE id = :i"), {"i": mid})
        db.execute(text("UPDATE products SET stock_qty = stock_qty - 1 WHERE id = (SELECT product_id FROM inventory_movements WHERE id = :i)"), {"i": mid})
        db.commit()
    assert ops.integrity_check(a.agent)["state"] == "mismatch"
    with pytest.raises(AssertionError):
        S.check_all(rig, [a, b], "cloud and local ledger differ", pgx=pgx)


def _tamper_both(pair_, sql):
    rig, a, b, pgx = pair_
    for d in (a, b):
        with d.sf() as db:
            db.execute(text(sql))
            db.commit()


def test_the_contract_sees_a_wrong_batch_counter_with_the_independent_recomputation(pair):
    _tamper_both(pair, "UPDATE product_batches SET qty_remaining = qty_remaining + 1")
    rig, a, b, pgx = pair
    with pytest.raises(AssertionError, match=r"ledger sum != counters on \w+: \{"):
        S.check_all(rig, [a, b], "tampered batch counter", pgx=pgx)


def test_the_contract_sees_a_wrong_branch_stock_counter_with_the_independent_recomputation(pair):
    _tamper_both(pair, "UPDATE branch_stock SET qty = qty + 1")
    rig, a, b, pgx = pair
    with pytest.raises(AssertionError, match=r"ledger sum != counters on \w+: \{"):
        S.check_all(rig, [a, b], "tampered branch counter", pgx=pgx)


def test_the_contract_sees_an_integrity_verdict_that_is_not_match_when_everything_local_is_consistent(pair):
    """Ledger AND counters changed together on EVERY device (so the devices agree, ledger == counters, nothing unpushed, the server log is what they wrote): only the comparison with the
    cloud notices, and `check_all` must fail on it."""
    rig, a, b, pgx = pair
    for d in (a, b):
        with d.sf() as db:
            from app.models.sync import InventoryMovement as M
            from app.models.business import Product
            m = db.query(M).order_by(M.id.desc()).first()
            m.qty_delta -= 1
            db.get(Product, m.product_id).stock_qty -= 1
            if m.batch_id:
                db.execute(text("UPDATE product_batches SET qty_remaining = qty_remaining - 1 WHERE id = :i"), {"i": m.batch_id})
            if m.branch_id:
                db.execute(text("UPDATE branch_stock SET qty = qty - 1 WHERE product_id = :p AND branch_id = :b"), {"p": m.product_id, "b": m.branch_id})
            db.commit()
    with pytest.raises(AssertionError, match="integrity on"):
        S.check_all(rig, [a, b], "cloud differs, everything local consistent", pgx=pgx)
