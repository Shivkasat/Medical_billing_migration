"""S5d volume run: a joiner with N documents of its own onboards into a store that already holds N. Skipped unless S5D_VOLUME=<N> (e.g. 50000).
Timings go to $S5D_EVIDENCE_DIR/volume.json (written after every phase, so a killed run still reports what completed). SQLite on both desktops and the sync server
(the real-PostgreSQL volume run is a separate, bigger job - NOT RUN)."""
from __future__ import annotations

import json
import os
import time
from datetime import date, datetime, timezone
from pathlib import Path

import pytest
from sqlalchemy import func

from tests.sync_harness import Desk, ServerRig
from tests.test_sync_s5d_onboarding import hooks_on, onboard, seed_offline  # noqa: F401
from sync_server.config import Limits
from app.core import branch_stock as bs
from app.models.business import Product, ProductBatch, Sale, SaleItem
from app.models.sync import InventoryMovement as M, SyncInbox, SyncOutbox

N = int(os.environ.get("S5D_VOLUME", "0") or 0)
pytestmark = pytest.mark.skipif(not N, reason="set S5D_VOLUME=50000 to run the volume test")
OUT = Path(os.environ.get("S5D_EVIDENCE_DIR", ".")) / "volume.json"
NAMES = 200


def note(key, value):
    cur = json.loads(OUT.read_text()) if OUT.exists() else {}
    cur[key] = value
    OUT.write_text(json.dumps(cur, indent=2))


def bulk(d: Desk, prefix: str, n: int):
    """n sales (one line each) in big transactions, ledger on, capture off (data made before sync existed)."""
    with d.sf() as db:
        prods = db.query(Product).filter(Product.client_id == d.cid).all()
        for i in range(n):
            prod = prods[i % len(prods)]
            total = round(prod.selling_price * 2, 2)
            s = Sale(client_id=d.cid, invoice_no=f"{prefix}-{i + 1:06d}", sale_date=datetime.now(timezone.utc), customer_name="Walk-in", branch_id=d.main, subtotal=total, discount=0,
                     discount_type="amount", discount_value=0, gst_percent=0, gst_amount=0, grand_total=total, payment_mode="Cash", payment_splits="[]", profit=1.0, status="paid", amount_paid=total)
            db.add(s)
            db.flush()
            db.add(SaleItem(client_id=d.cid, sale_id=s.id, product_id=prod.id, product_name=prod.name, quantity=2, unit_price=prod.selling_price, purchase_price=prod.purchase_price,
                            total_price=total, batch_no="B1"))
            bs.change(db, d.cid, prod, d.main, -2)
            if (i + 1) % 2000 == 0:
                db.commit()
        db.commit()


def test_a_joiner_with_n_documents_onboards_into_a_store_with_n(tmp_path, monkeypatch):
    monkeypatch.setenv("MEDVERSE_LEDGER", "1")
    monkeypatch.setenv("MEDVERSE_SYNC_NUMBERING", "1")
    rig = ServerRig(tmp_path, limits=Limits(rate_device_per_min=0, rate_tenant_per_min=0))
    note("n_documents_each", N)
    t = time.time()
    a, b = rig.mk_desk("A", tmp_path), rig.mk_desk("B", tmp_path)

    def seed(d):
        for i in range(NAMES):
            pid = d.add_product(f"Medicine {i:03d}", price=10 + i % 7, cost=5, barcode=f"89{i:05d}")
            d.buy(pid, N * 2 + 1000, "B1")
    monkeypatch.setenv("MEDVERSE_SYNC_CAPTURE", "0")
    seed(a)
    seed(b)
    bulk(a, "A", N)
    t_a = time.time()
    note("seed_A_seconds", round(t_a - t))
    bulk(b, "B", N)
    note("seed_B_seconds", round(time.time() - t_a))
    monkeypatch.setenv("MEDVERSE_SYNC_CAPTURE", "1")

    t = time.time()
    oa = onboard(a, tmp_path, None)
    assert oa.run() == "live"
    note("A_snapshot_seconds", round(time.time() - t))
    t = time.time()
    while True:
        r = a.agent.push_once()
        if not r["more"] or not r["ok"]:
            break
    note("A_push_all_seconds", round(time.time() - t))
    with a.sf() as db:
        note("A_outbox_events", db.query(SyncOutbox).count())

    t = time.time()
    ob = onboard(b, tmp_path, None)
    assert ob.run() == "merge_pending"
    note("B_hold_and_report_seconds", round(time.time() - t))
    with b.sf() as db:
        from app.sync import merge as MG
        rep = MG.describe(MG.current(db))["report"]
        note("report_summary", rep["summary"])
        note("report_documents", rep["documents"])
        note("held_events", db.query(SyncInbox).filter(SyncInbox.status == "merge_hold").count())
    ob.approve_merge("owner")
    t = time.time()
    assert ob.run() == "live"
    note("B_merge_apply_and_publish_seconds", round(time.time() - t))
    t = time.time()
    for _ in range(100000):
        r = b.agent.push_once()
        if not r["more"] or not r["ok"]:
            break
    note("B_push_all_seconds", round(time.time() - t))
    t = time.time()
    for _ in range(100000):
        r = a.agent.pull_once()
        if not r["more"] or not r["ok"]:
            break
    note("A_pull_B_history_seconds", round(time.time() - t))
    for d in (a, b):
        with d.sf() as db:
            assert db.query(Sale).count() == 2 * N, d.name
            ids = [x[0] for x in db.query(M.movement_uuid).all()]
            assert len(ids) == len(set(ids))
            stock = db.query(func.sum(Product.stock_qty)).scalar()
            led = db.query(func.sum(M.qty_delta)).scalar()
            assert int(stock) == int(led), "stock equals the merged ledger"
            note(f"{d.name}_final", {"sales": db.query(Sale).count(), "products": db.query(Product).count(), "stock": int(stock), "ledger": int(led)})
    note("completed", True)
