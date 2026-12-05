"""S6c static checks of installer/medverse.iss and installer/build_installer.ps1 for the updater. Inno Setup and Windows are NOT available here: this proves what can be
read from the text (guards, quoting, 'check only', no silent install, nothing overwritten). The real behaviour is Test 23 on Windows."""
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
ISS = (ROOT / "installer" / "medverse.iss").read_text(encoding="utf-8")
BUILD = (ROOT / "installer" / "build_installer.ps1").read_text(encoding="utf-8")
UPDATER_MAIN = (ROOT / "updater" / "medverse_updater" / "__main__.py").read_text(encoding="utf-8")


def section(name: str) -> list[str]:
    body = ISS.split(f"[{name}]", 1)[1].split("\n[", 1)[0]
    return [ln.strip() for ln in body.splitlines() if ln.strip() and not ln.strip().startswith(";")]


def unescape_inno(param: str) -> str:
    """What Inno hands to the program: the quoted Parameters value with "" turned into ", and {app} expanded."""
    assert param.startswith('"') and param.endswith('"')
    return param[1:-1].replace('""', '"').replace("{app}", r"C:\Program Files\Medverse")


def field(line: str, name: str) -> str:
    m = re.search(name + r': ("(?:[^"]|"")*"|[^;]*)', line)
    assert m, (name, line)
    return m.group(1).strip()


# ── compile guards ───────────────────────────────────────────────────────────
def test_compile_stops_without_the_updater_inputs_and_with_no_trusted_certificate():
    assert re.search(r"#ifndef UpdaterDist\s+#error", ISS) and re.search(r"#ifndef UpdateBaseUrl\s+#error", ISS)
    assert re.search(r'#if TrustedThumbprints == ""\s+#error', ISS)
    assert '#define UpdateChannel "stable"' in ISS


def test_updater_files_and_public_key_are_installed():
    files = section("Files")
    up = [ln for ln in files if "{app}\\updater" in ln]
    assert any("{#UpdaterDist}" in ln and "recursesubdirs" in ln for ln in up)
    assert any("release\\keys\\update_public_keys.json" in ln for ln in up)
    assert not any("private" in ln.lower() for ln in files)


# ── shortcut and schedule never install silently ─────────────────────────────
def test_start_menu_shortcut_asks_for_administrator_and_runs_update_not_apply_yes():
    ln = next(x for x in section("Icons") if "Check for updates" in x)
    params = unescape_inno(field(ln, "Parameters"))
    assert "Start-Process -Verb RunAs" in params and "medverse_updater.exe" in params and "'update','--pause'" in params
    assert "--yes" not in params and "VERYSILENT" not in params and "apply" not in params
    assert "Check: HasBackend" in ln                                                          # a PC without a database has nothing to update
    assert "{app}\\updater\\medverse_updater.exe" in field(ln, "Parameters")


def test_scheduled_task_is_optional_off_by_default_and_runs_check_only():
    task = next(x for x in section("Tasks") if x.startswith('Name: "schedcheck"'))
    assert "unchecked" in task and "Check: HasBackend" in task and "never installs" in task
    run = next(x for x in section("Run") if "schtasks.exe" in x and "/Create" in x)
    assert "Tasks: schedcheck" in run and "Check: HasBackend" in run
    params = unescape_inno(field(run, "Parameters"))
    assert params.endswith(r'/TR "\"C:\Program Files\Medverse\updater\medverse_updater.exe\" check"'), params
    assert "/SC DAILY" in params and "/RU SYSTEM" in params
    tr = params.split("/TR", 1)[1]
    assert " apply" not in tr and "update " not in tr and "--yes" not in tr


def test_nothing_in_the_installer_runs_apply_or_a_silent_update_of_its_own():
    assert "medverse_updater.exe apply" not in ISS and "' apply" not in ISS and "'apply" not in ISS
    assert " apply" not in "\n".join(section("Run") + section("Icons") + section("Tasks"))


def test_uninstall_removes_the_scheduled_task_and_still_deletes_no_data():
    un = "\n".join(section("UninstallRun"))
    assert "/Delete /F /TN" in un and "Check for updates" in un
    assert ISS.count("DelTree(") == 1                                                          # unchanged: only the guarded data removal


# ── updater.json: written by the updater program, never by Pascal, never over an existing file ─────
def test_updater_json_is_written_only_through_write_config_for_backend_modes():
    code = "\n".join(re.sub(r"//.*", "", ln) for ln in ISS.splitlines() if not ln.lstrip().startswith(";"))
    assert "updater.json" not in code                                                          # the .iss never names, let alone writes, that file: the updater program does
    seg = ISS.split("// 1b)", 1)[1].split("// 2) service", 1)[0]
    assert "if HasBackend then" in seg and "write-config" in seg and "medverse_updater.exe" in seg
    for opt in re.findall(r"--[a-z-]+", seg):
        assert f'"{opt}"' in UPDATER_MAIN or f"'{opt}'" in UPDATER_MAIN or f'"--{opt[2:]}"' in UPDATER_MAIN or f'"{opt[2:]}"' in UPDATER_MAIN, opt
    assert "{#TrustedThumbprints}" in seg and "{#UpdateBaseUrl}" in seg and "{#UpdateChannel}" in seg
    assert "Code <> 0" in seg                                                                  # a failure is reported, not ignored
    # runs after the settings step and before the service is installed
    assert ISS.index("// 1) marker + env") < ISS.index("// 1b)") < ISS.index("// 2) service")


def test_upgrade_does_not_show_the_tasks_page_and_does_not_kill_updater_processes_by_name():
    skip = ISS.split("function ShouldSkipPage", 1)[1].split("end;", 1)[0]
    assert "wpSelectTasks" in skip
    assert not re.search(r"taskkill[^\n]*medverse_updater", ISS, re.I)                         # the copy that runs THIS upgrade has the same name


# ── build_installer.ps1 ──────────────────────────────────────────────────────
def test_build_script_requires_the_updater_parameters():
    for p in ("UpdaterDist", "UpdateBaseUrl", "TrustedThumbprints"):
        assert re.search(rf"\[Parameter\(Mandatory = \$true\)\]\[[^$]+\]\${p}", BUILD), p
    assert "[ValidateSet('stable', 'beta')][string]$UpdateChannel = 'stable'" in BUILD


def test_build_script_refuses_empty_or_bad_thumbprints_and_http_addresses():
    assert "$thumbs.Count -eq 0" in BUILD and "^[0-9A-F]{40}$" in BUILD and "^https://" in BUILD
    assert BUILD.index("$thumbs.Count -eq 0") < BUILD.index("& $InnoCompiler")


def test_build_script_checks_the_updater_folder_before_packing_and_passes_the_defines():
    assert "--role updater" in BUILD and BUILD.index("--role updater") < BUILD.index("& $InnoCompiler")
    for d in ("/DUpdaterDist=", "/DUpdateBaseUrl=", "/DTrustedThumbprints=", "/DUpdateChannel="):
        assert d in BUILD
    assert "medverse_updater.exe" in BUILD and "update_public_keys.json" in BUILD
    assert "'environment' " not in BUILD and "$keyDoc.environment -eq 'dev'" in BUILD         # the DEV key is called out loudly


def test_build_desktop_script_knows_the_updater_target():
    ps = (ROOT / "backend" / "scripts" / "build_desktop.ps1").read_text(encoding="utf-8")
    assert "ValidateSet('service', 'launcher', 'updater', 'all')" in ps
    assert "entry_updater.dist" in ps and "medverse_updater.exe" in ps and "--require-updater" in ps
    assert "@('service', 'launcher', 'updater')" in ps


@pytest.mark.parametrize("text", [ISS, BUILD])
def test_no_secret_or_private_key_in_the_new_installer_text(text):
    assert not re.search(r"(?i)private[_ ]?key|signing[_ ]key|MEDVERSE_UPDATE_SIGNING", text)
