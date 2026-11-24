"""
S2c - static checks of the Windows service files (WinSW template, install script, check script). PowerShell and WinSW
themselves cannot run here, so this only guards what can be read: placeholders, recovery rules, no secrets, the
non-admin account, the order "service exists -> permissions", the S2c wiring. Real behaviour: PENDING MANUAL TESTS.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

SVC = Path(__file__).resolve().parents[1] / "scripts" / "service"
TEMPLATE = SVC / "medverse-service.xml.template"
CTL = SVC / "medverse_service.ps1"
CHECK = SVC / "service_check.ps1"


def _filled() -> ET.Element:
    text = TEMPLATE.read_text(encoding="utf-8")
    text = re.sub(r"@@([A-Z_]+)@@", lambda m: f"X_{m.group(1)}", text)
    return ET.fromstring(text)


def test_template_is_valid_xml_after_filling_and_every_placeholder_is_known():
    root = _filled()
    assert root.tag == "service"
    names = set(re.findall(r"@@([A-Z_]+)@@", TEMPLATE.read_text(encoding="utf-8")))
    script = CTL.read_text(encoding="utf-8")
    for n in names:
        assert f"'@@{n}@@'" in script, f"{n} is in the template but install never fills it"


def test_recovery_restarts_three_times_then_stops_and_resets_after_an_hour():
    root = _filled()
    actions = [(e.get("action"), e.get("delay")) for e in root.findall("onfailure")]
    assert actions == [("restart", "10 sec"), ("restart", "30 sec"), ("restart", "60 sec"), ("none", None)]
    assert root.findtext("resetfailure") == "1 hour"


def test_start_and_stop_commands_use_the_supervisor_and_stop_waits_less_than_the_stop_timeout():
    root = _filled()
    assert root.findtext("arguments") == "-m app.desktop.medverse_service run"
    stop = root.findtext("stoparguments")
    assert "app.desktop.medverse_service stop" in stop
    wait = int(re.search(r"--timeout (\d+)", stop).group(1))
    assert wait < int(root.findtext("stoptimeout").split()[0])
    assert root.findtext("startmode") == "Automatic"


def test_template_has_no_secret_and_passes_only_non_secret_settings():
    root = _filled()
    env = {e.get("name") for e in root.findall("env")}
    assert env == {"DEPLOY_MODE", "MEDVERSE_HOME", "MEDVERSE_PG_BIN", "PYTHONUTF8", "PYTHONUNBUFFERED"}
    text = TEMPLATE.read_text(encoding="utf-8").lower()
    for bad in ("password", "secret_key", "database_url", "<serviceaccount"):
        assert bad not in text.replace("no password", "").replace("passwords live", "")


def test_install_runs_as_a_virtual_non_admin_account_and_hardens_after_the_service_exists():
    s = CTL.read_text(encoding="utf-8")
    assert "NT SERVICE\\" in s and "obj=" in s
    assert "LocalSystem" not in s and "-Verb RunAs" not in s
    i_install = s.index("Invoke-Native $serviceExe @('install')")
    i_obj = s.index("'obj='")
    i_acl = s.index("'acl', '--account'")
    i_icacls = s.index("icacls.exe")
    assert i_install < i_obj < i_icacls < i_acl
    assert "failureflag" in s and "qfailure" in s


def test_install_refuses_the_cases_that_would_fail_for_the_service_account():
    s = CTL.read_text(encoding="utf-8")
    assert "*\\Users\\*" in s                       # program folder under C:\Users
    assert "sys.base_prefix" in s                    # per-user Python
    assert "Test-Admin" in s and "initdb.exe" in s


def test_uninstall_never_deletes_shop_data():
    s = CTL.read_text(encoding="utf-8")
    block = s[s.index("'uninstall' {"):]
    assert "NOT deleted" in block
    for bad in ("Remove-Item -Recurse", "rmdir", "del /s"):
        assert bad not in block
    assert block.count("Remove-Item") == 1 and "$serviceExe, $serviceXml" in block


def test_powershell_files_are_balanced_and_write_no_secret():
    for f in (CTL, CHECK):
        t = f.read_text(encoding="utf-8")
        body = re.sub(r"<#.*?#>", "", t, flags=re.S)
        body = re.sub(r"'[^'\n]*'", "''", body)
        body = re.sub(r'"(?:[^"`\n]|`.)*"', '""', body)
        body = re.sub(r"#.*", "", body)
        assert body.count("{") == body.count("}"), f.name
        assert body.count("(") == body.count(")"), f.name
        assert not re.search(r"(?i)password\s*=|api[_-]?key\s*=|BEGIN (RSA |EC )?PRIVATE", t), f.name
        assert "db.key" not in t.replace("never prints", "") or "Get-Content" not in t[t.index("db.key"):t.index("db.key") + 80]


def test_check_script_uses_its_own_service_name_folder_and_ports_and_covers_the_matrix_rows():
    t = CHECK.read_text(encoding="utf-8")
    assert "$name    = 'MedverseCheck'" in t and "MedverseCheck'" in t
    assert "8471" in t and "54339" in t
    for row in ("S2c-W1", "S2c-W2", "S2c-W3", "S2c-W4", "S2c-W5", "S2c-W6", "S2c-W7", "S2c-W8", "S2c-W9", "S2c-W10"):
        assert row in t
    assert "taskkill.exe /F" in t and "medverse-service-report.txt" in t


def test_check_script_only_trusts_the_last_value_of_a_step():
    assert "$r[-1]" in CHECK.read_text(encoding="utf-8")


def test_requirements_desktop_is_windows_only_and_not_in_the_main_requirements():
    desk = (SVC.parents[1] / "requirements-desktop.txt").read_text(encoding="utf-8")
    assert "pywebview" in desk and 'sys_platform == "win32"' in desk
    assert "pywebview" not in (SVC.parents[1] / "requirements.txt").read_text(encoding="utf-8")


@pytest.mark.parametrize("f", [CTL, CHECK, TEMPLATE])
def test_service_files_exist_and_are_not_empty(f):
    assert f.stat().st_size > 500
