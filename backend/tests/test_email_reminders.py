"""
Email invoices + payment reminders (core/email_provider, core/email_render, core/outstanding, core/reminders,
routers/notifications). No network: the provider's `send` is replaced; the SAFE-MODE test uses the real guard (it raises before
any network call). The worker pass is called directly: reminders.tick(SessionLocal, now=..., sleep=no-op).
"""
import base64
import dataclasses
import hashlib
import hmac
import time
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from urllib.parse import parse_qs, urlsplit

import pytest
from cryptography.fernet import Fernet

from app.core import email_provider as ep
from app.core import reminders as rem
from app.core.auth import hash_password
from app.core.outstanding import outstanding_by_phone
from app.core.tenancy import TenantScope
from app.database import SessionLocal
from app.models.business import Sale, SaleItem, SalePayment
from app.models.gmail import GmailConnection
from app.models.notifications import (
    CustomerContact, NotificationLog, ReminderCampaign, ReminderRecipient, ReminderRule, ReminderSettings,
)
from app.models.tenant import Permission, Role, RolePermission, TenantUser
from app.routers import notifications as nr

PW = "correct-horse-battery"
WHSEC = "whsec_" + base64.b64encode(b"unit-test-secret").decode()
NOW = datetime(2026, 10, 20, 6, 30, tzinfo=timezone.utc)   # 12:00 in Asia/Kolkata


@pytest.fixture()
def mail(monkeypatch):
    """Email 'live' (no allow-list), provider replaced. `mail.calls` = what would have been sent; `mail.fail` = exception to raise."""
    cfg = dataclasses.replace(ep.settings, env="production", email_enabled=True, resend_api_key="k", email_from_address="shop@example.com",
                              email_from_name="Shop", email_test_recipients=(), email_dry_run=False, resend_webhook_secret=WHSEC,
                              email_bulk_confirm_threshold=25, email_max_attempts=3)
    for mod in (ep, rem, nr):
        monkeypatch.setattr(mod, "settings", cfg)

    class M:
        calls: list = []
        fail = None
        cfg_ = cfg
    m = M()
    m.calls = []

    def fake_send(msg):
        if m.fail:
            raise m.fail
        m.calls.append(msg)
        return f"re_{len(m.calls)}"
    monkeypatch.setattr(ep, "send", fake_send)
    return m


def _login(c, username="ownerA"):
    assert c.post("/api/auth/login", json={"username": username, "password": PW}).status_code == 200


def _sale(db, tenant, phone="9876500001", name="Ravi", total=1000.0, paid=0.0, days_ago=10, invoice_no=None):
    n = db.query(Sale).count() + 1
    s = Sale(client_id=tenant.id, invoice_no=invoice_no or f"INV-T-{n}", sale_date=NOW - timedelta(days=days_ago), customer_name=name,
             customer_phone=phone, subtotal=total, grand_total=total, amount_paid=paid, status="partial" if paid else "due")
    db.add(s)
    db.flush()
    db.add(SaleItem(client_id=tenant.id, sale_id=s.id, product_name="Dolo 650", quantity=1, unit_price=total, total_price=total))
    if paid:
        db.add(SalePayment(client_id=tenant.id, sale_id=s.id, amount=paid))
    db.commit()
    return s


def _email(db, tenant, phone, email="cust@example.com"):
    db.add(CustomerContact(client_id=tenant.id, phone=phone, email=email, email_opt_out=False))
    db.commit()


def _worker(now=NOW):
    return rem.tick(SessionLocal, now=now, sleep=lambda s: None)


def _campaign(c, phones, key="key-12345678", **extra):
    body = {"audience": "selected", "phones": phones, "channels": {"email": True}, "idempotency_key": key, **extra}
    return c.post("/api/reminders/campaigns", json=body)


# ── outstanding balance ─────────────────────────────────────────────────────
def test_outstanding_uses_partial_payments_and_drops_fully_paid(db, make_tenant):
    a, _ = make_tenant()
    s = _sale(db, a, total=1000, paid=400)
    t = TenantScope(db, a.id)
    got = outstanding_by_phone(t, NOW.date(), timezone.utc)
    assert got["9876500001"].total == 600.0
    db.add(SalePayment(client_id=a.id, sale_id=s.id, amount=600))
    s.amount_paid = 1000
    db.commit()
    assert outstanding_by_phone(t, NOW.date(), timezone.utc) == {}


def test_outstanding_paid_sale_without_payment_rows_is_not_due(db, make_tenant):
    a, _ = make_tenant()
    s = _sale(db, a, total=500)
    s.amount_paid = 500          # a normal cash bill: amount_paid = total, no sale_payments rows
    db.commit()
    assert outstanding_by_phone(TenantScope(db, a.id), NOW.date(), timezone.utc) == {}


def test_quiet_hours_and_timezone():
    rs = ReminderSettings(timezone="Asia/Kolkata", quiet_start="21:00", quiet_end="09:00")
    assert rem.in_quiet_hours(rs, datetime(2026, 10, 20, 16, 0, tzinfo=timezone.utc))      # 21:30 IST
    assert rem.in_quiet_hours(rs, datetime(2026, 10, 20, 2, 0, tzinfo=timezone.utc))       # 07:30 IST
    assert not rem.in_quiet_hours(rs, NOW)                                                  # 12:00 IST
    assert rem.quiet_end_utc(rs, datetime(2026, 10, 20, 16, 0, tzinfo=timezone.utc)).astimezone(ZoneInfo("Asia/Kolkata")).hour == 9


# ── invoice email ───────────────────────────────────────────────────────────
def test_send_invoice_email_attaches_pdf_and_logs(client, db, make_tenant, mail):
    a, _ = make_tenant()
    s = _sale(db, a, total=1000, paid=400)
    _login(client)
    r = client.post(f"/api/email/send-invoice/{s.id}", json={"to": "Cust@Example.com"}).json()
    assert r["sent"] is True and r["status"] == "sent"
    msg = mail.calls[0]
    assert msg.to == "cust@example.com" and msg.attachments[0].content[:4] == b"%PDF" and s.invoice_no in msg.subject
    assert "600.00" in msg.html                                   # outstanding on the bill
    log = db.query(NotificationLog).one()
    assert log.status == "sent" and log.provider_message_id == "re_1" and log.kind == "invoice"


def test_gmail_authorization_is_tenant_bound_and_queues_invoice_once(client, db, make_tenant, mail, monkeypatch):
    a, _ = make_tenant()
    make_tenant("Shop B", "ownerB")
    sale = _sale(db, a)
    cipher = Fernet(Fernet.generate_key())
    cfg = ("web-client", "web-secret", "https://example.test/api/email/gmail/callback", cipher)
    monkeypatch.setattr(nr.gmail, "oauth_config", lambda: cfg)
    monkeypatch.setattr(nr.gmail, "exchange", lambda config, code, verifier: ("google-subject", "shop@example.com", "test-refresh-token"))
    _login(client)
    begin = client.post("/api/email/gmail/connect")
    assert begin.status_code == 200
    params = parse_qs(urlsplit(begin.json()["url"]).query)
    assert params["code_challenge_method"] == ["S256"] and nr.gmail.SEND_SCOPE in params["scope"][0]
    callback = {"state": params["state"][0], "code": "code"}
    _login(client, "ownerB")
    assert client.get("/api/email/gmail/callback", params=callback).status_code == 400
    _login(client)
    assert client.get("/api/email/gmail/callback", params=callback, follow_redirects=False).status_code == 303
    assert client.get("/api/email/gmail/callback", params=callback).status_code == 400
    row = db.get(GmailConnection, a.id)
    assert row.address == "shop@example.com"
    assert row.refresh_ciphertext != "test-refresh-token" and cipher.decrypt(row.refresh_ciphertext.encode()) == b"test-refresh-token"
    status = client.get("/api/email/gmail").json()
    assert status["connected"] and status["daily_limit"] == 400 and "test-refresh-token" not in str(status)
    path = f"/api/email/send-invoice/{sale.id}"
    assert client.post(path, json={"to": "customer@example.com"}).json()["status"] == "queued"
    assert client.post(path, json={"to": "customer@example.com"}).json()["status"] == "skipped"
    assert db.query(NotificationLog).filter_by(sale_id=sale.id).count() == 1
    assert not mail.calls


def test_gmail_exchange_checks_granted_scope_and_verified_identity(monkeypatch):
    cfg = ("web-client", "web-secret", "https://example.test/api/email/gmail/callback", Fernet(Fernet.generate_key()))
    calls = []

    def fake_request(url, **kwargs):
        calls.append((url, kwargs))
        if url == nr.gmail.TOKEN_URL:
            return {"access_token": "test-access", "refresh_token": "test-refresh", "scope": f"openid email {nr.gmail.SEND_SCOPE}"}
        return {"sub": "account-id", "email": "Owner@Example.com", "email_verified": True}

    monkeypatch.setattr(nr.gmail, "_request", fake_request)
    assert nr.gmail.exchange(cfg, "authorization-code", "verifier") == ("account-id", "owner@example.com", "test-refresh")
    assert calls[0][1]["form"]["code_verifier"] == "verifier"
    assert calls[1] == (nr.gmail.USERINFO_URL, {"bearer": "test-access"})

    monkeypatch.setattr(nr.gmail, "_request", lambda *args, **kwargs: {"access_token": "token", "refresh_token": "refresh", "scope": "email"})
    with pytest.raises(ep.EmailError, match="offline Gmail sending access"):
        nr.gmail.exchange(cfg, "authorization-code", "verifier")


def test_gmail_automatic_invoice_uses_saved_address_and_respects_opt_out(db, make_tenant, mail, monkeypatch):
    from app.core import gmail_invoices

    tenant, _ = make_tenant()
    sale = _sale(db, tenant)
    monkeypatch.setattr(gmail_invoices, "settings", mail.cfg_)
    monkeypatch.setattr(nr.gmail, "oauth_config", lambda: object())
    db.add(GmailConnection(client_id=tenant.id, subject="account-id", address="shop@example.com",
                           refresh_ciphertext="encrypted", connected_at=NOW, auto_invoice=True))
    contact = CustomerContact(client_id=tenant.id, phone=sale.customer_phone, email="buyer@example.com", email_opt_out=True)
    db.add(contact)
    db.commit()
    gmail_invoices.queue_automatic_invoice(tenant.id, sale.id)
    assert db.query(NotificationLog).count() == 0
    contact.email_opt_out = False
    db.commit()
    gmail_invoices.queue_automatic_invoice(tenant.id, sale.id)
    gmail_invoices.queue_automatic_invoice(tenant.id, sale.id)
    job = db.query(NotificationLog).one()
    assert (job.to_address, job.status, job.gmail_source) == ("buyer@example.com", "queued", "automatic")
    assert not mail.calls


def test_invoice_email_invalid_address_does_not_call_provider(client, db, make_tenant, mail):
    a, _ = make_tenant()
    s = _sale(db, a)
    _login(client)
    r = client.post(f"/api/email/send-invoice/{s.id}", json={"to": "not-an-email"}).json()
    assert r["sent"] is False and r["reason"] == "no_valid_email" and mail.calls == []


def test_invoice_email_provider_failure_is_failed_not_sent_and_retry_works(client, db, make_tenant, mail):
    a, _ = make_tenant()
    s = _sale(db, a)
    _login(client)
    mail.fail = ep.EmailError("provider down", transient=True)
    r = client.post(f"/api/email/send-invoice/{s.id}", json={"to": "c@example.com"})
    assert r.status_code == 200 and r.json()["sent"] is False and r.json()["status"] == "failed"      # bill flow never blocked
    log = db.query(NotificationLog).one()
    assert log.status == "failed" and log.error == "provider down"
    mail.fail = None
    ok = client.post(f"/api/notifications/{log.id}/retry").json()
    assert ok["sent"] is True
    db.expire_all()
    assert db.query(NotificationLog).count() == 1 and db.query(NotificationLog).one().status == "sent"


def test_invoice_email_double_click_guard(client, db, make_tenant, mail):
    a, _ = make_tenant()
    s = _sale(db, a)
    _login(client)
    assert client.post(f"/api/email/send-invoice/{s.id}", json={"to": "c@example.com"}).json()["sent"] is True
    again = client.post(f"/api/email/send-invoice/{s.id}", json={"to": "c@example.com"}).json()
    assert again["sent"] is False and again["reason"] == "already_sent" and len(mail.calls) == 1


def test_safe_mode_blocks_real_customers(client, db, make_tenant, monkeypatch):
    cfg = dataclasses.replace(ep.settings, env="development", email_enabled=True, resend_api_key="k", email_from_address="s@example.com",
                              email_test_recipients=("me@example.com",), email_dry_run=False)
    for mod in (ep, nr, rem):
        monkeypatch.setattr(mod, "settings", cfg)
    a, _ = make_tenant()
    s = _sale(db, a)
    _login(client)
    r = client.post(f"/api/email/send-invoice/{s.id}", json={"to": "real.customer@gmail.com"}).json()    # real ep.send: guard raises before any network
    assert r["sent"] is False and r["status"] == "skipped" and db.query(NotificationLog).one().status == "skipped"


def test_invoice_email_is_tenant_scoped(client, db, make_tenant, mail):
    a, _ = make_tenant()
    b, _ = make_tenant("Shop B", "ownerB")
    s = _sale(db, b)
    _login(client, "ownerA")
    assert client.post(f"/api/email/send-invoice/{s.id}", json={"to": "c@example.com"}).status_code == 404
    assert client.get(f"/api/email/invoice-context/{s.id}").status_code == 404


def test_notification_permission_required(client, db, make_tenant, mail):
    a, _ = make_tenant()
    role = Role(client_id=a.id, name="Nobody")
    db.add(role)
    db.flush()
    db.add(TenantUser(client_id=a.id, name="S", username="staff", password_hash=hash_password("pw-12345678"), role_id=role.id))
    db.commit()
    assert client.post("/api/auth/login", json={"username": "staff", "password": "pw-12345678"}).status_code == 200
    assert client.get("/api/reminders/customers").status_code == 403
    assert client.post("/api/email/send-invoice/1", json={}).status_code == 403


# ── campaigns ───────────────────────────────────────────────────────────────
def test_selected_campaign_sends_skips_paid_and_missing_email(client, db, make_tenant, mail):
    a, _ = make_tenant()
    _sale(db, a, phone="111", name="Has Email", total=800, paid=300)
    _sale(db, a, phone="222", name="No Email", total=500)
    s3 = _sale(db, a, phone="333", name="Paid Up", total=400)
    s3.amount_paid = 400
    db.commit()
    _email(db, a, "111")
    _email(db, a, "333")
    _login(client)
    r = _campaign(client, ["111", "222", "333"])
    assert r.status_code == 200 and r.json()["campaign"]["status"] == "queued"
    _worker()
    db.expire_all()
    by = {x.customer_phone: x for x in db.query(ReminderRecipient).all()}
    assert by["111"].status == "sent" and by["222"].skip_reason == "no_valid_email" and by["333"].skip_reason == "paid_in_full"
    assert len(mail.calls) == 1 and "500.00" in mail.calls[0].html and "Payment Reminder" in mail.calls[0].subject
    assert db.query(ReminderCampaign).one().status == "completed"


def test_duplicate_campaign_key_creates_one_campaign(client, db, make_tenant, mail):
    a, _ = make_tenant()
    _sale(db, a, phone="111")
    _login(client)
    first, second = _campaign(client, ["111"]), _campaign(client, ["111"])
    assert first.json()["duplicate"] is False and second.json()["duplicate"] is True
    assert db.query(ReminderCampaign).count() == 1 and db.query(ReminderRecipient).count() == 1


def test_large_send_needs_confirmation(client, db, make_tenant, mail, monkeypatch):
    for mod in (rem, nr):
        monkeypatch.setattr(mod, "settings", dataclasses.replace(mail.cfg_, email_bulk_confirm_threshold=1))
    a, _ = make_tenant()
    _sale(db, a, phone="111")
    _sale(db, a, phone="222")
    _login(client)
    assert _campaign(client, ["111", "222"], key="key-large-0001").status_code == 409
    assert _campaign(client, ["111", "222"], key="key-large-0002", confirm_large=True).status_code == 200


def test_scheduled_campaign_skips_customer_who_paid_before_execution(client, db, make_tenant, mail):
    a, _ = make_tenant()
    s = _sale(db, a, phone="111", total=700)
    _email(db, a, "111")
    _login(client)
    when = (datetime.now(timezone.utc) + timedelta(hours=3)).isoformat()
    r = _campaign(client, ["111"], schedule_at=when)
    assert r.json()["campaign"]["status"] == "scheduled"
    _worker(datetime.now(timezone.utc))                       # too early: nothing happens
    assert mail.calls == []
    client.post(f"/api/sales/{s.id}/payments", json={"amount": 700, "mode": "Cash"})
    _worker(datetime.now(timezone.utc) + timedelta(hours=4))
    db.expire_all()
    assert mail.calls == [] and db.query(ReminderRecipient).one().skip_reason == "paid_in_full"


def test_all_customers_audience_is_resolved_when_it_runs(client, db, make_tenant, mail):
    a, _ = make_tenant()
    _sale(db, a, phone="111")
    _email(db, a, "111")
    _login(client)
    when = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
    client.post("/api/reminders/campaigns", json={"audience": "all", "channels": {"email": True}, "idempotency_key": "all-key-0001", "schedule_at": when})
    _sale(db, a, phone="444", name="Late", total=300)         # becomes outstanding AFTER scheduling
    _email(db, a, "444")
    _worker(datetime.now(timezone.utc) + timedelta(hours=2))
    assert sorted(m.to for m in mail.calls) == ["cust@example.com", "cust@example.com"]


def test_transient_failure_backs_off_then_manual_retry_after_permanent_failure(client, db, make_tenant, mail):
    a, _ = make_tenant()
    _sale(db, a, phone="111")
    _email(db, a, "111")
    _login(client)
    _campaign(client, ["111"])
    mail.fail = ep.EmailError("rate limited", transient=True, status=429)
    _worker()
    db.expire_all()
    r = db.query(ReminderRecipient).one()
    assert r.status == "pending" and r.attempts == 1 and r.next_attempt_at is not None
    _worker(NOW + timedelta(hours=2))
    _worker(NOW + timedelta(hours=4))                          # 3rd attempt = EMAIL_MAX_ATTEMPTS -> dead letter
    db.expire_all()
    r = db.query(ReminderRecipient).one()
    assert r.status == "failed" and r.attempts == 3
    mail.fail = None
    assert client.post(f"/api/reminders/recipients/{r.id}/retry").status_code == 200
    _worker(NOW + timedelta(hours=5))
    db.expire_all()
    assert db.query(ReminderRecipient).one().status == "sent" and len(mail.calls) == 1


def test_opted_out_customer_is_skipped(client, db, make_tenant, mail):
    a, _ = make_tenant()
    _sale(db, a, phone="111")
    _email(db, a, "111")
    db.query(CustomerContact).one().email_opt_out = True
    db.commit()
    _login(client)
    _campaign(client, ["111"])
    _worker()
    db.expire_all()
    assert mail.calls == [] and db.query(ReminderRecipient).one().skip_reason == "opted_out"


def test_cancel_campaign_skips_pending(client, db, make_tenant, mail):
    a, _ = make_tenant()
    _sale(db, a, phone="111")
    _email(db, a, "111")
    _login(client)
    cid = _campaign(client, ["111"]).json()["campaign"]["id"]
    assert client.post(f"/api/reminders/campaigns/{cid}/cancel").json()["campaign"]["status"] == "cancelled"
    _worker()
    assert mail.calls == []


def test_campaign_and_customers_are_tenant_scoped(client, db, make_tenant, mail):
    a, _ = make_tenant()
    b, _ = make_tenant("Shop B", "ownerB")
    _sale(db, b, phone="999")
    _email(db, b, "999")
    _login(client, "ownerA")
    assert client.get("/api/reminders/customers").json()["total"] == 0
    cid_b = rem.create_campaign(TenantScope(db, b.id), rem.get_settings(TenantScope(db, b.id)), NOW, user_id=None, name="B", audience="selected",
                                phones=["999"], email=True, whatsapp=False, schedule_at=None, as_draft=False, templates={}, attach_invoices=False,
                                key="b-key-00001", force=False, confirm_large=True)[0].id
    db.commit()
    assert client.get(f"/api/reminders/campaigns/{cid_b}").status_code == 404
    assert client.post(f"/api/reminders/campaigns/{cid_b}/cancel").status_code == 404
    # a phone that only exists in shop B is simply not outstanding for shop A
    assert _campaign(client, ["999"], key="a-key-00001").status_code == 400


# ── automation ──────────────────────────────────────────────────────────────
def test_automation_rule_runs_once_per_day(client, db, make_tenant, mail):
    a, _ = make_tenant()
    _sale(db, a, phone="111", days_ago=3)
    _email(db, a, "111")
    _login(client)
    assert client.put("/api/reminders/settings", json={"automation_on": True, "send_time": "10:00"}).status_code == 200
    assert client.post("/api/reminders/rules", json={"name": "3 days overdue", "trigger": "after_due", "offset_days": 3, "channel": "email"}).status_code == 200
    _worker()
    _worker()                                                  # same shop-local day: no second campaign / email
    db.expire_all()
    assert db.query(ReminderCampaign).filter_by(kind="automation").count() == 1 and len(mail.calls) == 1


def test_automation_respects_quiet_hours_and_min_gap(client, db, make_tenant, mail):
    a, _ = make_tenant()
    _sale(db, a, phone="111", days_ago=3)
    _email(db, a, "111")
    _login(client)
    client.put("/api/reminders/settings", json={"automation_on": True, "send_time": "10:00"})
    client.post("/api/reminders/rules", json={"name": "r", "trigger": "after_due", "offset_days": 3, "channel": "email"})
    _worker(datetime(2026, 10, 20, 17, 0, tzinfo=timezone.utc))        # 22:30 IST = quiet hours -> nothing yet
    assert mail.calls == [] and db.query(ReminderCampaign).count() == 0
    _worker()
    assert len(mail.calls) == 1
    db.query(NotificationLog).update({"sent_at": NOW})
    db.query(ReminderRule).one().last_run_on = None            # same customer again the next day inside min gap (7 days)
    db.commit()
    _worker(NOW + timedelta(days=1))
    db.expire_all()
    assert len(mail.calls) == 1


# ── webhook / unsubscribe / templates ───────────────────────────────────────
def _signed(raw: bytes):
    mid, ts = "msg_1", str(int(time.time()))
    key = base64.b64decode(WHSEC.split("_", 1)[1])
    sig = base64.b64encode(hmac.new(key, f"{mid}.{ts}.".encode() + raw, hashlib.sha256).digest()).decode()
    return {"svix-id": mid, "svix-timestamp": ts, "svix-signature": "v1," + sig}


def test_webhook_needs_valid_signature_and_never_downgrades(client, db, make_tenant, mail):
    a, _ = make_tenant()
    db.add(NotificationLog(client_id=a.id, channel="email", kind="reminder", status="sent", provider_message_id="re_77", customer_phone="111"))
    db.commit()
    raw = b'{"type":"email.delivered","data":{"email_id":"re_77"}}'
    assert client.post("/api/email/webhook", content=raw).status_code == 403
    assert client.post("/api/email/webhook", content=raw, headers={**_signed(raw), "svix-signature": "v1,AAAA"}).status_code == 403
    assert client.post("/api/email/webhook", content=raw, headers=_signed(raw)).status_code == 200
    db.expire_all()
    assert db.query(NotificationLog).one().status == "delivered"
    late = b'{"type":"email.sent","data":{"email_id":"re_77"}}'
    client.post("/api/email/webhook", content=late, headers=_signed(late))
    db.expire_all()
    assert db.query(NotificationLog).one().status == "delivered"


def test_unsubscribe_link_opts_customer_out(client, db, make_tenant, mail):
    from app.core import email_render as er
    a, _ = make_tenant()
    tok = er.make_unsub_token(a.id, "111")
    assert client.get(f"/api/email/unsubscribe?token={tok}").status_code == 200
    assert client.post("/api/email/unsubscribe", content=f"token={tok}".encode(), headers={"content-type": "application/x-www-form-urlencoded"}).status_code == 200
    assert db.query(CustomerContact).filter_by(client_id=a.id, phone="111").one().email_opt_out is True
    assert "not valid" in client.get("/api/email/unsubscribe?token=garbage").text


def test_preview_escapes_html_in_templates_and_names(client, db, make_tenant, mail):
    a, _ = make_tenant()
    _sale(db, a, phone="111", name="<script>alert(1)</script>")
    _login(client)
    r = client.post("/api/reminders/preview", json={"phone": "111", "templates": {"body": "Hi <img src=x onerror=1> {customer_name}"}}).json()
    assert "<script>" not in r["html"] and "<img" not in r["html"] and "&lt;script&gt;" in r["html"]
    assert client.put("/api/reminders/settings", json={"subject": "a\nb"}).status_code == 400
    assert client.post("/api/reminders/preview", json={"phone": "no-such"}).status_code == 404
