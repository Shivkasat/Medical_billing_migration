"""S5c: the whole chain with REAL parts: licence server (S3a + the new sync-token endpoint and revocation queue) -> desktop licence manager (sync_token) ->
sync agent -> real sync server. Nothing is mocked except the network (in-process transports)."""
from __future__ import annotations

import json

import pytest

from tests import licence_harness as LH

pytestmark = pytest.mark.skipif(not LH.HAVE_SERVER, reason="license-server is not next to backend")

if LH.HAVE_SERVER:
    from license_server.services import sync_push
    from tests.sync_harness import Desk, ServerRig, sync_both
    from app.sync.agent import SyncAgent, TokenCache


@pytest.fixture(autouse=True)
def hooks_on(monkeypatch):
    monkeypatch.setenv("MEDVERSE_LEDGER", "1")
    monkeypatch.setenv("MEDVERSE_SYNC_CAPTURE", "1")


class Chain:
    def __init__(self, tmp_path):
        self.world = LH.World(tmp_path)
        w = self.world
        keyfile = w.tmp / f"pub-{w.active_kid}.json"
        doc = json.loads(keyfile.read_text())
        ops = w.tmp / "ops-from-licence.json"
        ops.write_text(json.dumps({**doc, "purpose": "sync-ops"}))                     # the licence server's public key, as an ops key of the sync server
        self.rig = ServerRig(tmp_path, device_keys_file=keyfile, ops_keys_file=ops, clock=w.clock)
        self.lic = w.new_licence()
        self.desks = []

    def desk(self, name):
        d = Desk(self.rig, name, self.world.tmp)
        desktop = self.world.desktop(name.lower())
        desktop.activate(self.lic["key"])

        def provider():
            r = desktop.manager.sync_token()
            return r.token, r.expires_in, r.outcome
        d.agent = SyncAgent(d.sf, d.transport, TokenCache(provider), label=name)
        d.desktop = desktop
        self.desks.append(d)
        return d

    def deliver(self):
        rig = self.rig

        class T:
            def post(self, path, bearer, body):
                return rig.client.post(path, json=body, headers={"Authorization": "Bearer " + bearer}).status_code
        return sync_push.deliver_pending(self.world.app.state.ctx, T())

    def close(self):
        for d in self.desks:
            d.close()
        self.rig.close()


@pytest.fixture
def chain(tmp_path):
    c = Chain(tmp_path)
    yield c
    c.close()


def test_a_token_from_the_real_licence_server_opens_the_real_sync_server_and_two_devices_converge(chain):
    a, b = chain.desk("A"), chain.desk("B")
    pid = a.add_product("P")
    a.buy(pid, 25)
    a.sell(pid, 5, "INV-1")
    sync_both(a, b)
    assert a.state() == b.state() and b.state()["products"]["P"][0] == 20
    assert a.agent.blocked() is None and chain.rig.client.get("/healthz").status_code == 200


def test_deactivating_a_device_at_the_licence_server_revokes_it_at_the_sync_server_through_the_queue(chain):
    a, b = chain.desk("A"), chain.desk("B")
    a.add_product("P")
    sync_both(a, b)
    w = chain.world
    a_dev = a.desktop.record()["licence"]["device_id"]
    assert w.admin("POST", f"/devices/{a_dev}/deactivate").status_code == 200
    out = chain.deliver()
    assert out["sent"] >= 1 and out["waiting"] == 0
    a.buy(a.add_product("Q"), 3)
    a.agent.run_cycle()
    assert a.agent.blocked() in ("device_revoked", "licence_device_deactivated")                          # the sync server said so (token still fresh) or the licence server did
    assert b.agent.run_cycle()["registered"] is True and b.agent.blocked() is None                         # the other device keeps working


def test_the_manager_reports_every_sync_token_outcome_and_stores_a_licence_verdict(tmp_path):
    w = LH.World(tmp_path)
    lic = w.new_licence()
    d = w.desktop("pc-1")
    assert d.manager.sync_token().outcome == "no_licence"                       # not activated yet
    d.activate(lic["key"])
    ok = d.manager.sync_token()
    assert ok.outcome == "ok" and ok.token.count(".") == 2 and ok.expires_in == 3600 and ok.tenant_id == lic["store_id"]
    assert d.manager.sync_token().outcome == "ok"                               # a fresh nonce every time: no replay problem
    w.transport.down = True
    assert d.manager.sync_token().outcome == "offline"                          # no network is not a verdict
    assert d.status().state == "valid"
    w.transport.down = False
    assert w.admin("POST", f"/licences/{lic['id']}/revoke", {"reason": "unpaid"}).status_code == 200
    r = d.manager.sync_token()
    assert r.outcome == "verdict:licence_revoked" and r.token is None
    assert d.status().state != "valid"                                          # the verdict is stored exactly like a refresh would store it
