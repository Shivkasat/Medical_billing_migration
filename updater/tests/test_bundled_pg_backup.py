import subprocess

from medverse_updater.ports import ServiceExeBackup


def test_database_commands_use_the_installed_postgresql_runtime(tmp_path, monkeypatch):
    monkeypatch.delenv("MEDVERSE_PG_BIN", raising=False)
    program = tmp_path / "Program Files" / "Medverse"
    pg_bin = program / "pgsql" / "bin"
    pg_bin.mkdir(parents=True)
    commands = []

    def run(command, **kwargs):
        commands.append((command, kwargs["env"]))
        return subprocess.CompletedProcess(command, 0, stdout="OK verified", stderr="")

    backup = ServiceExeBackup(str(program / "service" / "medverse_service.exe"), str(tmp_path / "data"), run=run)
    backup.verify("backup.dump")
    assert commands[0][1]["MEDVERSE_PG_BIN"] == str(pg_bin)
    assert commands[0][0][-2:] == ["verify", "backup.dump"]


def test_explicit_postgresql_runtime_is_preserved(tmp_path, monkeypatch):
    monkeypatch.setenv("MEDVERSE_PG_BIN", "D:/Explicit/PostgreSQL/bin")
    pg_bin = tmp_path / "Medverse" / "pgsql" / "bin"
    pg_bin.mkdir(parents=True)
    calls = []

    def run(command, **kwargs):
        calls.append(kwargs["env"])
        return subprocess.CompletedProcess(command, 0, stdout="OK verified", stderr="")

    backup = ServiceExeBackup(str(tmp_path / "Medverse" / "service" / "medverse_service.exe"), str(tmp_path / "data"), run=run)
    backup.verify("backup.dump")
    assert calls[0]["MEDVERSE_PG_BIN"] == "D:/Explicit/PostgreSQL/bin"
