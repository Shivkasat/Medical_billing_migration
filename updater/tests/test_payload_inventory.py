from pathlib import Path

import pytest

from medverse_updater import payload_inventory as inventory
from .conftest import EXE, make


def test_inventory_detects_same_size_corruption_and_layout_changes(tmp_path):
    root = tmp_path / 'program'
    root.mkdir()
    (root / 'empty').mkdir()
    file = root / 'engine.dll'
    file.write_bytes(b'original')
    expected = inventory.inventory(root)
    file.write_bytes(b'modified')
    with pytest.raises(inventory.InventoryError, match='mismatch'):
        inventory.verify(root, expected)
    file.write_bytes(b'original')
    inventory.verify(root, expected)
    (root / 'empty').rmdir()
    with pytest.raises(inventory.InventoryError, match='mismatch'):
        inventory.verify(root, expected)


def test_snapshot_copy_corruption_prevents_installation(world, server, key, monkeypatch):
    from medverse_updater import flow
    server.publish(key, EXE)
    up, ports, cfg, _ = make(world, server, key)
    original = flow.shutil.copytree
    def corrupted(source, destination, *args, **kwargs):
        result = original(source, destination, *args, **kwargs)
        if Path(source) == world.app:
            file = Path(destination) / 'VERSION'
            file.write_bytes(b'X' * file.stat().st_size)
        return result
    monkeypatch.setattr(flow.shutil, 'copytree', corrupted)
    result = up.run()
    assert result['code'] == 'snapshot_failed'
    assert 'installer.run' not in world.calls and (world.app / 'VERSION').read_text() == '1.0'


def test_modified_rollback_snapshot_never_replaces_installed_program(world, server, key):
    server.publish(key, EXE)
    up, ports, cfg, _ = make(world, server, key)
    def failed_installer(exe, log):
        snapshot = next(p for p in (cfg.updates / 'previous_app').iterdir() if p.is_dir())
        file = snapshot / 'VERSION'
        file.write_bytes(b'X' * file.stat().st_size)
        return 9
    ports.installer.run = failed_installer
    result = up.run()
    assert result['state'] == 'rollback_failed'
    assert (world.app / 'VERSION').read_text() == '1.0'
    assert 'backup.restore' not in world.calls
    assert list((cfg.updates / 'previous_app').glob('*.inventory.json'))


def test_manifest_cannot_redirect_verification_outside_program(tmp_path):
    root = tmp_path / 'program'
    root.mkdir()
    with pytest.raises(inventory.InventoryError, match='path'):
        inventory.verify(root, {'schema': 1, 'directories': [], 'files': {'../secret': {}}})


def test_cleanup_keeps_legacy_damaged_and_locked_recovery_sets(world, server, key, monkeypatch):
    from medverse_updater import flow
    up, _, cfg, _ = make(world, server, key)
    root = cfg.updates / 'previous_app'
    root.mkdir(parents=True, exist_ok=True)
    sets = {}
    for name in ('keep', 'legacy', 'damaged', 'locked', 'retire'):
        directory = root / name
        directory.mkdir()
        (directory / 'program.exe').write_bytes(b'old program')
        if name != 'legacy':
            inventory.save(root / (name + '.inventory.json'), inventory.inventory(directory))
        sets[name] = directory
    (sets['damaged'] / 'program.exe').write_bytes(b'changed')
    original = flow.shutil.rmtree
    def remove(path, *args, **kwargs):
        if Path(path) == sets['locked']:
            raise PermissionError('file in use')
        return original(path, *args, **kwargs)
    monkeypatch.setattr(flow.shutil, 'rmtree', remove)
    up._cleanup(sets['keep'])
    assert all(sets[name].exists() for name in ('keep', 'legacy', 'damaged', 'locked'))
    assert not sets['retire'].exists()
    assert all((root / (name + '.inventory.json')).exists() for name in ('keep', 'damaged', 'locked'))
    assert not (root / 'retire.inventory.json').exists()


def test_manifest_replace_retries_transient_windows_lock(tmp_path, monkeypatch):
    destination = tmp_path / 'inventory.json'
    original = inventory.os.replace
    attempts = []
    def replace(source, target):
        attempts.append(target)
        if len(attempts) < 3:
            raise PermissionError('scanner lock')
        return original(source, target)
    monkeypatch.setattr(inventory.os, 'replace', replace)
    monkeypatch.setattr(inventory.time, 'sleep', lambda _: None)
    inventory.save(destination, {'schema': 1})
    assert inventory.load(destination) == {'schema': 1}
    assert len(attempts) == 3
    assert not list(tmp_path.glob('*.part'))


def test_manifest_replace_failure_preserves_previous_document(tmp_path, monkeypatch):
    destination = tmp_path / 'inventory.json'
    inventory.save(destination, {'schema': 1})
    def locked(*_):
        raise PermissionError('permanent lock')
    monkeypatch.setattr(inventory.os, 'replace', locked)
    monkeypatch.setattr(inventory.time, 'sleep', lambda _: None)
    with pytest.raises(PermissionError):
        inventory.save(destination, {'schema': 2})
    assert inventory.load(destination) == {'schema': 1}
    assert not list(tmp_path.glob('*.part'))


def test_cleanup_permission_failure_does_not_report_healthy_update_as_failed(world, server, key, monkeypatch):
    server.publish(key, EXE)
    up, _, _, _ = make(world, server, key)
    def locked(_):
        raise PermissionError('download still open')
    monkeypatch.setattr(up, '_cleanup', locked)
    result = up.run()
    assert result['state'] == 'success'
    assert world.running and world.running_version == '1.1'
    assert 'backup.restore' not in world.calls
