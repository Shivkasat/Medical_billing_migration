"""
Bill Entry "Scan Bill" — app/core/gemini_ocr.py + app/routers/purchase_scan.py (POST /api/purchases/scan).

Gemini is NEVER called for real: `call_gemini` / `urllib.request.urlopen` are replaced. The raw JSON used below is
what the 4 sample bills (Jaju Agencies x2, Shree Medical, Sagar Medical) should come back as. Real Gemini accuracy on the
photos is NOT tested here (needs the user's key).
"""
import base64
import io
import json
import urllib.error
from dataclasses import replace

import pytest

from app.core import gemini_ocr
from app.core.gemini_ocr import ScanError, clean_date, clean_expiry, decode_image, normalize_scan, parse_json_text
from app.models.business import Product, ProductBatch, Purchase
from app.models.tenant import Permission, Role, RolePermission, TenantUser
from app.core.auth import hash_password

PW = "correct-horse-battery"
PNG = base64.b64encode(b"\x89PNG\r\n\x1a\nfake").decode()


# ── sample answers (what Gemini should return for the photos) ─────────────────

def shree_bill() -> dict:
    """Shree Medical printout (INV 5525, 26/06/2026): no %Disc column, bottom 'Less Cash Disc' 127.55 on 4251.84."""
    rows = [
        ("MEFTAL SPAS TAB", 51.56, "10'S", "BLU", "MST2612", "12/28", 5, 24, 6, 39.28, 942.72),
        ("MEFTAL SPAS SYP", 93.75, "60ML", "BLU", "FZ2606", "01/28", 5, 8, 2, 71.43, 571.44),
        ("EXTACEF 200 DT", 92.81, "10'S", "BLU", "TC2544", "04/28", 5, 24, 6, 70.71, 1697.04),
        ("DICLOTAL-FORTE GEL", 117.18, "30GM", "BLU", "DG2604", "06/27", 5, 5, 5, 89.28, 446.40),
        ("BLUVIT TAB", 48.75, "15'S", "BLU", "ZAGI2607", "02/28", 5, 16, 4, 37.14, 594.24),
    ]
    return {
        "supplier_name": "SHREE MEDICAL & GENERAL STORES", "invoice_no": "5525", "invoice_date": "26/06/2026",
        "items_total": 4251.84, "cash_discount_amount": 127.55, "printed_total": 4331.00,
        "items": [dict(item_name=n, mrp=m, pack=p, mfg=mf, batch_no=b, expiry=e, gst_percent=g, qty=q, free_qty=f,
                       rate=r, disc_percent=None, amount=a) for n, m, p, mf, b, e, g, q, f, r, a in rows],
    }


def jaju_bill() -> dict:
    """Jaju Agencies H2666 (25/06/2026): %Disc column on some rows; bottom 'Less Discount 4.61' = sum of row discounts."""
    return {
        "supplier_name": "JAJU AGENCIES", "invoice_no": "H2666", "invoice_date": "2026-06-25",
        "items_total": 1386.40, "cash_discount_amount": 4.61, "printed_total": 1428.00,
        "items": [
            dict(item_name="SUMO GEL", mrp=76.85, pack="15GM", mfg="ALKE", batch_no="SB002G", expiry="12/27",
                 gst_percent=5, qty=3, free_qty=0, rate=17.30, disc_percent=3, amount=51.90),
            dict(item_name="STUD-5000 SPRAY", mrp=180, pack="20GM", mfg="UNIW", batch_no="E256", expiry="01/29",
                 gst_percent=5, qty=1, free_qty=None, rate=65.50, disc_percent=3, amount=65.50),
        ],
    }


# ── pure cleaning ────────────────────────────────────────────────────────────

def test_shree_bill_is_cleaned_into_grid_text():
    b = normalize_scan(shree_bill())
    assert (b["supplier_name"], b["invoice_no"], b["invoice_date"]) == ("SHREE MEDICAL & GENERAL STORES", "5525", "2026-06-26")
    assert b["printed_total"] == "4331"
    assert b["cash_discount_percent"] == "3"          # 127.55 / 4251.84 = 3.0 %
    assert b["warnings"] == []
    first = b["items"][0]
    assert first == {
        "item_name": "MEFTAL SPAS TAB", "mrp": "51.56", "pack": "10'S", "mfg": "BLU", "batch_no": "MST2612",
        "exp": "12/28", "gst": "5", "qty": "24", "free": "6", "rate": "39.28", "disc": "", "warn": "",
    }
    assert all(i["warn"] == "" for i in b["items"])


def test_bottom_less_discount_of_a_bill_with_row_discounts_is_not_a_cash_discount():
    b = normalize_scan(jaju_bill())
    assert b["cash_discount_percent"] == ""            # would double-discount otherwise
    assert any("double discount" in w for w in b["warnings"])
    assert [i["disc"] for i in b["items"]] == ["3", "3"]
    assert b["items"][1]["free"] == ""                  # None free = blank


def test_row_where_qty_times_rate_is_not_the_amount_is_flagged():
    raw = shree_bill()
    raw["items"][1]["amount"] = 600.00                  # 8 x 71.43 = 571.44
    b = normalize_scan(raw)
    assert "Row 2" in b["items"][1]["warn"] and "571.44" in b["items"][1]["warn"] and "600" in b["items"][1]["warn"]
    assert b["items"][0]["warn"] == ""
    assert any("jod" in w for w in b["warnings"])        # sum of amounts no longer equals the bill total


def test_missing_or_bad_qty_rate_expiry_are_flagged_not_dropped():
    raw = {"supplier_name": "X", "invoice_no": "1", "invoice_date": "", "items": [
        {"item_name": "A", "qty": None, "rate": 10, "expiry": "13/27"},
        {"item_name": "B", "qty": 2.5, "rate": None, "expiry": ""},
    ]}
    b = normalize_scan(raw)
    assert len(b["items"]) == 2
    assert "Qty" in b["items"][0]["warn"] and "Exp" in b["items"][0]["warn"] and b["items"][0]["exp"] == ""
    assert "Qty" in b["items"][1]["warn"] and "Rate" in b["items"][1]["warn"]
    assert b["items"][0]["qty"] == "" and b["items"][1]["qty"] == "2.5"


def test_carried_forward_page_has_no_printed_total():
    raw = shree_bill()
    raw["printed_total"] = None
    raw["items_total"] = None
    raw["cash_discount_amount"] = None
    b = normalize_scan(raw)
    assert b["printed_total"] == "" and b["cash_discount_percent"] == "" and b["warnings"] == []


def test_cash_discount_without_a_total_is_left_for_the_user():
    raw = shree_bill()
    raw["items_total"] = None
    b = normalize_scan(raw)
    assert b["cash_discount_percent"] == "" and any("Cash Disc" in w for w in b["warnings"])


def test_absurd_cash_discount_is_not_filled():
    raw = shree_bill()
    raw["cash_discount_amount"] = 3000
    b = normalize_scan(raw)
    assert b["cash_discount_percent"] == "" and any("ajeeb" in w for w in b["warnings"])


def test_rows_without_a_name_are_skipped_and_text_is_cleaned():
    raw = {"supplier_name": "  JAJU \n AGENCIES ", "invoice_no": " H2893 ", "invoice_date": "02/07/2026", "items": [
        {"item_name": "", "qty": 1, "rate": 1},
        "junk",
        {"item_name": "  NIVEA   CREAM WHITE ", "mfg": "nive", "qty": "3", "rate": "45.00", "gst_percent": "18", "mrp": "60.00"},
    ]}
    b = normalize_scan(raw)
    assert b["supplier_name"] == "JAJU AGENCIES" and b["invoice_no"] == "H2893" and b["invoice_date"] == "2026-07-02"
    assert len(b["items"]) == 1
    i = b["items"][0]
    assert (i["item_name"], i["mfg"], i["qty"], i["rate"], i["gst"], i["mrp"]) == ("NIVEA CREAM WHITE", "NIVE", "3", "45", "18", "60")


def test_no_item_rows_is_a_422():
    for raw in ({}, {"items": []}, {"items": [{"item_name": ""}]}, {"items": "nope"}):
        with pytest.raises(ScanError) as e:
            normalize_scan(raw)
        assert e.value.status == 422


def test_more_than_200_rows_are_cut_with_a_warning():
    raw = {"items": [{"item_name": f"P{i}", "qty": 1, "rate": 1} for i in range(205)]}
    b = normalize_scan(raw)
    assert len(b["items"]) == 200 and any("200" in w for w in b["warnings"])


@pytest.mark.parametrize("raw,want", [
    ("2026-07-02", "2026-07-02"), ("02/07/2026", "2026-07-02"), ("2-7-26", "2026-07-02"), ("02.07.2026", "2026-07-02"),
    ("31/02/2026", ""), ("", ""), (None, ""), ("July", ""), ("2026-13-01", ""),
])
def test_clean_date(raw, want):
    assert clean_date(raw) == want


@pytest.mark.parametrize("raw,want", [
    ("10/27", "10/27"), ("1/28", "01/28"), ("10/2027", "10/27"), ("10-27", "10/27"), ("2027-10", "10/27"),
    ("2027-10-31", "10/27"), ("13/27", ""), ("00/27", ""), ("abc", ""), ("", ""), (None, ""),
])
def test_clean_expiry(raw, want):
    assert clean_expiry(raw) == want


def test_parse_json_text_accepts_fences_and_rejects_the_rest():
    assert parse_json_text('```json\n{"a": 1}\n```') == {"a": 1}
    assert parse_json_text(' {"a": 1} ') == {"a": 1}
    for bad in ("not json", "[1, 2]", '"x"'):
        with pytest.raises(ScanError):
            parse_json_text(bad)


def test_decode_image():
    assert decode_image("data:image/png;base64," + PNG).startswith(b"\x89PNG")
    for bad in ("", "   ", "@@@not base64@@@"):
        with pytest.raises(ScanError) as e:
            decode_image(bad)
        assert e.value.status == 400
    big = base64.b64encode(b"0" * (gemini_ocr.MAX_IMAGE_BYTES + 1)).decode()
    with pytest.raises(ScanError) as e:
        decode_image(big)
    assert e.value.status == 400


# ── the Gemini HTTP call (urlopen replaced) ──────────────────────────────────

class _Resp:
    def __init__(self, body: dict):
        self._b = json.dumps(body).encode()

    def read(self):
        return self._b

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr(gemini_ocr.time, "sleep", lambda s: None)
    gemini_ocr._THINK_OK.clear()


def _with_key(monkeypatch, key="SECRET-KEY-123", model="test-model"):
    monkeypatch.setattr(gemini_ocr, "settings", replace(gemini_ocr.settings, gemini_api_key=key, gemini_model=model))


def _gemini_reply(obj: dict) -> dict:
    return {"candidates": [{"content": {"parts": [{"text": json.dumps(obj)}]}}]}


def test_call_gemini_sends_key_in_header_not_url_and_the_image_inline(monkeypatch):
    _with_key(monkeypatch)
    seen = {}

    def fake_urlopen(req, timeout=None):
        seen["url"], seen["headers"], seen["body"], seen["timeout"] = req.full_url, dict(req.header_items()), json.loads(req.data), timeout
        return _Resp(_gemini_reply({"ok": 1}))

    monkeypatch.setattr(gemini_ocr.urllib.request, "urlopen", fake_urlopen)
    assert gemini_ocr.call_gemini(b"IMG", "image/jpeg") == {"ok": 1}
    assert seen["url"] == "https://generativelanguage.googleapis.com/v1beta/models/test-model:generateContent"
    assert "SECRET-KEY-123" not in seen["url"]
    assert seen["headers"]["X-goog-api-key"] == "SECRET-KEY-123"
    parts = seen["body"]["contents"][0]["parts"]
    assert parts[0]["text"] == gemini_ocr.PROMPT
    assert parts[1]["inline_data"] == {"mime_type": "image/jpeg", "data": base64.b64encode(b"IMG").decode()}
    cfg = seen["body"]["generationConfig"]
    assert cfg["responseMimeType"] == "application/json" and cfg["temperature"] == 0 and cfg["responseSchema"] == gemini_ocr.RESPONSE_SCHEMA
    assert seen["timeout"] == gemini_ocr.settings.gemini_timeout_seconds


def test_call_gemini_without_a_key_is_a_503_and_makes_no_request(monkeypatch):
    _with_key(monkeypatch, key="")
    monkeypatch.setattr(gemini_ocr.urllib.request, "urlopen", lambda *a, **k: pytest.fail("must not call Gemini"))
    with pytest.raises(ScanError) as e:
        gemini_ocr.call_gemini(b"IMG", "image/png")
    assert e.value.status == 503 and "GEMINI_API_KEY" in e.value.message


def _http_error(code, message="boom"):
    body = json.dumps({"error": {"message": message}}).encode()
    return urllib.error.HTTPError("https://x", code, "err", {}, io.BytesIO(body))


@pytest.mark.parametrize("code,status,needle", [
    (400, 502, "Key"), (403, 502, "Key"), (404, 502, "GEMINI_MODEL"), (429, 429, "quota"), (500, 502, "500"),
])
def test_call_gemini_http_errors_become_readable_scan_errors(monkeypatch, code, status, needle):
    _with_key(monkeypatch)

    def boom(*a, **k):
        raise _http_error(code)

    monkeypatch.setattr(gemini_ocr.urllib.request, "urlopen", boom)
    with pytest.raises(ScanError) as e:
        gemini_ocr.call_gemini(b"IMG", "image/png")
    assert e.value.status == status and needle in e.value.message
    assert "SECRET-KEY-123" not in e.value.message


def test_call_gemini_network_failure_and_bad_replies(monkeypatch):
    _with_key(monkeypatch)

    def down(*a, **k):
        raise urllib.error.URLError("no net")

    monkeypatch.setattr(gemini_ocr.urllib.request, "urlopen", down)
    with pytest.raises(ScanError) as e:
        gemini_ocr.call_gemini(b"IMG", "image/png")
    assert e.value.status == 502

    for reply in ({"candidates": []}, {"candidates": [{"content": {"parts": []}}]}, {"promptFeedback": {"blockReason": "SAFETY"}}):
        monkeypatch.setattr(gemini_ocr.urllib.request, "urlopen", lambda *a, _r=reply, **k: _Resp(_r))
        with pytest.raises(ScanError) as e:
            gemini_ocr.call_gemini(b"IMG", "image/png")
        assert e.value.status == 502


# ── the endpoint ─────────────────────────────────────────────────────────────

def _login(c, username="ownerA", password=PW):
    assert c.post("/api/auth/login", json={"username": username, "password": password}).status_code == 200


def _employee(db, client, perm_codes, username="emp"):
    role = Role(client_id=client.id, name=f"Role-{username}")
    db.add(role)
    db.flush()
    for code in perm_codes:
        perm = db.query(Permission).filter_by(code=code).one()
        db.add(RolePermission(role_id=role.id, permission_id=perm.id))
    db.add(TenantUser(client_id=client.id, name="Emp", username=username,
                      password_hash=hash_password("pw-12345678"), role_id=role.id))
    db.commit()


def _post(c, **kw):
    body = {"image_base64": PNG, "mime_type": "image/png"}
    body.update(kw)
    return c.post("/api/purchases/scan", json=body)


def test_endpoint_requires_login(client, make_tenant):
    make_tenant()
    r = _post(client)
    assert r.status_code == 403 and r.json() == {"success": False, "error": "Access Denied"}


def test_endpoint_needs_purchase_create(client, db, make_tenant, monkeypatch):
    c, _ = make_tenant()
    monkeypatch.setattr(gemini_ocr, "call_gemini", lambda *a, **k: pytest.fail("must not call Gemini"))
    _employee(db, c, ["purchase.view"])
    _login(client, "emp", "pw-12345678")
    r = _post(client)
    assert r.status_code == 403 and r.json() == {"success": False, "error": "Missing permission: purchase.create"}


def test_endpoint_returns_the_cleaned_bill_and_saves_nothing(client, db, make_tenant, monkeypatch):
    make_tenant()
    seen = {}

    def fake(image, mime, **k):
        seen["image"], seen["mime"] = image, mime
        return shree_bill()

    monkeypatch.setattr(gemini_ocr, "call_gemini", fake)
    _login(client)
    r = _post(client)
    assert r.status_code == 200
    j = r.json()
    assert j["success"] is True and j["model"] == gemini_ocr.settings.gemini_model
    assert j["bill"]["invoice_no"] == "5525" and len(j["bill"]["items"]) == 5 and j["bill"]["cash_discount_percent"] == "3"
    assert seen["mime"] == "image/png" and seen["image"].startswith(b"\x89PNG")
    db.expire_all()
    assert db.query(Purchase).count() == 0 and db.query(ProductBatch).count() == 0 and db.query(Product).count() == 0


def test_endpoint_accepts_data_url_and_image_jpg_alias(client, make_tenant, monkeypatch):
    make_tenant()
    seen = {}
    monkeypatch.setattr(gemini_ocr, "call_gemini", lambda image, mime, **k: seen.update(mime=mime) or shree_bill())
    _login(client)
    r = _post(client, image_base64="data:image/jpeg;base64," + PNG, mime_type="image/jpg")
    assert r.status_code == 200 and seen["mime"] == "image/jpeg"
    r = _post(client, mime_type=None)
    assert r.status_code == 200 and seen["mime"] == "image/jpeg"     # default
    r = _post(client, image_base64=base64.b64encode(b"%PDF-1.7\n").decode(), mime_type="application/pdf")
    assert r.status_code == 200 and seen["mime"] == "application/pdf"


@pytest.mark.parametrize("body,msg", [
    ({"mime_type": "application/pdf"}, "valid PDF"),
    ({"mime_type": "image/gif"}, "JPG, PNG, WEBP or PDF"),
    ({"image_base64": ""}, "photo nahi mili"),
    ({"image_base64": "@@@"}, "base64"),
])
def test_endpoint_bad_input_is_400(client, make_tenant, monkeypatch, body, msg):
    make_tenant()
    monkeypatch.setattr(gemini_ocr, "call_gemini", lambda *a, **k: pytest.fail("must not call Gemini"))
    _login(client)
    r = _post(client, **body)
    assert r.status_code == 400 and msg in r.json()["error"]


def test_endpoint_non_object_body_is_400(client, make_tenant):
    make_tenant()
    _login(client)
    r = client.post("/api/purchases/scan", json=[1, 2])
    assert r.status_code == 400


@pytest.mark.parametrize("status", [422, 429, 502, 503])
def test_endpoint_passes_scan_error_status_and_message(client, make_tenant, monkeypatch, status):
    make_tenant()

    def fail(*a, **k):
        raise ScanError("bad thing", status)

    monkeypatch.setattr(gemini_ocr, "call_gemini", fail)
    _login(client)
    r = _post(client)
    assert r.status_code == status and r.json() == {"success": False, "error": "bad thing"}


def test_endpoint_without_a_key_says_where_to_put_it(client, make_tenant, monkeypatch):
    make_tenant()
    _with_key(monkeypatch, key="")
    _login(client)
    r = _post(client)
    assert r.status_code == 503 and "GEMINI_API_KEY" in r.json()["error"]


def test_bulk_and_single_routes_still_work_next_to_scan(client, db, make_tenant):
    c, _ = make_tenant()
    _login(client)
    r = client.post("/api/purchases/bulk", json={"items": [{"name": "Aspirin 75", "quantity": 10, "purchase_cost": 5}]})
    assert r.status_code == 200 and r.json()["new_products"] == 1
    assert client.get("/api/purchases").status_code == 200


# ── model choice, thinking (cost), usage, fallback ───────────────────────────────

def _cfg(monkeypatch, **kw):
    kw.setdefault("gemini_api_key", "KEY")
    kw.setdefault("gemini_model", "gemini-3.8-flash")
    monkeypatch.setattr(gemini_ocr, "settings", replace(gemini_ocr.settings, **kw))


def _capture(monkeypatch, replies):
    """urlopen replaced: replies = list of dicts (success) or ints (HTTP error). Returns the list of request bodies/urls."""
    sent = []

    def fake(req, timeout=None):
        sent.append((req.full_url, json.loads(req.data)))
        r = replies[min(len(sent) - 1, len(replies) - 1)]
        if isinstance(r, int):
            raise _http_error(r, "thinking level not supported" if r == 400 else "boom")
        return _Resp(r)

    monkeypatch.setattr(gemini_ocr.urllib.request, "urlopen", fake)
    return sent


def test_default_thinking_sends_no_thinking_config_and_caps_output(monkeypatch):
    _cfg(monkeypatch, gemini_max_output_tokens=4000)
    sent = _capture(monkeypatch, [_gemini_reply({"ok": 1})])
    gemini_ocr.call_gemini(b"IMG", "image/png")
    gen = sent[0][1]["generationConfig"]
    assert "thinkingConfig" not in gen and gen["maxOutputTokens"] == 4000


def test_minimal_thinking_uses_level_for_new_models_and_budget_zero_for_25(monkeypatch):
    _cfg(monkeypatch)
    sent = _capture(monkeypatch, [_gemini_reply({"ok": 1})])
    gemini_ocr.call_gemini(b"IMG", "image/png", model="gemini-3.5-flash-lite", thinking="minimal")
    assert sent[-1][1]["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "minimal"}
    assert sent[-1][0].endswith("/models/gemini-3.5-flash-lite:generateContent")
    gemini_ocr.call_gemini(b"IMG", "image/png", model="gemini-2.5-flash-lite", thinking="minimal")
    assert sent[-1][1]["generationConfig"]["thinkingConfig"] == {"thinkingBudget": 0}
    gemini_ocr.call_gemini(b"IMG", "image/png", model="gemini-2.5-pro", thinking="minimal")
    assert sent[-1][1]["generationConfig"]["thinkingConfig"] == {"thinkingBudget": 128}   # Pro cannot go to 0


def test_a_model_that_rejects_the_thinking_setting_is_retried_with_the_next_variant_and_remembered(monkeypatch):
    _cfg(monkeypatch)
    sent = _capture(monkeypatch, [400, 400, _gemini_reply({"ok": 1})])
    assert gemini_ocr.call_gemini(b"IMG", "image/png", model="m-x", thinking="low") == {"ok": 1}
    cfgs = [b["generationConfig"].get("thinkingConfig") for _, b in sent]
    assert cfgs == [{"thinkingLevel": "low"}, {"thinkingLevel": "LOW"}, None]
    gemini_ocr.call_gemini(b"IMG", "image/png", model="m-x", thinking="low")     # remembered: goes straight to "nothing"
    assert sent[-1][1]["generationConfig"].get("thinkingConfig") is None and len(sent) == 4


def test_usage_and_cost_are_reported(monkeypatch):
    _cfg(monkeypatch)
    reply = _gemini_reply(shree_bill())
    reply["usageMetadata"] = {"promptTokenCount": 2000, "candidatesTokenCount": 1000, "thoughtsTokenCount": 500, "totalTokenCount": 3500}
    _capture(monkeypatch, [reply])
    bill, info = gemini_ocr.scan_bill(b"IMG", "image/png")
    assert info["usage"] == {"in": 2000, "out": 1000, "thinking": 500, "total": 3500}
    assert info["cost_usd"] == round((2000 * 0.75 + 1500 * 3.75) / 1e6, 5) and info["model"] == "gemini-3.8-flash"
    assert bill["items"]


def test_truncated_answer_is_a_clear_error(monkeypatch):
    _cfg(monkeypatch)
    reply = _gemini_reply({"x": 1})
    reply["candidates"][0]["finishReason"] = "MAX_TOKENS"
    _capture(monkeypatch, [reply])
    with pytest.raises(ScanError) as e:
        gemini_ocr.call_gemini(b"IMG", "image/png")
    assert e.value.status == 422


def test_busy_default_model_falls_back_but_a_picked_model_does_not(monkeypatch):
    _cfg(monkeypatch, gemini_fallback_models="gemini-3.6-flash")

    def fake_call(image, mime, model=None, thinking="default", meta=None):
        if model == "gemini-3.8-flash":
            raise ScanError("busy", 502, retryable=True)
        return shree_bill()

    monkeypatch.setattr(gemini_ocr, "call_gemini", fake_call)
    bill, info = gemini_ocr.scan_bill(b"IMG", "image/png")
    assert info["model"] == "gemini-3.6-flash" and info["fallback_used"] is True and bill["items"]
    with pytest.raises(ScanError) as e:                                   # tested model is really tested: no silent switch
        gemini_ocr.scan_bill(b"IMG", "image/png", "gemini-3.8-flash")
    assert e.value.message == "busy" or e.value.status == 502


def test_fallback_not_used_for_non_retryable_errors(monkeypatch):
    _cfg(monkeypatch)
    calls = []

    def fake_call(image, mime, model=None, **k):
        calls.append(model)
        raise ScanError("Key galat", 502, http=403)

    monkeypatch.setattr(gemini_ocr, "call_gemini", fake_call)
    with pytest.raises(ScanError):
        gemini_ocr.scan_bill(b"IMG", "image/png")
    assert calls == ["gemini-3.8-flash"]


def test_unknown_model_or_thinking_is_rejected(monkeypatch):
    _cfg(monkeypatch)
    for kw in ({"model": "evil-model-9000"}, {"thinking": "ultra"}):
        with pytest.raises(ScanError) as e:
            gemini_ocr.scan_bill(b"IMG", "image/png", **kw)
        assert e.value.status == 400


def test_model_list_endpoint_and_picking_a_model_through_the_endpoint(client, make_tenant, monkeypatch):
    make_tenant()
    _login(client)
    r = client.get("/api/purchases/scan/models")
    assert r.status_code == 200
    j = r.json()
    assert j["default"] == gemini_ocr.settings.gemini_model and j["models"][0]["id"] == j["default"]
    assert "gemini-2.5-flash-lite" in [m["id"] for m in j["models"]] and "KEY" not in json.dumps(j).upper().replace("KEYWORD", "")
    seen = {}

    def fake(image, mime, model=None, thinking="default", meta=None):
        seen.update(model=model, thinking=thinking)
        meta["usage"] = {"in": 10, "out": 5, "thinking": 0, "total": 15}
        return shree_bill()

    monkeypatch.setattr(gemini_ocr, "call_gemini", fake)
    r = _post(client, model="gemini-2.5-flash-lite", thinking="minimal")
    assert r.status_code == 200 and seen == {"model": "gemini-2.5-flash-lite", "thinking": "minimal"}
    assert r.json()["model"] == "gemini-2.5-flash-lite" and r.json()["scan"]["usage"]["in"] == 10
    assert _post(client, model="nope").status_code == 400


def test_model_list_needs_login(client):
    assert client.get("/api/purchases/scan/models").status_code in (401, 403)
