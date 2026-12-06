"""
Tests for Invoice Templates & Print/PDF/Email Configuration (works both locally and in cloud).
"""
import base64
import io
from datetime import date, datetime, timezone

from PIL import Image

from app.core import email_render as er
from app.core.invoice_templates import INVOICE_TEMPLATES, amount_in_words
from app.models.business import Sale, SaleItem

PW = "correct-horse-battery"


def _login(c, username="ownerA", password=PW):
    r = c.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200
    return r


def _tiny_png_data_url() -> str:
    im = Image.new("RGB", (24, 24), (15, 76, 129))
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/png;base64,{b64}"


def test_amount_in_words():
    assert amount_in_words(0) == "Rupees Zero Only"
    assert amount_in_words(904.40) == "Rupees Nine Hundred Four and Forty Paise Only"
    assert amount_in_words(125000) == "Rupees One Lakh Twenty Five Thousand Only"


def test_get_and_update_invoice_template_config(client, make_tenant):
    make_tenant()
    _login(client)
    r = client.get("/api/invoice-templates/config")
    assert r.status_code == 200
    body = r.json()
    assert body["success"] is True
    assert len(body["templates"]) == 10
    assert body["config"]["template_id"] == "classic-medical"

    logo = _tiny_png_data_url()
    r2 = client.put(
        "/api/invoice-templates/config",
        json={
            "template_id": "dot-matrix-80",
            "paper_size": "dot-80",
            "gstin": "27AABCU9603R1ZM",
            "dl_no": "MH-MZ4-123456",
            "logo_data_url": logo,
            "shop_photo_data_url": logo,
            "show_shop_photo": True,
            "preprinted_mode": True,
            "preprinted_top_mm": 30,
            "upi_id": "mediverse@okicici",
        },
    )
    assert r2.status_code == 200
    saved = r2.json()["config"]
    assert saved["template_id"] == "dot-matrix-80"
    assert saved["gstin"] == "27AABCU9603R1ZM"
    assert saved["dl_no"] == "MH-MZ4-123456"
    assert saved["logo_data_url"] == logo
    assert saved["preprinted_mode"] is True
    assert saved["preprinted_top_mm"] == 30

    # Reject invalid image data URL
    r_bad = client.put("/api/invoice-templates/config", json={"logo_data_url": "not-an-image"})
    assert r_bad.status_code == 400


def test_all_10_templates_pdf_and_email_render(client, db, make_tenant):
    c_a, _ = make_tenant()
    sale = Sale(
        client_id=c_a.id,
        invoice_no="INV-TPL-001",
        sale_date=datetime(2026, 12, 6, 10, 0, tzinfo=timezone.utc),
        customer_name="Amit <script>alert(1)</script>",
        customer_phone="9876543210",
        doctor_name="Dr. Mehta",
        doctor_reg_no="MMC-991",
        subtotal=500.0,
        discount=25.0,
        discount_type="flat",
        discount_value=25.0,
        gst_percent=12.0,
        gst_amount=57.0,
        grand_total=532.0,
        payment_mode="UPI",
        status="paid",
        amount_paid=532.0,
    )
    db.add(sale)
    db.flush()
    item = SaleItem(
        client_id=c_a.id,
        sale_id=sale.id,
        product_name="Augmentin 625 Tab",
        quantity=2,
        unit_price=250.0,
        total_price=500.0,
        item_gst_percent=12.0,
        batch_no="AUG26",
        expiry_date=date(2027, 9, 1),
    )
    db.add(item)
    db.commit()

    _login(client)
    logo = _tiny_png_data_url()
    client.put(
        "/api/invoice-templates/config",
        json={"logo_data_url": logo, "shop_photo_data_url": logo, "show_shop_photo": True, "gstin": "27TEST1234Z1"},
    )

    for tpl in INVOICE_TEMPLATES:
        res = client.get(f"/api/invoice-templates/pdf/{sale.id}?template_id={tpl['id']}&paper_size={tpl['paper_default']}")
        assert res.status_code == 200, f"Failed PDF for {tpl['id']}"
        assert res.headers["content-type"] == "application/pdf"
        assert res.content.startswith(b"%PDF-"), f"Invalid PDF header for {tpl['id']}"

        shop = {
            "name": "Test Pharmacy",
            "address": "MG Road",
            "phone": "9999999999",
            "invoice_config": {"template_id": tpl["id"], "gstin": "27TEST1234Z1", "dl_no": "DL-123"},
        }
        subj, html, text = er.render_invoice_email(shop, sale, [item], 532.0, True)
        assert "INV-TPL-001" in subj
        assert "<script>" not in html
        assert "Augmentin 625 Tab" in html
        assert "Augmentin 625 Tab" in text
