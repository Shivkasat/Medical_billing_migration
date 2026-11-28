"""S6b: the compiled service exe must expose the database CLI (backup / restore / verify) so the separate updater can take the pre-update backup
and restore it. Before S6b only `python -m app.desktop` had these commands, and a customer PC has no Python."""
import pytest

from app.desktop import cli, medverse_service


def test_db_subcommand_forwards_to_the_cli_and_returns_its_code(monkeypatch):
    seen = []
    monkeypatch.setattr(cli, "main", lambda argv=None: seen.append(list(argv)) or 7)
    assert medverse_service.main(["db", "backup", "--reason", "manual"]) == 7
    assert seen == [["backup", "--reason", "manual"]]


def test_db_restore_arguments_survive_unchanged(monkeypatch):
    seen = []
    monkeypatch.setattr(cli, "main", lambda argv=None: seen.append(list(argv)) or 0)
    medverse_service.main(["db", "restore", "--file", "C:\\b\\x.dump", "--replace-live", "--yes"])
    assert seen == [["restore", "--file", "C:\\b\\x.dump", "--replace-live", "--yes"]]


def test_db_without_arguments_is_an_error_not_a_crash(capsys):
    with pytest.raises(SystemExit):
        medverse_service.main(["db"])
