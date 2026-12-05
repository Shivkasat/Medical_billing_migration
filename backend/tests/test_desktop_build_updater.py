"""S6c: the `updater` target of the desktop build (stage, Nuitka command plan, release check). Nuitka itself is Windows-only (Test 23)."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.desktop_build import manifest as M
from scripts.desktop_build import nuitka_cmd
from scripts.desktop_build import release_check as rc
from scripts.desktop_build import stage as st

BACKEND = Path(__file__).resolve().parents[1]
UPDATER_SRC = BACKEND.parent / "updater" / "medverse_updater"


def staged(tmp_path, **kw):
    out = tmp_path / "stage"
    st.stage(BACKEND, out, "1.0", **kw)
    return out


def rules(findings):
    return {f.rule for f in rc.failures(findings)}


# ── target definition ────────────────────────────────────────────────────────
def test_updater_target_is_a_console_standalone_exe():
    t = M.TARGETS["updater"]
    assert t["exe"] == "medverse_updater" and t["entry"] == "entry_updater.py" and t["console"] == "force"
    assert "medverse_updater" in t["packages"] and "cryptography" in t["packages"]
    assert not {"sqlalchemy", "psycopg2", "alembic", "fastapi", "uvicorn"} & set(t["packages"] + t["modules"])
    assert {"app", "sqlalchemy", "psycopg2", "alembic", "fastapi", "uvicorn"} <= set(t["nofollow"])           # told not to follow, even if something imports them


def test_entry_source_starts_the_updater_main():
    src = M.ENTRY_SOURCES["entry_updater.py"]
    assert "from medverse_updater.__main__ import main" in src and "sys.exit(main())" in src
    compile(src, "entry_updater.py", "exec")


def test_updater_name_is_not_a_panel_name():
    # the release check's path fragments must not match the program's own file names
    for name in ("medverse_updater.exe", "update_public_keys.json", "python312.dll"):
        assert not any(f in name.lower() for f in M.FORBIDDEN_PATH_FRAGMENTS)


# ── stage ────────────────────────────────────────────────────────────────────
def test_stage_copies_the_updater_next_to_app(tmp_path):
    out = staged(tmp_path)
    names = sorted(p.name for p in (out / "medverse_updater").glob("*.py"))
    assert {"__main__.py", "flow.py", "selfcopy.py", "installcfg.py", "verify.py"} <= set(names)
    assert (out / "entry_updater.py").is_file() and (out / "app").is_dir()
    assert not list((out / "medverse_updater").rglob("__pycache__")) and not (out / "medverse_updater" / "tests").exists()
    info = json.loads((out / "stage_manifest.json").read_text())
    assert any(t.startswith("medverse_updater/ copied") for t in info["transforms"])
    assert "medverse_updater/flow.py" in info["files"]


def test_stage_works_when_the_backend_folder_is_given_as_a_relative_dot(tmp_path, monkeypatch):
    """Regression (found by running the CLI the way build_desktop.ps1 does: `--backend .`): Path('.').parent is '.', so the updater was not found."""
    monkeypatch.chdir(BACKEND)
    out = tmp_path / "s"
    assert st.main(["--backend", ".", "--out", str(out), "--version", "1.0", "--require-updater"]) == 0
    assert (out / "medverse_updater" / "__main__.py").is_file()


def test_stage_source_files_are_byte_identical_to_the_repository(tmp_path):
    out = staged(tmp_path)
    for f in UPDATER_SRC.glob("*.py"):
        assert (out / "medverse_updater" / f.name).read_bytes() == f.read_bytes()      # not stripped, not rewritten


def test_stage_without_updater_source_is_fine_unless_required(tmp_path):
    fake_backend = tmp_path / "b" / "backend"
    import shutil
    shutil.copytree(BACKEND / "app", fake_backend / "app", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copytree(BACKEND / "alembic", fake_backend / "alembic", ignore=shutil.ignore_patterns("__pycache__"))
    out = tmp_path / "o"
    st.stage(fake_backend, out, "1.0")
    assert not (out / "medverse_updater").exists()
    with pytest.raises(st.StageError, match="updater source"):
        st.stage(fake_backend, tmp_path / "o2", "1.0", require_updater=True)
    assert st.main(["--backend", str(fake_backend), "--out", str(tmp_path / "o3"), "--require-updater"]) == 1


def test_stage_check_passes_with_the_real_updater_and_catches_bad_text(tmp_path):
    out = staged(tmp_path)
    assert rc.failures(rc.check_stage(out)) == []
    target = out / "medverse_updater" / "flow.py"
    for bad in ("import sqlalchemy", "x = 'app.routers.superadmin'", "from app.core import auth", "KEY = 'MEDVERSE_UPDATE_SIGNING_KEY_B64'", "def sign_payload(): pass"):
        original = target.read_bytes()
        target.write_bytes(original + b"\n" + bad.encode() + b"\n")
        assert "S5" in rules(rc.check_stage(out)), bad
        target.write_bytes(original)


def test_stage_check_catches_a_secret_even_in_a_comment_and_stray_files(tmp_path):
    out = staged(tmp_path)
    f = out / "medverse_updater" / "net.py"
    original = f.read_bytes()
    f.write_bytes(original + b"\n# -----BEGIN PRIVATE KEY-----\n")
    assert "S6" in rules(rc.check_stage(out))
    f.write_bytes(original)
    (out / "medverse_updater" / "update_private.key").write_bytes(b"x")
    assert "S5" in rules(rc.check_stage(out))
    (out / "medverse_updater" / "update_private.key").unlink()
    (out / "medverse_updater" / "__main__.py").unlink()
    assert "S5" in rules(rc.check_stage(out))


# ── the Nuitka command ───────────────────────────────────────────────────────
def test_nuitka_plan_for_the_updater_windows(tmp_path):
    a = nuitka_cmd.build_args("updater", tmp_path / "stage", tmp_path / "out", version="1.2.3-beta.1", platform="windows")
    assert a[0] == "--mode=standalone" and f"--main={tmp_path / 'stage' / 'entry_updater.py'}" in a and "--output-filename=medverse_updater.exe" in a
    assert "--include-package=medverse_updater" in a and "--include-package=cryptography" in a
    assert "--windows-console-mode=force" in a and "--windows-product-name=Medverse updater" in a and "--windows-file-version=1.2.3.0" in a
    for mod in ("sqlalchemy", "psycopg2", "alembic", "fastapi", "app"):
        assert f"--nofollow-import-to={mod}" in a
    assert not any(x.startswith("--include-data-dir") for x in a)                          # no alembic, no frontend
    assert not any("--include-package=app" == x for x in a)


def test_nuitka_plan_cli_prints_json_for_updater():
    r = subprocess.run([sys.executable, "-m", "scripts.desktop_build", "plan", "--json", "--target", "updater", "--stage", "s", "--out", "o", "--version", "1.0"],
                       cwd=BACKEND, capture_output=True, text=True)
    assert r.returncode == 0 and "--output-filename=medverse_updater.exe" in json.loads(r.stdout)
    r = subprocess.run([sys.executable, "-m", "scripts.desktop_build", "plan", "--target", "nope"], cwd=BACKEND, capture_output=True, text=True)
    assert r.returncode != 0


# ── the release check of a compiled updater folder ───────────────────────────
def fake_dist(tmp_path):
    d = tmp_path / "dist"
    d.mkdir(parents=True)
    (d / "medverse_updater.exe").write_bytes(b"MZ" + b"\0" * 5000)
    (d / "python312.dll").write_bytes(b"\0" * 3000)
    (d / "cryptography").mkdir()
    (d / "cryptography" / "_rust.pyd").write_bytes(b"\0" * 2000)
    return d


def test_clean_updater_folder_passes(tmp_path):
    assert rc.failures(rc.check_build(fake_dist(tmp_path), role="updater")) == []


def test_updater_does_not_flag_standard_crypto_symbols_as_release_code(tmp_path):
    dist = fake_dist(tmp_path)
    (dist / "cryptography" / "_rust.pyd").write_bytes(b"load_private_key")
    assert rc.failures(rc.check_build(dist, role="updater")) == []
    (dist / "medverse_updater.exe").write_bytes(b"MZmedverse_release.signing")
    assert "B7" in rules(rc.check_build(dist, role="updater"))


def test_updater_folder_needs_its_exe(tmp_path):
    d = fake_dist(tmp_path); (d / "medverse_updater.exe").unlink()
    assert "B0" in rules(rc.check_build(d, role="updater"))
    d2 = fake_dist(tmp_path / "x"); (d2 / "medverse_updater.exe").unlink(); (d2 / "medverse_service.exe").write_bytes(b"MZ")
    assert "B0" in rules(rc.check_build(d2, role="updater"))                              # the service exe is not the updater


@pytest.mark.parametrize("needle,token", [(b"import sqlalchemy", "sqlalchemy"), (b"psycopg2", "psycopg2"), (b"alembic", "alembic"), (b"fastapi", "fastapi"), (b"app.routers.x", "app.routers"),
                                          (b"MEDVERSE_UPDATE_SIGNING_KEY_B64", "MEDVERSE_UPDATE_SIGNING_KEY"), (b"sign_payload", "sign_payload"), (b"MEDVERSE_SIGN_PASSWORD", "MEDVERSE_SIGN_PASSWORD")])
def test_updater_folder_with_backend_or_signing_text_fails(tmp_path, needle, token):
    d = fake_dist(tmp_path)
    (d / "cryptography" / "_rust.pyd").write_bytes(b"\0" * 100 + needle + b"\0" * 100)
    f = [x for x in rc.failures(rc.check_build(d, role="updater")) if x.rule == "B7"]
    assert f and token in f[0].detail


def test_text_split_over_the_read_chunk_boundary_is_still_found(tmp_path, monkeypatch):
    monkeypatch.setattr(rc, "_CHUNK", 64)
    d = fake_dist(tmp_path)
    (d / "python312.dll").write_bytes(b"\0" * 60 + b"sqlalchemy" + b"\0" * 60)
    assert "B7" in rules(rc.check_build(d, role="updater"))


@pytest.mark.parametrize("folder", ["alembic", "frontend", "pgsql", "service", "launcher", "winsw", "app"])
def test_updater_folder_with_another_programs_folder_fails(tmp_path, folder):
    d = fake_dist(tmp_path)
    (d / folder).mkdir(); (d / folder / "x.dat").write_bytes(b"x")
    assert "B7" in rules(rc.check_build(d, role="updater"))


def test_the_same_text_is_fine_in_a_service_build_role_service_has_no_such_rule(tmp_path):
    d = tmp_path / "svc"; d.mkdir()
    (d / "medverse_service.exe").write_bytes(b"MZ" + b"sqlalchemy psycopg2" * 10)
    (d / "alembic").mkdir(); (d / "alembic" / "env.py").write_text("x = 1"); (d / "alembic" / "versions").mkdir(); (d / "alembic" / "versions" / "0001_a.py").write_text("x = 1")
    assert rc.failures(rc.check_build(d, role="service")) == []


def test_updater_folder_still_gets_the_general_rules(tmp_path):
    d = fake_dist(tmp_path)
    (d / ".env").write_text("X=1")
    assert "B3" in rules(rc.check_build(d, role="updater"))
    d = fake_dist(tmp_path / "y")
    (d / "x.bin").write_bytes(b"-----BEGIN PRIVATE KEY-----")
    assert "B4" in rules(rc.check_build(d, role="updater"))
    d = fake_dist(tmp_path / "z")
    (d / "storefront.pyd").write_bytes(b"x")
    assert "B1" in rules(rc.check_build(d, role="updater"))


def test_check_cli_accepts_role_updater(tmp_path):
    d = fake_dist(tmp_path)
    ok = subprocess.run([sys.executable, "-m", "scripts.desktop_build", "check", str(d), "--role", "updater"], cwd=BACKEND, capture_output=True, text=True)
    assert ok.returncode == 0 and "PASSED" in ok.stdout
    (d / "cryptography" / "_rust.pyd").write_bytes(b"fastapi")
    bad = subprocess.run([sys.executable, "-m", "scripts.desktop_build", "check", str(d), "--role", "updater"], cwd=BACKEND, capture_output=True, text=True)
    assert bad.returncode == 1 and "B7" in bad.stdout


def test_role_any_still_accepts_a_folder_with_only_the_updater(tmp_path):
    assert rc.failures(rc.check_build(fake_dist(tmp_path), role="any")) == []
