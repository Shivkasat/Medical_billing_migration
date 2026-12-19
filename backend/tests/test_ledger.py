"""S5a: the inventory ledger reproduces the three stock counters after every kind of stock change, and the new schema is additive.
The ledger hooks are enabled with MEDVERSE_LEDGER=1 here (desktop modes enable them by themselves); cloud mode keeps them off."""
from __future__ import annotations

import dataclasses
import uuid
from pathlib import Path

import pytest
from sqlalchemy import func, text

from app.core import ledger
from app.models.branch import Branch, BranchStock
from app.models.business import Product, ProductBatch, Sale
from app.models.platform import Client
from app.models.sync import InventoryMovement as M

PW = "correct-horse-battery"
H = lambda branch: {"X-Branch-Id": str(branch)}


@pytest.fixture(autouse=True)
def ledger_on(monkeypatch):
    monkeypatch.setenv("MEDVERSE_LEDGER", "1")


def _login(c):
    assert c.post("/api/auth/login", json={"username": "ownerA", "password": PW}).status_code == 200


def _shop(client, db, make_tenant, branches=False):
    c, _ = make_tenant()
    db.get(Client, c.id).max_branches = 3
    db.commit()
    _login(client)
    main = db.query(Branch).filter_by(client_id=c.id, is_default=True).one().id
    civil = client.post("/api/branches", json={"name": "Civil Lines", "code": "CIV"}).json()["id"] if branches else None
    return c, main, civil


def _check(db, c, label=""):
    db.expire_all()
    r = ledger.integrity(db, c.id)
    assert r["ok"], (label, r)
    return r


def _product(client, db, c, name="Paracetamol", qty=0):
    p = Product(client_id=c.id, name=name, selling_price=10, purchase_price=5, stock_qty=qty)
    db.add(p); db.commit()
    return p


def _buy(client, p, qty, batch="B1", cost=4, expiry="2030-01-01", branch=None):
    r = client.post("/api/purchases", json={"product_id": p.id, "quantity": qty, "purchase_cost": cost, "batch_no": batch, "expiry_date": expiry}, headers=H(branch) if branch else {})
    assert r.status_code == 200, r.text
    return r.json()


def _sell(client, p, qty=1, branch=None):
    r = client.post("/api/sales", json={"items": [{"product_id": p.id, "quantity": qty}], "customer_name": "Asha", "customer_phone": "9000000001", "is_due": True}, headers=H(branch) if branch else {})
    assert r.status_code == 200, r.text
    return r.json()


# ═══════════════════════════ every stock-changing path keeps ledger == counters ═══════════════════════════
def test_purchase_sale_refund_each_write_movements_with_the_right_reason(client, db, make_tenant):
    c, main, _ = _shop(client, db, make_tenant)
    p = _product(client, db, c)
    _buy(client, p, 50)
    _check(db, c, "purchase")
    sale = _sell(client, p, 3)
    _check(db, c, "sale")
    item = db.query(Sale).filter_by(id=sale["sale_id"]).one().items[0]
    assert client.post(f"/api/sales/{sale['sale_id']}/refund", json={"items": [{"sale_item_id": item.id, "quantity": 2}], "reason": "x"}).status_code == 200
    _check(db, c, "refund")
    reasons = [(m.reason, m.qty_delta, m.source_type) for m in db.query(M).order_by(M.id).all()]
    assert ("purchase", 50, "purchase") in reasons and ("sale", -3, "sale") in reasons and ("refund", 2, "refund") in reasons
    assert db.get(Product, p.id).stock_qty == 49


def test_sale_and_purchase_documents_are_linked_by_their_sync_uuid(client, db, make_tenant):
    c, *_ = _shop(client, db, make_tenant)
    p = _product(client, db, c)
    _buy(client, p, 10)
    sale = _sell(client, p, 2)
    s = db.query(Sale).filter_by(id=sale["sale_id"]).one()
    mv = db.query(M).filter(M.reason == "sale").all()
    assert mv and all(m.source_uuid == s.sync_uuid for m in mv) and isinstance(s.sync_uuid, uuid.UUID)


def test_fefo_sale_across_batches_is_tracked_per_batch(client, db, make_tenant):
    c, *_ = _shop(client, db, make_tenant)
    p = _product(client, db, c)
    _buy(client, p, 5, "EARLY", expiry="2027-01-01")
    _buy(client, p, 5, "LATE", expiry="2030-01-01")
    _sell(client, p, 7)
    r = _check(db, c)
    left = {b.batch_no: b.qty_remaining for b in db.query(ProductBatch).filter_by(product_id=p.id)}
    assert left == {"EARLY": 0, "LATE": 3}
    per_batch = {bid: q for bid, q in db.query(M.batch_id, func.sum(M.qty_delta)).filter(M.product_id == p.id, M.batch_id.isnot(None)).group_by(M.batch_id)}
    assert sorted(per_batch.values()) == [0, 3] and r["checked"]["batches"] == 2


def test_product_created_with_opening_stock_and_direct_orm_edit(client, db, make_tenant):
    c, *_ = _shop(client, db, make_tenant)
    p = _product(client, db, c, qty=10)                                   # legacy path: stock_qty set directly, no branch row, no batch
    _check(db, c, "opening")
    assert db.query(func.sum(M.qty_delta)).filter(M.product_id == p.id).scalar() == 10
    p.stock_qty = 14                                                      # a direct edit of the shop total
    db.commit()
    _check(db, c, "direct edit")
    assert db.query(func.sum(M.qty_delta)).filter(M.product_id == p.id).scalar() == 14


def test_branch_stock_rows_created_lazily_do_not_double_count(client, db, make_tenant):
    c, main, civil = _shop(client, db, make_tenant, branches=True)
    p = _product(client, db, c, qty=10)
    _check(db, c, "before any branch row")
    assert client.post("/api/stock-transfers", json={"from_branch_id": main, "to_branch_id": civil, "product_id": p.id, "quantity": 4}).status_code == 200
    r = _check(db, c, "transfer")
    by_branch = {b: q for b, q in db.query(M.branch_id, func.sum(M.qty_delta)).filter(M.product_id == p.id).group_by(M.branch_id)}
    assert by_branch == {main: 6, civil: 4}
    assert any(m.reason == "transfer" for m in db.query(M).all())
    _sell(client, p, 2, branch=civil)
    _check(db, c, "sale in the second branch")


def test_purchase_return_sale_edit_purchase_edit_and_product_edit(client, db, make_tenant):
    c, main, _ = _shop(client, db, make_tenant)
    p = _product(client, db, c, name="Cetzine")
    bought = _buy(client, p, 20, "CZ1")
    batch = db.query(ProductBatch).filter_by(product_id=p.id).one()
    assert client.post("/api/purchase-returns", json={"batch_id": batch.id, "quantity": 3}).status_code in (200, 201)
    _check(db, c, "purchase return")
    assert any(m.reason == "purchase_return" for m in db.query(M).all())
    sale = _sell(client, p, 4)
    sid = sale["sale_id"]
    item = db.query(Sale).filter_by(id=sid).one().items[0]
    edit_token = client.get(f"/api/sales/{sid}").json()['sale']['edit_token']
    r = client.put(f"/api/sales/{sid}", json={"edit_token": edit_token, "items": [{"id": item.id, "product_id": p.id, "quantity": 6}]})
    assert r.status_code == 200, r.text
    _check(db, c, "sale edit")
    assert any(m.source_type == "sale_edit" for m in db.query(M).all())
    r = client.put(f"/api/products/{p.id}", json={"name": "Cetzine", "selling_price": 10, "stock_qty": db.get(Product, p.id).stock_qty + 5})
    assert r.status_code == 200, r.text
    _check(db, c, "stock edit")


def test_failed_request_leaves_no_movement(client, db, make_tenant):
    c, *_ = _shop(client, db, make_tenant)
    p = _product(client, db, c)
    _buy(client, p, 5)
    before = db.query(M).count()
    r = client.post("/api/sales", json={"items": [{"product_id": p.id, "quantity": 99}], "customer_name": "A", "customer_phone": "9000000001", "is_due": True})
    assert r.status_code >= 400
    assert db.query(M).count() == before
    _check(db, c)


# ═══════════════════════════ integrity check detects what bypasses the ORM ═══════════════════════════
def test_integrity_check_reports_a_raw_sql_bypass(client, db, make_tenant):
    c, *_ = _shop(client, db, make_tenant)
    p = _product(client, db, c)
    _buy(client, p, 10)
    _check(db, c)
    db.execute(text("UPDATE products SET stock_qty = stock_qty - 3 WHERE id = :i"), {"i": p.id})
    db.execute(text("UPDATE product_batches SET qty_remaining = qty_remaining - 3 WHERE product_id = :i"), {"i": p.id})
    db.commit()
    r = ledger.integrity(db, c.id)
    assert not r["ok"] and r["products"][0]["counter"] == 7 and r["products"][0]["ledger"] == 10 and r["batches"][0]["ledger"] == 10


def test_reconcile_opening_repairs_it_and_is_idempotent(client, db, make_tenant):
    c, *_ = _shop(client, db, make_tenant)
    p = _product(client, db, c)
    _buy(client, p, 10)
    for sql in ("UPDATE products SET stock_qty = 7 WHERE id = :i", "UPDATE product_batches SET qty_remaining = 7 WHERE product_id = :i",
                "UPDATE branch_stock SET qty = 7 WHERE product_id = :i"):
        db.execute(text(sql), {"i": p.id})
    db.commit()
    assert not ledger.integrity(db, c.id)["ok"]
    first = ledger.reconcile_opening(db.connection(), c.id)
    db.commit()
    assert sum(first.values()) >= 1
    _check(db, c, "after reconcile")
    again = ledger.reconcile_opening(db.connection(), c.id)
    assert sum(again.values()) == 0


def test_counters_that_disagree_with_each_other_stay_visible_after_reconcile(client, db, make_tenant):
    c, *_ = _shop(client, db, make_tenant)
    p = _product(client, db, c)
    _buy(client, p, 10)
    db.execute(text("UPDATE products SET stock_qty = 7 WHERE id = :i"), {"i": p.id})      # only the shop total: the branch row and the batch still say 10
    db.commit()
    ledger.reconcile_opening(db.connection(), c.id)
    db.commit()
    r = ledger.integrity(db, c.id)
    assert r["products"] == [] and r["branches"] and r["branches"][0]["counter"] == 10    # the product total now matches; the disagreement between counters is reported, not hidden


def test_one_request_writes_clean_rows_not_a_plus_minus_trail(client, db, make_tenant):
    c, *_ = _shop(client, db, make_tenant)
    p = _product(client, db, c)
    _buy(client, p, 50)
    rows = [(m.reason, m.batch_id is not None, m.qty_delta) for m in db.query(M).all()]
    assert sorted(rows) == [("purchase", True, 50)]


def test_reconcile_builds_the_opening_balance_for_a_database_that_never_had_a_ledger(client, db, make_tenant, monkeypatch):
    monkeypatch.delenv("MEDVERSE_LEDGER")                                # hooks off, like the cloud: counters change, no ledger
    c, *_ = _shop(client, db, make_tenant)
    p = _product(client, db, c, qty=25)
    _buy(client, p, 10, "OLD1")
    assert db.query(M).count() == 0
    monkeypatch.setenv("MEDVERSE_LEDGER", "1")
    out = ledger.reconcile_opening(db.connection())
    db.commit()
    _check(db, c, "opening balance")
    assert out["batch_rows"] >= 1 and {m.reason for m in db.query(M).all()} == {"opening"}


# ═══════════════════════════ cloud mode is untouched ═══════════════════════════
def test_ledger_is_off_in_cloud_mode(client, db, make_tenant, monkeypatch):
    monkeypatch.delenv("MEDVERSE_LEDGER")
    assert ledger.enabled() is False
    c, *_ = _shop(client, db, make_tenant)
    p = _product(client, db, c)
    _buy(client, p, 5)
    _sell(client, p, 1)
    assert db.query(M).count() == 0                                      # the cloud writes no movements and bumps no row_version
    assert db.get(Product, p.id).row_version == 1


def test_desktop_modes_enable_the_ledger(monkeypatch):
    monkeypatch.delenv("MEDVERSE_LEDGER", raising=False)
    for mode in ("single", "lan_server", "sync"):
        monkeypatch.setattr(ledger, "settings", dataclasses.replace(ledger.settings, deploy_mode=mode))
        assert ledger.enabled() is True


# ═══════════════════════════ schema: sync columns ═══════════════════════════
def test_every_synced_table_has_a_unique_sync_uuid_and_masters_have_versions(client, db, make_tenant):
    from app.database import Base
    from app.models import sync
    t = Base.metadata.tables
    for name in sync.SYNC_TABLES:
        cols = t[name].c
        assert "sync_uuid" in cols and not cols["sync_uuid"].nullable
        assert any(i.unique and [c.name for c in i.columns] == ["client_id", "sync_uuid"] for i in t[name].indexes), name
    for name in sync.SYNC_LEDGER_TABLES:
        assert "device_id" in t[name].c
    for name in sync.SYNC_MASTER_TABLES:
        assert "row_version" in t[name].c and "updated_at" in t[name].c
    assert "sync_uuid" not in t["shop_settings"].c                         # keyed by name, not synced by identity


def test_new_rows_get_distinct_sync_uuids_and_master_changes_bump_row_version(client, db, make_tenant):
    c, *_ = _shop(client, db, make_tenant)
    a, b = _product(client, db, c, "A"), _product(client, db, c, "B")
    assert a.sync_uuid != b.sync_uuid and a.row_version == 1
    a.name = "A renamed"
    db.commit()
    db.refresh(a)
    assert a.row_version == 2                                              # ledger on (desktop / MEDVERSE_LEDGER): bumped
    a.name = "A renamed"                                                   # no change: no bump
    db.commit()
    db.refresh(a)
    assert a.row_version == 2


def test_migration_0025_is_additive_and_pinned():
    src = (Path(__file__).resolve().parents[1] / "alembic" / "versions" / "0025_sync_preparation.py").read_text(encoding="utf-8")
    assert "down_revision: Union[str, None] = '0024'" in src and src.count("op.create_table(") == 8
    assert "drop_column" not in src.split("def downgrade")[0] and "op.drop_table" not in src.split("def downgrade")[0]
    assert "reconcile_opening" in src and "SET sync_uuid = gen_random_uuid()" in src
