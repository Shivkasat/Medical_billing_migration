"""
WhatsApp enquiry bot: webhook handshake + signature, tenant routing, stock rules, dedupe, cost guards, settings API.

No network: `wa.send_text` / `wa.fetch_phone_number` are replaced, and the Meta app secret / verify token are injected
by the `wa_env` fixture (the test environment has none). CSRF is off under APP_ENV=testing, so the one test that
proves the webhook works WITH CSRF on switches it on explicitly.
"""
import dataclasses
import hashlib
import hmac
import json
import time
from datetime import date, datetime, timedelta, timezone

import pytest

from app.core import csrf as csrf_mod
from app.core import whatsapp as wa
from app.core import whatsapp_bot as bot
from app.core.tenancy import TenantScope
from app.database import SessionLocal
from app.models.business import Product, ProductBatch, ShopSetting
from app.models.platform import Client
from app.models.tenant import AuditLog
from app.models.whatsapp import WhatsAppConnection, WhatsAppMessage

PW = "correct-horse-battery"
SECRET = "app-secret-for-tests"
VERIFY = "verify-me"
PNID_A, PNID_B = "100000000000001", "100000000000002"


@pytest.fixture()
def wa_env(monkeypatch):
    cfg = dataclasses.replace(wa.settings, whatsapp_app_secret=SECRET, whatsapp_verify_token=VERIFY, whatsapp_dry_run=False)
    monkeypatch.setattr(wa, "settings", cfg)
    sent = []

    def fake_send(token, phone_number_id, to, body, reply_to=None):
        sent.append({"token": token, "pnid": phone_number_id, "to": to, "body": body, "reply_to": reply_to})
        return f"wamid.OUT{len(sent)}"

    monkeypatch.setattr(wa, "send_text", fake_send)
    monkeypatch.setattr(wa, "fetch_phone_number",
                        lambda token, pnid: {"id": pnid, "display_phone_number": "+1 555 000 1111", "verified_name": "Test Number"})
    return sent


def _connect(db, client, pnid=PNID_A, enabled=True, **kw):
    conn = WhatsAppConnection(client_id=client.id, phone_number_id=pnid, access_token_enc=wa.encrypt_token("TOK-ABCD"),
                              token_hint="ABCD", is_enabled=enabled, **kw)
    db.add(conn)
    db.commit()
    return conn


def _product(db, client, name, qty, price=10.0, **kw):
    p = Product(client_id=client.id, name=name, stock_qty=qty, selling_price=price, **kw)
    db.add(p)
    db.commit()
    return p


def _batch(db, client, product, qty, expiry, no="B1"):
    b = ProductBatch(client_id=client.id, product_id=product.id, batch_no=no, expiry_date=expiry, qty_received=qty, qty_remaining=qty)
    db.add(b)
    db.commit()
    return b


def _payload(text, pnid=PNID_A, wamid="wamid.IN1", frm="919800000001", mtype="text", ts=None):
    msg = {"from": frm, "id": wamid, "timestamp": str(ts or int(time.time())), "type": mtype}
    if mtype == "text":
        msg["text"] = {"body": text}
    return {"object": "whatsapp_business_account", "entry": [{"id": "WABA", "changes": [{"field": "messages", "value": {
        "messaging_product": "whatsapp", "metadata": {"display_phone_number": "15550001111", "phone_number_id": pnid},
        "contacts": [{"profile": {"name": "Cust"}, "wa_id": frm}], "messages": [msg]}}]}]}


def _post(client, payload, secret=SECRET, headers=None):
    raw = json.dumps(payload).encode()
    sig = "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    h = {"Content-Type": "application/json", "X-Hub-Signature-256": sig}
    h.update(headers or {})
    return client.post("/api/whatsapp/webhook", content=raw, headers=h)


def _login(c, username="ownerA"):
    assert c.post("/api/auth/login", json={"username": username, "password": PW}).status_code == 200


# ── handshake + signature ───────────────────────────────────────────────────

def test_verify_handshake_returns_bare_challenge(client, wa_env):
    r = client.get("/api/whatsapp/webhook", params={"hub.mode": "subscribe", "hub.verify_token": VERIFY, "hub.challenge": "1158201444"})
    assert r.status_code == 200 and r.text == "1158201444"


def test_verify_handshake_rejects_wrong_token_or_mode(client, wa_env):
    assert client.get("/api/whatsapp/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "nope", "hub.challenge": "1"}).status_code == 403
    assert client.get("/api/whatsapp/webhook", params={"hub.mode": "unsubscribe", "hub.verify_token": VERIFY, "hub.challenge": "1"}).status_code == 403


def test_verify_fails_closed_when_no_token_configured(client):
    assert client.get("/api/whatsapp/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "", "hub.challenge": "1"}).status_code == 403


def test_post_rejects_bad_missing_or_unconfigured_signature(client, wa_env, db, make_tenant):
    c, _ = make_tenant()
    _connect(db, c)
    assert _post(client, _payload("dolo"), secret="wrong").status_code == 403
    assert client.post("/api/whatsapp/webhook", json=_payload("dolo")).status_code == 403
    assert wa_env == []


def test_post_fails_closed_without_app_secret(client, db, make_tenant):
    c, _ = make_tenant()
    _connect(db, c)
    assert _post(client, _payload("dolo")).status_code == 403   # env has no secret -> nothing is trusted


def test_webhook_post_works_with_csrf_switched_on(client, wa_env, db, make_tenant, monkeypatch):
    monkeypatch.setattr(csrf_mod, "settings", dataclasses.replace(csrf_mod.settings, csrf_enabled=True))
    c, _ = make_tenant()
    _connect(db, c)
    _product(db, c, "Dolo 650", 40)
    assert _post(client, _payload("dolo 650")).status_code == 200
    assert len(wa_env) == 1
    # any other POST still needs CSRF
    assert client.post("/api/auth/login", json={"username": "x", "password": "y"}).status_code == 400


# ── end to end: reply content ───────────────────────────────────────────────

def test_in_stock_reply_has_price_and_threads_to_message(client, wa_env, db, make_tenant):
    c, _ = make_tenant()
    _connect(db, c)
    _product(db, c, "Dolo 650", 40, price=30.5, pack_size="1x15")
    assert _post(client, _payload("Do you have Dolo 650?")).status_code == 200
    assert len(wa_env) == 1
    m = wa_env[0]
    assert m["to"] == "919800000001" and m["pnid"] == PNID_A and m["reply_to"] == "wamid.IN1" and m["token"] == "TOK-ABCD"
    assert "Dolo 650 (1x15)" in m["body"] and "₹30.50" in m["body"] and "In stock" in m["body"]
    assert "40" not in m["body"]   # exact quantity hidden by default


def test_out_of_stock_and_low_stock(client, wa_env, db, make_tenant):
    c, _ = make_tenant()
    _connect(db, c)
    _product(db, c, "Crocin Advance", 0)
    _product(db, c, "Azithral 500", 3, low_stock_threshold=5)
    _post(client, _payload("crocin\nazithral", wamid="w2"))
    body = wa_env[0]["body"]
    assert "Out of stock" in body and "Low stock" in body


def test_show_quantity_and_hide_price_switches(client, wa_env, db, make_tenant):
    c, _ = make_tenant()
    _connect(db, c, show_price=False, show_quantity=True)
    _product(db, c, "Dolo 650", 40, price=30)
    _post(client, _payload("dolo"))
    body = wa_env[0]["body"]
    assert "40 available" in body and "₹" not in body


def test_expired_batches_are_not_offered(client, wa_env, db, make_tenant):
    c, _ = make_tenant()
    _connect(db, c)
    p = _product(db, c, "Dolo 650", 10)
    _batch(db, c, p, 10, date.today() - timedelta(days=5))   # all 10 units are expired
    _post(client, _payload("dolo 650"))
    assert "Out of stock" in wa_env[0]["body"]


def test_partly_expired_stock_counts_only_the_good_units(client, wa_env, db, make_tenant):
    c, _ = make_tenant()
    _connect(db, c, show_quantity=True)
    p = _product(db, c, "Dolo 650", 29)
    _batch(db, c, p, 25, date.today() - timedelta(days=1), "OLD")
    _batch(db, c, p, 4, date.today() + timedelta(days=200), "NEW")
    _post(client, _payload("dolo 650"))
    body = wa_env[0]["body"]
    assert "4 available" in body and "Low stock" in body   # 29 on the shelf - 25 expired = 4, below the default threshold of 5


def test_product_without_batches_uses_stock_qty(client, wa_env, db, make_tenant):
    c, _ = make_tenant()
    _connect(db, c)
    _product(db, c, "Dolo 650", 12)
    _post(client, _payload("dolo 650"))
    assert "In stock" in wa_env[0]["body"]


def test_duplicate_product_rows_are_merged(client, wa_env, db, make_tenant):
    c, _ = make_tenant()
    _connect(db, c, show_quantity=True)
    _product(db, c, "Dolo 650", 4)
    _product(db, c, "dolo 650 ", 3)
    _post(client, _payload("dolo 650"))
    body = wa_env[0]["body"]
    assert body.count("Dolo") + body.count("dolo") == 2   # one product line (+ the 🔎 label)
    assert "7 available" in body


def test_spacing_and_hinglish_variants_match(client, wa_env, db, make_tenant):
    c, _ = make_tenant()
    _connect(db, c)
    _product(db, c, "Dolo 650", 40)
    for i, text in enumerate(["dolo650", "DOLO-650 hai kya?", "bhai dolo 650 milega", "price of dolo 650 tablet"]):
        _post(client, _payload(text, wamid=f"w{i}"))
    assert len(wa_env) == 4 and all("Dolo 650" in m["body"] and "In stock" in m["body"] for m in wa_env)


def test_multiple_medicines_in_one_reply(client, wa_env, db, make_tenant):
    c, _ = make_tenant()
    _connect(db, c)
    _product(db, c, "Dolo 650", 40)
    _product(db, c, "Azithral 500", 40)
    _post(client, _payload("dolo 650, azithral 500 and zzzxqk"))
    assert len(wa_env) == 1   # one billed message, not three
    body = wa_env[0]["body"]
    assert "Dolo 650" in body and "Azithral 500" in body and "Not found" in body


def test_fuzzy_suggestion_for_a_typo(client, wa_env, db, make_tenant):
    c, _ = make_tenant()
    _connect(db, c)
    _product(db, c, "Azithral 500", 40)
    _post(client, _payload("azithrall 500"))
    body = wa_env[0]["body"]
    assert "Not found" not in body or "Did you mean: Azithral 500" in body


def test_like_wildcards_are_not_interpreted(client, wa_env, db, make_tenant):
    c, _ = make_tenant()
    _connect(db, c)
    _product(db, c, "Dolo 650", 40)
    _post(client, _payload("%%%"))
    assert "In stock" not in wa_env[0]["body"]   # "%%%" is not a wildcard that matches every medicine


def test_greeting_gets_help_text_and_no_inventory_search(client, wa_env, db, make_tenant):
    c, _ = make_tenant()
    _connect(db, c)
    _post(client, _payload("Hi"))
    assert "Send a medicine name" in wa_env[0]["body"] and c.shop_name in wa_env[0]["body"]


def test_media_message_gets_a_text_only_hint_and_sticker_is_ignored(client, wa_env, db, make_tenant):
    c, _ = make_tenant()
    _connect(db, c)
    _post(client, _payload("", wamid="img", mtype="image"))
    _post(client, _payload("", wamid="stk", mtype="sticker"))
    assert len(wa_env) == 1 and "text" in wa_env[0]["body"]


def test_shop_phone_in_footer_only_when_set(client, wa_env, db, make_tenant):
    c, _ = make_tenant()
    _connect(db, c)
    _product(db, c, "Dolo 650", 40)
    _post(client, _payload("dolo", wamid="a"))
    assert "call" not in wa_env[0]["body"]
    db.add(ShopSetting(client_id=c.id, key="shopPhone", value="+91-98765-43210"))
    db.commit()
    _post(client, _payload("dolo", wamid="b"))
    assert "+91-98765-43210" in wa_env[1]["body"]


# ── tenant isolation ────────────────────────────────────────────────────────

def test_each_number_only_searches_its_own_shops_stock(client, wa_env, db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    _connect(db, a, PNID_A)
    _connect(db, b, PNID_B)
    _product(db, a, "Dolo 650", 40, price=30)
    _product(db, b, "Dolo 650", 40, price=99)
    _product(db, b, "OnlyAtB Syrup", 40)
    _post(client, _payload("dolo 650", pnid=PNID_A, wamid="x1"))
    _post(client, _payload("onlyatb", pnid=PNID_A, wamid="x2"))
    _post(client, _payload("dolo 650", pnid=PNID_B, wamid="x3"))
    assert "₹30" in wa_env[0]["body"] and "₹99" not in wa_env[0]["body"]
    assert "OnlyAtB" not in wa_env[1]["body"] and "Not found" in wa_env[1]["body"]
    assert "₹99" in wa_env[2]["body"] and wa_env[2]["token"] == "TOK-ABCD"
    assert wa_env[0]["pnid"] == PNID_A and wa_env[2]["pnid"] == PNID_B


def test_same_customer_texting_two_shops_is_logged_per_shop(client, wa_env, db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    _connect(db, a, PNID_A)
    _connect(db, b, PNID_B)
    _post(client, _payload("hi", pnid=PNID_A, wamid="same"))
    _post(client, _payload("hi", pnid=PNID_B, wamid="same"))   # same wamid in two shops must not collide
    assert len(wa_env) == 2
    assert db.query(WhatsAppMessage).filter_by(client_id=a.id, direction="in").count() == 1
    assert db.query(WhatsAppMessage).filter_by(client_id=b.id, direction="in").count() == 1


def test_unknown_number_is_ignored_with_200(client, wa_env, db, make_tenant):
    c, _ = make_tenant()
    _connect(db, c)
    assert _post(client, _payload("dolo", pnid="999999999999")).status_code == 200
    assert wa_env == [] and db.query(WhatsAppMessage).count() == 0


# ── dedupe + cost guards + shop state ───────────────────────────────────────

def test_meta_redelivery_does_not_reply_twice(client, wa_env, db, make_tenant):
    c, _ = make_tenant()
    _connect(db, c)
    _product(db, c, "Dolo 650", 40)
    for _ in range(3):
        assert _post(client, _payload("dolo 650", wamid="same-wamid")).status_code == 200
    assert len(wa_env) == 1


def test_status_callbacks_are_ignored(client, wa_env, db, make_tenant):
    c, _ = make_tenant()
    _connect(db, c)
    payload = {"object": "whatsapp_business_account", "entry": [{"id": "W", "changes": [{"field": "messages", "value": {
        "metadata": {"phone_number_id": PNID_A}, "statuses": [{"id": "wamid.X", "status": "delivered"}]}}]}]}
    assert _post(client, payload).status_code == 200 and wa_env == []


def test_daily_reply_limit_stops_replies(client, wa_env, db, make_tenant):
    c, _ = make_tenant()
    _connect(db, c, daily_reply_limit=2)
    for i in range(4):
        _post(client, _payload("hi", wamid=f"m{i}"))
    assert len(wa_env) == 2
    assert db.query(WhatsAppMessage).filter_by(outcome="rate_limited").count() == 2


def test_per_customer_hourly_limit(client, wa_env, db, make_tenant, monkeypatch):
    monkeypatch.setattr(bot, "PER_CUSTOMER_PER_HOUR", 2)
    c, _ = make_tenant()
    _connect(db, c)
    for i in range(4):
        _post(client, _payload("hi", wamid=f"m{i}"))
    assert len(wa_env) == 2


def test_disabled_bot_stays_silent(client, wa_env, db, make_tenant):
    c, _ = make_tenant()
    _connect(db, c, enabled=False)
    _post(client, _payload("dolo"))
    assert wa_env == [] and db.query(WhatsAppMessage).filter_by(outcome="inactive").count() == 1


def test_expired_or_suspended_shop_gets_no_replies(client, wa_env, db, make_tenant):
    c, _ = make_tenant()
    _connect(db, c)
    row = db.get(Client, c.id)
    row.subscription_expiry = date.today() - timedelta(days=1)
    db.commit()
    _post(client, _payload("hi", wamid="e1"))
    row.subscription_expiry = date.today() + timedelta(days=5)
    row.status = "suspended"
    db.commit()
    _post(client, _payload("hi", wamid="e2"))
    assert wa_env == []


def test_stale_webhook_is_not_answered(client, wa_env, db, make_tenant):
    c, _ = make_tenant()
    _connect(db, c)
    _post(client, _payload("hi", ts=int(time.time()) - 7200))
    assert wa_env == [] and db.query(WhatsAppMessage).filter_by(outcome="stale").count() == 1


def test_send_failure_is_logged_not_raised(client, wa_env, db, make_tenant, monkeypatch):
    def boom(*a, **k):
        raise wa.WhatsAppError("Meta: token expired (code 190)")
    monkeypatch.setattr(wa, "send_text", boom)
    c, _ = make_tenant()
    _connect(db, c)
    assert _post(client, _payload("hi")).status_code == 200
    m = db.query(WhatsAppMessage).filter_by(direction="in").one()
    assert m.outcome == "error" and "token expired" in m.error


# ── settings API ────────────────────────────────────────────────────────────

def test_settings_connect_encrypts_token_and_never_returns_it(client, wa_env, db, make_tenant):
    c, _ = make_tenant()
    _login(client)
    r = client.put("/api/whatsapp/settings", json={"phone_number_id": PNID_A, "access_token": "EAAB-secret-1234", "is_enabled": True})
    assert r.status_code == 200, r.text
    conn = r.json()["connection"]
    assert conn["is_enabled"] and conn["token_hint"] == "1234" and conn["display_phone_number"] == "+1 555 000 1111"
    assert "EAAB-secret" not in r.text and "EAAB-secret" not in client.get("/api/whatsapp/settings").text
    row = db.query(WhatsAppConnection).filter_by(client_id=c.id).one()
    assert "EAAB-secret" not in row.access_token_enc and wa.decrypt_token(row.access_token_enc) == "EAAB-secret-1234"
    assert db.query(AuditLog).filter_by(client_id=c.id, action="whatsapp.settings").count() == 1


def test_settings_validation(client, wa_env, db, make_tenant):
    make_tenant()
    _login(client)
    put = lambda **b: client.put("/api/whatsapp/settings", json=b)
    assert put(phone_number_id="+91 98765", access_token="t").status_code == 400
    assert put(phone_number_id=PNID_A).status_code == 400   # first connect needs a token
    assert put(phone_number_id=PNID_A, access_token="t", daily_reply_limit=0).status_code == 400
    assert put(phone_number_id=PNID_A, access_token="t", is_enabled="yes").status_code == 400


def test_settings_bad_token_is_rejected_by_meta_check(client, wa_env, db, make_tenant, monkeypatch):
    def deny(token, pnid):
        raise wa.WhatsAppError("Meta: Invalid OAuth access token (code 190)")
    monkeypatch.setattr(wa, "fetch_phone_number", deny)
    make_tenant()
    _login(client)
    r = client.put("/api/whatsapp/settings", json={"phone_number_id": PNID_A, "access_token": "bad"})
    assert r.status_code == 400 and "Invalid OAuth" in r.json()["error"]
    assert db.query(WhatsAppConnection).count() == 0


def test_a_number_cannot_be_claimed_by_two_shops(client, wa_env, db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    _connect(db, a, PNID_A)
    _login(client, "ownerB")
    r = client.put("/api/whatsapp/settings", json={"phone_number_id": PNID_A, "access_token": "t"})
    assert r.status_code == 409
    assert db.query(WhatsAppConnection).filter_by(client_id=b.id).count() == 0


def test_update_switches_without_resending_token(client, wa_env, db, make_tenant):
    c, _ = make_tenant()
    _connect(db, c)
    _login(client)
    r = client.put("/api/whatsapp/settings", json={"show_quantity": True, "daily_reply_limit": 50})
    assert r.status_code == 200
    row = db.query(WhatsAppConnection).filter_by(client_id=c.id).one()
    db.refresh(row)
    assert row.show_quantity and row.daily_reply_limit == 50 and wa.decrypt_token(row.access_token_enc) == "TOK-ABCD"


def test_disconnect_deletes_token_and_stops_replies(client, wa_env, db, make_tenant):
    c, _ = make_tenant()
    _connect(db, c)
    _login(client)
    assert client.delete("/api/whatsapp/settings").status_code == 200
    assert db.query(WhatsAppConnection).count() == 0
    _post(client, _payload("hi"))
    assert wa_env == []
    assert client.delete("/api/whatsapp/settings").status_code == 404


def test_settings_need_login_and_are_tenant_isolated(client, wa_env, db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    _connect(db, a, PNID_A)
    assert client.get("/api/whatsapp/settings").status_code == 403
    _login(client, "ownerB")
    assert client.get("/api/whatsapp/settings").json()["connection"]["configured"] is False
    assert client.get("/api/whatsapp/activity").json()["messages"] == []


def test_activity_lists_this_shops_messages(client, wa_env, db, make_tenant):
    c, _ = make_tenant()
    _connect(db, c)
    _post(client, _payload("hi"))
    _login(client)
    body = client.get("/api/whatsapp/activity").json()
    assert {m["direction"] for m in body["messages"]} == {"in", "out"}
    assert body["last_webhook_at"]   # the screen's "Last message from Meta" line is fed by this polled endpoint


# ── unit: parsing ───────────────────────────────────────────────────────────

def test_parse_items():
    assert bot.parse_items("Do you have Dolo 650?") == [["dolo", "650"]]
    assert bot.parse_items("dolo 650, azithral 500 aur crocin") == [["dolo", "650"], ["azithral", "500"], ["crocin"]]
    assert bot.parse_items("hi") == [] and bot.parse_items("") == []
    assert len(bot.parse_items("\n".join(f"med{i}x" for i in range(9)))) == bot.MAX_ITEMS
