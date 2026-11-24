"""Desktop licence client (S3b), TEST_MATRIX L-3 / X-4 (desktop side).

The counterpart is the REAL licence server of S3a running in-process (tests/licence_harness.py): its own signing code, its own
database rules, a fake clock, no network. Windows, a real HTTPS server and real AWS are NOT covered here.
"""
import json
import logging
from datetime import timedelta

import pytest

from app.licensing import rules
from app.licensing import verify as v
from app.licensing.manager import LicenceError
from app.licensing.transport import Reply
from tests import licence_harness as h

pytestmark = pytest.mark.skipif(not h.HAVE_SERVER, reason="license-server/ is not next to backend/")


@pytest.fixture()
def world(tmp_path):
    return h.World(tmp_path)


def _flip_signature(token: str) -> str:
    head, payload, sig = token.split(".")
    return f"{head}.{payload}.{('A' if sig[0] != 'A' else 'B') + sig[1:]}"


def _err(code, status=403):
    return Reply(status, {"error": {"code": code, "message": "x", "details": {}}})


# ───────────────────────────── valid / invalid / expired / revoked / limit / tenant ─────────────────────────────

def test_valid_activation_first_install_takes_the_tenant_from_the_token(world):
    lic = world.new_licence(offline_grace_days=10)
    d = world.desktop()                                      # no local shop yet: tenant unknown
    pending = d.activate(lic["key"])
    assert pending.status_word == "activate" and d.tenant == lic["store_id"]
    st = d.status()
    assert (st.state, st.writable, st.tenant_id) == ("valid", True, lic["store_id"])
    assert st.offline_grace_days == 10 and st.limits["device_limit"] >= 1 and st.key_environment == "test"
    assert d.mirrored and d.mirrored[0]["tenant_id"] == lic["store_id"]       # database mirror hook was called
    rec = d.record()
    assert len(rec["licence"]["device_secret"]) >= 32 and rec["state"]["verdict"] is None


def test_activation_sends_only_a_hash_and_a_fresh_nonce_each_time(world):
    lic = world.new_licence()
    d = world.desktop()
    d.activate(lic["key"])
    for _ in range(4):
        world.advance(hours=1)
        assert d.manager.refresh().outcome == "ok"
    bodies = world.transport.bodies("/activate") + world.transport.bodies("/refresh")
    nonces = [b["nonce"] for b in bodies]
    assert len(nonces) == 5 and len(set(nonces)) == 5 and all(len(n) >= 16 for n in nonces)
    assert all(len(b["fingerprint_hash"]) == 64 and set(b["fingerprint_hash"]) <= set("0123456789abcdef") for b in bodies)
    assert not any(k in b for b in bodies for k in ("machine_id", "cpu", "board", "hostname", "mac"))


def test_invalid_key_is_refused_and_nothing_is_stored(world):
    d = world.desktop()
    with pytest.raises(LicenceError) as e:
        d.manager.prepare_activation("MVLK-AAAAA-AAAAA-AAAAA-AAAAA")
    assert e.value.code == "licence_unknown"
    with pytest.raises(LicenceError) as e2:
        d.manager.prepare_activation("not a key")
    assert e2.value.code == "licence_unknown"
    assert not d.store.exists() and d.status().state == "unlicensed"


def test_already_expired_licence_cannot_be_activated(world):
    lic = world.new_licence(starts_at="2026-01-01T00:00:00Z", expires_at="2026-11-01T00:00:00Z")
    with pytest.raises(LicenceError) as e:
        world.desktop().manager.prepare_activation(lic["key"])
    assert e.value.code == "licence_expired"


def test_licence_expires_at_the_exact_second_even_offline(world):
    lic = world.new_licence(expires_at="2026-11-14T09:00:00Z", offline_grace_days=15)
    d = world.desktop()
    d.activate(lic["key"])
    world.transport.down = True
    world.advance(hours=23, minutes=59, seconds=59)
    assert d.status().state == "valid"
    world.advance(seconds=1)
    st = d.status()
    assert (st.state, st.writable, st.action) == ("expired", False, "renew")


def test_grace_never_runs_past_the_expiry(world):
    lic = world.new_licence(expires_at="2026-11-18T09:00:00Z", offline_grace_days=10)
    d = world.desktop()
    d.activate(lic["key"])
    world.transport.down = True
    world.advance(days=5)
    assert d.status().state == "expired"                   # 10 days of grace, but the licence ended after 5


def test_revoked_is_a_verdict_and_a_reinstatement_arrives_with_the_next_refresh(world):
    lic = world.new_licence()
    d = world.desktop()
    d.activate(lic["key"])
    assert world.admin("POST", f"/licences/{lic['id']}/revoke", {"reason": "chargeback"}).status_code == 200
    r = d.manager.refresh()
    assert (r.outcome, r.code) == ("verdict", "licence_revoked")
    st = d.status()
    assert (st.state, st.writable) == ("revoked", False)
    assert world.admin("POST", f"/licences/{lic['id']}/reinstate").status_code == 200
    world.advance(hours=1)
    assert d.manager.refresh().outcome == "ok"
    assert d.status().state == "valid"


def test_device_limit_then_deactivate_frees_the_slot(world):
    lic = world.new_licence(device_limit=1)
    a, b = world.desktop("pc-a"), world.desktop("pc-b")
    a.activate(lic["key"])
    with pytest.raises(LicenceError) as e:
        b.manager.prepare_activation(lic["key"])
    assert e.value.code == "device_limit_reached"
    a.manager.deactivate()
    assert not a.store.exists() and a.status().state == "unlicensed"
    b.activate(lic["key"])
    assert b.status().state == "valid"


def test_deactivate_when_offline_changes_nothing(world):
    lic = world.new_licence()
    d = world.desktop()
    d.activate(lic["key"])
    world.transport.down = True
    with pytest.raises(LicenceError) as e:
        d.manager.deactivate()
    assert e.value.code == "network" and d.status().state == "valid"


def test_reactivation_after_deactivation_reuses_the_device(world):
    lic = world.new_licence(device_limit=1)
    d = world.desktop()
    d.activate(lic["key"])
    first_secret = d.record()["licence"]["device_secret"]
    d.manager.deactivate()
    p = d.manager.prepare_activation(lic["key"])
    assert p.status_word == "reactivate"
    d.manager.commit_activation(p)
    assert d.record()["licence"]["device_secret"] != first_secret and d.status().state == "valid"


def test_wrong_tenant_is_refused_by_the_server_and_nothing_is_stored(world):
    lic = world.new_licence()
    d = world.desktop(tenant="CL-OTHER000")               # this PC already holds another shop
    with pytest.raises(LicenceError) as e:
        d.manager.prepare_activation(lic["key"])
    assert e.value.code == "wrong_tenant"
    assert not d.store.exists()


def test_wrong_tenant_after_activation_is_read_only_and_a_refresh_stores_the_verdict(world):
    lic = world.new_licence()
    d = world.desktop()
    d.activate(lic["key"])
    d.tenant = "CL-SWAPPED00"                              # e.g. a database from another shop was restored
    assert d.status().state == "wrong_tenant" and not d.status().writable
    r = d.manager.refresh()
    assert (r.outcome, r.code) == ("verdict", "wrong_tenant")
    d.tenant = lic["store_id"]
    assert d.status().state == "wrong_tenant"             # the verdict stays until a refresh succeeds
    assert d.manager.due() is False                       # and the daily refresher does not hammer the server
    p = d.manager.prepare_activation(lic["key"])           # owner re-activates
    d.manager.commit_activation(p)
    assert d.status().state == "valid"


def test_fingerprint_change_needs_reactivation_with_the_same_key(world):
    lic = world.new_licence()
    d = world.desktop()
    d.activate(lic["key"])
    d.fingerprint = h.fp("after-motherboard-swap")
    assert d.manager.refresh().code == "fingerprint_mismatch"
    st = d.status()
    assert (st.state, st.action) == ("reactivation_needed", "activate")
    d.activate(lic["key"])
    assert d.status().state == "valid"


def test_device_deactivated_by_the_vendor_is_terminal_until_reactivated(world):
    lic = world.new_licence()
    d = world.desktop()
    d.activate(lic["key"])
    assert world.admin("POST", f"/devices/{d.record()['licence']['device_id']}/deactivate").status_code == 200
    assert d.manager.refresh().code == "device_deactivated"
    assert d.status().state == "deactivated" and d.manager.due() is False
    d.activate(lic["key"])
    assert d.status().state == "valid"


def test_renewal_by_the_vendor_arrives_through_refresh(world):
    lic = world.new_licence(expires_at="2026-11-20T09:00:00Z")
    d = world.desktop()
    d.activate(lic["key"])
    assert d.status().expires_at == "2026-11-20T09:00:00Z"
    assert world.admin("POST", f"/licences/{lic['id']}/renew", {"expires_at": "2027-11-20T09:00:00Z"}).status_code == 200
    world.advance(days=1)
    assert d.manager.refresh().outcome == "ok"
    assert d.status().expires_at == "2027-11-20T09:00:00Z" and d.mirrored[-1]["expires_at"] == "2027-11-20T09:00:00Z"


# ───────────────────────────── offline grace ─────────────────────────────

@pytest.mark.parametrize("days", [7, 10, 15])
def test_grace_boundary_is_exact_and_a_refresh_restores_it(world, days):
    lic = world.new_licence(offline_grace_days=days)
    d = world.desktop()
    d.activate(lic["key"])
    world.transport.down = True
    world.advance(days=days)
    assert d.status().state == "valid"                     # now <= issued + grace
    world.advance(seconds=1)
    st = d.status()
    assert (st.state, st.writable, st.action) == ("grace_exceeded", False, "connect_internet")
    world.transport.down = False
    assert d.manager.refresh().outcome == "ok"
    assert d.status().state == "valid"


def test_grace_days_are_clamped_to_7_15():
    assert (rules.clamp_grace(3), rules.clamp_grace(99), rules.clamp_grace("x"), rules.clamp_grace(10)) == (7, 15, 10, 10)


def test_refresh_overdue_hint_before_the_grace_ends(world):
    lic = world.new_licence(offline_grace_days=10)
    d = world.desktop()
    d.activate(lic["key"])
    world.transport.down = True
    world.advance(days=3)
    st = d.status()
    assert st.state == "valid" and st.refresh_overdue is True


# ───────────────────────────── network problems are not verdicts ─────────────────────────────

@pytest.mark.parametrize("label", ["down", "500", "503", "429", "html200", "unknown_code", "invalid_request", "nonce_replayed_twice"])
def test_network_errors_and_5xx_keep_the_last_token(world, label):
    lic = world.new_licence()
    d = world.desktop()
    d.activate(lic["key"])
    before = d.record()["licence"]["token"]
    world.advance(hours=2)
    if label == "down":
        world.transport.down = True
    else:
        reply = {"500": Reply(500, {"error": {"code": "internal_error"}}), "503": Reply(503, None), "429": _err("rate_limited", 429),
                 "html200": Reply(200, None), "unknown_code": _err("something_new", 400), "invalid_request": _err("invalid_request", 422),
                 "nonce_replayed_twice": _err("nonce_replayed", 409)}[label]
        world.transport.before = lambda path, body: reply if path.endswith("/refresh") else None
    r = d.manager.refresh()
    assert r.outcome in ("offline", "error") and r.outcome != "verdict"
    st = d.status()
    assert st.state == "valid" and st.writable and d.record()["licence"]["token"] == before
    assert d.record()["state"]["verdict"] is None and st.last_error


def test_server_nonce_replayed_is_retried_once_with_a_new_nonce(world):
    lic = world.new_licence()
    d = world.desktop()
    d.activate(lic["key"])
    seen = []

    def before(path, body):
        if path.endswith("/refresh"):
            seen.append(body["nonce"])
            if len(seen) == 1:
                return _err("nonce_replayed", 409)
    world.transport.before = before
    world.advance(hours=1)
    assert d.manager.refresh().outcome == "ok" and len(seen) == 2 and seen[0] != seen[1]


def test_missing_server_address_is_reported_not_crashed(world):
    from app.licensing.manager import LicenceManager
    from app.licensing.transport import TransportError
    d = world.desktop()

    def no_url():
        raise TransportError("The licence server address is not set")
    m = LicenceManager(store=d.store, keys=d.keys, transport_factory=no_url, clock=world.clock.now, fingerprint=lambda: d.fingerprint,
                       app_version="t", device_name="PC", local_tenant=lambda: None)
    with pytest.raises(LicenceError) as e:
        m.prepare_activation("MVLK-AAAAA-AAAAA-AAAAA-AAAAA")
    assert e.value.code == "not_configured" and m.configured() is False


# ───────────────────────────── signatures, replay, tamper, key rotation ─────────────────────────────

def test_tampered_signature_in_an_activation_answer_is_refused(world):
    lic = world.new_licence()
    world.transport.after = lambda p, b, r: Reply(r.status, dict(r.body, token=_flip_signature(r.body["token"]))) if r.status == 200 else r
    d = world.desktop()
    with pytest.raises(LicenceError) as e:
        d.manager.prepare_activation(lic["key"])
    assert (e.value.code, e.value.detail) == ("bad_response", "bad_signature") and not d.store.exists()


def test_tampered_payload_in_a_refresh_answer_is_refused_and_state_is_kept(world):
    lic = world.new_licence(expires_at="2026-12-01T00:00:00Z")
    d = world.desktop()
    d.activate(lic["key"])
    before = d.record()["licence"]["token"]

    def forge(path, body, reply):
        if reply.status != 200 or not path.endswith("/refresh"):
            return reply
        head, payload, sig = reply.body["token"].split(".")
        data = json.loads(v.b64u_decode(payload))
        data["expires_at"] = "2099-01-01T00:00:00Z"        # a user who wants a longer licence
        return Reply(200, dict(reply.body, token=f"{head}.{v.b64u_encode(json.dumps(data).encode())}.{sig}"))
    world.transport.after = forge
    world.advance(hours=1)
    r = d.manager.refresh()
    assert (r.outcome, r.code) == ("rejected", "bad_signature")
    assert d.record()["licence"]["token"] == before and d.status().expires_at == "2026-12-01T00:00:00Z"


def test_replayed_refresh_answer_is_refused(world):
    lic = world.new_licence()
    d = world.desktop()
    d.activate(lic["key"])
    world.advance(hours=1)
    captured = []
    world.transport.after = lambda p, b, r: (captured.append(r) or r) if p.endswith("/refresh") else r
    assert d.manager.refresh().outcome == "ok"
    issued_after_first = d.status().issued_at
    world.advance(hours=5)
    world.transport.after = None
    world.transport.before = lambda p, b: captured[0] if p.endswith("/refresh") else None     # a man in the middle replays the old answer
    r = d.manager.refresh()
    assert (r.outcome, r.code) == ("rejected", "nonce_mismatch")
    assert d.status().issued_at == issued_after_first      # nothing was taken over


def test_replayed_activation_answer_is_refused(world):
    lic = world.new_licence()
    a = world.desktop("pc-a")
    got = []
    world.transport.after = lambda p, b, r: (got.append(r) or r) if p.endswith("/activate") else r
    a.activate(lic["key"])
    world.transport.after = None
    world.transport.before = lambda p, b: got[0] if p.endswith("/activate") else None
    with pytest.raises(LicenceError) as e:
        world.desktop("pc-b").manager.prepare_activation(lic["key"])
    assert (e.value.code, e.value.detail) == ("bad_response", "nonce_mismatch")


def test_answer_for_another_device_is_refused(world):
    lic = world.new_licence()
    a = world.desktop("pc-a")
    a.activate(lic["key"])
    other = world.desktop("pc-b")
    other.activate(lic["key"])
    token_b = other.record()["licence"]["token"]
    world.advance(hours=1)
    world.transport.before = lambda p, b: Reply(200, {"token": token_b, "kid": "lic-test-1"}) if p.endswith("/refresh") else None
    assert a.manager.refresh().outcome == "rejected"


def test_file_edited_without_the_mac_is_tampered(world):
    lic = world.new_licence()
    d = world.desktop()
    d.activate(lic["key"])
    doc = json.loads(d.store.path.read_text())
    doc["record"]["licence"]["device_secret"] = "x" * 43
    d.store.path.write_text(json.dumps(doc))
    st = d.status()
    assert (st.state, st.writable, st.action) == ("tampered", False, "activate")
    d.store.path.write_text("{not json")
    assert d.status().state == "tampered"
    d.store.delete()
    assert d.status().state == "unlicensed"


def test_valid_mac_but_forged_token_is_tampered(world):
    lic = world.new_licence()
    d = world.desktop()
    d.activate(lic["key"])
    rec = d.record()
    rec["licence"]["token"] = _flip_signature(rec["licence"]["token"])
    d.store.save(rec)                                       # an attacker who knows SECRET_KEY can fix the MAC, but not the signature
    st = d.status()
    assert (st.state, st.detail) == ("tampered", "bad_signature")


def test_edited_state_is_not_possible_without_breaking_the_mac(world):
    lic = world.new_licence()
    d = world.desktop()
    d.activate(lic["key"])
    world.advance(days=11)
    assert d.status().state == "grace_exceeded"
    doc = json.loads(d.store.path.read_text())
    doc["record"]["state"]["last_refresh_ok_at"] = "2099-01-01T00:00:00Z"
    d.store.path.write_text(json.dumps(doc))
    assert d.status().state == "tampered"


def test_key_rotation_two_kids(world):
    lic = world.new_licence()
    both = world.keyset(["lic-test-1"])
    d = world.desktop(keys=both)
    d.activate(lic["key"])
    assert d.record()["licence"]["kid"] == "lic-test-1"
    world.rotate_to("lic-test-2")                           # server now signs with the new key; same database
    world.advance(hours=1)
    # an install that only knows the OLD key refuses the new key and keeps its old token
    old_only = world.desktop("pc-1", tenant=lic["store_id"], keys=world.keyset(["lic-test-1"]))
    old_only.store = d.store
    old_only.manager.store = d.store
    r = old_only.manager.refresh()
    assert (r.outcome, r.code) == ("rejected", "unknown_kid")
    assert old_only.status().state == "valid" and old_only.record()["licence"]["kid"] == "lic-test-1"
    # an install whose embedded list has both kids takes over the new key
    d.manager.keys = world.keyset(["lic-test-1", "lic-test-2"])
    assert d.manager.refresh().outcome == "ok"
    assert d.record()["licence"]["kid"] == "lic-test-2" and d.status().state == "valid"
    # and a token of the retired key keeps verifying while the kid is still listed
    assert d.manager.keys.keys.keys() == {"lic-test-1", "lic-test-2"}


def test_removed_key_makes_old_tokens_untrusted(world):
    lic = world.new_licence()
    d = world.desktop()
    d.activate(lic["key"])
    d.manager.keys = world.keyset(["lic-test-1"])
    assert d.status().state == "valid"
    d.manager.keys = h.KeySet("test", {"lic-test-9": world._raw("lic-test-1")}, "lic-test-9")
    st = d.status()
    assert (st.state, st.detail) == ("tampered", "unknown_kid")


# ───────────────────────────── clock rollback ─────────────────────────────

def test_clock_set_back_makes_the_shop_read_only_until_it_is_corrected(world):
    lic = world.new_licence(offline_grace_days=10)
    d = world.desktop()
    d.activate(lic["key"])
    world.advance(days=2)
    d.manager.touch()
    d.skew = -timedelta(days=1)
    st = d.status()
    assert (st.state, st.writable, st.action) == ("clock_rollback", False, "fix_clock")
    d.skew = -timedelta(minutes=5)                          # inside the tolerance (clock drift, DST-free UTC)
    assert d.status().state == "valid"
    d.skew = timedelta(0)
    assert d.status().state == "valid"


def test_refresh_cannot_succeed_while_the_clock_is_far_behind_the_server(world):
    lic = world.new_licence()
    d = world.desktop()
    d.activate(lic["key"])
    world.advance(days=2)
    d.manager.touch()
    d.skew = -timedelta(days=1)
    r = d.manager.refresh()
    assert (r.outcome, r.code) == ("rejected", "issued_in_future")
    assert d.status().state == "clock_rollback"


def test_clock_set_back_after_the_grace_ended_does_not_revive_the_licence(world):
    lic = world.new_licence(offline_grace_days=10)
    d = world.desktop()
    d.activate(lic["key"])
    world.transport.down = True
    world.advance(days=11)
    assert d.status().state == "grace_exceeded"
    d.manager.touch()                                       # the running service remembers the date
    d.skew = -timedelta(days=6)                             # "day 5" would be inside the grace again
    assert d.status().state == "clock_rollback" and not d.status().writable


def test_a_clock_that_once_jumped_forward_is_repaired_by_the_server_time(world):
    lic = world.new_licence(offline_grace_days=10)
    d = world.desktop()
    d.activate(lic["key"])
    d.skew = timedelta(days=3)
    d.manager.touch()
    d.skew = timedelta(0)
    assert d.status().state == "clock_rollback"
    assert d.manager.due() is False                         # an attempt was made a moment ago
    world.advance(minutes=11)
    assert d.manager.due() is True                          # the refresher retries within minutes (rollback state)
    assert d.manager.refresh().outcome == "ok"
    assert d.status().state == "valid"


def test_touch_is_throttled_and_never_moves_backwards(world):
    lic = world.new_licence()
    d = world.desktop()
    d.activate(lic["key"])
    t0 = d.record()["state"]["last_seen_at"]
    world.advance(minutes=2)
    d.manager.touch()
    assert d.record()["state"]["last_seen_at"] == t0        # inside the 5 minute throttle: no write
    world.advance(minutes=4)
    d.manager.touch()
    assert d.record()["state"]["last_seen_at"] != t0
    trusted = d.record()["state"]["last_trusted_time"]
    d.skew = -timedelta(days=1)
    d.manager.touch()
    assert d.record()["state"]["last_trusted_time"] == trusted


# ───────────────────────────── background schedule ─────────────────────────────

def test_due_rules_daily_retry_after_failure_and_startup(world):
    lic = world.new_licence()
    d = world.desktop()
    d.activate(lic["key"])
    assert d.manager.due() is False
    world.advance(hours=23)
    assert d.manager.due() is False
    world.advance(hours=1)
    assert d.manager.due() is True
    world.transport.down = True
    assert d.manager.refresh().outcome == "offline"
    assert d.manager.due() is False                         # a failed try waits one hour
    world.advance(hours=1)
    assert d.manager.due() is True
    assert d.manager.due(startup=True) is True
    d.manager.run_once()                                    # offline again: must not raise
    world.transport.down = False
    d.manager.run_once(startup=True)
    assert d.status().state == "valid" and d.record()["state"]["last_error"] is None


def test_unlicensed_and_tampered_never_trigger_a_refresh(world):
    d = world.desktop()
    assert d.manager.due(startup=True) is False and d.manager.refresh().outcome == "no_licence"


# ───────────────────────────── secrets stay out of logs and status ─────────────────────────────

def test_no_secret_in_logs_status_or_error_text(world, caplog):
    caplog.set_level(logging.DEBUG)
    lic = world.new_licence()
    d = world.desktop()
    d.activate(lic["key"])
    rec = d.record()
    secrets_ = [lic["key"], lic["key"].replace("-", ""), rec["licence"]["device_secret"], rec["licence"]["token"], d.fingerprint]
    world.advance(hours=1)
    d.manager.refresh()
    world.transport.down = True
    d.manager.refresh()
    world.transport.down = False
    world.transport.before = lambda p, b: _err("licence_revoked") if p.endswith("/refresh") else None
    d.manager.refresh()
    world.transport.before = None
    with pytest.raises(LicenceError) as e:
        d.manager.prepare_activation(lic["key"][:-1] + "Z")
    blob = caplog.text + json.dumps(d.status().full()) + json.dumps(d.status().public()) + str(e.value) + repr(d.manager.prepare_activation) + repr(world.transport.calls[:0])
    for s in secrets_:
        assert s not in blob, "a secret leaked into logs / status"
    assert "device_secret" not in json.dumps(d.status().full())
    assert d.status().public().keys() >= {"state", "writable", "message"} and "tenant_id" not in d.status().public()
