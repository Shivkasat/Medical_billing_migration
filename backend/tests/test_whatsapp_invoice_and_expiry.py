"""
Send-bill-on-WhatsApp (core/whatsapp_invoice.py) and the shop-configurable expiry report / dashboard window.

No network: wa.send_text is replaced. The 24 h rule, cost guards and tenant isolation are what matter here.
"""
import dataclasses
from datetime import date, datetime, timedelta, timezone

import pytest

from app.core import whatsapp as wa
from app.core import whatsapp_invoice as inv
from app.core.auth import hash_password
from app.models.business import Product, ProductBatch, Sale, SaleItem, SalePayment, Supplier
from app.models.tenant import AuditLog, Permission, Role, RolePermission, TenantUser
from app.models.whatsapp import WhatsAppConnection, WhatsAppMessage

PW = "correct-horse-battery"
PNID = "100000000000001"
CUSTOMER = "919876543210"


@pytest.fixture()
def sent(monkeypatch):
    cfg = dataclasses.replace(wa.settings, whatsapp_dry_run=False, whatsapp_default_country_code="91")
    monkeypatch.setattr(wa, "settings", cfg)
    out = []

    def fake_send(token, phone_number_id, to, body, reply_to=None):
        out.append({"token": token, "pnid": phone_number_id, "to": to, "body": body})
        return f"wamid.OUT{len(out)}"

    monkeypatch.setattr(wa, "send_text", fake_send)
    return out


def _login(c, username="ownerA", password=PW):
    assert c.post("/api/auth/login", json={"username": username, "password": password}).status_code == 200


def _connect(db, tenant, **kw):
    conn = WhatsAppConnection(client_id=tenant.id, phone_number_id=PNID, access_token_enc=wa.encrypt_token("TOK-ABCD"),
                              token_hint="ABCD", is_enabled=kw.pop("is_enabled", True), **kw)
    db.add(conn)
    db.commit()
    return conn


def _sale(db, tenant, phone="98765 43210", invoice_no="INV-1"):
    s = Sale(client_id=tenant.id, invoice_no=invoice_no, sale_date=datetime.now(timezone.utc), customer_name="Ravi",
             customer_phone=phone, subtotal=100, discount=10, discount_type="amount", discount_value=10,
             gst_percent=5, gst_amount=4.5, grand_total=94.5, payment_mode="Cash", status="due")
    db.add(s)
    db.flush()
    db.add(SaleItem(client_id=tenant.id, sale_id=s.id, product_name="Dolo 650", quantity=2, unit_price=50, total_price=100))
    db.add(SalePayment(client_id=tenant.id, sale_id=s.id, amount=40))
    db.commit()
    return s


def _customer_messaged(db, tenant, frm=CUSTOMER, hours_ago=1, wamid="wamid.IN1"):
    db.add(WhatsAppMessage(client_id=tenant.id, wa_message_id=wamid, direction="in", customer_wa_id=frm, body="hi",
                           outcome="help", created_at=datetime.now(timezone.utc) - timedelta(hours=hours_ago)))
    db.commit()


def _employee(db, tenant, codes, username="staff"):
    role = Role(client_id=tenant.id, name=f"R-{username}")
    db.add(role)
    db.flush()
    for code in codes:
        db.add(RolePermission(role_id=role.id, permission_id=db.query(Permission).filter_by(code=code).one().id))
    db.add(TenantUser(client_id=tenant.id, name="Staff", username=username, password_hash=hash_password("pw-12345678"), role_id=role.id))
    db.commit()


# ── phone numbers ───────────────────────────────────────────────────────────

def test_normalize_phone(sent):
    assert inv.normalize_phone("98765 43210") == "919876543210"
    assert inv.normalize_phone("+91 98765-43210") == "919876543210"
    assert inv.normalize_phone("098765 43210") == "919876543210"
    assert inv.normalize_phone("0091 9876543210") == "919876543210"
    assert inv.normalize_phone("+1 555 674 4946") == "15556744946"
    assert inv.normalize_phone("12345") is None and inv.normalize_phone("") is None and inv.normalize_phone(None) is None
    assert inv.normalize_phone("1" * 16) is None


# ── send a bill ─────────────────────────────────────────────────────────────

def test_bill_is_sent_inside_the_24h_window_and_logged(client, sent, db, make_tenant):
    tenant, _ = make_tenant()
    _connect(db, tenant)
    sale = _sale(db, tenant)
    _customer_messaged(db, tenant)
    _login(client)
    r = client.post(f"/api/whatsapp/send-invoice/{sale.id}")
    assert r.status_code == 200 and r.json()["sent"] is True and r.json()["reason"] == "sent"
    assert len(sent) == 1 and sent[0]["to"] == CUSTOMER and sent[0]["pnid"] == PNID and sent[0]["token"] == "TOK-ABCD"
    body = sent[0]["body"]
    assert "INV-1" in body and "Dolo 650 x2 = ₹100.00" in body and "*Grand Total: ₹94.50*" in body and "Balance due: ₹54.50" in body
    out = db.query(WhatsAppMessage).filter_by(direction="out", outcome="invoice").one()
    assert out.customer_wa_id == CUSTOMER and out.body.startswith("[Invoice INV-1]") and "Dolo" not in out.body   # no bill contents stored
    assert db.query(AuditLog).filter_by(action="billing.whatsapp_invoice").count() == 1


def test_no_message_from_customer_in_24h_means_no_send(client, sent, db, make_tenant):
    tenant, _ = make_tenant()
    _connect(db, tenant)
    sale = _sale(db, tenant)
    _login(client)
    r = client.post(f"/api/whatsapp/send-invoice/{sale.id}").json()
    assert r["sent"] is False and r["reason"] == "window_closed" and sent == []
    _customer_messaged(db, tenant, hours_ago=25)   # window already closed
    assert client.post(f"/api/whatsapp/send-invoice/{sale.id}").json()["reason"] == "window_closed" and sent == []


def test_other_customers_window_does_not_count(client, sent, db, make_tenant):
    tenant, _ = make_tenant()
    _connect(db, tenant)
    sale = _sale(db, tenant)
    _customer_messaged(db, tenant, frm="919000000000")
    _login(client)
    assert client.post(f"/api/whatsapp/send-invoice/{sale.id}").json()["reason"] == "window_closed" and sent == []


def test_double_click_sends_once(client, sent, db, make_tenant):
    tenant, _ = make_tenant()
    _connect(db, tenant)
    sale = _sale(db, tenant)
    _customer_messaged(db, tenant)
    _login(client)
    assert client.post(f"/api/whatsapp/send-invoice/{sale.id}").json()["sent"] is True
    second = client.post(f"/api/whatsapp/send-invoice/{sale.id}").json()
    assert second["sent"] is False and second["reason"] == "already_sent" and len(sent) == 1


def test_refusals_not_connected_no_phone_inactive_limit(client, sent, db, make_tenant):
    tenant, _ = make_tenant()
    sale = _sale(db, tenant)
    _login(client)
    assert client.post(f"/api/whatsapp/send-invoice/{sale.id}").json()["reason"] == "not_connected"
    conn = _connect(db, tenant, daily_reply_limit=1)
    _customer_messaged(db, tenant)
    nophone = _sale(db, tenant, phone="", invoice_no="INV-2")
    assert client.post(f"/api/whatsapp/send-invoice/{nophone.id}").json()["reason"] == "no_phone"
    # the shared daily cap (also used by the enquiry bot) stops the send
    db.add(WhatsAppMessage(client_id=tenant.id, wa_message_id="out:x", direction="out", customer_wa_id="919111111111", outcome="sent"))
    db.commit()
    assert client.post(f"/api/whatsapp/send-invoice/{sale.id}").json()["reason"] == "rate_limited" and sent == []
    conn.daily_reply_limit = 200
    tenant.status = "suspended"
    db.commit()
    assert client.post(f"/api/whatsapp/send-invoice/{sale.id}").status_code == 403   # suspended shops are read-only
    assert sent == []
    from app.core.tenancy import TenantScope   # and the module refuses on its own, should it ever be called directly
    assert inv.send_invoice(db, TenantScope(db, tenant.id), sale)["reason"] == "inactive" and sent == []


def test_meta_failure_is_reported_not_raised(client, sent, db, make_tenant, monkeypatch):
    tenant, _ = make_tenant()
    _connect(db, tenant)
    sale = _sale(db, tenant)
    _customer_messaged(db, tenant)

    def boom(*a, **k):
        raise wa.WhatsAppError("Meta: Authentication Error (code 190)")

    monkeypatch.setattr(wa, "send_text", boom)
    _login(client)
    r = client.post(f"/api/whatsapp/send-invoice/{sale.id}").json()
    assert r["sent"] is False and r["reason"] == "send_failed" and "190" in r["message"]
    assert db.query(WhatsAppMessage).filter_by(direction="out").count() == 0


def test_send_invoice_is_tenant_isolated_and_needs_permission(client, sent, db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    _connect(db, a)
    sale_b = _sale(db, b, invoice_no="B-1")
    _customer_messaged(db, a)
    _login(client, "ownerA")
    assert client.post(f"/api/whatsapp/send-invoice/{sale_b.id}").status_code == 404   # another shop's bill
    assert sent == []
    client.post("/api/auth/logout")
    _employee(db, a, ["billing.view"])
    _login(client, "staff", "pw-12345678")
    sale_a = _sale(db, a, invoice_no="A-1")
    r = client.post(f"/api/whatsapp/send-invoice/{sale_a.id}")
    assert r.status_code == 403 and "billing.whatsapp_invoice" in r.json()["error"]


def test_send_invoice_requires_login(client, sent, db, make_tenant):
    tenant, _ = make_tenant()
    sale = _sale(db, tenant)
    assert client.post(f"/api/whatsapp/send-invoice/{sale.id}").status_code in (401, 403)


# ── expiry report: shop-chosen windows ──────────────────────────────────────

def _expiry_setup(db, tenant):
    sup = Supplier(client_id=tenant.id, agency_name="Sharma Agency", mobile="9811111111")
    db.add(sup)
    db.flush()
    p = Product(client_id=tenant.id, name="Amoxicillin")
    db.add(p)
    db.commit()
    today = date.today()
    for no, delta, sid in [("EXP", -3, sup.id), ("D10", 10, sup.id), ("D45", 45, None), ("D120", 120, sup.id), ("D400", 400, sup.id)]:
        db.add(ProductBatch(client_id=tenant.id, product_id=p.id, batch_no=no, expiry_date=today + timedelta(days=delta),
                            qty_received=1, qty_remaining=1, purchase_price=2, supplier_id=sid))
    db.commit()
    return sup


def test_expiry_custom_window_any_number_of_days(client, db, make_tenant):
    tenant, _ = make_tenant()
    _expiry_setup(db, tenant)
    _login(client)
    nos = lambda q: [r["batch_no"] for r in client.get("/api/reports/expiring-stock" + q).json()["report"]]
    assert nos("") == ["EXP", "D10", "D45"]                     # default 90 unchanged
    assert nos("?days=7") == ["EXP"]
    assert nos("?days=45") == ["EXP", "D10", "D45"]             # boundary day included
    assert nos("?days=150") == ["EXP", "D10", "D45", "D120"]
    assert nos("?days=500") == ["EXP", "D10", "D45", "D120", "D400"]


def test_expiry_custom_colour_bands(client, db, make_tenant):
    tenant, _ = make_tenant()
    _expiry_setup(db, tenant)
    _login(client)
    default = {r["batch_no"]: r["status"] for r in client.get("/api/reports/expiring-stock?days=150").json()["report"]}
    assert default == {"EXP": "expired", "D10": "critical", "D45": "warning", "D120": "notice"}
    body = client.get("/api/reports/expiring-stock?days=150&critical_days=15&warning_days=100").json()
    assert {r["batch_no"]: r["status"] for r in body["report"]} == {"EXP": "expired", "D10": "critical", "D45": "warning", "D120": "notice"}
    assert body["critical_days"] == 15 and body["warning_days"] == 100
    body = client.get("/api/reports/expiring-stock?days=150&critical_days=60&warning_days=20").json()   # warning can never sit below critical
    assert body["warning_days"] == 60 and {r["batch_no"]: r["status"] for r in body["report"]}["D45"] == "critical"
    assert client.get("/api/reports/expiring-stock?critical_days=abc").status_code == 400


def test_expiry_supplier_and_expired_filters(client, db, make_tenant):
    tenant, _ = make_tenant()
    sup = _expiry_setup(db, tenant)
    _login(client)
    nos = lambda q: [r["batch_no"] for r in client.get("/api/reports/expiring-stock" + q).json()["report"]]
    assert nos(f"?days=150&supplier_id={sup.id}") == ["EXP", "D10", "D120"]
    assert nos("?days=150&supplier_id=none") == ["D45"]
    assert nos("?days=150&include_expired=0") == ["D10", "D45", "D120"]
    assert client.get("/api/reports/expiring-stock?supplier_id=x").status_code == 400
    assert nos("?days=150&supplier_id=999999") == []


def test_expiry_supplier_filter_cannot_cross_shops(client, db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    sup_b = _expiry_setup(db, b)
    _login(client, "ownerA")
    assert client.get(f"/api/reports/expiring-stock?days=500&supplier_id={sup_b.id}").json()["report"] == []


# ── dashboard window ────────────────────────────────────────────────────────

def test_dashboard_expiring_window_is_adjustable(client, db, make_tenant):
    tenant, _ = make_tenant()
    _expiry_setup(db, tenant)
    _login(client)
    d = client.get("/api/dashboard").json()
    assert d["expiry_days"] == 90 and d["expiring_soon_batch_count"] == 2 and d["expired_batch_count"] == 1
    assert client.get("/api/dashboard?expiry_days=15").json()["expiring_soon_batch_count"] == 1
    assert client.get("/api/dashboard?expiry_days=150").json()["expiring_soon_batch_count"] == 3
    junk = client.get("/api/dashboard?expiry_days=abc").json()
    assert junk["expiry_days"] == 90 and junk["expiring_soon_batch_count"] == 2
    assert client.get("/api/dashboard?expiry_days=99999").json()["expiry_days"] == 730
