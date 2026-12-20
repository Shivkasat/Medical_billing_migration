"""Step 3f — CSRF (core/csrf.py) and rate limiting (core/ratelimit.py)."""
from dataclasses import replace

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from slowapi.errors import RateLimitExceeded
from slowapi.middleware import SlowAPIMiddleware

from app.config import settings
from app.core import csrf
from app.core.ratelimit import build_limiter, rate_limit_handler


# ── CSRF ─────────────────────────────────────────────────────────────────────

@pytest.fixture()
def csrf_on(monkeypatch):
    monkeypatch.setattr(csrf, "settings", replace(settings, csrf_enabled=True))


def test_get_hands_out_a_signed_readable_csrf_cookie(csrf_on, probe):
    r = probe.get("/healthz")
    assert r.status_code == 200
    token = probe.cookies.get("csrf_token")
    assert csrf.is_valid_token(token)
    # SPA must be able to read it -> NOT httpOnly
    assert "httponly" not in r.headers["set-cookie"].lower()


def test_post_without_header_is_rejected_with_json_400(csrf_on, probe):
    probe.get("/healthz")
    r = probe.post("/api/_t/write")
    assert r.status_code == 400
    body = r.json()
    assert body["success"] is False and "refresh the page" in body["error"]
    assert r.headers["x-frame-options"] == "DENY"   # security headers still applied to rejections


def test_rejected_post_still_issues_a_cookie_so_retry_can_work(csrf_on, probe):
    r = probe.post("/api/_t/login", json={"user_id": 1, "client_id": 1})   # very first request, no cookie
    assert r.status_code == 400
    assert csrf.is_valid_token(probe.cookies.get("csrf_token"))


def test_matching_cookie_and_header_passes_csrf(csrf_on, probe, make_tenant):
    c, owner = make_tenant()
    probe.get("/healthz")
    h = {"X-CSRF-Token": probe.cookies.get("csrf_token")}
    assert probe.post("/api/_t/login", json={"user_id": owner.id, "client_id": c.id}, headers=h).status_code == 200
    result = probe.post("/api/_t/write", headers=h)
    assert result.status_code == 200, result.text


def test_mismatched_header_is_rejected(csrf_on, probe):
    probe.get("/healthz")
    other = csrf.generate_token()
    assert probe.post("/api/_t/write", headers={"X-CSRF-Token": other}).status_code == 400


def test_forged_cookie_with_matching_header_is_rejected(csrf_on, probe):
    forged = "attacker-chosen.0000"
    probe.cookies.set("csrf_token", forged)
    assert probe.post("/api/_t/write", headers={"X-CSRF-Token": forged}).status_code == 400


def test_put_patch_delete_are_protected_too(csrf_on, probe):
    probe.get("/healthz")
    for method in ("put", "patch", "delete"):
        assert getattr(probe, method)("/api/_t/write").status_code == 400


def test_csrf_is_off_in_testing_env(probe):
    assert probe.post("/api/_t/write").status_code == 403   # reaches the endpoint (auth error), not CSRF


# ── Rate limiting ────────────────────────────────────────────────────────────

def _limited_app(default="100/minute"):
    lim = build_limiter(replace(settings, ratelimit_enabled=True, ratelimit_default=default,
                                ratelimit_storage_url="memory://"))
    app = FastAPI()
    app.state.limiter = lim
    app.add_exception_handler(RateLimitExceeded, rate_limit_handler)
    app.add_middleware(SlowAPIMiddleware)

    @app.post("/login")
    @lim.limit("3/minute")
    def login(request: Request):
        return {"ok": True}

    @app.get("/healthz")
    @lim.exempt
    def health():
        return {"status": "ok"}

    @app.get("/other")
    def other():
        return {"ok": True}

    return app


def test_login_style_limit_returns_429_json_after_n_calls():
    c = TestClient(_limited_app())
    assert [c.post("/login").status_code for _ in range(3)] == [200, 200, 200]
    r = c.post("/login")
    assert r.status_code == 429
    assert r.json()["success"] is False and "Too many requests" in r.json()["error"]


def test_global_default_limit_applies_to_other_routes():
    c = TestClient(_limited_app(default="2/minute"))
    assert [c.get("/other").status_code for _ in range(3)] == [200, 200, 429]


def test_healthz_is_exempt_from_rate_limit():
    c = TestClient(_limited_app(default="2/minute"))
    assert all(c.get("/healthz").status_code == 200 for _ in range(10))


def test_limiter_is_disabled_in_testing_env():
    from app.core.ratelimit import limiter
    assert limiter.enabled is False
