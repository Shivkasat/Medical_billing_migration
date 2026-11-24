"""Installer helper (S3c): detect / configure / service-xml. Pure file work, no Windows needed."""
import json
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from app.desktop import installer_tool as it
from app.desktop.medverse_service import main as service_main

TEMPLATE = Path(__file__).resolve().parents[1] / "scripts" / "service" / "medverse-service-installed.xml.template"


def run(capsys, *argv):
    code = it.main(list(argv))
    out = capsys.readouterr()
    return code, out.out, out.err


def test_fresh_home_is_not_an_upgrade(tmp_path):
    assert it.detect(str(tmp_path)) == {"installed": False, "upgrade": False}


@pytest.mark.parametrize("mode", ["single", "lan_server", "sync"])
def test_backend_modes_create_folders_env_and_marker(tmp_path, mode):
    extra = {"device_name": "Counter 1", "pairing_code": "ABC123XYZ"} if mode == "sync" else {}
    r = it.configure(str(tmp_path), mode, version="1.0.0", pg_bin=r"C:\Program Files\Medverse\pgsql\bin", **extra)
    assert r["env_written"] is True
    for d in ("config", "data", "logs", "backups", "license"):
        assert (tmp_path / d).is_dir()
    env = (tmp_path / "config" / "medverse.env").read_text()
    assert "APP_ENV=production" in env and "MEDVERSE_PG_BIN=" in env
    assert "DEPLOY_MODE" not in env and "SECRET" not in env.upper().replace("SECRET_KEY IS NOT", "")
    marker = json.loads((tmp_path / "config" / "install.json").read_text())
    assert marker["mode"] == mode and marker["version"] == "1.0.0" and marker["installed_at"].endswith("Z")
    assert it.detect(str(tmp_path))["upgrade"] is True


def test_lan_client_installs_no_database_no_env_no_service_files(tmp_path):
    r = it.configure(str(tmp_path), "lan_client", version="1.0.0", server_url="shop-pc:8470")
    assert r["env_written"] is False and r["server_url"] == "https://shop-pc:8470"
    assert sorted(p.name for p in tmp_path.rglob("*") if p.is_file()) == ["install.json"]
    for d in ("data", "backups", "license", "logs"):
        assert not (tmp_path / d).exists()
    assert not (tmp_path / "config" / "medverse.env").exists()
    assert not (tmp_path / "config" / "secret.key").exists()


@pytest.mark.parametrize("bad", ["", "ftp://x", "https://user:pw@host", "https://host/page", "https://host?x=1", "https://ho st",
                                 "https://0.0.0.0", "https://host:99999", "https://-bad-", "javascript:alert(1)"])
def test_bad_server_addresses_are_refused_and_nothing_is_written(tmp_path, bad):
    with pytest.raises(it.Refused):
        it.configure(str(tmp_path), "lan_client", version="1.0.0", server_url=bad)
    assert not any(tmp_path.rglob("*")) or not (tmp_path / "config" / "install.json").exists()


def test_server_address_normalising():
    assert it.check_server_url("192.168.1.10") == "https://192.168.1.10"
    assert it.check_server_url("HTTP://Shop-PC:8470/") == "http://shop-pc:8470"


def test_sync_needs_valid_device_name_and_code(tmp_path):
    with pytest.raises(it.Refused):
        it.configure(str(tmp_path), "sync", version="1.0.0", device_name="")
    with pytest.raises(it.Refused):
        it.configure(str(tmp_path), "sync", version="1.0.0", device_name="Counter", pairing_code="short")
    with pytest.raises(it.Refused):
        it.configure(str(tmp_path), "sync", version="1.0.0", device_name="Counter", pairing_code="has space 123")


def test_pairing_code_is_stored_outside_install_json_and_never_printed(tmp_path, capsys):
    code_file = tmp_path / "in.txt"
    code_file.write_text("SECRETCODE-9921\n")
    c, out, err = run(capsys, "configure", "--home", str(tmp_path / "h"), "--mode", "sync", "--version", "1.0.0",
                      "--device-name", "Counter 2", "--pairing-code-file", str(code_file))
    assert c == 0
    assert "SECRETCODE" not in out + err
    assert "SECRETCODE" not in (tmp_path / "h" / "config" / "install.json").read_text()
    assert (tmp_path / "h" / "config" / it.PAIRING_FILE).read_text().strip() == "SECRETCODE-9921"


def test_upgrade_keeps_mode_env_and_data_and_only_changes_version(tmp_path):
    h = str(tmp_path)
    it.configure(h, "single", version="1.0.0", pg_bin="C:\\pg\\bin")
    (tmp_path / "config" / "medverse.env").write_text("APP_ENV=production\nMEDVERSE_PORT=9000\n")      # the owner edited it
    (tmp_path / "data" / "PG_VERSION").write_text("16")
    (tmp_path / "license" / "licence.json").write_text("{}")
    before = json.loads((tmp_path / "config" / "install.json").read_text())
    r = it.configure(h, "lan_client", version="1.1.0", upgrade=True)          # a wrong --mode on upgrade must be ignored
    assert r["mode"] == "single" and r["upgrade"] is True
    after = json.loads((tmp_path / "config" / "install.json").read_text())
    assert after["mode"] == "single" and after["version"] == "1.1.0" and after["installed_at"] == before["installed_at"]
    assert "MEDVERSE_PORT=9000" in (tmp_path / "config" / "medverse.env").read_text()
    assert (tmp_path / "data" / "PG_VERSION").read_text() == "16"
    assert (tmp_path / "license" / "licence.json").read_text() == "{}"


def test_upgrade_of_client_keeps_server_address(tmp_path):
    it.configure(str(tmp_path), "lan_client", version="1.0.0", server_url="https://srv:8470")
    r = it.configure(str(tmp_path), "lan_client", version="1.2.0", upgrade=True)
    assert r["server_url"] == "https://srv:8470"


def test_upgrade_without_existing_install_is_refused(tmp_path):
    with pytest.raises(it.Refused):
        it.configure(str(tmp_path), "single", version="1.0.0", upgrade=True)


def test_fresh_install_over_other_mode_is_refused(tmp_path):
    it.configure(str(tmp_path), "single", version="1.0.0")
    with pytest.raises(it.Refused, match="already installed"):
        it.configure(str(tmp_path), "lan_server", version="1.0.0")
    assert json.loads((tmp_path / "config" / "install.json").read_text())["mode"] == "single"


def test_damaged_marker_is_refused_not_overwritten(tmp_path):
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "install.json").write_text("{not json")
    with pytest.raises(it.Refused):
        it.detect(str(tmp_path))
    with pytest.raises(it.Refused):
        it.configure(str(tmp_path), "single", version="1.0.0")
    assert (tmp_path / "config" / "install.json").read_text() == "{not json"


def test_unknown_mode_and_cloud_are_refused(tmp_path):
    for m in ("cloud", "", "SINGLEX"):
        with pytest.raises(it.Refused):
            it.configure(str(tmp_path), m, version="1.0.0")


def test_service_xml_is_valid_filled_and_escaped(tmp_path):
    xml = it.service_xml(TEMPLATE.read_text(encoding="utf-8"), exe=r"C:\Program Files\Medverse\service\medverse_service.exe",
                         home=r"C:\ProgramData\Med&verse", mode="lan_server", pg_bin=r"C:\Program Files\Medverse\pgsql\bin")
    root = ET.fromstring(xml)
    assert "@@" not in xml
    assert root.findtext("executable").endswith("medverse_service.exe")
    assert root.findtext("arguments") == "run"
    env = {e.get("name"): e.get("value") for e in root.findall("env")}
    assert env["DEPLOY_MODE"] == "lan_server" and env["MEDVERSE_HOME"] == r"C:\ProgramData\Med&verse"
    assert "python" not in (root.findtext("executable") + root.findtext("stopexecutable")).lower()


def test_service_xml_refuses_client_and_bad_names():
    t = TEMPLATE.read_text(encoding="utf-8")
    with pytest.raises(it.Refused):
        it.service_xml(t, exe="x", home="h", mode="lan_client")
    with pytest.raises(it.Refused):
        it.service_xml(t, exe="x", home="h", mode="single", service_name="bad name;")


def test_template_has_no_secret_slot():
    t = TEMPLATE.read_text(encoding="utf-8").lower()
    for w in ("password", "secret", "key=", "token"):
        assert w not in t.replace("no password and no key", "")


def test_cli_exit_codes(tmp_path, capsys):
    assert run(capsys, "detect", "--home", str(tmp_path))[0] == 0
    c, _, err = run(capsys, "configure", "--home", str(tmp_path), "--mode", "lan_client", "--version", "1", "--server-url", "ftp://x")
    assert c == 1 and err.startswith("REFUSED:")
    assert run(capsys, "configure")[0] == 2


def test_service_exe_forwards_tool_arguments(tmp_path, capsys):
    assert service_main(["tool", "detect", "--home", str(tmp_path)]) == 0
    assert json.loads(capsys.readouterr().out)["installed"] is False
    assert service_main(["tool", "configure", "--home", str(tmp_path), "--mode", "lan_client", "--version", "1.0.0",
                         "--server-url", "srv:8470"]) == 0
    assert json.loads((tmp_path / "config" / "install.json").read_text())["server_url"] == "https://srv:8470"


def test_acl_locks_the_four_data_folders_and_never_touches_a_client(tmp_path):
    it.configure(str(tmp_path), "single", version="1.0.0")
    calls = []

    class Done:
        returncode = 0
        stdout = stderr = ""

    def fake(argv, **kw):
        calls.append(argv)
        return Done()

    it.harden(str(tmp_path), "NT SERVICE\\Medverse", is_windows=True, run=fake)
    assert len(calls) == 4
    assert {Path(c[1]).name for c in calls} == {"config", "data", "backups", "license"}
    assert all("NT SERVICE\\Medverse:(OI)(CI)M" in c for c in calls)
    client = tmp_path / "c"
    it.configure(str(client), "lan_client", version="1.0.0", server_url="srv")
    with pytest.raises(it.Refused):
        it.harden(str(client), None, is_windows=True, run=fake)
    with pytest.raises(it.Refused):
        it.harden(str(tmp_path / "nothing"), None, is_windows=True, run=fake)


def test_launcher_exe_forwards_tool_arguments_for_lan_client_pcs(tmp_path, capsys):
    from app.desktop.launcher import main as launcher_main
    assert launcher_main(["tool", "configure", "--home", str(tmp_path), "--mode", "lan_client", "--version", "1.0.0", "--server-url", "srv"]) == 0
    assert json.loads(capsys.readouterr().out)["env_written"] is False
    assert sorted(p.name for p in tmp_path.rglob("*") if p.is_file()) == ["install.json"]
