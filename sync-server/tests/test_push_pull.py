"""C-4: duplicate push, out-of-order push, interrupted batch, oversize event and batch, same event_uuid with a different payload (+ the validation rules)."""
from __future__ import annotations

import json
import uuid

import pytest

from sync_server.config import Limits
from sync_server.models import Event, Tenant
from sqlalchemy.orm import Session
from sqlalchemy import select, func


def codes(r):
    return [x.get("code") or x["status"] for x in r.json()["results"]]


def seqs(env, tenant):
    with Session(env.engine) as s:
        return [x for (x,) in s.execute(select(Event.seq).where(Event.tenant_id == tenant).order_by(Event.seq)).all()]


def test_push_then_pull_round_trip_between_two_devices(env):
    a, b = env.device(), env.device()
    evs = [a.event("sale.created", {"invoice_no": f"INV-A-{i}"}) for i in range(3)]
    r = a.push(evs)
    assert r.status_code == 200
    body = r.json()
    assert [x["status"] for x in body["results"]] == ["accepted"] * 3 and [x["seq"] for x in body["results"]] == [1, 2, 3]
    assert (body["accepted"], body["duplicates"], body["rejected"], body["last_seq"]) == (3, 0, 0, 3)
    got = b.pull().json()
    assert [e["seq"] for e in got["events"]] == [1, 2, 3] and got["next_cursor"] == 3 and got["has_more"] is False and got["last_seq"] == 3
    e0 = got["events"][0]
    assert e0["event_uuid"] == evs[0]["event_uuid"] and e0["device_code"] == "A" and e0["device_id"] == str(a.device_id) and e0["payload"] == evs[0]["payload"]
    assert e0["occurred_at"] == "2026-11-21T09:59:00Z" and e0["event_type"] == "sale.created" and e0["schema_version"] == 1
    assert a.pull().json()["events"] == []                                         # a device does not get its own events back by default
    assert len(a.pull(include_own="true").json()["events"]) == 3


def test_duplicate_push_is_acknowledged_once_and_stored_once(env):
    a = env.device()
    evs = [a.event() for _ in range(4)]
    first = a.push(evs).json()
    second = a.push(evs).json()                                                    # the whole batch again (the response was lost)
    assert [x["status"] for x in second["results"]] == ["duplicate"] * 4
    assert second["last_seq"] == first["last_seq"] == 4 and seqs(env, a.tenant) == [1, 2, 3, 4]
    third = a.push(evs[:2] + [a.event()]).json()                                    # mixed: 2 known + 1 new
    assert [x["status"] for x in third["results"]] == ["duplicate", "duplicate", "accepted"] and third["results"][2]["seq"] == 5


def test_the_same_event_twice_inside_one_batch(env):
    a = env.device()
    e = a.event()
    r = a.push([e, e, dict(e, payload={"changed": 1})]).json()
    assert [x.get("code") or x["status"] for x in r["results"]] == ["accepted", "duplicate", "event_uuid_reused"] and seqs(env, a.tenant) == [1]


def test_out_of_order_push_is_stored_in_arrival_order_and_pull_follows_the_server_sequence(env):
    a, b = env.device(), env.device()
    old = a.event(occurred_at="2026-11-01T08:00:00Z")
    mid = b.event(occurred_at="2026-11-10T08:00:00Z")
    new = a.event(occurred_at="2026-11-20T08:00:00Z")
    a.push([new])                                                                  # the newest event arrives first...
    a.push([old])
    b.push([mid])                                                                  # ...another device's event arrives in between
    got = a.pull(include_own="true").json()["events"]
    assert [e["event_uuid"] for e in got] == [new["event_uuid"], old["event_uuid"], mid["event_uuid"]]                 # order = server seq, NOT occurred_at
    assert [e["seq"] for e in got] == [1, 2, 3] and got[1]["occurred_at"] < got[0]["occurred_at"]                      # the device clock is kept as data for S5d
    # an event that references something pushed later is accepted: the server never orders by business dependency (S5c applies with retry)
    assert a.push([a.event("sale.payment_added", {"sale_uuid": str(uuid.uuid4())})]).json()["accepted"] == 1


def test_interrupted_batch_resumes_without_loss_or_duplicates(env):
    """The client sends 10 events and dies after the server stored the first 6 (it never saw the answer). On restart it sends the SAME batch again."""
    a = env.device()
    evs = [a.event("sale.created", {"n": i}) for i in range(10)]
    a.push(evs[:6])                                                                # what the server actually got before the connection dropped
    r = a.push(evs).json()                                                        # the client retries from the beginning (it has no acknowledgement)
    assert [x["status"] for x in r["results"]] == ["duplicate"] * 6 + ["accepted"] * 4
    assert [x["seq"] for x in r["results"][6:]] == [7, 8, 9, 10]
    got, _ = a.pull_all(include_own="true")
    assert [e["payload"]["n"] for e in got] == list(range(10)) and len({e["event_uuid"] for e in got}) == 10


def test_a_server_failure_in_the_middle_of_a_batch_stores_nothing_and_burns_no_sequence_number(env, monkeypatch):
    a = env.device()
    a.push([a.event()])
    evs = [a.event() for _ in range(5)]
    from sync_server.services import events as svc
    real = svc.insert

    def boom(*args, **kw):                                                        # fail right after the rows were handed to the database, before the commit
        real(*args, **kw)
        raise RuntimeError("simulated crash before commit")
    monkeypatch.setattr(svc, "insert", boom)
    r = a.push(evs)
    assert r.status_code == 500 and r.json()["error"]["code"] == "internal_error" and "simulated" not in r.text
    monkeypatch.setattr(svc, "insert", real)
    assert seqs(env, a.tenant) == [1]                                             # nothing from the failed batch is in the log
    with Session(env.engine) as s:
        assert s.get(Tenant, a.tenant).last_seq == 1
    r = a.push(evs).json()                                                        # retry: accepted, sequence continues without a hole
    assert [x["seq"] for x in r["results"]] == [2, 3, 4, 5, 6] and seqs(env, a.tenant) == [1, 2, 3, 4, 5, 6]


def test_one_bad_event_does_not_break_the_rest_and_costs_no_sequence_number(env):
    a = env.device()
    good1, good2 = a.event(), a.event()
    bad = [a.event(device_id=str(uuid.uuid4())), a.event("nonsense"), a.event("tombstone.created"), a.event("draft_bill.saved"), a.event(schema_version=9), a.event(occurred_at="2026-11-21T10:00:00"),
           a.event(payload=[1]), {"event_uuid": "nope"}, 5]
    r = a.push([good1] + bad + [good2]).json()
    assert [x["status"] for x in r["results"]] == ["accepted"] + ["rejected"] * len(bad) + ["accepted"]
    assert [x.get("seq") for x in r["results"] if x["status"] == "accepted"] == [1, 2]            # no gap
    assert [x["code"] for x in r["results"][1:-1]] == ["device_mismatch", "invalid_event", "unknown_event_type", "not_syncable", "unsupported_schema_version", "invalid_event",
                                                        "invalid_event", "invalid_event", "invalid_event"]
    assert r["results"][8]["event_uuid"] is None


def test_oversize_event_is_rejected_alone_but_the_batch_goes_on(env_sqlite):
    e = env_sqlite
    a = e.device()
    just_under = a.event(payload={"blob": "x" * (262144 - 20)})
    too_big = a.event(payload={"blob": "x" * 262144})
    r = a.push([a.event(), just_under, too_big, a.event()]).json()
    assert [x.get("code") or x["status"] for x in r["results"]] == ["accepted", "accepted", "event_too_large", "accepted"]
    assert "262144" in r["results"][2]["message"]


def test_oversize_batch_is_refused_whole_by_count_and_by_bytes(make_env):
    e = make_env(Limits(max_batch_events=50, max_batch_bytes=64 * 1024, max_event_bytes=40 * 1024))
    a = e.device()
    r = a.push([a.event() for _ in range(51)])
    assert r.status_code == 413 and r.json()["error"]["code"] == "batch_too_large" and seqs(e, a.tenant) == []        # nothing of it was stored
    assert a.push([a.event() for _ in range(50)]).status_code == 200                                                   # exactly at the limit is fine
    big = [a.event(payload={"b": "y" * 30_000}) for _ in range(3)]                                                      # each event is under 40 KB, together over 64 KB
    r = a.push(big)
    assert r.status_code == 413 and r.json()["error"]["code"] == "batch_too_large" and len(seqs(e, a.tenant)) == 50


def test_oversize_body_is_cut_off_while_streaming_even_without_a_content_length(make_env):
    e = make_env(Limits(max_batch_bytes=64 * 1024, max_event_bytes=40 * 1024))
    a = e.device()

    def chunks():
        for _ in range(200):                                                      # 200 KB sent in pieces, no Content-Length header
            yield b" " * 1024
    r = e.client.post("/v1/events/push", content=chunks(), headers=a.headers)
    assert r.status_code == 413
    assert e.client.post("/v1/events/push", content=b"{not json", headers=a.headers).status_code == 422
    assert e.client.post("/v1/events/push", json={"events": []}, headers=a.headers).status_code == 422
    assert e.client.post("/v1/events/push", json={"nope": 1}, headers=a.headers).status_code == 422


def test_the_same_event_uuid_with_a_different_payload_is_an_error_not_a_silent_skip(env):
    a = env.device()
    e = a.event(payload={"total": "10.00"})
    assert a.push([e]).json()["results"][0]["status"] == "accepted"
    for changed in (dict(e, payload={"total": "99.00"}), dict(e, event_type="sale.refunded"), dict(e, occurred_at="2026-11-21T09:00:00Z"), dict(e, entity_uuid=str(uuid.uuid4())),
                    dict(e, entity_type="other")):
        r = a.push([changed]).json()
        assert r["results"][0]["status"] == "rejected" and r["results"][0]["code"] == "event_uuid_reused" and r["rejected"] == 1
    again = a.push([dict(e, payload={"total": "10.00"})]).json()                   # key order / formatting differences are not a change
    assert again["results"][0]["status"] == "duplicate"
    assert a.push([dict(e, payload=json.loads('{"total": "10.00"}'))]).json()["duplicates"] == 1
    assert seqs(env, a.tenant) == [1]


def test_stock_travels_only_as_ledger_movements_never_as_counters(env_sqlite):
    a = env_sqlite.device()
    p, b, br = (str(uuid.uuid4()) for _ in range(3))
    for key in ("stock_qty", "qty_remaining", "branch_stock", "branch_qty", "latest_batch_no", "latest_expiry_date", "amount_paid", "profit"):
        r = a.push([a.event("product.upserted", {"name": "x", "nested": [{"deep": {key: 5}}]})]).json()
        assert r["results"][0]["code"] == "counter_value_forbidden", key
    ok_move = {"movement_uuid": str(uuid.uuid4()), "product_uuid": p, "batch_uuid": b, "branch_uuid": br, "qty_delta": -2, "reason": "sale", "source_type": "sale"}
    assert a.push([a.event("sale.created", {"movements": [ok_move]})]).json()["accepted"] == 1
    assert a.push([a.event("stock.adjusted", {"movements": [dict(ok_move, movement_uuid=str(uuid.uuid4()), batch_uuid=None, branch_uuid=None, reason="opening", qty_delta=40)]})]).json()["accepted"] == 1
    bad = {
        "integer_id_forbidden": [dict(ok_move, product_id=7), dict(ok_move, batch_id=3), dict(ok_move, branch_id=1)],
        "invalid_movements": [dict(ok_move, qty_delta=0), dict(ok_move, qty_delta="3"), dict(ok_move, qty_delta=True), dict(ok_move, reason="gift"), dict(ok_move, product_uuid="7"),
                              dict(ok_move, movement_uuid=None), {k: v for k, v in ok_move.items() if k != "product_uuid"}, "text"],
    }
    for code, moves in bad.items():
        for m in moves:
            r = a.push([a.event("sale.created", {"movements": [m]})]).json()
            assert r["results"][0].get("code") == code, (m, r)
    assert a.push([a.event("stock.adjusted", {"note": "no movements"})]).json()["results"][0]["code"] == "invalid_movements"
    assert a.push([a.event("stock.adjusted", {"movements": []})]).json()["results"][0]["code"] == "invalid_movements"
    assert a.push([a.event("sale.created", {"movements": {"a": 1}})]).json()["results"][0]["code"] == "invalid_movements"


def test_payload_depth_is_limited(env_sqlite):
    a = env_sqlite.device()
    deep: dict = {}
    cur = deep
    for _ in range(40):
        cur["x"] = {}
        cur = cur["x"]
    assert a.push([a.event(payload=deep)]).json()["results"][0]["code"] == "payload_too_deep"


# ------------------------------------------------------------------ pull
def test_pull_pages_are_ordered_clamped_and_resumable(make_env):
    e = make_env(Limits(max_pull_page=7))
    a, b = e.device(), e.device()
    a.push([a.event("sale.created", {"n": i}) for i in range(20)])
    p1 = b.pull(0, limit=1000).json()
    assert len(p1["events"]) == 7 and p1["has_more"] is True and p1["next_cursor"] == 7                  # limit is clamped to the server maximum
    got, cur = b.pull_all()
    assert [x["seq"] for x in got] == list(range(1, 21)) and cur == 20
    assert b.pull(20).json() == {"events": [], "next_cursor": 20, "has_more": False, "last_seq": 20}
    assert b.pull(18).json()["events"][0]["seq"] == 19


def test_pull_cursor_skips_a_tail_of_own_events_and_never_loops(env):
    a, b = env.device(), env.device()
    a.push([a.event() for _ in range(3)])
    b.push([b.event() for _ in range(5)])
    page = b.pull(0, limit=3).json()                                              # first page: all three are a's events
    assert [x["seq"] for x in page["events"]] == [1, 2, 3] and page["next_cursor"] == 3 and page["has_more"] is True
    page = b.pull(3, limit=3).json()                                              # the rest are b's own: nothing to deliver, and the cursor jumps to the end
    assert page["events"] == [] and page["next_cursor"] == 8 and page["has_more"] is False


def test_pull_with_a_cursor_ahead_of_the_log_is_an_explicit_error(env):
    a = env.device()
    a.push([a.event()])
    r = a.pull(99)
    assert r.status_code == 409 and r.json()["error"]["code"] == "cursor_ahead" and r.json()["error"]["details"]["last_seq"] == 1
    assert env.client.get("/v1/events/pull?after=-1", headers=a.headers).status_code == 422
    assert env.client.get("/v1/events/pull?after=abc", headers=a.headers).status_code == 422


def test_the_event_must_come_from_the_calling_device(env):
    a, b = env.device(), env.device()
    r = a.push([b.event()]).json()                                                # a cannot write events in b's name
    assert r["results"][0]["code"] == "device_mismatch" and seqs(env, a.tenant) == []
