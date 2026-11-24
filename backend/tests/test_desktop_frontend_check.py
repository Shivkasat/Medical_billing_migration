"""
S2e: the desktop frontend bundle and its release check (TEST_MATRIX X-8 frontend part, S2e-1).
Fake bundles run everywhere; the real bundle test runs when `frontend/dist-desktop` has been built (npm run build:desktop).
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.desktop_build import manifest as M
from scripts.desktop_build import release_check as rc

BACKEND = Path(__file__).resolve().parent.parent
FRONTEND = BACKEND.parent / "frontend"
GOOD_JS = ("var a=1;" * 700)                        # one long line, > 4 KB: looks minified


def _rules(findings):
    return {f.rule for f in rc.failures(findings)}


def _bundle(root: Path) -> Path:
    (root / "assets").mkdir(parents=True)
    (root / "index.html").write_text(
        '<!doctype html><html><head><meta charset="UTF-8" /><script type="module" crossorigin src="/assets/index-AbCd1234.js"></script>'
        '<link rel="stylesheet" crossorigin href="/assets/index-EfGh5678.css">' + M.FRONTEND_EDITION_META + '</head><body><div id="root"></div></body></html>')
    (root / "assets" / "index-AbCd1234.js").write_text(GOOD_JS)
    (root / "assets" / "index-EfGh5678.css").write_text("body{margin:0}")
    (root / "assets" / "SalesPage-Zx9Yw8Vu.js").write_text("export default 1;")          # the client's own sales history page: allowed
    return root


def test_clean_bundle_passes(tmp_path):
    assert rc.check_frontend(_bundle(tmp_path / "b")) == []


def test_missing_folder_empty_folder_and_missing_index_fail_f0(tmp_path):
    assert _rules(rc.check_frontend(tmp_path / "nope")) == {"F0"}
    (tmp_path / "e").mkdir()
    assert "F0" in _rules(rc.check_frontend(tmp_path / "e"))
    b = _bundle(tmp_path / "b")
    (b / "index.html").unlink()
    assert "F0" in _rules(rc.check_frontend(b))


def test_index_html_pointing_to_a_missing_asset_fails_f0(tmp_path):
    b = _bundle(tmp_path / "b")
    (b / "assets" / "index-AbCd1234.js").unlink()
    assert any("index-AbCd1234.js" in f.detail for f in rc.failures(rc.check_frontend(b)))


def test_cloud_bundle_without_the_desktop_marker_fails_f6(tmp_path):
    b = _bundle(tmp_path / "b")
    (b / "index.html").write_text((b / "index.html").read_text().replace(M.FRONTEND_EDITION_META, ""))
    assert _rules(rc.check_frontend(b)) == {"F6"}


@pytest.mark.parametrize("name", [
    "SuperAdminApp-AbCd1234.js", "SaClientsPage-AbCd1234.js", "SaDashboardPage-AbCd1234.js", "saHooks-AbCd1234.js",
    "SalesApp-AbCd1234.js", "SalesClientDetailPage-AbCd1234.js", "SalesLoginPage-AbCd1234.js", "salesHooks-AbCd1234.js",
    "StorefrontApp-AbCd1234.js", "storeApi-AbCd1234.js", "storefront-AbCd1234.css", "WebsitePane-AbCd1234.js",
    "WebsiteOrdersPane-AbCd1234.js", "SuperAdminApp.js", "superadmin-login.js",
])
def test_panel_file_names_fail_f1(tmp_path, name):
    b = _bundle(tmp_path / "b")
    (b / "assets" / name).write_text("export default 1;")
    assert "F1" in _rules(rc.check_frontend(b)), name


@pytest.mark.parametrize("name", ["SalesPage-AbCd1234.js", "SalesReportPanes-AbCd1234.js", "SalesReport-AbCd1234.js", "Saved-AbCd1234.js",
                                  "StatusPage-AbCd1234.js", "BillingPage-AbCd1234.js", "queries-AbCd1234.js"])
def test_the_clients_own_files_do_not_fail_f1(tmp_path, name):
    b = _bundle(tmp_path / "b")
    (b / "assets" / name).write_text("export default 1;")
    assert "F1" not in _rules(rc.check_frontend(b)), name


@pytest.mark.parametrize("text", ["/api/superadmin/clients", "/api/superadmin", "/api/sales-exec/login", "/api/storefront/public/x",
                                  "/api/storefront", "/superadmin/login", "support-return", "support-handoff", "host-kind"])
def test_panel_text_inside_any_file_fails_f2(tmp_path, text):
    b = _bundle(tmp_path / "b")
    (b / "assets" / "index-AbCd1234.js").write_text(GOOD_JS + f'fetch("{text}")')
    assert "F2" in _rules(rc.check_frontend(b)), text


def test_a_source_map_file_and_a_map_reference_fail_f3(tmp_path):
    b = _bundle(tmp_path / "b")
    (b / "assets" / "index-AbCd1234.js.map").write_text("{}")
    assert "F3" in _rules(rc.check_frontend(b))
    b2 = _bundle(tmp_path / "b2")
    (b2 / "assets" / "index-AbCd1234.js").write_text(GOOD_JS + "\n//# sourceMappingURL=index-AbCd1234.js.map")
    assert "F3" in _rules(rc.check_frontend(b2))


@pytest.mark.parametrize("rel", [".env", ".env.production", "key.pem", "package.json", "tsconfig.json", "src/main.tsx", "assets/x.ts",
                                 "node_modules/x/y.js", "tests/a.test.mjs", ".git/config", "assets/__pycache__/x.pyc"])
def test_env_keys_sources_tests_and_project_files_fail_f3(tmp_path, rel):
    b = _bundle(tmp_path / "b")
    f = b / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text("x")
    assert "F3" in _rules(rc.check_frontend(b)), rel


def test_a_secret_in_the_bundle_fails_f4_and_is_never_printed(tmp_path, capsys):
    b = _bundle(tmp_path / "b")
    secret = "AKIA" + "ABCDEFGHIJKLMNOP"
    (b / "assets" / "index-AbCd1234.js").write_text(GOOD_JS + secret)
    assert "F4" in _rules(rc.check_frontend(b))
    rc.main(["--frontend", str(b)])
    assert secret not in capsys.readouterr().out


def test_unminified_javascript_fails_f5_but_a_small_file_does_not(tmp_path):
    b = _bundle(tmp_path / "b")
    (b / "assets" / "index-AbCd1234.js").write_text("function add(a, b) {\n  return a + b;\n}\n" * 400)
    assert "F5" in _rules(rc.check_frontend(b))
    b2 = _bundle(tmp_path / "b2")
    (b2 / "assets" / "tiny-AbCd1234.js").write_text("function add(a, b) {\n  return a + b;\n}\n")
    assert "F5" not in _rules(rc.check_frontend(b2))


def test_check_build_applies_the_bundle_rules_to_the_frontend_folder(tmp_path):
    from tests.test_desktop_build import _clean_build
    d = _clean_build(tmp_path / "dist")
    _bundle(d / "frontend")
    assert rc.failures(rc.check_build(d, role="service")) == []
    (d / "frontend" / "assets" / "SaClientsPage-AbCd1234.js").write_text("export default 1;")
    bad = rc.failures(rc.check_build(d, role="service"))
    assert any(f.rule == "F1" and f.path == "frontend/assets/SaClientsPage-AbCd1234.js" for f in bad)


def test_service_build_without_a_frontend_only_warns(tmp_path):
    from tests.test_desktop_build import _clean_build
    findings = rc.check_build(_clean_build(tmp_path / "dist"), role="service")
    assert rc.failures(findings) == [] and any(f.severity == rc.WARN and f.rule == "F0" for f in findings)


def test_cli_frontend_exit_codes(tmp_path):
    good, bad = _bundle(tmp_path / "g"), _bundle(tmp_path / "b")
    (bad / "assets" / "SalesApp-AbCd1234.js").write_text("x")
    run = lambda p: subprocess.run([sys.executable, "-m", "scripts.desktop_build", "check", "--frontend", str(p)], cwd=BACKEND, capture_output=True, text=True)
    assert run(good).returncode == 0
    r = run(bad)
    assert r.returncode == 1 and "F1" in r.stdout and "RELEASE CHECK FAILED" in r.stdout


# ── the manifest and the source cannot drift apart ────────────────────────────────────────────────────────────

def _panel_sources():
    files = [p for d in ("superadmin", "sales", "storefront") for p in (FRONTEND / "src" / d).glob("*.ts*")]
    files += list((FRONTEND / "src" / "pages").glob("Website*.tsx"))
    return files


# Stems that other, harmless files also have (storefront/branch.ts, storefront/types.ts, storefront/cart.ts): the content rules F2 cover them.
GENERIC_STEMS = {"branch", "types", "cart"}


def test_every_panel_source_file_name_is_matched_by_a_stem_pattern():
    assert len(_panel_sources()) >= 30
    for f in _panel_sources():
        if f.stem in GENERIC_STEMS:
            continue
        assert rc.panel_stem(f"{f.stem}-AbCd1234.js") == f.stem, f"{f.relative_to(FRONTEND)} is not covered by manifest.FRONTEND_PANEL_STEM_PATTERNS"


def test_no_client_source_file_is_mistaken_for_a_panel_file():
    panel = {f.resolve() for f in _panel_sources()}
    for f in (FRONTEND / "src").rglob("*.ts*"):
        if f.resolve() in panel or f.parent.name in ("superadmin", "sales", "storefront"):
            continue
        assert rc.panel_stem(f"{f.stem}-AbCd1234.js") is None, f"{f.relative_to(FRONTEND)} would be refused by the release check"


def test_client_files_that_mention_a_panel_are_guarded_by_the_desktop_flag():
    """A client file that names a panel route must test __MEDVERSE_DESKTOP__, otherwise the string reaches the desktop bundle."""
    rx = re.compile(r"/api/superadmin|/api/sales-exec|/api/storefront|/superadmin/|support-return|host-kind|storefront/|pages/Website|sales/SalesApp|superadmin/SuperAdminApp")
    panel_dirs = ("superadmin", "sales", "storefront")
    for f in (FRONTEND / "src").rglob("*.ts*"):
        rel = f.relative_to(FRONTEND / "src")
        if rel.parts[0] in panel_dirs or f.name.startswith("Website"):
            continue                                   # whole files that are never in the desktop bundle (the guard plugin proves it)
        code = "\n".join(l for l in f.read_text(encoding="utf-8").splitlines() if not l.lstrip().startswith("//"))
        if rx.search(code):
            assert "__MEDVERSE_DESKTOP__" in code, f"{rel} names a panel but has no __MEDVERSE_DESKTOP__ guard"


def test_vite_config_sets_the_desktop_bundle_up():
    cfg = (FRONTEND / "vite.config.ts").read_text(encoding="utf-8")
    assert "sourcemap: false" in cfg and 'minify: "esbuild"' in cfg and '"dist-desktop"' in cfg
    assert "__MEDVERSE_DESKTOP__" in cfg and "medverse-edition" in cfg and M.FRONTEND_BUILD_DIR in cfg
    assert '"build:desktop"' in (FRONTEND / "package.json").read_text(encoding="utf-8")


def test_build_script_checks_the_frontend_before_the_compile():
    ps = (BACKEND / "scripts" / "build_desktop.ps1").read_text(encoding="utf-8")
    assert ps.index("check --frontend") < ps.index("Step \"5. Nuitka")
    assert "dist-desktop" in ps


@pytest.mark.skipif(not (FRONTEND / M.FRONTEND_BUILD_DIR / "index.html").is_file(), reason="frontend/dist-desktop not built (cd frontend; npm run build:desktop)")
def test_the_real_desktop_bundle_is_clean():
    assert rc.failures(rc.check_frontend(FRONTEND / M.FRONTEND_BUILD_DIR)) == []
