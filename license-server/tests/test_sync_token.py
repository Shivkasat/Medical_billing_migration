"""S5c: the sync access token endpoint and the revocation push queue. The sync server's verifier is loaded BY PATH from ../sync-server (not imported as a
package) so the two projects stay independent but the token format is proven against the real verifier."""
from __future__ import annotations

import importlib.util
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from license_server.models import SyncNotification
from license_server.services import sync_push
from license_server.verify import TokenError, verify_licence_token

from .conftest import activate, code, fp, nonce

SYNC_TOKENS = Path(__file__).resolve().parents[2] / "sync-server" / "sync_server" / "tokens.py"
needs_sync_server = pytest.mark.skipif(not SYNC_TOKENS.exists(), reason="sync-server is not next to license-server")


def sync_verifier():
    spec = importlib.util.spec_from_file_location("sync_tokens_under_test", SYNC_TOKENS)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def sync_token(client, act, device="pc-1", *, n=None, secret=None, tenant_id=None):
    body = {"device_id": act["device_id"], "device_secret": secret or act["device_secret"], "fingerprint_hash": fp(device), "nonce": n or nonce(), "app_version": "0.1.0"}
    if tenant_id:
        body["tenant_id"] = tenant_id
    return client.post("/v1/sync/token", json=body)


class FakeTransport:
    def __init__(self, codes=None, raise_os=False):
        self.calls, self.codes, self.raise_os = [], list(codes or []), raise_os

    def post(self, path, bearer, body):
        self.calls.append((path, bearer, body))
        if self.raise_os:
            raise OSError("unreachable")
        return self.codes.pop(0) if self.codes else 200


def rows(app):
    ctx = app.state.ctx
    with ctx.sessionmaker() as s:
        return s.execute(select(SyncNotification).order_by(SyncNotification.id)).scalars().all()


# ---------------------------------------------------------------- the endpoint
@needs_sync_server
def test_the_token_is_accepted_by_the_real_sync_verifier_and_refused_by_the_licence_verifier(client, admin, accepted, clock, signer):
    lic = admin.new_licence()
    act = activate(client, lic["key"]).json()
    r = sync_token(client, act, tenant_id=lic["store_id"])
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["expires_in"] == 3600 and body["tenant_id"] == lic["store_id"] and body["kid"] == signer.kid
    sv = sync_verifier()
    claims = sv.verify_sync_token(body["token"], accepted, now=clock.now())
    assert claims["tenant_id"] == lic["store_id"] and str(claims["device_id"]) == act["device_id"] and str(claims["licence_id"]) == lic["id"]
    assert (claims["expires_at"] - claims["issued_at"]).total_seconds() == 3600
    with pytest.raises(TokenError):
        verify_licence_token(body["token"], accepted)                      # a sync token is not a licence token
    licence_token = client.post("/v1/licences/refresh", json={"device_id": act["device_id"], "device_secret": act["device_secret"], "fingerprint_hash": fp("pc-1"),
                                                                 "nonce": nonce()}).json()["token"]
    with pytest.raises(sv.TokenError):
        sv.verify_sync_token(licence_token, accepted, now=clock.now())      # a licence token (same key) is not a sync token
    clock.advance(hours=1, seconds=1)
    with pytest.raises(sv.TokenError):
        sv.verify_sync_token(body["token"], accepted, now=clock.now())      # short lived


def test_the_ttl_is_a_setting(tmp_path, signer, clock, engine):
    from fastapi.testclient import TestClient
    from license_server.main import create_app
    from .conftest import Admin, make_settings
    app = create_app(make_settings(tmp_path, signer, LICENSE_SYNC_TOKEN_TTL_SECONDS=900), signer=signer, clock=clock, engine=engine)
    with TestClient(app) as c:
        lic = Admin(c, app).new_licence()
        assert sync_token(c, activate(c, lic["key"]).json()).json()["expires_in"] == 900


def test_same_proof_as_a_refresh_every_failure_is_a_clear_code(client, admin, clock):
    lic = admin.new_licence()
    act = activate(client, lic["key"]).json()
    assert code(sync_token(client, act, secret="z" * 40)) == "device_auth_failed"
    assert code(sync_token(client, act, device="other-pc")) == "fingerprint_mismatch"
    assert code(sync_token(client, dict(act, device_id="22222222-2222-2222-2222-222222222222"))) == "device_unknown"
    assert code(sync_token(client, act, tenant_id="CL-OTHER")) == "wrong_tenant"
    n = nonce()
    assert sync_token(client, act, n=n).status_code == 200
    assert code(sync_token(client, act, n=n)) == "nonce_replayed"
    assert client.post("/v1/sync/token", json={"device_id": act["device_id"]}).status_code == 422


def test_no_token_for_a_revoked_licence_an_expired_licence_or_a_deactivated_device(client, admin, clock):
    lic = admin.new_licence()
    act = activate(client, lic["key"]).json()
    admin.post(f"/admin/v1/licences/{lic['id']}/revoke", {"reason": "unpaid"})
    assert code(sync_token(client, act)) == "licence_revoked"
    admin.post(f"/admin/v1/licences/{lic['id']}/reinstate")
    assert sync_token(client, act).status_code == 200
    admin.post(f"/admin/v1/devices/{act['device_id']}/deactivate")
    assert code(sync_token(client, act)) == "device_deactivated"
    lic2 = admin.new_licence(store_id="CL-TWO00001")
    act2 = activate(client, lic2["key"], "pc-2").json()
    clock.advance(days=400)
    admin.relogin()
    assert code(sync_token(client, act2, "pc-2")) == "licence_expired"


def test_the_token_expiry_claim_follows_the_licence_end_date(client, admin, clock, accepted):
    lic = admin.new_licence()
    act = activate(client, lic["key"]).json()
    tok = sync_token(client, act).json()["token"]
    import base64, json
    payload = json.loads(base64.urlsafe_b64decode(tok.split(".")[1] + "=="))
    assert payload["licence_expires_at"] == lic["licence"]["expires_at"] and payload["scope"] == "sync" and payload["device_id"] == act["device_id"]


# ---------------------------------------------------------------- the revocation queue
def test_a_status_change_is_queued_in_the_same_transaction_for_every_path(client, admin, app):
    lic = admin.new_licence(store_id="CL-QUEUE001")
    a = activate(client, lic["key"], "pc-1").json()
    b = activate(client, lic["key"], "pc-2").json()
    assert rows(app) == []
    client.post("/v1/devices/deactivate", json={"device_id": a["device_id"], "device_secret": a["device_secret"]})
    client.post("/v1/devices/deactivate", json={"device_id": a["device_id"], "device_secret": a["device_secret"]})          # idempotent retry: no second row
    r = rows(app)
    assert [(x.store_id, str(x.licence_device_id), x.new_status, x.status) for x in r] == [("CL-QUEUE001", a["device_id"], "revoked", "pending")]
    admin.post(f"/admin/v1/licences/{lic['id']}/revoke", {"reason": "unpaid"})                                           # only b is still active
    admin.post(f"/admin/v1/licences/{lic['id']}/reinstate")
    got = [(str(x.licence_device_id), x.new_status) for x in rows(app)]
    assert got == [(a["device_id"], "revoked"), (b["device_id"], "revoked"), (b["device_id"], "active")]
    admin.post(f"/admin/v1/devices/{b['device_id']}/deactivate")
    assert [(str(x.licence_device_id), x.new_status) for x in rows(app)][-1] == (b["device_id"], "revoked")


def test_delivery_signs_an_ops_token_the_sync_server_accepts_and_marks_done(client, admin, app, accepted, clock):
    lic = admin.new_licence(store_id="CL-QUEUE002")
    a = activate(client, lic["key"]).json()
    admin.post(f"/admin/v1/devices/{a['device_id']}/deactivate")
    t = FakeTransport()
    out = sync_push.deliver_pending(app.state.ctx, t)
    assert out == {"sent": 1, "failed": 0, "waiting": 0}
    path, bearer, body = t.calls[0]
    assert path == f"/v1/ops/tenants/CL-QUEUE002/licence-devices/{a['device_id']}/status" and body["status"] == "revoked"
    if SYNC_TOKENS.exists():
        assert sync_verifier().verify_ops_token(bearer, accepted, now=clock.now()) == {"sub": "licence-server", "role": "licence-service"}
    assert sync_push.deliver_pending(app.state.ctx, FakeTransport())["sent"] == 0                                           # nothing is sent twice
    assert rows(app)[0].status == "done" and rows(app)[0].done_at is not None


def test_an_unreachable_or_failing_sync_server_keeps_the_row_and_backs_off(client, admin, app, clock):
    lic = admin.new_licence(store_id="CL-QUEUE003")
    a = activate(client, lic["key"]).json()
    admin.post(f"/admin/v1/devices/{a['device_id']}/deactivate")
    ctx = app.state.ctx
    assert sync_push.deliver_pending(ctx, FakeTransport(raise_os=True)) == {"sent": 0, "failed": 1, "waiting": 1}
    r = rows(app)[0]
    assert r.status == "pending" and r.attempts == 1 and r.next_attempt_at == clock.now() + timedelta(seconds=60) and "unreachable" in r.last_error
    assert sync_push.deliver_pending(ctx, FakeTransport())["sent"] == 0                    # not due yet: no call
    clock.advance(seconds=61)
    assert sync_push.deliver_pending(ctx, FakeTransport([500]))["failed"] == 1 and rows(app)[0].attempts == 2
    clock.advance(hours=1)
    assert sync_push.deliver_pending(ctx, FakeTransport([200])) == {"sent": 1, "failed": 0, "waiting": 0}


def test_without_a_sync_server_address_rows_wait_and_nothing_is_attempted(client, admin, app):
    lic = admin.new_licence(store_id="CL-QUEUE004")
    a = activate(client, lic["key"]).json()
    admin.post(f"/admin/v1/devices/{a['device_id']}/deactivate")
    assert sync_push.deliver_pending(app.state.ctx)["disabled"] is True
    assert rows(app)[0].status == "pending" and rows(app)[0].attempts == 0


def test_the_sync_server_address_must_be_https_or_loopback():
    with pytest.raises(ValueError):
        sync_push.HttpSyncOpsTransport("http://sync.example.com")
    sync_push.HttpSyncOpsTransport("https://sync.example.com")
    sync_push.HttpSyncOpsTransport("http://127.0.0.1:8490")
