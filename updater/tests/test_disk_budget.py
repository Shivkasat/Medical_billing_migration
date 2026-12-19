from pathlib import Path

import pytest

from medverse_updater import disk_budget
from .conftest import make, EXE


def test_allocations_on_same_volume_are_added(tmp_path):
    with pytest.raises(OSError, match='Not enough free space'):
        disk_budget.check([(tmp_path, 80), (tmp_path, 80)], lambda p: disk_budget.MIN_RESERVE + 100, volume_of=lambda p: 'one')


def test_another_volume_cannot_hide_full_application_drive(tmp_path):
    program, data = tmp_path / 'program', tmp_path / 'data'
    program.mkdir(); data.mkdir()
    with pytest.raises(OSError, match='program'):
        disk_budget.check([(program, 1000), (data, 1000)],
            lambda p: disk_budget.MIN_RESERVE + (999 if p == program else 10**9), volume_of=lambda p: p.name)


def test_missing_destination_is_checked_on_nearest_existing_volume(tmp_path):
    checked = []
    disk_budget.check([(tmp_path/'not-created'/'snapshot', 100)], lambda p: checked.append(p) or 10**12)
    assert checked == [tmp_path]
    assert not (tmp_path/'not-created').exists()


def test_capacity_unknown_stops_before_service_and_backup(world, server, key):
    server.publish(key, EXE)
    up, ports, cfg, clock = make(world, server, key)
    ports.backup.capacity_plan = lambda: (_ for _ in ()).throw(RuntimeError('old helper'))
    result = up.run()
    assert result['code'] == 'capacity_unknown'
    assert 'service.stop' not in world.calls and 'backup.create' not in world.calls


def test_database_backup_and_restore_headroom_precedes_service_stop(world, server, key):
    server.publish(key, EXE)
    up, ports, cfg, clock = make(world, server, key)
    ports.backup.capacity_plan = lambda: {'data_dir': str(world.home/'data'), 'backup_dir': str(world.home/'backups'), 'data_bytes': 10**10}
    ports.disk_free = lambda p: 10**9
    result = up.run()
    assert result['code'] == 'disk_full'
    assert 'service.stop' not in world.calls and 'backup.create' not in world.calls
