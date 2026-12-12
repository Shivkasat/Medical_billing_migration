import base64
import json
import os
import re
from pathlib import Path

import pytest

from medverse_release import build as B
from medverse_release import manifest as M
from medverse_release import signing
from medverse_release import update_verify as V
from medverse_release.__main__ import main

from .conftest import REPO, make_pe


def test_env_key_loads_and_error_never_shows_it():
    seed, pub = signing.generate_keypair()
    k = signing.load_private_key({signing.ENV_KEY_B64: seed})
    assert base64.b64encode(signing.public_raw(k)).decode() == pub
    with pytest.raises(signing.SigningError) as e:
        signing.load_private_key({signing.ENV_KEY_B64: "SECRETSECRETSECRET"})
    assert "SECRETSECRETSECRET" not in str(e.value)


def test_no_key_configured_is_a_clear_error():
    with pytest.raises(signing.SigningError):
        signing.load_private_key({})


def test_key_file_inside_repo_is_refused(tmp_path):
    seed, _ = signing.generate_keypair()
    inside = tmp_path / "repo" / "k.txt"; inside.parent.mkdir(); inside.write_text(seed)
    with pytest.raises(signing.SigningError) as e:
        signing.load_private_key({signing.ENV_KEY_FILE: str(inside)}, repo_root=tmp_path / "repo")
    assert "inside the repository" in str(e.value) and seed not in str(e.value)
    outside = tmp_path / "out.txt"; outside.write_text(seed)
    assert signing.load_private_key({signing.ENV_KEY_FILE: str(outside)}, repo_root=tmp_path / "repo")


def test_key_file_symlink_into_repo_is_refused(tmp_path):
    seed, _ = signing.generate_keypair()
    repo = tmp_path / "repo"; repo.mkdir(); real = repo / "k.txt"; real.write_text(seed)
    link = tmp_path / "link.txt"; link.symlink_to(real)
    with pytest.raises(signing.SigningError):
        signing.load_private_key({signing.ENV_KEY_FILE: str(link)}, repo_root=repo)


def test_gen_keypair_cli_refuses_repo_and_overwrite_and_sets_mode(tmp_path, capsys):
    assert main(["gen-keypair", "--private-out", str(REPO / "release" / "oops.key")]) == 1
    assert not (REPO / "release" / "oops.key").exists()
    out = tmp_path / "k"
    assert main(["gen-keypair", "--private-out", str(out)]) == 0
    if os.name != "nt":                                    # Windows has no POSIX mode bits (it reports 0o666); see RELEASE_HOWTO about the key folder
        assert (out.stat().st_mode & 0o777) == 0o600
    assert main(["gen-keypair", "--private-out", str(out)]) == 1
    printed = capsys.readouterr().out
    assert out.read_text().strip() not in printed          # the seed is never printed


def _is_test_path(rel: str) -> bool:
    rel = rel.replace("\\", "/")
    return "/tests/" in rel or rel.startswith("tests/")


def test_test_code_paths_are_recognised_with_windows_and_posix_separators():
    """Regression (found on the owner's Windows PC): the filter looked for '/tests/' and so flagged backend\\tests\\test_desktop_build.py."""
    from tests.test_keys_build import _is_test_path
    assert _is_test_path("backend/tests/test_desktop_build.py") and _is_test_path("backend\\tests\\test_desktop_build.py")
    assert _is_test_path("release/tests/x.py") and _is_test_path("release\\tests\\x.py")
    assert not _is_test_path("release/medverse_release/signing.py") and not _is_test_path("release\\keys\\a.pem")


def test_repo_contains_no_private_key_material():
    import subprocess

    pem = re.compile(rb"-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----")
    bad = []
    files = subprocess.check_output(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"], cwd=REPO)
    for relative in files.decode("utf-8").split("\0"):
        p = REPO / relative
        if not relative or not p.is_file():
            continue
        if p.suffix in (".pem", ".key", ".pfx", ".p12") or (p.stat().st_size < 2_000_000 and pem.search(p.read_bytes()[:200000] if p.suffix in (".py", ".md", ".txt", ".json", ".ps1", ".env") else b"")):
            bad.append(str(p.relative_to(REPO)))
    # tests of other projects may build PEM text on purpose; only files that are not test code count
    assert [b for b in bad if not _is_test_path(b)] == []


def test_alembic_head_of_this_repo():
    assert M.alembic_head(REPO / "backend" / "alembic" / "versions") == "0034"


def test_alembic_head_two_heads_and_none(tmp_path):
    (tmp_path / "a.py").write_text("revision = 'a'\ndown_revision = None\n")
    (tmp_path / "b.py").write_text("revision: str = 'b'\ndown_revision: Union[str, None] = 'a'\n")
    assert M.alembic_head(tmp_path) == "b"
    (tmp_path / "c.py").write_text("revision = 'c'\ndown_revision = 'a'\n")
    with pytest.raises(ValueError):
        M.alembic_head(tmp_path)
    with pytest.raises(ValueError):
        M.alembic_head(tmp_path / "nothing") if (tmp_path / "nothing").mkdir() is None else None


def test_alembic_head_merge_revision_tuple(tmp_path):
    (tmp_path / "a.py").write_text("revision = 'a'\ndown_revision = None\n")
    (tmp_path / "b.py").write_text("revision = 'b'\ndown_revision = 'a'\n")
    (tmp_path / "c.py").write_text("revision = 'c'\ndown_revision = 'a'\n")
    (tmp_path / "m.py").write_text("revision = 'm'\ndown_revision = ('b', 'c')\n")
    assert M.alembic_head(tmp_path) == "m"


def run_fake(tmp_path, **kw):
    key = signing.Ed25519PrivateKey.generate() if hasattr(signing, "Ed25519PrivateKey") else None
    args = dict(out=tmp_path / "o", version="1.0", channel="beta", min_supported="1.0", notes="n", key=key, kid="k", fake_windows=True, system="Linux")
    args.update(kw)
    return B.build(**args), key


def test_fake_build_marks_every_windows_step_not_run(tmp_path):
    rep, _ = run_fake(tmp_path)
    win = [s for s in rep.steps if s.where == "windows-only"]
    assert len(win) == 4 and all(s.status == "NOT RUN" for s in win)
    assert [s.status for s in rep.steps if "FAKE" in s.name] == ["FAKE"]
    assert not any(s.status == "RAN" and s.where == "windows-only" for s in rep.steps)


def test_fake_build_folder_content(tmp_path):
    rep, key = run_fake(tmp_path)
    out = tmp_path / "o"
    exe = out / "releases" / "v1.0" / "Medverse_Setup.exe"
    assert b"FAKE - DO NOT UPLOAD" in exe.read_bytes() and (out / "FAKE_DO_NOT_UPLOAD.txt").is_file()
    doc = json.loads((out / "releases" / "v1.0" / "manifest.json").read_text())
    assert doc["payload"]["fake"] is True and doc["payload"]["authenticode"] == "not_run" and doc["payload"]["db_schema_revision"] == "0034"
    assert doc["payload"]["updater"] == {"included": True, "version": "1.0", "location": "inside Medverse_Setup.exe, installed to {app}\\updater\\medverse_updater.exe"}   # S6c (was: included false, reserved for S6b)
    assert not (out / "_fake_work").exists()
    assert (out / "channels" / "beta.json").read_text() == (out / "releases" / "v1.0" / "manifest.json").read_text()


def test_build_output_never_contains_the_private_seed(tmp_path):
    seed, _ = signing.generate_keypair()
    key = signing.load_private_key({signing.ENV_KEY_B64: seed})
    B.build(out=tmp_path / "o", version="1.0", channel="beta", min_supported="1.0", notes="n", key=key, kid="k", fake_windows=True, system="Linux")
    for p in (tmp_path / "o").rglob("*"):
        if p.is_file():
            assert seed.encode() not in p.read_bytes()


def test_linux_without_fake_flag_refuses(tmp_path):
    with pytest.raises(RuntimeError):
        B.build(out=tmp_path / "o", version="1.0", channel="beta", min_supported="1.0", notes="n", key=None, kid="k", system="Linux")
    assert not (tmp_path / "o").exists() or not any((tmp_path / "o").rglob("Medverse_Setup.exe"))


def test_empty_notes_bad_version_and_rebuild_in_place(tmp_path):
    with pytest.raises(ValueError):
        run_fake(tmp_path, notes="  ")
    with pytest.raises(V.UpdateError):
        run_fake(tmp_path, version="v1")
    run_fake(tmp_path)
    with pytest.raises(FileExistsError):
        run_fake(tmp_path)


def test_manifest_rejects_min_supported_newer_and_bad_channel(tmp_path):
    exe = tmp_path / "a.exe"; exe.write_bytes(make_pe(True))
    kw = dict(version="1.0", channel="beta", min_supported_version="1.0", db_schema_revision="0027", notes="n", installer=exe, fake=False, authenticode="signed")
    assert M.build_payload(**kw)["installer"]["size"] == exe.stat().st_size
    for bad in (dict(min_supported_version="1.1"), dict(channel="nightly"), dict(authenticode="yes"), dict(version="x")):
        with pytest.raises((ValueError, V.UpdateError)):
            M.build_payload(**{**kw, **bad})


UPD = dict(update_base_url="https://downloads.example.com", trusted_thumbprints="AB" * 20, license_server_url="https://licence.example.com")


def test_windows_branch_builds_the_right_commands(tmp_path, monkeypatch):
    """Command construction only. NOTHING is executed: _run is replaced; the 'installer' is a signed-looking PE placed where build_installer.ps1 would write it."""
    calls = []

    def fake_run(cmd, cwd):
        calls.append((cmd, str(cwd)))
        if "build_installer.ps1" in " ".join(map(str, cmd)):
            work = tmp_path / "o" / "_installer_work"; work.mkdir(parents=True, exist_ok=True)
            (work / "Medverse_Setup.exe").write_bytes(make_pe(True))
    monkeypatch.setattr(B, "_run", fake_run)
    key = signing.Ed25519PrivateKey.generate()
    rep = B.build(out=tmp_path / "o", version="1.0", channel="beta", min_supported="1.0", notes="n", key=key, kid="k", system="Windows",
                  windows=dict(service_dist="S", launcher_dist="L", pg_dist="P", winsw="W", nuitka_done=True, update_channel="beta", **UPD))
    flat = [" ".join(map(str, c)) for c, _ in calls]
    assert flat[0] == "npm ci" and flat[1] == "npm run build:desktop"
    assert "-ServiceDist S" in flat[2] and "-LauncherDist L" in flat[2] and "-Version 1.0" in flat[2]
    assert [s.status for s in rep.steps if s.name.startswith("Nuitka")] == ["NOT RUN"]
    doc = json.loads((tmp_path / "o" / "releases" / "v1.0" / "manifest.json").read_text())
    assert doc["payload"]["fake"] is False and doc["payload"]["authenticode"] == "signed"


def test_windows_branch_runs_nuitka_service_with_frontend_then_launcher_then_installer(tmp_path, monkeypatch):
    calls = []

    def fake_run(cmd, cwd):
        calls.append(" ".join(map(str, cmd)))
        if "build_installer.ps1" in calls[-1]:
            work = tmp_path / "o" / "_installer_work"; work.mkdir(parents=True, exist_ok=True)
            (work / "Medverse_Setup.exe").write_bytes(make_pe(False))
    monkeypatch.setattr(B, "_run", fake_run)
    key = signing.Ed25519PrivateKey.generate()
    rep = B.build(out=tmp_path / "o", version="1.1", channel="beta", min_supported="1.0", notes="n", key=key, kid="k", system="Windows",
                  windows=dict(pg_dist="P", winsw="W", **UPD))
    order = [c.split("\\")[-1].split(" ")[0] if "ps1" in c else c for c in calls]
    assert calls[0] == "npm ci" and calls[1] == "npm run build:desktop"
    assert "build_desktop.ps1 -Target service -Version 1.1 -Production -FrontendDist" in calls[2]
    assert "dist-desktop" in calls[2] and "-PgBin" in calls[2]
    assert "build_desktop.ps1 -Target launcher -Version 1.1" in calls[3] and "-FrontendDist" not in calls[3]
    assert "build_desktop.ps1 -Target updater -Version 1.1" in calls[4] and "-FrontendDist" not in calls[4]            # S6c: the third Nuitka target
    assert "build_installer.ps1" in calls[5]
    doc = json.loads((tmp_path / "o" / "releases" / "v1.1" / "manifest.json").read_text())
    assert doc["payload"]["production_licensing"] is True
    assert doc["payload"]["authenticode"] == "unsigned" and doc["payload"]["fake"] is False     # a build without a certificate says so in the manifest


def test_windows_branch_requires_inputs(tmp_path):
    with pytest.raises(ValueError):
        B.build(out=tmp_path / "o", version="1.0", channel="beta", min_supported="1.0", notes="n", key=None, kid="k", system="Windows", windows={})


# ── S6c: the updater in the release ──────────────────────────────────────────
def test_payload_says_the_updater_is_inside_the_installer(tmp_path):
    exe = tmp_path / "Medverse_Setup.exe"; exe.write_bytes(b"x" * 10)
    kw = dict(version="1.2", channel="beta", min_supported_version="1.0", db_schema_revision="0027", notes="n", installer=exe, fake=False, authenticode="signed")
    assert M.build_payload(**kw, updater_version="1.2")["updater"]["included"] is True
    assert M.build_payload(**kw, updater_version="1.2")["updater"]["version"] == "1.2"
    assert "sha256" not in M.build_payload(**kw, updater_version="1.2")["updater"]            # inside the installer: the installer's hash covers it
    assert M.build_payload(**kw)["updater"] == {"included": False}                            # a release made without an updater says so


def test_fake_build_has_no_placeholder_file_any_more_and_the_tree_is_what_is_documented(tmp_path):
    run_fake(tmp_path)
    out = tmp_path / "o"
    names = sorted(str(p.relative_to(out)).replace("\\", "/") for p in out.rglob("*") if p.is_file())
    assert names == ["FAKE_DO_NOT_UPLOAD.txt", "Medverse_Setup.sha256.txt", "channels/beta.json", "release_report.json",
                     "releases/v1.0/Medverse_Setup.exe", "releases/v1.0/manifest.json"]


@pytest.mark.parametrize("missing", ["update_base_url", "trusted_thumbprints", "license_server_url"])
def test_windows_branch_refuses_to_build_an_installer_that_cannot_update(tmp_path, monkeypatch, missing):
    calls = []
    monkeypatch.setattr(B, "_run", lambda cmd, cwd: calls.append(cmd))
    w = dict(pg_dist="P", winsw="W", **UPD); w.pop(missing)
    with pytest.raises(ValueError, match=missing.replace("_", "-")):
        B.build(out=tmp_path / "o", version="1.0", channel="beta", min_supported="1.0", notes="n", key=None, kid="k", system="Windows", windows=w)
    assert calls == []                                                                         # refused before npm, Nuitka or Inno ran


def test_windows_branch_passes_the_updater_settings_to_the_installer(tmp_path, monkeypatch):
    calls = []
    def fake_run(cmd, cwd):
        calls.append(list(map(str, cmd)))
        if any("build_installer.ps1" in c for c in map(str, cmd)):
            work = tmp_path / "o" / "_installer_work"; work.mkdir(parents=True, exist_ok=True); (work / "Medverse_Setup.exe").write_bytes(make_pe(True))
    monkeypatch.setattr(B, "_run", fake_run)
    B.build(out=tmp_path / "o", version="1.0", channel="beta", min_supported="1.0", notes="n", key=signing.Ed25519PrivateKey.generate(), kid="k", system="Windows",
            windows=dict(pg_dist="P", winsw="W", updater_dist="U", update_channel="beta", **UPD))
    inst = calls[-1]
    assert inst[inst.index("-UpdaterDist") + 1] == "U" and inst[inst.index("-UpdateBaseUrl") + 1] == "https://downloads.example.com"
    assert inst[inst.index("-LicenseServerUrl") + 1] == "https://licence.example.com"
    assert inst[inst.index("-TrustedThumbprints") + 1] == "AB" * 20 and inst[inst.index("-UpdateChannel") + 1] == "beta"
    doc = json.loads((tmp_path / "o" / "releases" / "v1.0" / "manifest.json").read_text())
    assert doc["payload"]["updater"]["included"] is True
    assert not list((tmp_path / "o").rglob("PLACEHOLDER*"))


def test_cli_build_accepts_the_updater_options():
    from medverse_release import __main__ as cli
    import argparse
    src = Path(cli.__file__).read_text()
    for opt in ("--updater-dist", "--update-base-url", "--trusted-thumbprints", "--update-channel"):
        assert opt in src
