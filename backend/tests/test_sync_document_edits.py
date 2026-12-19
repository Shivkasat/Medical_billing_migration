import json

from tests.test_sync_agent import rig, pgx, pg_cluster, hooks_on
from tests.sync_harness import sync_both
from app.models.business import Sale, SaleItem, Product
from app.models.sync import SyncOutbox, SyncConflict, SyncInbox, InventoryMovement
from app.sync.documents import snapshot, digest, _normal


def test_sequential_document_correction_uses_matching_business_baseline(rig):
    a, b = rig.mk('A'), rig.mk('B')
    pid = a.add_product('P')
    a.buy(pid, 20)
    sid = a.sell(pid, 3, 'BASELINE-1')
    sync_both(a, b)
    with a.sf() as db:
        row = db.get(Sale, sid)
        uid = row.sync_uuid
        source = snapshot(db, 'sales', uid, a.cid)
        row.customer_name = 'Updated'
        db.commit()
        event = db.query(SyncOutbox).filter_by(event_type='sale.corrected').order_by(SyncOutbox.id.desc()).first()
        payload = json.loads(event.payload)
        assert payload.get('v') == 3, payload
        assert payload['base_document_hash'] == digest(source, 'sales')
    with b.sf() as db:
        remote = snapshot(db, 'sales', uid, b.cid)
        assert remote is not None
    sync_both(a, b)
    with b.sf() as db:
        assert db.query(Sale).filter_by(sync_uuid=uid).one().customer_name == 'Updated'


def test_concurrent_document_edits_preserve_each_local_bill_and_record_conflict(rig):
    from app.core import branch_stock as bs
    a, b = rig.mk('A'), rig.mk('B')
    pid = a.add_product('P')
    a.buy(pid, 20)
    sid = a.sell(pid, 3, 'CONCURRENT-1', mode='due')
    sync_both(a, b)
    before = {}
    for desk, qty in ((a, 4), (b, 5)):
        with desk.sf() as db:
            sale = db.query(Sale).filter_by(invoice_no='CONCURRENT-1').one()
            line = db.query(SaleItem).filter_by(sale_id=sale.id).one()
            product = db.get(Product, line.product_id)
            bs.change(db, desk.cid, product, sale.branch_id, -(qty-line.quantity))
            line.quantity = qty
            line.total_price = 10 * qty
            sale.subtotal = sale.grand_total = 10 * qty
            db.commit()
            before[desk.name] = (product.stock_qty, db.query(InventoryMovement).count())
    sync_both(a, b)
    for desk, qty in ((a, 4), (b, 5)):
        with desk.sf() as db:
            assert db.query(SaleItem).one().quantity == qty
            assert db.query(SyncConflict).filter_by(resolution='document_edit_conflict').count() >= 1
            incoming = db.query(SyncInbox).filter_by(event_type='sale.corrected', status='conflict').one()
            assert json.loads(incoming.payload)['payload']['base_document']
            assert (db.query(Product).one().stock_qty, db.query(InventoryMovement).count()) == before[desk.name]
            from app.sync.ops import review_document, OpsError
            import pytest
            conflict = db.query(SyncConflict).filter_by(resolution='document_edit_conflict').first()
            review = review_document(db, conflict.id, desk.cid)
            assert review['current']['lines'][0]['quantity'] == qty
            assert review['incoming']['lines'][0]['quantity'] == (5 if qty == 4 else 4)
            with pytest.raises(OpsError):
                review_document(db, conflict.id, desk.cid + 999)
            from app.sync.ops import acknowledge_conflict
            from app.sync.status import status
            acknowledge_conflict(db, conflict.id, 'Owner')
            db.flush()
            assert status(db)['document_conflicts_pending'] >= 1


def test_purchase_correction_preserves_independent_collection_and_moves_stock_once(rig):
    from datetime import date
    from app.core import branch_stock as bs
    from app.models.business import PurchaseBill, Purchase, PurchasePayment
    a, b = rig.mk('A'), rig.mk('B')
    pid = a.add_product('P')
    with a.sf() as db:
        bill = PurchaseBill(client_id=a.cid, branch_id=a.main, invoice_no='PB-EDIT', bill_date=date.today(), total=50, amount_paid=0, status='due', payment_mode='Due')
        db.add(bill); db.flush()
        db.add(Purchase(client_id=a.cid, bill_id=bill.id, branch_id=a.main, product_id=pid, product_name='P', quantity=5, purchase_cost=10, date=date.today()))
        bs.change(db, a.cid, db.get(Product, pid), a.main, 5)
        db.commit()
        uid = bill.sync_uuid
    sync_both(a, b)
    with b.sf() as db:
        bill = db.query(PurchaseBill).filter_by(sync_uuid=uid).one()
        db.add(PurchasePayment(client_id=b.cid, bill_id=bill.id, amount=10, mode='Cash'))
        db.commit()
    sync_both(a, b)
    with a.sf() as db:
        bill = db.query(PurchaseBill).filter_by(sync_uuid=uid).one()
        row = db.query(Purchase).filter_by(bill_id=bill.id).one()
        row.quantity = 6
        bill.total = 60
        bs.change(db, a.cid, db.get(Product, row.product_id), bill.branch_id, 1)
        db.commit()
    sync_both(a, b)
    for desk in (a, b):
        with desk.sf() as db:
            assert db.query(Purchase).one().quantity == 6
            assert db.query(PurchaseBill).one().total == 60
            assert db.query(PurchasePayment).one().amount == 10
            assert db.query(Product).one().stock_qty == 6
