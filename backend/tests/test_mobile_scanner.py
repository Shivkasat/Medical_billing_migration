"""Comprehensive automated tests for Mediverse Mobile QR & Barcode Scanner."""
from __future__ import annotations

import asyncio
import os
import sys
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

# Configure test environment before importing app.*
BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

os.environ.setdefault("APP_ENV", "testing")
os.environ.setdefault("SECRET_KEY", "test-secret-key-for-mobile-scanner-suite-0123456789")
os.environ.setdefault("DATABASE_URL", "sqlite:///./test_scanner_suite.db")

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.main  # noqa: F401
from app.core import scanner_service as svc
from app.core.barcode_intel import parse_barcode
from app.core.scanner_ws import ScannerBroker
from app.database import Base
from app.models.branch import Branch, BranchStock
from app.models.business import Product, ProductBatch
from app.models.platform import Client, SubscriptionPlan
from app.models.scanner import ScannerBarcodeMapping, ScannerCounter, ScannerScanEvent
from app.models.tenant import Role, TenantUser


class BarcodeIntelTests(unittest.TestCase):
    def test_rejects_upi_and_urls_and_pairing(self):
        upi = parse_barcode("upi://pay?pa=pharmacy@okicici&pn=Mediverse&am=150")
        self.assertEqual(upi.classification, "upi_payment")

        url = parse_barcode("https://example.com/offer?ref=123")
        self.assertEqual(url.classification, "url")

        pair = parse_barcode("https://192.168.1.50:8000/mobile-scanner?session=abc123&token=tok999")
        self.assertEqual(pair.classification, "pairing_qr")

    def test_parses_gs1_datamatrix_and_digital_link(self):
        raw = "]d2010890123456789310BATCH42\x1d112501151727123121SER001"
        p = parse_barcode(raw)
        self.assertEqual(p.classification, "gs1_pharma")
        self.assertEqual(p.gtin, "08901234567893")
        self.assertIn("8901234567893", p.lookup_candidates)
        self.assertEqual(p.batch_no, "BATCH42")
        self.assertEqual(p.mfg_date, "2025-01-15")
        self.assertEqual(p.expiry_date, "2027-12-31")
        self.assertEqual(p.serial_no, "SER001")

        link = parse_barcode("https://id.gs1.org/01/08901234567893/10/LOT99/17/260600")
        self.assertEqual(link.classification, "gs1_pharma")
        self.assertEqual(link.batch_no, "LOT99")
        self.assertEqual(link.expiry_date, "2026-06-30")  # DD=00 -> last day of June

    def test_parses_standard_1d_barcodes(self):
        ean = parse_barcode("8901234567893")
        self.assertEqual(ean.classification, "product")
        self.assertEqual(ean.barcode_format, "EAN_13")


class ScannerServiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
        Base.metadata.create_all(cls.engine)
        cls.Session = sessionmaker(bind=cls.engine, autoflush=False, autocommit=False)

    def setUp(self):
        self.db = self.Session()
        # Clean all tables between tests
        for table in reversed(Base.metadata.sorted_tables):
            self.db.execute(table.delete())
        self.db.commit()

        plan = SubscriptionPlan(name="Pro", price_monthly=999.0, barcode_module=True, max_branches=5)
        self.db.add(plan)
        self.db.flush()

        self.client_a = Client(
            client_code="SHOPA",
            shop_name="Mediverse Shop A",
            owner_name="Owner A",
            mobile="9999999991",
            email="a@mediverse.test",
            plan_id=plan.id,
            subscription_expiry=datetime.now(timezone.utc) + timedelta(days=365),
            status="active",
        )
        self.client_b = Client(
            client_code="SHOPB",
            shop_name="Mediverse Shop B",
            owner_name="Owner B",
            mobile="9999999992",
            email="b@mediverse.test",
            plan_id=plan.id,
            subscription_expiry=datetime.now(timezone.utc) + timedelta(days=365),
            status="active",
        )
        self.db.add_all([self.client_a, self.client_b])
        self.db.flush()

        self.role_a = Role(client_id=self.client_a.id, name="Owner")
        self.db.add(self.role_a)
        self.db.flush()

        self.user_a = TenantUser(
            client_id=self.client_a.id,
            name="Owner A",
            username="ownera",
            password_hash="x",
            role_id=self.role_a.id,
            is_owner=True,
            status="active",
        )
        self.db.add(self.user_a)
        self.db.flush()

        self.branch_a1 = Branch(client_id=self.client_a.id, name="Main", code="MAIN", is_default=True, status="active")
        self.branch_a2 = Branch(client_id=self.client_a.id, name="City", code="CITY", is_default=False, status="active")
        self.db.add_all([self.branch_a1, self.branch_a2])
        self.db.flush()

        self.prod_para = Product(
            client_id=self.client_a.id,
            name="Paracetamol 650mg",
            barcode="8901234567893",
            purchase_price=15.0,
            selling_price=25.0,
            stock_qty=50,
            gst_percent=12.0,
        )
        self.prod_zero = Product(
            client_id=self.client_a.id,
            name="Out of Stock Syrup",
            barcode="8900000000001",
            purchase_price=40.0,
            selling_price=60.0,
            stock_qty=0,
            gst_percent=12.0,
        )
        self.prod_b = Product(
            client_id=self.client_b.id,
            name="Shop B Exclusive",
            barcode="8909999999999",
            purchase_price=10.0,
            selling_price=20.0,
            stock_qty=10,
        )
        self.db.add_all([self.prod_para, self.prod_zero, self.prod_b])
        self.db.flush()

        self.db.add_all([
            BranchStock(client_id=self.client_a.id, product_id=self.prod_para.id, branch_id=self.branch_a1.id, qty=30),
            BranchStock(client_id=self.client_a.id, product_id=self.prod_para.id, branch_id=self.branch_a2.id, qty=20),
            BranchStock(client_id=self.client_a.id, product_id=self.prod_zero.id, branch_id=self.branch_a1.id, qty=0),
        ])

        self.batch_old = ProductBatch(
            client_id=self.client_a.id,
            product_id=self.prod_para.id,
            branch_id=self.branch_a1.id,
            batch_no="B-FEFO-1",
            expiry_date=date.today() + timedelta(days=30),
            mrp=25.0,
            qty_received=10,
            qty_remaining=10,
        )
        self.batch_new = ProductBatch(
            client_id=self.client_a.id,
            product_id=self.prod_para.id,
            branch_id=self.branch_a1.id,
            batch_no="B-LATER-2",
            expiry_date=date.today() + timedelta(days=180),
            mrp=26.0,
            qty_received=20,
            qty_remaining=20,
        )
        self.db.add_all([self.batch_old, self.batch_new])
        self.db.commit()

    def tearDown(self):
        self.db.close()

    def test_pairing_lifecycle_and_revocation(self):
        pair = svc.create_pairing_session(
            self.db,
            client_id=self.client_a.id,
            branch_id=self.branch_a1.id,
            counter_id=None,
            user_id=self.user_a.id,
            module="retail_billing",
            connection_mode="wifi_lan",
            draft_token="draft-1",
            request_base_url="http://192.168.1.50:8000",
        )
        self.assertIn("session=", pair["pair_url"])
        self.assertEqual(len(pair["pairing_code"]), 6)

        # Invalid token rejected
        with self.assertRaises(ValueError):
            svc.connect_pairing_session(
                self.db,
                session_id=pair["session_id"],
                pairing_token="wrong-token",
                pairing_code=None,
                device_name="Phone",
            )

        # Valid token connects
        conn = svc.connect_pairing_session(
            self.db,
            session_id=pair["session_id"],
            pairing_token=pair["pairing_token"],
            pairing_code=None,
            device_name="Pixel 8",
        )
        device, sess = svc.verify_scanner_token(self.db, conn["scanner_token"])
        self.assertEqual(device.client_id, self.client_a.id)
        self.assertEqual(sess.id, pair["session_id"])

        # Re-using already paired session fails
        with self.assertRaises(ValueError):
            svc.connect_pairing_session(
                self.db,
                session_id=pair["session_id"],
                pairing_token=pair["pairing_token"],
                pairing_code=None,
                device_name="Second Phone",
            )

        # Revocation invalidates token immediately
        device.is_revoked = True
        self.db.flush()
        with self.assertRaises(ValueError):
            svc.verify_scanner_token(self.db, conn["scanner_token"])

    def test_expired_pairing_token_rejected(self):
        pair = svc.create_pairing_session(
            self.db,
            client_id=self.client_a.id,
            branch_id=self.branch_a1.id,
            counter_id=None,
            user_id=self.user_a.id,
            module="retail_billing",
            connection_mode="cloud",
            draft_token="d1",
            request_base_url="https://app.mediverse.test",
        )
        from app.models.scanner import ScannerPairingSession
        row = self.db.get(ScannerPairingSession, pair["session_id"])
        row.expires_at = datetime.now(timezone.utc) - timedelta(seconds=10)
        self.db.flush()
        with self.assertRaises(ValueError):
            svc.connect_pairing_session(
                self.db,
                session_id=None,
                pairing_token=None,
                pairing_code=pair["pairing_code"],
                device_name="iPhone",
            )

    def test_scan_resolution_fefo_idempotency_and_isolation(self):
        pair = svc.create_pairing_session(
            self.db,
            client_id=self.client_a.id,
            branch_id=self.branch_a1.id,
            counter_id=None,
            user_id=self.user_a.id,
            module="retail_billing",
            connection_mode="wifi_lan",
            draft_token="draft-abc",
            request_base_url="http://192.168.1.50:8000",
        )
        conn = svc.connect_pairing_session(
            self.db,
            session_id=None,
            pairing_token=None,
            pairing_code=pair["pairing_code"],
            device_name="Counter Phone",
        )

        # Known product -> FEFO picks B-FEFO-1
        res = svc.resolve_and_record_scan(
            self.db,
            client_id=self.client_a.id,
            session_id=conn["session_id"],
            device_id=conn["device_id"],
            branch_id=self.branch_a1.id,
            counter_id=conn["counter"]["id"],
            module="retail_billing",
            event_id="evt-1",
            raw_code="8901234567893",
            draft_token="draft-abc",
            expected_draft_token="draft-abc",
        )
        self.assertEqual(res["status"], "accepted")
        self.assertEqual(res["selected_batch"]["batch_no"], "B-FEFO-1")

        # Idempotent retry with same event_id does not duplicate
        replay = svc.resolve_and_record_scan(
            self.db,
            client_id=self.client_a.id,
            session_id=conn["session_id"],
            device_id=conn["device_id"],
            branch_id=self.branch_a1.id,
            counter_id=conn["counter"]["id"],
            module="retail_billing",
            event_id="evt-1",
            raw_code="8901234567893",
        )
        self.assertTrue(replay.get("idempotent_replay"))
        self.assertEqual(self.db.query(ScannerScanEvent).filter_by(session_id=conn["session_id"]).count(), 1)

        # Draft mismatch guard rejects delayed scan from old bill
        stale = svc.resolve_and_record_scan(
            self.db,
            client_id=self.client_a.id,
            session_id=conn["session_id"],
            device_id=conn["device_id"],
            branch_id=self.branch_a1.id,
            counter_id=conn["counter"]["id"],
            module="retail_billing",
            event_id="evt-stale",
            raw_code="8901234567893",
            draft_token="old-draft",
            expected_draft_token="new-draft",
        )
        self.assertEqual(stale["status"], "rejected")

        # Out of stock product
        oos = svc.resolve_and_record_scan(
            self.db,
            client_id=self.client_a.id,
            session_id=conn["session_id"],
            device_id=conn["device_id"],
            branch_id=self.branch_a1.id,
            counter_id=conn["counter"]["id"],
            module="retail_billing",
            event_id="evt-oos",
            raw_code="8900000000001",
        )
        self.assertEqual(oos["status"], "out_of_stock")

        # Cross-tenant barcode (belongs to Shop B) must NOT resolve in Shop A!
        cross = svc.resolve_and_record_scan(
            self.db,
            client_id=self.client_a.id,
            session_id=conn["session_id"],
            device_id=conn["device_id"],
            branch_id=self.branch_a1.id,
            counter_id=conn["counter"]["id"],
            module="retail_billing",
            event_id="evt-cross",
            raw_code="8909999999999",
        )
        self.assertEqual(cross["status"], "not_found")
        self.assertFalse(cross["found"])

        # UPI QR must be rejected
        upi = svc.resolve_and_record_scan(
            self.db,
            client_id=self.client_a.id,
            session_id=conn["session_id"],
            device_id=conn["device_id"],
            branch_id=self.branch_a1.id,
            counter_id=conn["counter"]["id"],
            module="retail_billing",
            event_id="evt-upi",
            raw_code="upi://pay?pa=test@upi",
        )
        self.assertEqual(upi["status"], "rejected")
        self.assertEqual(upi["classification"], "upi_payment")


class BrokerTests(unittest.IsolatedAsyncioTestCase):
    async def test_local_broker_routes_by_role(self):
        class FakeWs:
            def __init__(self):
                self.messages = []

            async def send_text(self, text: str):
                self.messages.append(text)

        b = ScannerBroker()
        desk = FakeWs()
        mob = FakeWs()
        await b.register("s1", "desktop", desk)
        await b.register("s1", "mobile", mob)
        await b.publish("s1", {"type": "scan.result", "id": 1}, target_role="desktop")
        self.assertEqual(len(desk.messages), 1)
        self.assertEqual(len(mob.messages), 0)
        await b.publish("s1", {"type": "scan.ack", "accepted": True}, target_role="mobile")
        self.assertEqual(len(mob.messages), 1)


if __name__ == "__main__":
    unittest.main()
