"""
S2a - DEPLOY_MODE decides what the app registers.

* cloud (default) must register EXACTLY what it registered before S2a: the golden file tests/golden/cloud_routes.txt was
  generated from the untouched main.py (264 routes + the middleware stack) and is compared line by line.
* single / lan_server / sync must be cloud MINUS the cloud-only features, nothing added, same order.
* OWNER RULE (D6): no /api/superadmin and no /api/sales-exec route in any desktop mode (test X-8b in TEST_MATRIX.md).

To regenerate the golden file on purpose (a deliberate new cloud route): see the docstring in tests/_routes.py;
the diff must be reviewed by a human, that is the point of the file.
"""
from __future__ import annotations

import dataclasses
import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import app.main as main_module
from app import runtime
from app.config import settings
from app.main import create_app
from tests._routes import fingerprint, flatten_routes, middleware_names

BACKEND = Path(__file__).resolve().parent.parent
GOLDEN = BACKEND / "tests" / "golden" / "cloud_routes.txt"
# _build() mounts /assets + the React shell when frontend/dist exists. The golden file was taken WITHOUT a build, so every
# route-list test points the app at a folder that does not exist: the result no longer depends on `npm run build` having run.
NO_DIST = BACKEND / "tests" / "_no_frontend_dist_here"


def _build(mode=None):
    return create_app(frontend_dist=NO_DIST, deploy_mode=mode)

DESKTOP_APP_MODES = (runtime.SINGLE, runtime.LAN_SERVER, runtime.SYNC)
# Prefixes (and endpoint modules) that exist ONLY in the cloud SaaS.
CLOUD_ONLY_PATH_PREFIXES = ("/api/superadmin", "/api/sales-exec", "/api/storefront")
CLOUD_ONLY_ENDPOINT_MODULES = (
    "app.routers.superadmin", "app.routers.superadmin_branches", "app.routers.sales_exec",
    "app.routers.storefront_admin", "app.routers.storefront_public", "app.routers.storefront_superadmin",
    "app.routers.website_manager", "app.routers.website_publish",
)
# Single Super Admin leftovers that live INSIDE a kept router and are filtered out in desktop modes (main._DESKTOP_EXCLUDED_ROUTES).
LAN_ROUTES = ["/api/lan/identity", "/api/lan/ca.crt", "/api/lan/sessions", "/api/lan/sessions/logout-all", "/api/lan/sessions/{sid}/revoke"]
SUPPORT_HANDOFF = ("GET", "/api/auth/support-handoff/{token}")


def _under(path: str, prefix: str) -> bool:
    return path == prefix or path.startswith(prefix + "/")


def _cloud_only(path: str) -> bool:
    return any(_under(path, p) for p in CLOUD_ONLY_PATH_PREFIXES)


@pytest.fixture(scope="module")
def cloud_routes():
    return flatten_routes(_build("cloud"))


# ── cloud regression ────────────────────────────────────────────────────────────

def test_default_mode_is_cloud():
    assert settings.deploy_mode == "cloud"
    assert not settings.is_desktop


def test_cloud_routes_and_middleware_match_the_pre_s2a_golden_file():
    golden = GOLDEN.read_text(encoding="utf-8").replace("\r\n", "\n")
    assert fingerprint(_build()) == golden                      # default (no argument)
    assert fingerprint(_build("cloud")) == golden   # explicit


def test_cloud_still_has_the_superadmin_sales_exec_and_storefront_routes(cloud_routes):
    paths = [p for _, p, _ in cloud_routes]
    assert sum(_under(p, "/api/superadmin") for p in paths) == 53
    assert sum(_under(p, "/api/sales-exec") for p in paths) == 12
    assert sum(_under(p, "/api/storefront") for p in paths) == 39
    assert len(cloud_routes) == 297  # shared public app-version metadata endpoint
    assert {"MarketingSiteGateway", "CustomSiteGateway"} <= set(middleware_names(_build("cloud")))


# ── desktop route lists ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("mode", DESKTOP_APP_MODES)
def test_desktop_mode_has_no_superadmin_or_sales_exec_route(mode):
    """The owner rule. This test is the one the S2d release check must mirror on the built exe."""
    routes = flatten_routes(_build(mode))
    bad = [(m, p) for m, p, _ in routes if _under(p, "/api/superadmin") or _under(p, "/api/sales-exec")]
    assert bad == []
    bad_modules = [e for _, _, e in routes if e.startswith(CLOUD_ONLY_ENDPOINT_MODULES)]
    assert bad_modules == []


@pytest.mark.parametrize("mode", DESKTOP_APP_MODES)
def test_desktop_routes_are_cloud_minus_cloud_only_features_in_the_same_order(mode, cloud_routes):
    desktop_all = flatten_routes(_build(mode))
    # S4a: the /api/lan/* routes exist in lan_server ONLY (identity, CA download, sessions); they are removed here and pinned in a test of their own
    lan = [r for r in desktop_all if r[1].startswith("/api/lan/")]
    assert [r[1] for r in lan] == (LAN_ROUTES if mode == "lan_server" else [])
    desktop_all = [r for r in desktop_all if not r[1].startswith("/api/lan/")]
    # S5c: /api/sync/status exists in mode `sync` ONLY (the device agent); removed here and pinned
    sync_routes = [r[1] for r in desktop_all if r[1].startswith("/api/sync/")]
    S5D_ROUTES = ["/api/sync/status", "/api/sync/onboarding", "/api/sync/pairing", "/api/sync/onboarding/start", "/api/sync/onboarding/run", "/api/sync/onboarding/rollback", "/api/sync/merge",
                  "/api/sync/merge/{merge_id}/approve", "/api/sync/merge/{merge_id}/cancel", "/api/sync/recovery/assess", "/api/sync/recovery/verify", "/api/sync/recovery/confirm",
                  "/api/sync/recovery/identity", "/api/sync/recovery/server-restore", "/api/sync/consistency/sweep", "/api/sync/consistency/ledger-check", "/api/sync/consistency/repair",
                  "/api/sync/consistency/duplicates",
                  # S5e: the Sync page (conflicts, stuck changes, sync now, devices of the shop, integrity check)
                  "/api/sync/conflicts", "/api/sync/conflicts/{conflict_id}/document", "/api/sync/conflicts/{conflict_id}/acknowledge", "/api/sync/failed", "/api/sync/retry-failed", "/api/sync/now", "/api/sync/devices",
                  "/api/sync/integrity"]            # S5d + S5e: the owner API of the device (sync mode only; every one needs the shop owner)
    assert sorted(sync_routes) == (sorted(S5D_ROUTES) if mode == "sync" else [])
    desktop_all = [r for r in desktop_all if not r[1].startswith("/api/sync/")]
    # S6b: the updater's two endpoints exist in every desktop mode (never in cloud); removed here and pinned, the counts below are unchanged
    assert [r[1] for r in desktop_all if r[1].startswith("/api/update/")] == ["/api/update/safe", "/api/update/last-result"]
    desktop_all = [r for r in desktop_all if not r[1].startswith("/api/update/")]
    backup_routes = [r[1] for r in desktop_all if r[1].startswith("/api/desktop-backups")]
    assert backup_routes == ["/api/desktop-backups/status", "/api/desktop-backups", "/api/desktop-backups/jobs", "/api/desktop-backups/jobs/{job_id}",
                             "/api/desktop-backups/destinations", "/api/desktop-backups/destination", "/api/desktop-backups/recovery-key",
                             "/api/desktop-backups/{backup_id}/portable", "/api/desktop-backups/restore-preview", "/api/desktop-backups/restore"]
    desktop_all = [r for r in desktop_all if not r[1].startswith("/api/desktop-backups")]
    # S3b: the licence endpoints exist in desktop modes only (never in cloud); everything else must stay cloud minus cloud-only
    desktop = [r for r in desktop_all if not r[1].startswith("/api/license/")]
    assert [r[1] for r in desktop_all if r[1].startswith("/api/license/")] == [
        "/api/license/recover-owner", "/api/license/status", "/api/license/details", "/api/license/activate", "/api/license/refresh", "/api/license/deactivate"]
    expected = [r for r in cloud_routes if not _cloud_only(r[1]) and (r[0], r[1]) != SUPPORT_HANDOFF]
    assert desktop == expected
    assert len(desktop) == 192 and len(desktop_all) == 198
    assert len(cloud_routes) - len(desktop) == 105   # 53 superadmin + 12 sales-exec + 39 storefront + 1 support-handoff


@pytest.mark.parametrize("mode", DESKTOP_APP_MODES)
def test_desktop_keeps_the_client_portal_api(mode):
    paths = {p for _, p, _ in flatten_routes(_build(mode))}
    for must in ("/api/auth/login", "/api/auth/logout", "/api/auth/me", "/api/sales", "/api/products", "/api/purchases",
                 "/api/customers", "/api/billing/new-invoice-no", "/api/dashboard", "/api/settings", "/healthz"):
        assert must in paths, must


@pytest.mark.parametrize("mode", DESKTOP_APP_MODES)
def test_desktop_has_no_support_handoff_route_at_all(mode):
    """Super Admin "login as shop": its receiving end is removed from desktop modes too (owner decision)."""
    routes = {(m, p) for m, p, _ in flatten_routes(_build(mode))}
    assert SUPPORT_HANDOFF not in routes
    assert [r for r in routes if "support" in r[1]] == []
    assert ("POST", "/api/auth/login") in routes                    # the rest of the auth router is untouched


def test_building_a_desktop_app_does_not_damage_the_cloud_router():
    """The desktop filter works on a COPY; the shared auth router must still hold the route for cloud."""
    _build("single")
    cloud = {(m, p) for m, p, _ in flatten_routes(_build("cloud"))}
    assert SUPPORT_HANDOFF in cloud


@pytest.mark.parametrize("mode", DESKTOP_APP_MODES)
def test_desktop_has_no_site_gateway_or_marketing_middleware(mode):
    names = middleware_names(_build(mode))
    assert "CustomSiteGateway" not in names and "MarketingSiteGateway" not in names
    assert "SlowAPIMiddleware" in names


def test_desktop_modes_have_identical_route_sets():
    a, b, c = (flatten_routes(_build(m)) for m in DESKTOP_APP_MODES)
    strip = lambda routes: [r for r in routes if not r[1].startswith(("/api/lan/", "/api/sync/"))]      # S4a: lan_server alone adds /api/lan/*; S5c: sync alone adds /api/sync/*
    assert strip(a) == strip(b) == strip(c)


def test_lan_client_has_no_backend():
    with pytest.raises(RuntimeError, match="lan_client has no backend"):
        _build("lan_client")


def test_unknown_mode_is_refused():
    with pytest.raises(RuntimeError, match="Invalid DEPLOY_MODE"):
        _build("desktop")


# ── the code is not even loaded in a desktop process (what S2d relies on to exclude it from the build) ─────────

_IMPORT_PROBE = (
    "import sys\n"
    "import app.main\n"
    "bad = sorted(m for m in sys.modules if m in {mods!r})\n"
    "print('LOADED:' + ','.join(bad))\n"
)
_CLOUD_ONLY_MODULES = [
    "app.routers.superadmin", "app.routers.superadmin_branches", "app.routers.sales_exec",
    "app.routers.storefront_admin", "app.routers.storefront_public", "app.routers.storefront_superadmin",
    "app.routers.website_manager", "app.routers.website_publish",
    "app.core.site_gateway", "app.core.marketing_site",
]


def _run(code: str, env_extra: dict, tmp_path: Path) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k not in ("DEPLOY_MODE", "MEDVERSE_HOME", "WEB_CONCURRENCY", "REDIS_URL", "ALLOW_MEMORY_RATELIMIT")}
    env.update({"APP_ENV": "production", "DATABASE_URL": "sqlite:///:memory:", "MEDVERSE_HOME": str(tmp_path / "mv"),
                "PYTHONPATH": str(BACKEND), "SECRET_KEY": "s" * 40})
    env.update(env_extra)
    return subprocess.run([sys.executable, "-c", code], cwd=BACKEND, env=env, capture_output=True, text=True, timeout=120)


@pytest.mark.parametrize("mode", DESKTOP_APP_MODES)
def test_desktop_process_never_imports_the_cloud_only_modules(mode, tmp_path):
    r = _run(_IMPORT_PROBE.format(mods=set(_CLOUD_ONLY_MODULES)), {"DEPLOY_MODE": mode}, tmp_path)
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip().splitlines()[-1] == "LOADED:", r.stdout


def test_cloud_process_does_import_them(tmp_path):
    """Guards the probe itself: if this stopped being true the test above would pass for the wrong reason."""
    r = _run(_IMPORT_PROBE.format(mods=set(_CLOUD_ONLY_MODULES)),
             {"ALLOW_MEMORY_RATELIMIT": "true"}, tmp_path)
    assert r.returncode == 0, r.stderr
    loaded = set(r.stdout.strip().splitlines()[-1].removeprefix("LOADED:").split(","))
    assert loaded == set(_CLOUD_ONLY_MODULES)


# ── desktop policy: rate limiting without Redis, one worker, HSTS ────────────────────────────────────────────────

def _as_production(monkeypatch, **extra):
    monkeypatch.setattr(main_module, "settings", dataclasses.replace(
        settings, env="production", debug=False, ratelimit_storage_url="memory://", allow_memory_ratelimit=False, **extra))


def test_cloud_production_still_refuses_memory_ratelimit_without_the_explicit_flag(monkeypatch):
    _as_production(monkeypatch)
    with pytest.raises(RuntimeError, match="REDIS_URL is not set"):
        _build("cloud")


@pytest.mark.parametrize("mode", DESKTOP_APP_MODES)
def test_desktop_production_allows_memory_ratelimit_without_the_flag(monkeypatch, mode):
    _as_production(monkeypatch)
    _build(mode)   # must not raise


@pytest.mark.parametrize("mode", DESKTOP_APP_MODES)
def test_desktop_refuses_more_than_one_worker(monkeypatch, mode):
    monkeypatch.setenv("WEB_CONCURRENCY", "2")
    with pytest.raises(RuntimeError, match="ONE worker"):
        _build(mode)
    monkeypatch.setenv("WEB_CONCURRENCY", "1")
    _build(mode)


def test_cloud_ignores_web_concurrency(monkeypatch):
    monkeypatch.setenv("WEB_CONCURRENCY", "4")
    _build("cloud")


def _hsts(monkeypatch, **flags):
    monkeypatch.setattr(main_module, "settings", dataclasses.replace(settings, **flags))
    with TestClient(_build("cloud")) as c:
        return c.get("/healthz").headers.get("strict-transport-security")


def test_hsts_header_follows_the_hsts_setting(monkeypatch):
    assert _hsts(monkeypatch, hsts_enabled=True) == "max-age=31536000; includeSubDomains"
    assert _hsts(monkeypatch, hsts_enabled=False) is None


# ── the React shell: client-side routes of portals that do not exist on a desktop ─────────────────────────────────

@pytest.fixture()
def dist(tmp_path):
    d = tmp_path / "dist"
    (d / "assets").mkdir(parents=True)
    (d / "index.html").write_text("<html>SHELL</html>", encoding="utf-8")
    return d


@pytest.mark.parametrize("path", ["/superadmin", "/superadmin/clients/3", "/sales/dashboard", "/sales"])
def test_desktop_spa_answers_404_for_superadmin_and_sales_portals(dist, path):
    with TestClient(create_app(frontend_dist=dist, deploy_mode="single")) as c:
        r = c.get(path)
        assert r.status_code == 404
        assert r.json()["success"] is False
        assert c.get("/login").text == "<html>SHELL</html>"          # client portal still works
        assert c.get("/superadminx").status_code == 200              # segment-aware: not a prefix match on letters


@pytest.mark.parametrize("path", ["/superadmin/clients/3", "/sales/dashboard"])
def test_cloud_spa_still_serves_those_portals(dist, path):
    with TestClient(create_app(frontend_dist=dist, deploy_mode="cloud")) as c:
        assert c.get(path).text == "<html>SHELL</html>"
