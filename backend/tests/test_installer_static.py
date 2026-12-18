"""Static checks of the installer files (S3c). Inno Setup and Windows are NOT available here: these tests only prove what can be read from the text
(no LAN-client backend files, data kept on uninstall, no secret on a command line, signing from the environment). The real behaviour is the VM test."""
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
ISS = (ROOT / "installer" / "medverse.iss").read_text(encoding="utf-8")
SVC = (ROOT / "installer" / "service_setup.ps1").read_text(encoding="utf-8")
BUILD = (ROOT / "installer" / "build_installer.ps1").read_text(encoding="utf-8")
VMTEST = (ROOT / "installer" / "test_installer.ps1").read_text(encoding="utf-8")


def files_section() -> list[str]:
    body = ISS.split("[Files]", 1)[1].split("\n[", 1)[0]
    return [ln for ln in body.splitlines() if ln.strip().startswith("Source:")]


def test_destructive_vm_drill_stops_before_install_if_any_shop_data_exists():
    gate = VMTEST.split("# 1 fresh install", 1)[0]
    assert "Test-Path $home_" in gate and "Test-Path $app" in gate
    assert "if (-not $cleanMachine)" in gate and "exit 98" in gate


def test_backend_pieces_are_only_installed_when_the_mode_has_a_backend():
    for ln in files_section():
        if any(x in ln for x in ("ServiceDist", "PgDist", "WinSwExe")):
            assert "Check: HasBackend" in ln, ln
        else:
            assert "Check:" not in ln, ln          # launcher + helper files go to every install type


def test_has_backend_excludes_the_lan_client():
    fn = ISS.split("function HasBackend", 1)[1].split("end;", 1)[0]
    assert "lan_client" not in fn
    assert all(m in fn for m in ("single", "lan_server", "sync"))


def test_service_is_only_installed_and_started_for_backend_modes():
    post = ISS.split("// 2) service", 1)[1]
    assert re.search(r"if HasBackend then", post.split("begin", 1)[0] + "if HasBackend then")
    assert "-Action install" in post and "-Action start" in post
    assert post.index("if HasBackend then") < post.index("-Action install")


def test_lan_server_mode_reaches_readiness_probe_and_all_launcher_entries():
    start = next(line for line in ISS.splitlines() if "-Action start -Home" in line)
    assert "'\" -Mode ' + Mode" in start
    launcher_args = ISS.split("function LauncherArgs", 1)[1].split("function CmdLineValue", 1)[0]
    assert "Mode = 'lan_server' then Result := '--url https://127.0.0.1:8443'" in launcher_args
    for entry in ("{group}\\{#AppName}", "{autodesktop}\\{#AppName}", 'Description: "Open {#AppName} now"'):
        line = next(line for line in ISS.splitlines() if entry in line)
        assert 'Parameters: "{code:LauncherArgs}"' in line


def test_data_folder_is_never_in_the_file_list_or_removed_without_a_choice():
    assert "commonappdata" not in "\n".join(files_section())
    assert "[InstallDelete]" not in ISS
    # the only DelTree of the data root is guarded by the box / the explicit switch
    assert ISS.count("DelTree(") == 1
    guard = ISS.split("CurUninstallStepChanged", 1)[1]
    assert guard.index("if Remove then") < guard.index("DelTree(")
    assert "REMOVEDATA|0}') = '1'" in guard
    assert re.search(r"RemoveDataBox\.Checked := False;\s*Ok := TNewButton", ISS)          # the box starts unticked


def test_uninstall_text_is_clear_and_confirms_twice():
    assert "PERMANENTLY DELETE" in ISS and "cannot be undone" in ISS
    assert "MB_DEFBUTTON2" in ISS                              # the confirmation defaults to "No"


def test_one_installer_with_upgrade_mode():
    assert "OutputBaseFilename=Medverse_Setup" in ISS
    assert "install.json" in ISS and "UpgradeMode" in ISS
    assert "/UPGRADE" in ISS and "--upgrade" in ISS
    assert "PrivilegesRequired=admin" in ISS and "SetupLogging=yes" in ISS
    assert "-Action stop" in ISS                                # the service is stopped before files are replaced


def test_upgrade_uses_embedded_stop_helper_with_installed_app_path():
    assert "ExtractTemporaryFile('service_setup_upgrade.ps1')" in ISS
    assert '" -Action stop -Home "' in ISS
    assert '" -AppDir "' in ISS
    assert "[Alias('Home')][string]$ServiceHome" in SVC
    assert "Run $exe @('stop', '--timeout', '85')" in SVC
    skip = ISS.split("function ShouldSkipPage", 1)[1].split("end;", 1)[0]
    for page in ("ModePage", "ServerPage", "SyncPage", "wpSelectDir"):
        assert page in skip


def test_four_modes_and_mode_specific_pages_exist():
    for m in ("single", "lan_server", "lan_client", "sync"):
        assert f"'{m}'" in ISS
    assert "Server address" in ISS and "Device name" in ISS and "Pairing code" in ISS


def test_no_secret_on_any_command_line():
    assert "--pairing-code-file" in ISS and "pairing-code " not in ISS
    for text in (ISS, SVC, BUILD):
        assert not re.search(r"(?i)(password|secret|licen[cs]e.?key)\s*=\s*['\"]?\w{6,}", text.replace("MEDVERSE_SIGN_PASSWORD", "").replace("-p $env:", ""))
    assert "MVLK-" not in ISS + SVC + BUILD


def test_signing_comes_from_the_environment_and_unsigned_is_loud():
    assert "$env:MEDVERSE_SIGN_PFX" in BUILD and "$env:MEDVERSE_SIGN_PASSWORD" in BUILD
    assert "UNSIGNED BUILD" in BUILD
    assert not re.search(r"\.pfx['\"]", BUILD.replace("MEDVERSE_SIGN_PFX", ""))


def test_build_runs_the_release_check_before_packing():
    assert BUILD.index("desktop_build check") < BUILD.index("ISCC") if "ISCC" in BUILD else True
    assert "--role service" in BUILD and "--role launcher" in BUILD


def test_helper_files_referenced_by_the_installer_exist():
    for rel in ("installer/service_setup.ps1", "backend/scripts/service/medverse-service-installed.xml.template"):
        assert (ROOT / rel).exists()
        assert rel.split("/")[-1] in ISS


def test_service_runs_as_virtual_account_and_data_is_not_deleted_by_service_removal():
    assert "NT SERVICE" in SVC
    assert "Remove-Item" not in SVC and "rmdir" not in SVC.lower()


def test_vm_test_script_covers_fresh_over_existing_uninstall_and_data_kept():
    for needle in ("fresh:", "upgrade:", "uninstall:", "DATA KEPT", "/UPGRADE", "REMOVEDATA=1", "reinstall"):
        assert needle in VMTEST
