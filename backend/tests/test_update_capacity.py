import json
from types import SimpleNamespace

import pytest

from app import runtime
from app.desktop import cli
from app.desktop.backup import BackupError


def test_space_plan_uses_actual_data_and_backup_paths_without_starting_postgres(tmp_path, monkeypatch, capsys):
    paths = runtime.resolve_paths({'MEDVERSE_HOME': str(tmp_path/'home'), 'MEDVERSE_DATA_DIR': str(tmp_path/'other-data'), 'MEDVERSE_BACKUP_DIR': str(tmp_path/'other-backups')})
    paths.ensure()
    (paths.data/'current').write_bytes(b'a'*20)
    (paths.data/'retained-restore-copy').write_bytes(b'b'*30)
    manager = SimpleNamespace(s=SimpleNamespace(paths=paths))  # no start/SQL methods: they must not be called
    monkeypatch.setattr(cli, '_bootstrap', lambda args: (manager, paths))
    assert cli.run(SimpleNamespace(command='space-plan')) == 0
    plan = json.loads(capsys.readouterr().out)
    assert plan == {'data_dir': str(paths.data), 'backup_dir': str(paths.backups), 'data_bytes': 50}
    assert (paths.data/'retained-restore-copy').read_bytes() == b'b'*30


def test_space_plan_refuses_incomplete_directory_scan(tmp_path, monkeypatch):
    paths = runtime.resolve_paths({'MEDVERSE_HOME': str(tmp_path)})
    manager = SimpleNamespace(s=SimpleNamespace(paths=paths))
    monkeypatch.setattr(cli, '_bootstrap', lambda args: (manager, paths))
    def denied(path, *, followlinks, onerror):
        onerror(PermissionError('fixture denied'))
        return iter(())
    monkeypatch.setattr(cli.os, 'walk', denied)
    with pytest.raises(BackupError, match='fully inspected'):
        cli.run(SimpleNamespace(command='space-plan'))
