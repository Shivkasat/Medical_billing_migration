"""Medverse landing website - served only for the hosts in MARKETING_HOSTS (core/marketing_site.py); everything else is untouched."""
import dataclasses

import pytest
from fastapi.testclient import TestClient

from app.config import settings as real_settings
from app.core import marketing_site
from app.main import create_app

HOST = "marketing.example.com"
MARK = "MARKETING-INDEX"


@pytest.fixture()
def dist(tmp_path):
    d = tmp_path / "dist"
    (d / "site-assets").mkdir(parents=True)
    (d / "index.html").write_text(f"<!doctype html><title>{MARK}</title>")
    (d / "site-assets" / "app-abc12345.js").write_text("console.log(1)")
    (d / "favicon.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>")
    (tmp_path / "secret.txt").write_text("nope")
    return d


def make_client(monkeypatch, dist, hosts=(HOST,)):
    monkeypatch.setattr(marketing_site, "settings",
                        dataclasses.replace(real_settings, marketing_hosts=hosts, marketing_dist=str(dist)))
    return TestClient(create_app())


def test_shipped_default_is_off():
    assert real_settings.marketing_hosts == ()


def test_marketing_host_gets_the_landing_page_with_strict_headers(monkeypatch, dist):
    r = make_client(monkeypatch, dist).get("/", headers={"host": HOST})
    assert r.status_code == 200 and MARK in r.text
    assert r.headers["cache-control"] == "no-cache"
    csp = r.headers["content-security-policy"]
    assert "script-src 'self'" in csp and "fonts.googleapis.com" not in csp and "frame-ancestors 'none'" in csp
    assert r.headers["x-frame-options"] == "DENY" and r.headers["x-content-type-options"] == "nosniff"


def test_host_with_port_matches_and_extensionless_path_is_the_page_shell(monkeypatch, dist):
    c = make_client(monkeypatch, dist)
    assert MARK in c.get("/pricing", headers={"host": f"{HOST}:8000"}).text


def test_hashed_assets_are_cached_for_a_year_and_files_are_served(monkeypatch, dist):
    c = make_client(monkeypatch, dist)
    a = c.get("/site-assets/app-abc12345.js", headers={"host": HOST})
    assert a.status_code == 200 and "immutable" in a.headers["cache-control"]
    assert c.get("/favicon.svg", headers={"host": HOST}).status_code == 200


def test_missing_file_or_asset_is_a_404_not_the_shell(monkeypatch, dist):
    c = make_client(monkeypatch, dist)
    assert c.get("/missing.map", headers={"host": HOST}).status_code == 404
    assert c.get("/site-assets/missing", headers={"host": HOST}).status_code == 404


def test_path_traversal_never_leaves_dist(monkeypatch, dist):
    r = make_client(monkeypatch, dist).get("/%2e%2e/secret.txt", headers={"host": HOST})
    assert "nope" not in r.text


def test_other_hosts_are_untouched(monkeypatch, dist):
    c = make_client(monkeypatch, dist)
    assert MARK not in c.get("/", headers={"host": "app.example.com"}).text
    assert MARK not in c.get("/", headers={"host": "localhost"}).text


def test_api_and_healthz_pass_through_on_the_marketing_host(monkeypatch, dist):
    r = make_client(monkeypatch, dist).get("/healthz", headers={"host": HOST})
    assert r.status_code == 200 and MARK not in r.text


def test_feature_off_when_no_hosts_configured(monkeypatch, dist):
    assert MARK not in make_client(monkeypatch, dist, hosts=()).get("/", headers={"host": HOST}).text


def test_without_a_build_the_app_answers(monkeypatch, tmp_path):
    r = make_client(monkeypatch, tmp_path / "nothing-here").get("/", headers={"host": HOST})
    assert MARK not in r.text


def test_non_get_requests_pass_through(monkeypatch, dist):
    r = make_client(monkeypatch, dist).post("/", headers={"host": HOST})
    assert MARK not in r.text


def make_guest_client(monkeypatch, dist):
    monkeypatch.setattr(marketing_site, "settings",
                        dataclasses.replace(real_settings, marketing_guest_root_hosts=("localhost",), marketing_dist=str(dist)))
    return TestClient(create_app())


def test_guest_root_host_shows_landing_at_root_without_a_session(monkeypatch, dist):
    c = make_guest_client(monkeypatch, dist)
    assert MARK in c.get("/", headers={"host": "localhost:8000"}).text
    assert c.get("/site-assets/app-abc12345.js", headers={"host": "localhost"}).status_code == 200


def test_guest_root_host_gives_the_app_to_a_logged_in_user_and_for_other_paths(monkeypatch, dist):
    c = make_guest_client(monkeypatch, dist)
    assert MARK not in c.get("/", headers={"host": "localhost", "cookie": "client_session=abc"}).text
    assert MARK not in c.get("/login", headers={"host": "localhost"}).text
    assert MARK not in c.get("/pricing", headers={"host": "localhost"}).text


def test_guest_root_is_off_for_unlisted_hosts(monkeypatch, dist):
    assert MARK not in make_guest_client(monkeypatch, dist).get("/", headers={"host": "other.example.com"}).text
