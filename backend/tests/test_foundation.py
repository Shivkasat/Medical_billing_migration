"""Smoke tests for the foundation step (config, error contract, headers, health)."""


def test_healthz_ok(client):
    r = client.get("/healthz")
    assert r.status_code == 200
    assert r.json() == {"status": "ok"}


def test_unknown_route_uses_error_contract(client):
    r = client.get("/api/does-not-exist")
    assert r.status_code == 404
    body = r.json()
    assert body["success"] is False
    assert "error" in body


def test_security_headers_present(client):
    r = client.get("/healthz")
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["x-content-type-options"] == "nosniff"
    # Tesseract.js (OCR) needs this — regression guard for the earlier CSP bug.
    assert "wasm-unsafe-eval" in r.headers["content-security-policy"]


def test_docs_available_in_testing_env(client):
    # APP_ENV=testing counts as debug (same as the Flask TestingConfig) -> docs available.
    assert client.get("/api/docs").status_code == 200
