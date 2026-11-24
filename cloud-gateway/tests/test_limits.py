"""Per-tenant rate limits and quotas."""
from __future__ import annotations

import json

from cloud_gateway.vendors.base import HttpResult

from .conftest import World
from .factory import GEMINI_OK


def code(r) -> str:
    return r.json()["error"]["code"]


def test_defaults_are_the_proposed_ones(world):
    assert world.settings.limits == {"bill_scan": (6, 30, 600), "email": (30, 300, 6000), "whatsapp": (30, 200, 4000)}


def test_rate_limit_per_minute_then_window_resets(scan_body):
    w = World({"GATEWAY_LIMITS_JSON": json.dumps({"bill_scan": [3, 100, 1000]})})
    assert [w.post("/v1/bill-scan", scan_body).status_code for _ in range(3)] == [200, 200, 200]
    r = w.post("/v1/bill-scan", scan_body)
    assert r.status_code == 429 and code(r) == "rate_limited"
    assert 1 <= int(r.headers["Retry-After"]) <= 60 and r.json()["error"]["details"]["retryable"] is True
    w.clock.advance(seconds=61)
    assert w.post("/v1/bill-scan", scan_body).status_code == 200


def test_daily_quota_exceeded_and_resets_at_midnight_utc(scan_body):
    w = World({"GATEWAY_LIMITS_JSON": json.dumps({"bill_scan": [50, 2, 1000]})})
    assert w.post("/v1/bill-scan", scan_body).status_code == 200
    assert w.post("/v1/bill-scan", scan_body).status_code == 200
    r = w.post("/v1/bill-scan", scan_body)
    assert r.status_code == 429 and code(r) == "quota_exceeded"
    d = r.json()["error"]["details"]
    assert d["period"] == "day" and d["limit"] == 2 and d["resets_at"] == "2026-11-15T00:00:00Z" and d["retryable"] is False
    assert "Retry-After" not in r.headers
    assert len(w.http.calls_to("generativelanguage.googleapis.com")) == 2         # the refused request never reached Google
    w.clock.advance(hours=15)
    assert w.post("/v1/bill-scan", scan_body, token=w.token()).status_code == 200


def test_monthly_quota(scan_body):
    w = World({"GATEWAY_LIMITS_JSON": json.dumps({"bill_scan": [50, 50, 2]})})
    w.post("/v1/bill-scan", scan_body), w.post("/v1/bill-scan", scan_body)
    r = w.post("/v1/bill-scan", scan_body)
    assert code(r) == "quota_exceeded" and r.json()["error"]["details"]["period"] == "month"
    w.clock.advance(days=1)
    assert code(w.post("/v1/bill-scan", scan_body, token=w.token())) == "quota_exceeded"      # still November
    w.clock.advance(days=17)
    assert w.post("/v1/bill-scan", scan_body, token=w.token()).status_code == 200            # December


def test_tenants_do_not_share_counters(scan_body):
    w = World({"GATEWAY_LIMITS_JSON": json.dumps({"bill_scan": [50, 1, 1000]})})
    assert w.post("/v1/bill-scan", scan_body).status_code == 200
    assert code(w.post("/v1/bill-scan", scan_body)) == "quota_exceeded"
    other = w.token(tenant="CL-OTHER001")
    assert w.post("/v1/bill-scan", scan_body, token=other, tenant="CL-OTHER001").status_code == 200


def test_endpoints_do_not_share_counters(mail_body, scan_body):
    w = World({"GATEWAY_LIMITS_JSON": json.dumps({"bill_scan": [50, 1, 1000]})})
    assert w.post("/v1/bill-scan", scan_body).status_code == 200
    assert code(w.post("/v1/bill-scan", scan_body)) == "quota_exceeded"
    assert w.post("/v1/email/send", mail_body).status_code == 200


def test_per_tenant_override(scan_body):
    w = World({"GATEWAY_LIMITS_JSON": json.dumps({"bill_scan": [50, 1, 1000]}),
               "GATEWAY_TENANT_LIMITS_JSON": json.dumps({"CL-TEST0001": {"bill_scan": [50, 3, 1000]}})})
    assert [w.post("/v1/bill-scan", scan_body).status_code for _ in range(4)] == [200, 200, 200, 429]


def test_a_provider_failure_does_not_use_up_the_quota(scan_body):
    w = World({"GATEWAY_LIMITS_JSON": json.dumps({"bill_scan": [50, 2, 1000]})})
    w.http.set("generativelanguage.googleapis.com", HttpResult(500, b"{}"))
    for _ in range(5):
        assert w.post("/v1/bill-scan", scan_body).status_code == 503
    w.http.set("generativelanguage.googleapis.com", HttpResult(200, GEMINI_OK))
    assert w.post("/v1/bill-scan", scan_body).status_code == 200                    # allowance intact
    assert w.post("/v1/bill-scan", scan_body).status_code == 200
    assert code(w.post("/v1/bill-scan", scan_body)) == "quota_exceeded"


def test_validation_errors_do_not_use_the_quota(scan_body):
    w = World({"GATEWAY_LIMITS_JSON": json.dumps({"bill_scan": [50, 1, 1000]})})
    assert w.post("/v1/bill-scan", {**scan_body, "mime_type": "image/gif"}).status_code == 422
    assert w.post("/v1/bill-scan", scan_body).status_code == 200


def test_skipped_email_is_not_counted(mail_body):
    w = World({"GATEWAY_LIMITS_JSON": json.dumps({"email": [50, 1, 1000]})})
    r = w.post("/v1/email/send", {**mail_body, "to": "stranger@elsewhere.example"})          # not on the sandbox list -> skipped
    assert r.status_code == 200 and r.json()["status"] == "skipped"
    assert w.post("/v1/email/send", mail_body).status_code == 200


def test_usage_endpoint_shows_remaining(scan_body):
    w = World({"GATEWAY_LIMITS_JSON": json.dumps({"bill_scan": [50, 5, 100]})})
    w.post("/v1/bill-scan", scan_body), w.post("/v1/bill-scan", scan_body)
    r = w.client.get("/v1/usage", headers=w.headers())
    u = r.json()["usage"]["bill_scan"]
    assert r.status_code == 200 and u["day"] == {"used": 2, "limit": 5, "remaining": 3} and u["month"]["remaining"] == 98


def test_concurrent_requests_cannot_overshoot_the_quota(scan_body, tmp_path):
    """A file database (one connection per thread, like PostgreSQL): the in-memory test database shares ONE connection between threads,
    which would mix the threads' transactions and prove nothing."""
    import threading
    w = World({"GATEWAY_LIMITS_JSON": json.dumps({"bill_scan": [500, 5, 1000]}), "GATEWAY_DATABASE_URL": f"sqlite:///{tmp_path / 'c.db'}"})
    token = w.token()
    codes: list[int] = []

    def go():
        codes.append(w.client.post("/v1/bill-scan", json=scan_body, headers=w.headers(token)).status_code)
    threads = [threading.Thread(target=go) for _ in range(12)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert codes.count(200) == 5 and codes.count(429) == 7
