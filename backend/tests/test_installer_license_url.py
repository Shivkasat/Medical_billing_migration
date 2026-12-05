"""The licence server address is written by the installer into a NEW medverse.env, so the customer never types it. An existing file is never touched."""
import re
from pathlib import Path

import pytest

from app.desktop import installer_tool as it
from app.licensing.transport import validate_base_url

ROOT = Path(__file__).resolve().parents[2]
ISS = (ROOT / "installer" / "medverse.iss").read_text(encoding="utf-8")
BUILD = (ROOT / "installer" / "build_installer.ps1").read_text(encoding="utf-8")


def env_of(home):
    return (Path(home) / "config" / "medverse.env").read_text(encoding="utf-8")


@pytest.mark.parametrize("mode", ["single", "lan_server", "sync"])
def test_new_install_writes_the_address_into_medverse_env(tmp_path, mode):
    it.configure(str(tmp_path), mode, version="1.0", pg_bin=r"C:\Program Files\Medverse\pgsql\bin", license_url="https://licence.example.com/",
                 device_name="Counter 1" if mode == "sync" else None)
    text = env_of(tmp_path)
    assert "MEDVERSE_LICENSE_SERVER_URL=https://licence.example.com\n" in text                   # trailing slash removed, as the app would
    assert "APP_ENV=production" in text and "MEDVERSE_PG_BIN=" in text                           # the rest of the file is as before
    assert text.count("MEDVERSE_LICENSE_SERVER_URL") == 1


def test_without_an_address_the_file_is_exactly_what_it_was_before(tmp_path):
    it.configure(str(tmp_path), "single", version="1.0", pg_bin="P")
    assert "LICENSE" not in env_of(tmp_path) and env_of(tmp_path) == it.ENV_TEXT.format(pg="MEDVERSE_PG_BIN=P\n")


def test_an_existing_medverse_env_is_never_touched_by_install_or_upgrade(tmp_path):
    it.configure(str(tmp_path), "single", version="1.0", pg_bin="P", license_url="https://licence.example.com")
    mine = "APP_ENV=production\nMEDVERSE_LICENSE_SERVER_URL=https://my-own.example.org\nEXTRA=1\n"
    (tmp_path / "config" / "medverse.env").write_text(mine, encoding="utf-8")
    it.configure(str(tmp_path), "single", version="1.1", pg_bin="P", license_url="https://licence.example.com", upgrade=True)
    assert env_of(tmp_path) == mine
    it.configure(str(tmp_path), "single", version="1.1", pg_bin="P", license_url="https://other.example.com")
    assert env_of(tmp_path) == mine


@pytest.mark.parametrize("bad", ["http://licence.example.com", "ftp://x", "licence.example.com", "https://", "https://a b.example.com", 'https://x"y.example.com', "https://x\ny"])
def test_bad_addresses_are_refused_and_nothing_is_written(tmp_path, bad):
    with pytest.raises(it.Refused):
        it.configure(str(tmp_path), "single", version="1.0", pg_bin="P", license_url=bad)
    assert not (tmp_path / "config").exists()


@pytest.mark.parametrize("ok", ["http://127.0.0.1:8480", "http://localhost:8480", "https://licence.example.com"])
def test_test_builds_may_use_localhost_over_http_like_the_app_itself(tmp_path, ok):
    it.configure(str(tmp_path), "single", version="1.0", pg_bin="P", license_url=ok)
    assert f"MEDVERSE_LICENSE_SERVER_URL={ok}" in env_of(tmp_path)
    assert validate_base_url(ok) == ok                                                          # the app accepts exactly what the installer wrote


def test_a_lan_client_gets_no_env_and_ignores_the_address(tmp_path):
    r = it.configure(str(tmp_path), "lan_client", version="1.0", server_url="https://192.168.1.10:8443", license_url="https://licence.example.com")
    assert r["env_written"] is False and not (tmp_path / "config" / "medverse.env").exists()


def test_command_line(tmp_path, capsys):
    assert it.main(["configure", "--home", str(tmp_path), "--mode", "single", "--version", "1.0", "--license-url", "https://licence.example.com"]) == 0
    capsys.readouterr()
    assert "MEDVERSE_LICENSE_SERVER_URL=https://licence.example.com" in env_of(tmp_path)
    assert it.main(["configure", "--home", str(tmp_path / "x"), "--mode", "single", "--version", "1.0", "--license-url", "http://evil.example.com"]) != 0


# ── the text of the installer and its build script ──
def test_inno_stops_without_the_address_and_passes_it_only_for_backend_modes():
    assert re.search(r"#ifndef LicenseServerUrl\s+#error", ISS)
    assert """if not IsClient then Args := Args + ' --license-url "{#LicenseServerUrl}"';""" in ISS


def test_build_script_requires_and_checks_the_address():
    assert re.search(r"\[Parameter\(Mandatory = \$true\)\]\[string\]\$LicenseServerUrl", BUILD)
    assert "/DLicenseServerUrl=$LicenseServerUrl" in BUILD
    assert re.search(r"^if \(\$LicenseServerUrl -notmatch '\^\(https://", BUILD, re.M)               # the check itself, not only its message
    assert BUILD.index("must be https:// (http only for 127.0.0.1 or localhost)") < BUILD.index("& $InnoCompiler")
