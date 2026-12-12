"""
S2d: desktop build tooling (staging, release check, Nuitka command) and the owner rule D6 (TEST_MATRIX X-8, X-8b, S2d-2).
Everything here runs on Linux without Nuitka; the real compile is in test_desktop_build_compiled.py (skipped without a build).
"""
from __future__ import annotations

import ast
import os
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.desktop_build import manifest as M
from scripts.desktop_build import nuitka_cmd, release_check as rc, stage as st

BACKEND = Path(__file__).resolve().parent.parent
NO_DIST = BACKEND / "tests" / "_no_frontend_dist_here"


def test_windows_branding_icon_is_valid_and_supplied_to_nuitka(tmp_path):
    icon = BACKEND.parent / "installer" / "branding" / "medverse.ico"
    args = nuitka_cmd.build_args("launcher", tmp_path, tmp_path, icon=icon)
    assert f"--windows-icon-from-ico={icon}" in args
    with pytest.raises(ValueError, match="Invalid application icon"):
        nuitka_cmd.build_args("launcher", tmp_path, tmp_path, icon=tmp_path / "missing.ico")


def test_production_audit_rejects_compiler_debug_files(tmp_path):
    build = tmp_path / "distribution"
    build.mkdir()
    (build / "medverse_launcher.exe").write_bytes(b"fixture")
    (build / "symbols.pdb").write_bytes(b"fixture")
    assert any(f.rule == "B8" and f.path == "symbols.pdb"
               for f in rc.check_build(build, role="launcher", production=True))


@pytest.fixture(scope="module")
def staged(tmp_path_factory) -> Path:
    out = tmp_path_factory.mktemp("stage") / "s"
    st.stage(BACKEND, out, "1.2.3-test")
    return out


# ── the manifest cannot drift from the code ──────────────────────────────────────────────────────────────────

def test_every_excluded_module_exists_in_the_source():
    for m in M.EXCLUDED_MODULES:
        assert (BACKEND / (m.replace(".", "/") + ".py")).is_file(), m


def test_no_module_with_a_cloud_only_name_is_missing_from_the_exclusion_list():
    listed = {m.rsplit(".", 1)[1] for m in M.EXCLUDED_MODULES}
    for folder in ("routers", "core"):
        for f in (BACKEND / "app" / folder).glob("*.py"):
            if f.stem.startswith(M.EXCLUDED_NAME_PREFIXES):
                assert f.stem in listed, f"app/{folder}/{f.name} looks cloud-only but is not in manifest.EXCLUDED_MODULES"


def test_cloud_only_routers_of_main_are_all_excluded():
    tree = ast.parse((BACKEND / "app" / "main.py").read_text(encoding="utf-8"))
    rows = [n for n in ast.walk(tree) if isinstance(n, ast.Tuple) and len(n.elts) == 3
            and isinstance(n.elts[1], ast.Constant) and n.elts[1].value is True and isinstance(n.elts[0], ast.Constant)]
    names = {r.elts[0].value for r in rows}
    assert len(names) == 8
    for n in names:
        assert f"app.routers.{n}" in M.EXCLUDED_MODULES


def test_nothing_that_stays_imports_an_excluded_module_except_the_known_lazy_cloud_branches():
    """The only importers of excluded modules are main.py (gateways) and worker.py (website build); both are cut by the stage."""
    importers = set()
    for f in (BACKEND / "app").rglob("*.py"):
        rel = f.relative_to(BACKEND).with_suffix("").as_posix().replace("/", ".")
        if rel in M.EXCLUDED_MODULES:
            continue
        for node in ast.walk(ast.parse(f.read_bytes().decode("utf-8"))):
            names = []
            if isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module] + [f"{node.module}.{a.name}" for a in node.names]
            elif isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            if any(n in M.EXCLUDED_MODULES for n in names):
                importers.add(rel)
    assert importers == {"app.main", "app.worker"}


# ── staging ─────────────────────────────────────────────────────────────────────────────────────────────────

def test_stage_removes_every_excluded_module_and_keeps_the_rest(staged):
    for m in M.EXCLUDED_MODULES:
        assert not (staged / (m.replace(".", "/") + ".py")).exists(), m
    for must in ("app/main.py", "app/routers/auth.py", "app/routers/sales.py", "app/desktop/medverse_service.py",
                 "app/desktop/launcher.py", "app/models/platform.py", "app/_build_info.py", "entry_service.py", "entry_launcher.py",
                 "alembic/env.py", "alembic/versions/0001_baseline.py", "alembic/versions/0023_expenses.py"):
        assert (staged / must).is_file(), must


def test_stage_does_not_touch_the_repository():
    before = {p: p.stat().st_mtime_ns for p in (BACKEND / "app").rglob("*.py")}
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        st.stage(BACKEND, Path(d) / "s")
    assert before == {p: p.stat().st_mtime_ns for p in (BACKEND / "app").rglob("*.py")}
    assert "consume_support_token" in (BACKEND / "app" / "routers" / "auth.py").read_text(encoding="utf-8")


def test_staged_source_keeps_crlf_line_endings(staged):
    for rel in ("app/main.py", "app/routers/auth.py", "app/core/deps.py", "app/worker.py"):
        data = (staged / rel).read_bytes()
        assert b"\r\n" in data and b"\n" not in data.replace(b"\r\n", b""), rel


def test_staged_python_files_all_compile(staged):
    for f in (staged / "app").rglob("*.py"):
        compile(f.read_bytes().decode("utf-8"), str(f), "exec")


def test_stage_strips_the_super_admin_functions_and_the_support_handoff_handler(staged):
    auth = (staged / "app/routers/auth.py").read_text(encoding="utf-8")
    assert "consume_support_token" not in auth and "support-handoff" not in auth
    assert "def login" in auth and "def logout" in auth and "def me" in auth          # the client login stays
    deps = (staged / "app/core/deps.py").read_text(encoding="utf-8")
    assert "require_superadmin" not in deps and "require_sales_exec" not in deps and "def require_client" in deps
    core_auth = (staged / "app/core/auth.py").read_text(encoding="utf-8")
    assert "start_superadmin_session" not in core_auth and "start_sales_session" not in core_auth


def test_stage_main_has_no_cloud_only_row_gateway_or_excluded_route(staged):
    main = (staged / "app/main.py").read_text(encoding="utf-8")
    for word in ("sales_exec", "superadmin", "storefront", "website_manager", "website_publish", "site_gateway", "marketing_site",
                 "CustomSiteGateway", "MarketingSiteGateway", "support-handoff"):
        assert word not in "\n".join(l for l in main.splitlines() if not l.lstrip().startswith("#")), word
    assert "_DESKTOP_EXCLUDED_ROUTES" in main


def test_stage_removes_docstrings_that_would_end_up_as_strings_in_the_binary(staged):
    for f in (staged / "app").rglob("*.py"):
        tree = ast.parse(f.read_bytes().decode("utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                assert ast.get_docstring(node, clean=False) is None, f"{f}: {getattr(node, 'name', 'module')}"


def test_build_info_carries_the_version_and_the_app_reads_it(staged):
    code = (staged / "app/_build_info.py").read_text(encoding="utf-8")
    assert "VERSION = '1.2.3-test'" in code
    r = subprocess.run([sys.executable, "-c", "from app.version import app_version; print(app_version())"], cwd=staged,
                       env={**os.environ, "PYTHONPATH": str(staged)}, capture_output=True, text=True, timeout=60)
    assert r.stdout.strip() == "1.2.3-test", r.stderr


@pytest.mark.parametrize("bad", [
    ("strip_functions", b"def a():\r\n    pass\r\n", ("nope",)),
])
def test_a_rule_that_finds_nothing_fails_loudly(bad):
    with pytest.raises(st.StageError):
        st.strip_functions(bad[1], bad[2], "x.py")


def test_strip_docstrings_keeps_the_block_valid_and_line_endings():
    src = b'"""mod"""\r\nclass A:\r\n    """only doc"""\r\n\r\n\r\ndef f():\r\n    """doc"""\r\n    return 1\r\n'
    out = st.strip_docstrings(src)
    compile(out.decode(), "x", "exec")
    assert b'"""' not in out and out.count(b"\r\n") == out.count(b"\n")
    assert b"class A:\r\n    pass\r\n" in out and b"return 1" in out


def test_stage_transform_of_main_fails_when_the_source_changes_shape():
    with pytest.raises(st.StageError):
        st.transform_main(b"_ROUTERS = ((\"auth\", False, \"x\"),)\r\n_DESKTOP_EXCLUDED_ROUTES = {}\r\n")


# ── the staged app is the desktop app, byte for byte in behaviour (X-8b at build level) ─────────────────────────

_PROBE = r"""
import sys, importlib.util
from pathlib import Path
spec = importlib.util.spec_from_file_location("_routes", sys.argv[1]); r = importlib.util.module_from_spec(spec); spec.loader.exec_module(r)
from app.main import create_app
app = create_app(Path(sys.argv[2]), "single")
print("FP-BEGIN"); print(r.fingerprint(app)); print("FP-END")
print("LOADED:" + ",".join(sorted(m for m in sys.modules if m in %r)))
"""


def _fingerprint(root: Path, tmp: Path) -> tuple[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in ("DEPLOY_MODE", "WEB_CONCURRENCY", "REDIS_URL", "ALLOW_MEMORY_RATELIMIT")}
    env.update({"APP_ENV": "production", "DATABASE_URL": "sqlite:///:memory:", "MEDVERSE_HOME": str(tmp / "mv"),
                "PYTHONPATH": str(root), "SECRET_KEY": "s" * 40, "DEPLOY_MODE": "single"})
    r = subprocess.run([sys.executable, "-c", _PROBE % (set(M.EXCLUDED_MODULES),), str(BACKEND / "tests" / "_routes.py"), str(NO_DIST)],
                       cwd=tmp, env=env, capture_output=True, text=True, timeout=180)
    assert r.returncode == 0, r.stderr[-2000:]
    fp = r.stdout.split("FP-BEGIN\n", 1)[1].split("FP-END", 1)[0]
    loaded = [l for l in r.stdout.splitlines() if l.startswith("LOADED:")][-1]
    return fp, loaded


def test_staged_app_has_exactly_the_routes_and_middleware_of_the_source_desktop_app(staged, tmp_path):
    src_fp, _ = _fingerprint(BACKEND, tmp_path)
    stg_fp, loaded = _fingerprint(staged, tmp_path)
    assert stg_fp == src_fp
    assert "support-handoff" not in stg_fp and "/api/superadmin" not in stg_fp and "/api/sales-exec" not in stg_fp
    assert loaded == "LOADED:"


# ── X-8b extended: a desktop process of ANY entry point never loads an excluded module ─────────────────────────

_ENTRY_PROBE = (
    "import sys\n"
    "{imports}\n"
    "bad = sorted(m for m in sys.modules if m in {mods!r})\n"
    "print('LOADED:' + ','.join(bad))\n"
)


@pytest.mark.parametrize("imports", [
    "import app.desktop.medverse_service, app.desktop.supervisor, app.desktop.cli, app.serve",
    "import app.worker",
    "import app.desktop.launcher",
    "import app.desktop.supervisor as s; s.Supervisor",
])
def test_desktop_entry_points_never_load_an_excluded_module(imports, tmp_path):
    env = {k: v for k, v in os.environ.items() if k not in ("DEPLOY_MODE", "MEDVERSE_HOME", "WEB_CONCURRENCY", "REDIS_URL", "ALLOW_MEMORY_RATELIMIT")}
    env.update({"APP_ENV": "production", "DATABASE_URL": "sqlite:///:memory:", "MEDVERSE_HOME": str(tmp_path / "mv"),
                "PYTHONPATH": str(BACKEND), "SECRET_KEY": "s" * 40, "DEPLOY_MODE": "single"})
    code = _ENTRY_PROBE.format(imports=imports, mods=set(M.EXCLUDED_MODULES))
    r = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, env=env, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stderr[-1500:]
    assert r.stdout.strip().splitlines()[-1] == "LOADED:"


def test_worker_loop_in_desktop_mode_never_loads_the_website_build(tmp_path):
    env = {k: v for k, v in os.environ.items() if k not in ("DEPLOY_MODE", "MEDVERSE_HOME")}
    env.update({"APP_ENV": "production", "DATABASE_URL": "sqlite:///:memory:", "MEDVERSE_HOME": str(tmp_path / "mv"),
                "PYTHONPATH": str(BACKEND), "SECRET_KEY": "s" * 40, "DEPLOY_MODE": "single"})
    code = ("import threading, sys\nfrom app import worker\nev = threading.Event()\n"
            "try:\n    worker.run_loop(ev, once=True)\nexcept Exception as e:\n    print('ERR', type(e).__name__)\n"
            "print('LOADED:' + ','.join(m for m in sys.modules if m == 'app.core.website_build'))\n")
    r = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, env=env, capture_output=True, text=True, timeout=120)
    assert r.stdout.strip().splitlines()[-1] == "LOADED:", r.stdout + r.stderr[-800:]


# ── the release check (X-8): passes on a clean folder, FAILS on every kind of bad one ──────────────────────────

def _clean_build(root: Path, with_exe=True) -> Path:
    (root / "alembic" / "versions").mkdir(parents=True)
    (root / "alembic" / "env.py").write_text("# env\n")
    (root / "alembic" / "versions" / "0007_storefront.py").write_text("revision = '0007'\n")
    (root / "lib").mkdir()
    (root / "lib" / "libfoo.so").write_bytes(b"\x7fELF" + b"\x00" * 64 + b"nothing special here")
    if with_exe:
        (root / "medverse_service.exe").write_bytes(b"MZ" + b"\x00" * 128 + b"app.routers.auth app.routers.sales")
    return root


def _rules(findings):
    return {f.rule for f in rc.failures(findings)}


def test_clean_build_passes(tmp_path):
    findings = rc.check_build(_clean_build(tmp_path / "b"), role="service")
    assert rc.failures(findings) == [], [f.line() for f in findings]


def test_missing_folder_empty_folder_and_missing_program_fail(tmp_path):
    assert _rules(rc.check_build(tmp_path / "nope")) == {"B0"}
    (tmp_path / "e").mkdir()
    assert _rules(rc.check_build(tmp_path / "e")) == {"B0"}
    b = _clean_build(tmp_path / "b", with_exe=False)
    assert "B0" in _rules(rc.check_build(b, role="service"))


@pytest.mark.parametrize("name", ["superadmin.pyd", "app/routers/superadmin.so", "sales_exec.dll", "Storefront_admin.so",
                                  "assets/SuperAdminDashboard-3f2a.js", "sales-exec/index.html", "website_publish.pyd", "marketing_site.so"])
def test_a_panel_file_name_fails_rule_b1(tmp_path, name):
    b = _clean_build(tmp_path / "b")
    f = b / name
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(b"x")
    assert "B1" in _rules(rc.check_build(b, role="service"))


@pytest.mark.parametrize("text", ["app.routers.superadmin", "app.routers.sales_exec", "app.routers.storefront_public",
                                  "/api/superadmin/clients", "/api/sales-exec/login", "/api/storefront/admin/settings",
                                  "/api/auth/support-handoff/", "consume_support_token", "CustomSiteGateway", "app.core.website_build"])
def test_a_panel_string_inside_a_binary_fails_rule_b2(tmp_path, text):
    b = _clean_build(tmp_path / "b")
    (b / "lib" / "libfoo.so").write_bytes(b"\x7fELF" + b"\x00" * 1000 + text.encode() + b"\x00" * 50)
    f = rc.check_build(b, role="service")
    assert "B2" in _rules(f)
    assert any("libfoo.so" in x.path for x in f)


def test_a_panel_string_across_a_read_chunk_boundary_is_still_found(tmp_path, monkeypatch):
    monkeypatch.setattr(rc, "_CHUNK", 64)
    b = _clean_build(tmp_path / "b")
    (b / "lib" / "libfoo.so").write_bytes(b"a" * 60 + b"/api/superadmin/x" + b"b" * 100)
    assert "B2" in _rules(rc.check_build(b, role="service"))


def test_the_bare_prefix_of_the_cookie_router_is_not_a_panel_route(tmp_path):
    b = _clean_build(tmp_path / "b")
    (b / "lib" / "libfoo.so").write_bytes(b"/api/superadmin\x00/api/sales-exec\x00sa_session")
    assert rc.failures(rc.check_build(b, role="service")) == []


@pytest.mark.parametrize("rel", ["app/routers/auth.py", "main.py", "app/__pycache__/x.pyc", "x.pyc", "static/app.js.map", ".env",
                                 "config/.env.production", "config/secret.key", "keys/id_rsa", "server.pem", "cert.pfx", "tests/test_x.dll",
                                 "src/App.tsx", "alembic/other.py", ".git/config"])
def test_source_map_env_key_cache_and_test_files_fail_rule_b3(tmp_path, rel):
    b = _clean_build(tmp_path / "b")
    f = b / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(b"x")
    assert "B3" in _rules(rc.check_build(b, role="service")), rel


def test_a_javascript_file_pointing_to_a_source_map_fails(tmp_path):
    b = _clean_build(tmp_path / "b")
    (b / "frontend").mkdir()
    (b / "frontend" / "a.js").write_text("console.log(1)\n//# sourceMappingURL=a.js.map")
    assert "F3" in _rules(rc.check_build(b, role="service"))   # the bundle has its own rules since S2e


@pytest.mark.parametrize("secret", [b"-----BEGIN PRIVATE KEY-----", b"-----BEGIN RSA PRIVATE KEY-----", b"AKIAABCDEFGHIJKLMNOP",
                                    b"AIza" + b"A" * 35, b"sk-ant-" + b"a" * 30])
def test_a_secret_inside_any_file_fails_rule_b4_without_printing_it(tmp_path, secret):
    b = _clean_build(tmp_path / "b")
    (b / "lib" / "libfoo.so").write_bytes(b"xx" + secret + b"yy")
    f = rc.check_build(b, role="service")
    assert "B4" in _rules(f)
    assert all(secret.decode() not in x.line() for x in f)


def test_openssh_header_constant_is_not_a_private_key_block(tmp_path):
    build = _clean_build(tmp_path / "b")
    binary = build / "lib" / "libfoo.so"
    header = b"-----BEGIN OPENSSH PRIVATE KEY-----"
    binary.write_bytes(header + b"\x00")
    assert "B4" not in _rules(rc.check_build(build, role="service"))
    binary.write_bytes(header + b"\n" + b"c3ludGhldGljLXRlc3QtZml4dHVyZQ==\n")
    assert "B4" in _rules(rc.check_build(build, role="service"))


def test_alembic_files_may_mention_storefront_but_nothing_else_in_alembic_is_free(tmp_path):
    b = _clean_build(tmp_path / "b")
    assert rc.failures(rc.check_build(b, role="service")) == []              # 0007_storefront.py is allowed (one migration chain)
    (b / "alembic" / "versions" / "0099_x.py").write_text("x = '/api/superadmin/clients'")
    assert rc.failures(rc.check_build(b, role="service")) == []              # data of the migrations is not scanned for routes
    (b / "alembic" / "stray.txt").write_bytes(b"app.routers.superadmin")
    assert "B2" in _rules(rc.check_build(b, role="service"))


def test_missing_migrations_fail_rule_b6(tmp_path):
    b = _clean_build(tmp_path / "b")
    (b / "alembic" / "env.py").unlink()
    assert "B6" in _rules(rc.check_build(b, role="service"))


def test_the_compilation_report_is_checked_for_excluded_modules(tmp_path):
    b = _clean_build(tmp_path / "b")
    good = tmp_path / "ok.xml"
    good.write_text('<nuitka-compilation-report><modules><module name="app.routers.auth" kind="Python"/>'
                    '<module name="app.models.storefront" kind="Python"/></modules></nuitka-compilation-report>')
    assert rc.failures(rc.check_build(b, report=good, role="service")) == []
    bad = tmp_path / "bad.xml"
    bad.write_text('<nuitka-compilation-report><modules><module name="app.routers.sales_exec" kind="Python"/>'
                   '<module name="app.core.website_build.helpers" kind="Python"/></modules></nuitka-compilation-report>')
    findings = [f for f in rc.failures(rc.check_build(b, report=bad, role="service")) if f.rule == "B5"]
    assert len(findings) == 2
    assert "B5" in _rules(rc.check_build(b, report=tmp_path / "missing.xml", role="service"))


def test_command_line_exit_codes_and_output(tmp_path):
    good = _clean_build(tmp_path / "good")
    bad = _clean_build(tmp_path / "bad")
    (bad / "superadmin.pyd").write_bytes(b"x")
    run = lambda *a: subprocess.run([sys.executable, "-m", "scripts.desktop_build.release_check", *a], cwd=BACKEND, capture_output=True, text=True)
    r_good, r_bad, r_none = run(str(good), "--role", "service"), run(str(bad), "--role", "service"), run(str(tmp_path / "nope"))
    assert r_good.returncode == 0 and "RELEASE CHECK PASSED" in r_good.stdout
    assert r_bad.returncode == 1 and "RELEASE CHECK FAILED" in r_bad.stdout and "superadmin.pyd" in r_bad.stdout
    assert r_none.returncode == 1
    assert run().returncode == 2


def test_a_real_staged_desktop_tree_passes_the_stage_check(staged):
    findings = rc.check_stage(staged)
    assert rc.failures(findings) == [], [f.line() for f in findings]


def test_stage_check_fails_when_a_panel_module_or_route_is_put_back(staged, tmp_path):
    import shutil
    bad = tmp_path / "bad"
    shutil.copytree(staged, bad)
    (bad / "app/routers/superadmin.py").write_bytes(b"x = 1\r\n")
    (bad / "app/core/extra.py").write_bytes(b'ROUTE = "/api/sales-exec/login"\r\n')
    (bad / "app/core/gw.py").write_bytes(b"from app.core.site_gateway import CustomSiteGateway\r\n")
    f = rc.check_stage(bad)
    assert {"S1", "S2"} <= _rules(f)
    assert any("extra.py" in x.path and x.rule == "S2" for x in f)


def test_stage_check_notices_a_new_reference_outside_the_documented_residual_list(staged, tmp_path):
    import shutil
    bad = tmp_path / "bad"
    shutil.copytree(staged, bad)
    (bad / "app/core/newthing.py").write_bytes(b'X = "superadmin helper"\r\n')
    f = rc.check_stage(bad)
    assert any(x.rule == "S4" and x.severity == rc.FAIL and "newthing" in x.path for x in f)


def test_the_residual_list_is_exactly_what_a_desktop_build_still_mentions(staged):
    """Not a bigger list than needed: an entry nobody uses any more must be deleted, so the list stays honest."""
    found = set(rc.residual_references(staged))
    listed = set(M.RESIDUAL_ALLOWED_FILES)
    assert {f for f in found if not f.startswith(M.RESIDUAL_ALLOWED_PREFIXES)} == listed


def test_staged_build_still_contains_no_panel_route_handler_names(staged):
    text = "\n".join("\n".join(rc._string_and_name_tokens(p.read_bytes())) for p in (staged / "app").rglob("*.py"))   # what is compiled: names + strings, not comments
    for word in ("superadmin_login", "sales_exec_login", "support_return", "consume_return_token", "consume_support_token"):
        assert word not in text, word


# ── the Nuitka command ───────────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("platform", ["windows", "linux"])
def test_service_command_is_standalone_with_alembic_as_data_and_every_excluded_module_not_followed(platform, tmp_path):
    a = nuitka_cmd.build_args("service", tmp_path / "s", tmp_path / "o", version="1.2.3-rc1", platform=platform)
    assert "--mode=standalone" in a and not any("onefile" in x for x in a)
    assert f"--include-data-dir={tmp_path / 's' / 'alembic'}=alembic" in a
    for pkg in ("app", "uvicorn", "psycopg2", "alembic", "sqlalchemy.dialects.postgresql"):
        assert f"--include-package={pkg}" in a
    assert "--include-module=sqlalchemy.dialects.postgresql.psycopg2" in a
    for m in M.EXCLUDED_MODULES:
        assert f"--nofollow-import-to={m}" in a
    assert any(x.startswith("--main=") and x.endswith("entry_service.py") for x in a)
    assert not any(x.startswith("--include-package=app.routers.super") for x in a)


def test_windows_command_has_version_resources_console_mode_and_a_compiler(tmp_path):
    a = nuitka_cmd.build_args("service", tmp_path, tmp_path, version="1.2.3-rc1")
    assert "--output-filename=medverse_service.exe" in a and "--windows-console-mode=force" in a
    assert "--windows-file-version=1.2.3.0" in a and "--msvc=latest" in a
    b = nuitka_cmd.build_args("service", tmp_path, tmp_path, compiler="mingw64")
    assert "--mingw64" in b and "--msvc=latest" not in b
    c = nuitka_cmd.build_args("launcher", tmp_path, tmp_path, version="2.0")
    assert "--windows-console-mode=disable" in c and "--output-filename=medverse_launcher.exe" in c
    assert not any(x.startswith("--include-data-dir") for x in c)


def test_linux_command_has_no_windows_options(tmp_path):
    a = nuitka_cmd.build_args("service", tmp_path, tmp_path, platform="linux")
    assert not any(x.startswith("--windows") or x in ("--mingw64", "--msvc=latest") for x in a)
    assert "--output-filename=medverse_service.bin" in a


def test_numeric_version():
    assert nuitka_cmd.numeric_version("1.2.3-beta") == "1.2.3.0"
    assert nuitka_cmd.numeric_version("0.0.0-spike") == "0.0.0.0"
    assert nuitka_cmd.numeric_version("2.10") == "2.10.0.0"
    assert nuitka_cmd.numeric_version("1.2.3.4.5") == "1.2.3.4"


def test_unknown_target_or_platform_is_refused(tmp_path):
    with pytest.raises(ValueError):
        nuitka_cmd.build_args("nope", tmp_path, tmp_path)
    with pytest.raises(ValueError):
        nuitka_cmd.build_args("service", tmp_path, tmp_path, platform="macos")


def test_nuitka_version_is_pinned_exactly():
    assert M.NUITKA_VERSION.count(".") == 2 and all(p.isdigit() for p in M.NUITKA_VERSION.split("."))


def test_build_tooling_is_not_inside_the_app_package():
    """The manifest names the forbidden things; it must never be compiled into the build."""
    assert not list((BACKEND / "app").rglob("manifest.py"))
    assert not any("desktop_build" in str(p) for p in (BACKEND / "app").rglob("*.py"))


# ── frozen helper ────────────────────────────────────────────────────────────────────────────────────────────

def test_frozen_paths_in_a_source_checkout(monkeypatch):
    from app import frozen
    monkeypatch.delenv(frozen.ALEMBIC_ENV, raising=False)
    assert not frozen.is_compiled()
    assert frozen.install_dir() == BACKEND
    assert frozen.alembic_dir() == BACKEND / "alembic"
    assert frozen.default_frontend_dist() == BACKEND.parent / "frontend" / "dist"


def test_frozen_alembic_dir_can_be_overridden(monkeypatch, tmp_path):
    from app import frozen
    monkeypatch.setenv(frozen.ALEMBIC_ENV, str(tmp_path))
    assert frozen.alembic_dir() == tmp_path


def test_frozen_compiled_paths_use_the_containing_folder(monkeypatch, tmp_path):
    from app import frozen

    monkeypatch.setitem(frozen.__dict__, "__compiled__", object())
    monkeypatch.setattr(frozen.sys, "executable", str(tmp_path / "medverse_service.exe"))
    monkeypatch.delenv(frozen.ALEMBIC_ENV, raising=False)
    assert frozen.is_compiled()
    assert frozen.install_dir() == tmp_path.resolve()
    assert frozen.alembic_dir() == tmp_path.resolve() / "alembic"
    assert frozen.default_frontend_dist() == tmp_path.resolve() / "frontend"


def test_migrate_uses_the_frozen_alembic_folder(monkeypatch, tmp_path):
    from app import frozen
    from app.desktop import migrate
    monkeypatch.delenv(frozen.ALEMBIC_ENV, raising=False)
    assert migrate.default_script_location() == BACKEND / "alembic"
    monkeypatch.setenv(frozen.ALEMBIC_ENV, str(tmp_path))
    assert migrate.default_script_location() == tmp_path


# ── smoke driver helpers (the driver itself needs a compiled build: test_desktop_build_compiled.py) ─────────────

def test_alembic_head_of_the_real_chain_is_found_and_a_fork_is_refused(tmp_path):
    from scripts.desktop_build import smoke
    assert smoke.alembic_head(BACKEND / "alembic" / "versions") == "0034"
    (tmp_path / "a.py").write_text("revision: str = 'a'\ndown_revision: str | None = None\n")
    (tmp_path / "b.py").write_text("revision = 'b'\ndown_revision = 'a'\n")
    (tmp_path / "c.py").write_text("revision = 'c'\ndown_revision = 'a'\n")
    with pytest.raises(ValueError):
        smoke.alembic_head(tmp_path)


def test_smoke_finds_the_program_by_platform_name(tmp_path):
    from scripts.desktop_build import smoke
    with pytest.raises(FileNotFoundError):
        smoke.find_exe(tmp_path)
    (tmp_path / "medverse_service.bin").write_bytes(b"x")
    assert smoke.find_exe(tmp_path).name == "medverse_service.bin"


def test_smoke_environment_does_not_inherit_database_secret_or_mode(monkeypatch, tmp_path):
    from scripts.desktop_build import smoke
    (tmp_path / "medverse_service.exe").write_bytes(b"x")
    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@h/db")
    monkeypatch.setenv("SECRET_KEY", "leak-me")
    monkeypatch.setenv("DEPLOY_MODE", "cloud")
    s = smoke.Smoke(tmp_path, "C:/pg/bin")
    try:
        env = s.env()
        assert env["DEPLOY_MODE"] == "single" and "DATABASE_URL" not in env and "SECRET_KEY" not in env
        assert env["MEDVERSE_HOME"] == str(s.home)
    finally:
        s._cleanup()


# ── PowerShell scripts: real parser (PowerShell 7 on the machine, if there is one) ──────────────────────────

PS_FILES = ["scripts/build_desktop.ps1", "scripts/dev_local_stack.ps1", "scripts/service/medverse_service.ps1", "scripts/service/service_check.ps1"]


@pytest.mark.parametrize("rel", PS_FILES)
def test_powershell_scripts_parse_with_the_real_powershell_parser(rel, tmp_path):
    pwsh = os.environ.get("MEDVERSE_TEST_PWSH") or __import__("shutil").which("pwsh")
    if not pwsh:
        pytest.skip("no pwsh (set MEDVERSE_TEST_PWSH to a PowerShell 7 executable)")
    parser = tmp_path / "parse.ps1"
    parser.write_text("param([string]$File)\n$t=$null;$e=$null\n[void][System.Management.Automation.Language.Parser]::ParseFile($File,[ref]$t,[ref]$e)\n"
                      "if($e.Count){$e|ForEach-Object{Write-Output ('line '+$_.Extent.StartLineNumber+': '+$_.Message)};exit 1}\nexit 0\n")
    r = subprocess.run([pwsh, "-NoProfile", "-File", str(parser), str(BACKEND / rel)], capture_output=True, text=True, timeout=120,
                       env={**os.environ, "DOTNET_SYSTEM_GLOBALIZATION_INVARIANT": "1"})
    assert r.returncode == 0, r.stdout + r.stderr


def test_build_script_runs_the_stage_check_before_nuitka_and_the_release_check_after():
    text = (BACKEND / "scripts" / "build_desktop.ps1").read_text(encoding="utf-8")
    order = [text.index(x) for x in ("desktop_build stage", "check --stage", "-m nuitka @nuitkaArgs", "desktop_build check $dist")]
    assert order == sorted(order)
    assert "--mode=standalone" in (BACKEND / "scripts" / "desktop_build" / "nuitka_cmd.py").read_text(encoding="utf-8")
    assert "onefile" not in text.lower().replace("not onefile", "")
    for word in ("password", "secret", "api_key"):
        assert f"= '{word}" not in text.lower()
    assert "Fail 'the staged source holds" in text and "Fail \"release check FAILED" in text
