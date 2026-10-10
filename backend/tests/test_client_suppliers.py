"""
Step 4c — suppliers router (app/routers/suppliers.py).

Flask's only supplier test is tests/test_tenant_isolation.py:test_supplier_isolation (ported below as
test_supplier_isolation_legacy_port). Everything else here is new, written from the Flask code
(app/client/routes.py def lines: api_get_suppliers 474 / api_get_supplier 493 / api_add_supplier 506 /
api_update_supplier 530 / api_delete_supplier 556 / _sup 571) plus the permission / tenant / read-only
guarantees every client endpoint must keep. Tests marked [D20] cover the one decided difference
(audit row written before the commit); tests marked [1:1] pin a Flask quirk that was kept on purpose.

Uses the real app (`client` fixture), not the probe: /api/suppliers is a real route now.
"""
from datetime import date, datetime, timedelta

from fastapi.testclient import TestClient

from app.core.auth import hash_password
from app.main import app
from app.models.business import Supplier
from app.models.platform import SupportHandoff
from app.models.tenant import AuditLog, Permission, Role, RolePermission, TenantUser

PW = "correct-horse-battery"

SHAPE = {"id", "agency_name", "contact_person", "mobile", "address", "gst_number", "notes", "created_at"}


def _login(c, username="ownerA", password=PW):
    r = c.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200
    return r


def _employee(db, client, perm_codes, username="emp"):
    role = Role(client_id=client.id, name=f"Role-{username}")
    db.add(role)
    db.flush()
    for code in perm_codes:
        perm = db.query(Permission).filter_by(code=code).one()
        db.add(RolePermission(role_id=role.id, permission_id=perm.id))
    emp = TenantUser(client_id=client.id, name="Emp", username=username,
                     password_hash=hash_password("pw-12345678"), role_id=role.id)
    db.add(emp)
    db.commit()
    return emp


def _supplier(db, client_id, agency_name="Acme Pharma", **kw):
    s = Supplier(client_id=client_id, agency_name=agency_name, **kw)
    db.add(s)
    db.commit()
    return s.id


def _get(db, sid):
    db.expire_all()   # the API wrote through another session — never read a stale identity-map copy
    return db.get(Supplier, sid)


def _names(r):
    return [s["agency_name"] for s in r.json()["suppliers"]]


# ── login required on every route ────────────────────────────────────────────

def test_every_route_requires_login(client, db, make_tenant):
    c, _ = make_tenant()
    sid = _supplier(db, c.id)
    denied = {"success": False, "error": "Access Denied"}
    for r in (
        client.get("/api/suppliers"),
        client.get(f"/api/suppliers/{sid}"),
        client.post("/api/suppliers", json={"agency_name": "X"}),
        client.put(f"/api/suppliers/{sid}", json={"agency_name": "X"}),
        client.delete(f"/api/suppliers/{sid}"),
    ):
        assert r.status_code == 403 and r.json() == denied
    assert _get(db, sid).agency_name == "Acme Pharma"


# ── GET list ─────────────────────────────────────────────────────────────────

def test_list_is_empty_for_a_new_shop(client, make_tenant):
    make_tenant()
    _login(client)
    r = client.get("/api/suppliers")
    assert r.status_code == 200 and r.json() == {"success": True, "suppliers": []}


def test_list_returns_the_flask_shape_newest_first(client, db, make_tenant):
    c, _ = make_tenant()
    first = _supplier(db, c.id, "First", contact_person="Ravi", mobile="9876543210",
                      address="MG Road", gst_number="27ABCDE1234F1Z5", notes="net 30")
    second = _supplier(db, c.id, "Second")
    _login(client)
    r = client.get("/api/suppliers")
    assert r.status_code == 200 and r.json()["success"] is True
    rows = r.json()["suppliers"]
    assert [s["id"] for s in rows] == [second, first]          # ORDER BY id DESC
    assert set(rows[1]) == SHAPE
    assert (rows[1]["agency_name"], rows[1]["contact_person"], rows[1]["mobile"], rows[1]["address"],
            rows[1]["gst_number"], rows[1]["notes"]) == \
        ("First", "Ravi", "9876543210", "MG Road", "27ABCDE1234F1Z5", "net 30")
    assert isinstance(rows[1]["created_at"], str)
    datetime.fromisoformat(rows[1]["created_at"])              # ISO-8601, same as Flask `.isoformat()`


def test_list_search_matches_name_contact_and_mobile_case_insensitively(client, db, make_tenant):
    c, _ = make_tenant()
    _supplier(db, c.id, "Sun Pharma", contact_person="Anil Kumar", mobile="9000011111")
    _supplier(db, c.id, "Moon Distributors", contact_person="Sunita", mobile="9000022222")
    _supplier(db, c.id, "Star Agency", contact_person="Raj", mobile="9111133333")
    _login(client)
    assert sorted(_names(client.get("/api/suppliers", params={"q": "SUN"}))) == ["Moon Distributors", "Sun Pharma"]
    assert _names(client.get("/api/suppliers", params={"q": "anil"})) == ["Sun Pharma"]            # contact_person
    assert _names(client.get("/api/suppliers", params={"q": "911113"})) == ["Star Agency"]        # mobile
    assert _names(client.get("/api/suppliers", params={"q": "zzz-no-match"})) == []


def test_list_search_trims_and_blank_q_means_all(client, db, make_tenant):
    c, _ = make_tenant()
    _supplier(db, c.id, "Alpha")
    _supplier(db, c.id, "Beta")
    _login(client)
    assert _names(client.get("/api/suppliers", params={"q": "  alpha  "})) == ["Alpha"]
    assert sorted(_names(client.get("/api/suppliers", params={"q": "   "}))) == ["Alpha", "Beta"]
    assert sorted(_names(client.get("/api/suppliers", params={"q": ""}))) == ["Alpha", "Beta"]


def test_list_and_get_need_no_permission_even_for_an_employee_with_none(client, db, make_tenant):
    c, _ = make_tenant()
    sid = _supplier(db, c.id)
    _employee(db, c, [])
    _login(client, "emp", "pw-12345678")
    assert client.get("/api/suppliers").status_code == 200        # Flask GETs have no @permission_required
    assert client.get(f"/api/suppliers/{sid}").status_code == 200


def test_list_only_shows_this_shops_suppliers(client, db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    _supplier(db, a.id, "A-only")
    _supplier(db, b.id, "B-only")
    _login(client, "ownerA")
    assert _names(client.get("/api/suppliers")) == ["A-only"]
    assert _names(client.get("/api/suppliers", params={"q": "B-only"})) == []   # search can't reach B either


# ── GET one ──────────────────────────────────────────────────────────────────

def test_get_one_returns_the_supplier(client, db, make_tenant):
    c, _ = make_tenant()
    sid = _supplier(db, c.id, "Solo", mobile="123")
    _login(client)
    r = client.get(f"/api/suppliers/{sid}")
    assert r.status_code == 200 and r.json()["success"] is True
    assert set(r.json()["supplier"]) == SHAPE
    assert (r.json()["supplier"]["id"], r.json()["supplier"]["agency_name"], r.json()["supplier"]["mobile"]) == \
        (sid, "Solo", "123")


def test_get_unknown_id_is_404_supplier_not_found(client, make_tenant):
    make_tenant()
    _login(client)
    r = client.get("/api/suppliers/99999")
    assert r.status_code == 404 and r.json() == {"success": False, "error": "Supplier not found."}


def test_get_another_shops_supplier_is_404(client, db, make_tenant):
    make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    b_sid = _supplier(db, b.id, "B-only")
    _login(client, "ownerA")
    r = client.get(f"/api/suppliers/{b_sid}")
    assert r.status_code == 404 and r.json() == {"success": False, "error": "Supplier not found."}


def test_non_numeric_id_is_a_plain_404_like_flasks_int_converter_1to1(client, make_tenant):
    make_tenant()
    _login(client)
    for method in ("get", "put", "delete"):
        r = getattr(client, method)("/api/suppliers/abc")
        assert r.status_code == 404, method
        assert r.json()["success"] is False


# ── POST create ──────────────────────────────────────────────────────────────

def test_create_saves_a_row_and_returns_its_id(client, db, make_tenant):
    c, _ = make_tenant()
    _login(client)
    r = client.post("/api/suppliers", json={
        "agency_name": "Cipla Dist", "contact_person": "Mr Shah", "mobile": "9999900000",
        "address": "Pune", "gst_number": "27AAAAA0000A1Z5", "notes": "COD"})
    assert r.status_code == 200 and r.json()["success"] is True
    sid = r.json()["id"]
    assert set(r.json()) == {"success", "id"}
    s = _get(db, sid)
    assert (s.client_id, s.agency_name, s.contact_person, s.mobile, s.address, s.gst_number, s.notes) == \
        (c.id, "Cipla Dist", "Mr Shah", "9999900000", "Pune", "27AAAAA0000A1Z5", "COD")
    assert s.created_at is not None
    assert client.get(f"/api/suppliers/{sid}").json()["supplier"]["agency_name"] == "Cipla Dist"


def test_create_strips_whitespace_and_defaults_missing_fields_to_empty_string(client, db, make_tenant):
    make_tenant()
    _login(client)
    sid = client.post("/api/suppliers", json={"agency_name": "  Padded Name  ", "mobile": " 555 "}).json()["id"]
    s = _get(db, sid)
    assert (s.agency_name, s.mobile) == ("Padded Name", "555")
    assert (s.contact_person, s.address, s.gst_number, s.notes) == ("", "", "", "")   # '' not NULL, like Flask


def test_create_without_a_name_is_400(client, db, make_tenant):
    make_tenant()
    _login(client)
    bad_bodies = (
        {"json": {}}, {"json": {"agency_name": ""}}, {"json": {"agency_name": "   "}},
        {"json": {"agency_name": None, "mobile": "1"}}, {"json": {"mobile": "1"}},
        {"content": b""}, {"content": b"{not json"}, {"content": b"[]"}, {"content": b'"x"'},
    )
    for kwargs in bad_bodies:
        r = client.post("/api/suppliers", **kwargs)
        assert r.status_code == 400 and r.json() == {"success": False, "error": "Agency name is required."}, kwargs
    assert db.query(Supplier).count() == 0


def test_create_reads_json_even_without_json_content_type(client, db, make_tenant):
    """Flask: get_json(force=True) ignores Content-Type."""
    make_tenant()
    _login(client)
    r = client.post("/api/suppliers", content=b'{"agency_name": "Plain"}', headers={"Content-Type": "text/plain"})
    assert r.status_code == 200
    assert _get(db, r.json()["id"]).agency_name == "Plain"


def test_create_ignores_client_id_and_id_in_the_body(client, db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    _login(client, "ownerA")
    r = client.post("/api/suppliers", json={"agency_name": "Mine", "client_id": b.id, "id": 424242})
    assert r.status_code == 200
    s = _get(db, r.json()["id"])
    assert s.client_id == a.id and s.id != 424242
    assert db.query(Supplier).filter_by(client_id=b.id).count() == 0


def test_create_writes_no_audit_row_because_flask_never_logged_it_1to1(client, db, make_tenant):
    make_tenant()
    _login(client)
    client.post("/api/suppliers", json={"agency_name": "Quiet"})
    assert db.query(AuditLog).filter(AuditLog.action.like("supplier.%")).count() == 0


def test_create_non_string_value_is_a_500_like_flask_1to1(db, make_tenant):
    """Flask: `(123 or "").strip()` raises -> generic 500; nothing is saved."""
    make_tenant()
    with TestClient(app, raise_server_exceptions=False) as c:
        _login(c)
        r = c.post("/api/suppliers", json={"agency_name": 123})
    assert r.status_code == 500
    assert r.json() == {"success": False, "error": "Something went wrong. Please try again."}
    assert db.query(Supplier).count() == 0


# ── POST: who may create ─────────────────────────────────────────────────────

def test_employee_without_supplier_create_cannot_create(client, db, make_tenant):
    c, _ = make_tenant()
    _employee(db, c, ["supplier.view", "supplier.edit", "supplier.delete"])
    _login(client, "emp", "pw-12345678")
    r = client.post("/api/suppliers", json={"agency_name": "Hack"})
    assert r.status_code == 403
    assert r.json() == {"success": False, "error": "Missing permission: supplier.create"}
    assert db.query(Supplier).count() == 0


def test_employee_with_supplier_create_can_create(client, db, make_tenant):
    c, _ = make_tenant()
    _employee(db, c, ["supplier.create"])
    _login(client, "emp", "pw-12345678")
    r = client.post("/api/suppliers", json={"agency_name": "Allowed"})
    assert r.status_code == 200
    assert _get(db, r.json()["id"]).client_id == c.id


# ── PUT update ───────────────────────────────────────────────────────────────

def test_update_replaces_every_field_and_logs_audit_D20(client, db, make_tenant):
    c, owner = make_tenant()
    sid = _supplier(db, c.id, "Old Name", contact_person="Old C", mobile="1", address="Old A",
                    gst_number="OLDGST", notes="old notes")
    _login(client)
    r = client.put(f"/api/suppliers/{sid}", json={
        "agency_name": "  New Name ", "contact_person": "New C", "mobile": "2",
        "address": "New A", "gst_number": "NEWGST", "notes": "new notes"})
    assert r.status_code == 200 and r.json() == {"success": True, "message": "Supplier updated."}
    s = _get(db, sid)
    assert (s.agency_name, s.contact_person, s.mobile, s.address, s.gst_number, s.notes) == \
        ("New Name", "New C", "2", "New A", "NEWGST", "new notes")
    row = db.query(AuditLog).filter_by(action="supplier.edit").one()      # [D20] really committed
    assert (row.client_id, row.user_id, row.user_label) == (c.id, owner.id, owner.name)
    assert row.details == f"Updated supplier 'New Name' (id={sid})"


def test_update_is_a_full_replace_omitted_optional_fields_become_empty_1to1(client, db, make_tenant):
    c, _ = make_tenant()
    sid = _supplier(db, c.id, "Keep?", contact_person="Ravi", mobile="999", address="A", gst_number="G", notes="N")
    _login(client)
    assert client.put(f"/api/suppliers/{sid}", json={"agency_name": "Keep?"}).status_code == 200
    s = _get(db, sid)
    assert (s.contact_person, s.mobile, s.address, s.gst_number, s.notes) == ("", "", "", "", "")


def test_update_without_a_name_is_400_and_changes_nothing(client, db, make_tenant):
    c, _ = make_tenant()
    sid = _supplier(db, c.id, "Stay", mobile="777")
    _login(client)
    for kwargs in ({"json": {}}, {"json": {"agency_name": "  "}}, {"json": {"mobile": "1"}}, {"content": b"nope"}):
        r = client.put(f"/api/suppliers/{sid}", **kwargs)
        assert r.status_code == 400 and r.json() == {"success": False, "error": "Agency name is required."}, kwargs
    s = _get(db, sid)
    assert (s.agency_name, s.mobile) == ("Stay", "777")
    assert db.query(AuditLog).filter_by(action="supplier.edit").count() == 0


def test_update_checks_the_name_before_the_id_so_blank_name_plus_unknown_id_is_400_1to1(client, make_tenant):
    make_tenant()
    _login(client)
    r = client.put("/api/suppliers/99999", json={"agency_name": ""})
    assert r.status_code == 400 and r.json()["error"] == "Agency name is required."


def test_update_unknown_id_is_404_and_logs_nothing(client, db, make_tenant):
    make_tenant()
    _login(client)
    r = client.put("/api/suppliers/99999", json={"agency_name": "Ghost"})
    assert r.status_code == 404 and r.json() == {"success": False, "error": "Supplier not found."}
    assert db.query(AuditLog).filter_by(action="supplier.edit").count() == 0


def test_update_another_shops_supplier_is_404_and_leaves_it_untouched(client, db, make_tenant):
    make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    b_sid = _supplier(db, b.id, "B-original", mobile="b-mobile")
    _login(client, "ownerA")
    r = client.put(f"/api/suppliers/{b_sid}", json={"agency_name": "Hijacked", "mobile": "x"})
    assert r.status_code == 404 and r.json()["error"] == "Supplier not found."
    s = _get(db, b_sid)
    assert (s.agency_name, s.mobile) == ("B-original", "b-mobile")
    assert db.query(AuditLog).filter_by(action="supplier.edit").count() == 0


def test_update_cannot_move_a_supplier_to_another_shop_or_change_its_id(client, db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    sid = _supplier(db, a.id, "Mine")
    _login(client, "ownerA")
    r = client.put(f"/api/suppliers/{sid}", json={"agency_name": "Still mine", "client_id": b.id, "id": 99999})
    assert r.status_code == 200
    s = _get(db, sid)
    assert s.client_id == a.id and s.agency_name == "Still mine"
    assert db.get(Supplier, 99999) is None


def test_employee_without_supplier_edit_cannot_update(client, db, make_tenant):
    c, _ = make_tenant()
    sid = _supplier(db, c.id, "Safe")
    _employee(db, c, ["supplier.view", "supplier.create", "supplier.delete"])
    _login(client, "emp", "pw-12345678")
    r = client.put(f"/api/suppliers/{sid}", json={"agency_name": "Hack"})
    assert r.status_code == 403
    assert r.json() == {"success": False, "error": "Missing permission: supplier.edit"}
    assert _get(db, sid).agency_name == "Safe"
    assert db.query(AuditLog).filter_by(action="supplier.edit").count() == 0


def test_employee_with_supplier_edit_can_update_and_audit_names_them(client, db, make_tenant):
    c, _ = make_tenant()
    sid = _supplier(db, c.id, "Before")
    emp = _employee(db, c, ["supplier.edit"])
    _login(client, "emp", "pw-12345678")
    assert client.put(f"/api/suppliers/{sid}", json={"agency_name": "After"}).status_code == 200
    assert _get(db, sid).agency_name == "After"
    assert db.query(AuditLog).filter_by(action="supplier.edit").one().user_id == emp.id


# ── DELETE ───────────────────────────────────────────────────────────────────

def test_delete_removes_the_supplier_and_logs_audit_D20(client, db, make_tenant):
    c, owner = make_tenant()
    sid = _supplier(db, c.id, "Doomed")
    keep = _supplier(db, c.id, "Survivor")
    _login(client)
    r = client.delete(f"/api/suppliers/{sid}")
    assert r.status_code == 200 and r.json() == {"success": True, "message": "Supplier deleted."}
    assert _get(db, sid) is None and _get(db, keep) is not None
    row = db.query(AuditLog).filter_by(action="supplier.delete").one()   # [D20] really committed
    assert (row.client_id, row.user_id, row.user_label) == (c.id, owner.id, owner.name)
    assert row.details == f"Deleted supplier 'Doomed' (id={sid})"
    assert client.get(f"/api/suppliers/{sid}").status_code == 404


def test_delete_unknown_id_is_still_200_and_logs_nothing_1to1(client, db, make_tenant):
    make_tenant()
    _login(client)
    r = client.delete("/api/suppliers/99999")
    assert r.status_code == 200 and r.json() == {"success": True, "message": "Supplier deleted."}
    assert db.query(AuditLog).filter_by(action="supplier.delete").count() == 0


def test_delete_another_shops_supplier_is_a_silent_200_and_deletes_nothing_1to1(client, db, make_tenant):
    """Suppliers keep Flask's silent-200 (the D14 404 is for products only)."""
    make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    b_sid = _supplier(db, b.id, "B-only")
    _login(client, "ownerA")
    r = client.delete(f"/api/suppliers/{b_sid}")
    assert r.status_code == 200 and r.json() == {"success": True, "message": "Supplier deleted."}
    assert _get(db, b_sid) is not None
    assert db.query(AuditLog).filter_by(action="supplier.delete").count() == 0


def test_delete_twice_is_200_both_times_but_audits_once(client, db, make_tenant):
    c, _ = make_tenant()
    sid = _supplier(db, c.id, "Once")
    _login(client)
    assert client.delete(f"/api/suppliers/{sid}").status_code == 200
    assert client.delete(f"/api/suppliers/{sid}").status_code == 200
    assert db.query(AuditLog).filter_by(action="supplier.delete").count() == 1


def test_employee_without_supplier_delete_cannot_delete(client, db, make_tenant):
    c, _ = make_tenant()
    sid = _supplier(db, c.id, "Safe")
    _employee(db, c, ["supplier.view", "supplier.create", "supplier.edit"])
    _login(client, "emp", "pw-12345678")
    r = client.delete(f"/api/suppliers/{sid}")
    assert r.status_code == 403
    assert r.json() == {"success": False, "error": "Missing permission: supplier.delete"}
    assert _get(db, sid) is not None
    assert db.query(AuditLog).filter_by(action="supplier.delete").count() == 0


def test_employee_with_supplier_delete_can_delete(client, db, make_tenant):
    c, _ = make_tenant()
    sid = _supplier(db, c.id, "Bye")
    _employee(db, c, ["supplier.delete"])
    _login(client, "emp", "pw-12345678")
    assert client.delete(f"/api/suppliers/{sid}").status_code == 200
    assert _get(db, sid) is None


# ── read-only (expired / suspended) ──────────────────────────────────────────

def test_expired_tenant_can_read_but_not_write(client, db, make_tenant):
    c, _ = make_tenant()
    sid = _supplier(db, c.id, "Frozen")
    _login(client)
    c.subscription_expiry = date.today() - timedelta(days=1)
    db.commit()
    assert client.get("/api/suppliers").status_code == 200
    assert client.get(f"/api/suppliers/{sid}").status_code == 200
    readonly = "Subscription expired or account suspended. Read-only mode."
    for r in (
        client.post("/api/suppliers", json={"agency_name": "New"}),
        client.put(f"/api/suppliers/{sid}", json={"agency_name": "Changed"}),
        client.delete(f"/api/suppliers/{sid}"),
    ):
        assert r.status_code == 403 and r.json()["error"] == readonly
    assert _names(client.get("/api/suppliers")) == ["Frozen"]
    assert db.query(AuditLog).filter(AuditLog.action.like("supplier.%")).count() == 0


def test_suspended_tenant_cannot_write(client, db, make_tenant):
    c, _ = make_tenant()
    sid = _supplier(db, c.id, "Frozen")
    _login(client)
    c.status = "suspended"
    db.commit()
    assert client.post("/api/suppliers", json={"agency_name": "New"}).status_code == 403
    assert client.delete(f"/api/suppliers/{sid}").status_code == 403
    assert _get(db, sid) is not None


# ── tenant isolation, end to end ─────────────────────────────────────────────

def test_two_shops_never_see_or_change_each_others_suppliers(db, make_tenant):
    a, _ = make_tenant("Shop A", "ownerA")
    b, _ = make_tenant("Shop B", "ownerB")
    with TestClient(app) as ca, TestClient(app) as cb:
        _login(ca, "ownerA")
        _login(cb, "ownerB")
        a_sid = ca.post("/api/suppliers", json={"agency_name": "Only A"}).json()["id"]
        b_sid = cb.post("/api/suppliers", json={"agency_name": "Only B"}).json()["id"]
        assert _names(ca.get("/api/suppliers")) == ["Only A"]
        assert _names(cb.get("/api/suppliers")) == ["Only B"]
        assert ca.get(f"/api/suppliers/{b_sid}").status_code == 404
        assert cb.put(f"/api/suppliers/{a_sid}", json={"agency_name": "X"}).status_code == 404
        cb.delete(f"/api/suppliers/{a_sid}")                    # silent no-op (1:1)
        assert _names(ca.get("/api/suppliers")) == ["Only A"]
    assert _get(db, a_sid).client_id == a.id and _get(db, b_sid).client_id == b.id


def test_supplier_isolation_legacy_port(db, make_tenant):
    """Port of billing_app_full/tests/test_tenant_isolation.py:test_supplier_isolation (same scenario and asserts)."""
    make_tenant("Shop A", "ownerA")
    make_tenant("Shop B", "ownerB")
    with TestClient(app) as ca, TestClient(app) as cb:
        _login(ca, "ownerA")
        _login(cb, "ownerB")
        resp = ca.post("/api/suppliers", json={"agency_name": "Shop A's Distributor"})
        assert resp.status_code == 200
        assert "id" in resp.json()
        listing = cb.get("/api/suppliers").json()
        assert "Shop A's Distributor" not in [s["agency_name"] for s in listing["suppliers"]]


# ── audit in support mode [D20] ──────────────────────────────────────────────

def test_audit_row_in_support_mode_names_the_real_actor_D20(client, db, make_tenant):
    c, owner = make_tenant()
    sid = _supplier(db, c.id, "Via support")
    db.add(SupportHandoff(token="tok-sup", tenant_user_id=owner.id, client_id=c.id,
                          acting_super_admin_id=7, acting_super_admin_username="root"))
    db.commit()
    assert client.get("/api/auth/support-handoff/tok-sup", follow_redirects=False).status_code == 302
    assert client.put(f"/api/suppliers/{sid}", json={"agency_name": "Edited"}).status_code == 200
    assert client.delete(f"/api/suppliers/{sid}").status_code == 200
    expected = f"{owner.name} (via Support Mode — Super Admin 'root')"
    rows = db.query(AuditLog).filter(AuditLog.action.like("supplier.%")).all()
    assert sorted(r.action for r in rows) == ["supplier.delete", "supplier.edit"]
    assert all(r.user_label == expected for r in rows)
