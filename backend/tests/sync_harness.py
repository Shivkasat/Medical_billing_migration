"""Test rig for the S5c agent: several desktop databases (SQLite or real PostgreSQL) + ONE real sync server (the sync-server project, imported here by path;
the desktop product itself never imports it) + an in-process transport. Everything the agent does is the real agent code."""
from __future__ import annotations

import json
import sys
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "sync-server"))

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, select  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402
from sync_server import migrate as server_migrate  # noqa: E402
from sync_server.config import Limits, Settings  # noqa: E402
from sync_server.db import make_engine as server_engine  # noqa: E402
from sync_server.keys import LocalSigner  # noqa: E402
from sync_server.main import create_app as create_server_app  # noqa: E402
from sync_server.models import Base as ServerBase  # noqa: E402
from sync_server.tokens import encode_ops_token, encode_sync_token  # noqa: E402

import app.main  # noqa: E402,F401  (imported first: app.core has import cycles that only resolve through the app entry point)
import app.models  # noqa: E402,F401
import app.sync.capture  # noqa: E402,F401  (registers the outbox hooks)
from app.core import branch_stock as bs  # noqa: E402
from app.core.provisioning import create_client_with_owner, default_trial_expiry  # noqa: E402
from app.database import Base  # noqa: E402
from app.models.branch import Branch  # noqa: E402
from app.models.business import Product, ProductBatch, Purchase, Sale, SaleItem, SalePayment  # noqa: E402
from app.models.platform import Client, SubscriptionPlan  # noqa: E402
from app.models.tenant import Permission  # noqa: E402
from app.sync.agent import Intervals, SyncAgent, TokenCache  # noqa: E402
from app.sync.transport import Reply, TransportError  # noqa: E402

TENANT = "CL-STORE0001"


class ServerRig:
    def __init__(self, tmp, pg=None, limits=None, device_keys_file=None, ops_keys_file=None, clock=None, attach=None):
        self.signer, self.ops_signer = LocalSigner("lic-rig-1"), LocalSigner("ops-rig-1")
        d = Path(tmp)
        (d / "device.json").write_text(json.dumps(self.signer.public_key_file_doc("licence")))
        (d / "ops.json").write_text(json.dumps(self.ops_signer.public_key_file_doc("sync-ops")))
        device_keys_file, ops_keys_file = device_keys_file or d / "device.json", ops_keys_file or d / "ops.json"
        self.pg, self.db_name = pg, None
        if pg is None:
            url = "sqlite://"
            self.engine = server_engine(url)
            ServerBase.metadata.create_all(self.engine)
        else:
            self.attached = attach is not None                       # S5f: reopen the server database of an earlier process (the SIGKILL tests): nothing is created or migrated
            self.db_name = attach or "srv_" + uuid.uuid4().hex[:10]
            url = pg.url(self.db_name)
            if not self.attached:
                pg.admin(f'CREATE DATABASE "{self.db_name}"')
                server_migrate.upgrade(url)
            self.engine = server_engine(url, lock_timeout_ms=20000, statement_timeout_ms=120000)
        self.app = create_server_app(Settings(env="test", database_url=url, device_keys_file=device_keys_file, ops_keys_file=ops_keys_file, limits=limits or Limits()), engine=self.engine, clock=clock)
        self.client = TestClient(self.app, raise_server_exceptions=False)

    def token(self, licence_device_id, tenant=TENANT, ttl=3600):
        now = datetime.now(timezone.utc)
        return encode_sync_token(self.signer, tenant_id=tenant, licence_device_id=str(licence_device_id), licence_id=str(uuid.uuid4()), licence_expires_at=now + timedelta(days=30),
                                 issued_at=now, ttl_seconds=ttl)

    def ops(self, role="owner"):
        return {"Authorization": "Bearer " + encode_ops_token(self.signer if False else self.ops_signer, sub="rig", role=role, issued_at=datetime.now(timezone.utc))}

    def mk_desk(self, name, tmp):
        d = Desk(self, name, tmp)
        self.__dict__.setdefault('_desks', []).append(d)
        return d

    def close(self):
        for d in self.__dict__.get('_desks', []):
            d.close()
        self.client.close()
        self.engine.dispose()
        if self.pg and self.db_name and not getattr(self, 'attached', False):
            try:
                self.pg.admin(f'DROP DATABASE IF EXISTS "{self.db_name}" WITH (FORCE)')
            except Exception:
                pass


class InProc:
    """Transport that talks to the in-process sync server. `fail_after_server` = the server processes the request but the answer is lost (a crash after the ack)."""

    def __init__(self, rig: ServerRig):
        self.rig, self.fail_after_server, self.down, self.calls = rig, 0, False, []

    def request(self, method, path, token, *, json_body=None, params=None):
        if self.down:
            raise TransportError("offline")
        self.calls.append((method, path))
        r = self.rig.client.request(method, path, json=json_body, params=params, headers={"Authorization": "Bearer " + token})
        if self.fail_after_server and path == "/v1/events/push":
            self.fail_after_server -= 1
            raise TransportError("connection lost after the server answered")
        try:
            body = r.json()
        except ValueError:
            body = None
        return Reply(r.status_code, body if isinstance(body, dict) else None)


class Desk:
    """One desktop: its own database, a sync agent, and business helpers that go through the ORM (so the ledger and the outbox hooks run like in the product)."""

    def __init__(self, rig: ServerRig, name: str, tmp, pg=None):
        self.rig, self.name = rig, name
        self.licence_device_id = uuid.uuid4()
        self.db_name = None
        if pg is None:
            self.engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
        else:
            self.db_name = f"dev_{name}_{uuid.uuid4().hex[:8]}"
            pg.admin(f'CREATE DATABASE "{self.db_name}"')
            self.engine = create_engine(pg.url(self.db_name), pool_pre_ping=True)
        self.pg = pg
        Base.metadata.create_all(self.engine)
        self.sf = sessionmaker(bind=self.engine, autoflush=True)
        with self.sf() as db:
            Permission.seed_defaults(db)
            plan = SubscriptionPlan(name="Plan", price_monthly=1, max_users=10, max_products=500, max_bills_per_month=1000, cloud_backup=True, advanced_reports=True,
                                    barcode_module=True, multi_user=True)
            db.add(plan)
            db.commit()
            c = create_client_with_owner(db, shop_name="Shree Medical", owner_name="Owner", mobile="9990000000", email=None, address=None, gst_number=None, plan_id=plan.id,
                                         subscription_expiry=default_trial_expiry(), username="owner", password="correct-horse-battery", is_trial=True,
                                         created_by_type="super_admin", created_by_id=1)
            db.get(Client, c.id).max_branches = 5
            db.commit()
            self.cid = c.id
            self.main = db.query(Branch).filter_by(client_id=c.id, is_default=True).one().id
        self.transport = InProc(rig)
        self.agent = SyncAgent(self.sf, self.transport, TokenCache(lambda: (rig.token(self.licence_device_id), 3600, "ok")), app_version="test", label=name)

    def close(self):
        self.engine.dispose()
        if self.pg and self.db_name:
            try:
                self.pg.admin(f'DROP DATABASE IF EXISTS "{self.db_name}" WITH (FORCE)')
            except Exception:
                pass

    # ----------------------------------------------------------------- business (ORM)
    def add_product(self, name="Paracetamol", price=10, cost=5, **kw) -> int:
        with self.sf() as db:
            p = Product(client_id=self.cid, name=name, selling_price=price, purchase_price=cost, stock_qty=0, **kw)
            db.add(p)
            db.commit()
            return p.id

    def buy(self, pid, qty, batch="B1", cost=4, branch=None, expiry=date(2030, 1, 1)) -> int:
        with self.sf() as db:
            prod = db.get(Product, pid)
            br = branch or self.main
            b = db.query(ProductBatch).filter_by(client_id=self.cid, product_id=pid, branch_id=br, batch_no=batch).first()
            if b is None:
                b = ProductBatch(client_id=self.cid, product_id=pid, branch_id=br, batch_no=batch, expiry_date=expiry, purchase_price=cost, qty_received=0, qty_remaining=0,
                                 received_date=date.today())
                db.add(b)
                db.flush()
            b.qty_received += qty
            b.qty_remaining += qty
            db.add(Purchase(client_id=self.cid, product_id=pid, product_name=prod.name, quantity=qty, purchase_cost=cost, batch_no=batch, expiry_date=expiry, batch_id=b.id, branch_id=br,
                            date=date.today()))
            bs.change(db, self.cid, prod, br, qty)
            db.commit()
            return b.id

    def sell(self, pid, qty, invoice_no, *, branch=None, mode="cash", pay_extra=None) -> int:
        """mode: cash (paid in full, no rows) | due | split (rows)."""
        with self.sf() as db:
            prod = db.get(Product, pid)
            br = branch or self.main
            total = round(prod.selling_price * qty, 2)
            sale = Sale(client_id=self.cid, invoice_no=invoice_no, sale_date=datetime.now(timezone.utc), customer_name="Asha", customer_phone="9000000001", branch_id=br, subtotal=total,
                        discount=0, discount_type="amount", discount_value=0, gst_percent=0, gst_amount=0, grand_total=total, payment_mode="Cash", payment_splits="[]",
                        profit=round(total - prod.purchase_price * qty, 2), status="due" if mode == "due" else "paid", amount_paid=0.0 if mode == "due" else total)
            db.add(sale)
            db.flush()
            batch = db.query(ProductBatch).filter(ProductBatch.client_id == self.cid, ProductBatch.product_id == pid, ProductBatch.branch_id == br, ProductBatch.qty_remaining >= qty).first()
            db.add(SaleItem(client_id=self.cid, sale_id=sale.id, product_id=pid, product_name=prod.name, quantity=qty, unit_price=prod.selling_price, purchase_price=prod.purchase_price,
                            total_price=total, batch_no=batch.batch_no if batch else None))
            if batch:
                batch.qty_remaining -= qty
            if mode == "split":
                db.add(SalePayment(client_id=self.cid, sale_id=sale.id, amount=total, mode="UPI", paid_at=datetime.now(timezone.utc)))
            bs.change(db, self.cid, prod, br, -qty)
            db.commit()
            return sale.id

    def bill(self, pid, qty, *, mode="cash", refund=False) -> tuple[int, str]:
        """A bill numbered by the REAL generator (core.billing.generate_invoice_no / generate_refund_no) under the shop's `clients` row lock, like POST /api/sales.
        -> (sale id, internal invoice key)."""
        from app.core import billing
        from app.core.tenancy import TenantScope
        with self.sf() as db:
            db.query(Client).filter_by(id=self.cid).with_for_update().one()
            t = TenantScope(db, self.cid)
            no = billing.generate_refund_no(t) if refund else billing.generate_invoice_no(t)
            db.commit()                                              # releases the lock; the sale itself is written by sell() right after (one device = one writer in the tests)
        sid = self.sell(pid, qty, no, mode=mode)
        return sid, no

    def pid(self, name) -> int:
        with self.sf() as db:
            return db.query(Product).filter_by(client_id=self.cid, name=name).one().id

    def edit_product(self, pid, **fields):
        with self.sf() as db:
            p = db.get(Product, pid)
            for k, v in fields.items():
                setattr(p, k, v)
            db.commit()

    def product(self, name) -> dict | None:
        with self.sf() as db:
            p = db.query(Product).filter_by(client_id=self.cid, name=name).first()
            return None if p is None else {"price": p.selling_price, "cost": p.purchase_price, "stock": p.stock_qty, "version": p.row_version, "barcode": p.barcode,
                                           "category": p.category, "uuid": str(p.sync_uuid)}

    def set_setting(self, key, value):
        from app.core.shop import set_setting
        from app.core.tenancy import TenantScope
        with self.sf() as db:
            set_setting(TenantScope(db, self.cid), key, value)
            db.commit()

    def setting(self, key):
        from app.core.shop import get_setting
        from app.core.tenancy import TenantScope
        with self.sf() as db:
            return get_setting(TenantScope(db, self.cid), key)

    def conflicts(self, resolution=None):
        from app.models.sync import SyncConflict
        with self.sf() as db:
            q = db.query(SyncConflict)
            if resolution:
                q = q.filter_by(resolution=resolution)
            return [(c.entity_type, c.field, c.local_value, c.remote_value, c.resolution) for c in q.order_by(SyncConflict.id)]

    def pay(self, sale_id, amount):
        with self.sf() as db:
            s = db.get(Sale, sale_id)
            db.add(SalePayment(client_id=self.cid, sale_id=sale_id, amount=amount, mode="Cash", paid_at=datetime.now(timezone.utc)))
            db.flush()
            tot = float(sum(p.amount for p in db.query(SalePayment).filter_by(sale_id=sale_id)))
            s.amount_paid = tot
            s.status = "paid" if tot >= s.grand_total else "partial"
            db.commit()

    # ----------------------------------------------------------------- reading
    def state(self) -> dict:
        """A canonical picture of the business data, comparable between devices (no integer ids, no device-specific values)."""
        from app.core import ledger
        from app.models.business import PurchaseBill
        from app.models.sync import InventoryMovement as M
        with self.sf() as db:
            names = {p.id: p.name for p in db.query(Product).all()}
            out = {
                "products": {p.name: (p.stock_qty, p.selling_price, p.purchase_price) for p in db.query(Product).all()},
                "batches": {(names[b.product_id], b.batch_no): (b.qty_received, b.qty_remaining) for b in db.query(ProductBatch).all()},
                "branch_stock": {(names[r.product_id], db.get(Branch, r.branch_id).code): r.qty for r in db.query(bs.BranchStock).all() if r.qty},
                "sales": {s.invoice_no: (s.grand_total, s.amount_paid, s.status, s.profit, s.customer_name, sorted((i.product_name, i.quantity, i.total_price) for i in s.items),
                                         sorted((p.amount, p.mode) for p in db.query(SalePayment).filter_by(sale_id=s.id))) for s in db.query(Sale).all()},
                "movements": sorted((str(m.movement_uuid), m.qty_delta, m.reason) for m in db.query(M).all()),
                "integrity": ledger.integrity(db, self.cid)["ok"],
            }
            return out

    def count(self, model) -> int:
        with self.sf() as db:
            return db.query(model).count()

    def outbox(self):
        from app.models.sync import SyncOutbox
        with self.sf() as db:
            return [(o.id, o.event_type, o.pushed_at is not None, o.attempts, o.last_error) for o in db.query(SyncOutbox).order_by(SyncOutbox.id)]


def sync_both(*desks, rounds=3):
    """Run full cycles on every desk, several rounds (what the loop would do over time)."""
    for _ in range(rounds):
        for d in desks:
            d.agent._cool_until = 0.0                          # S5d: the loop would have waited out the back-off; the harness does not wait
            d.agent.run_cycle()
