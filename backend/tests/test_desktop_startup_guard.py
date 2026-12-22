from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

from app import runtime
from app.desktop import startup_guard as guard
from app.desktop import windows_security as security

SERVICE = 'S-1-5-80-101-102-103-104-105'
USER = 'S-1-5-32-545'


def fixture(monkeypatch, tmp_path, rules=None):
    paths = runtime.resolve_paths({'MEDVERSE_HOME': str(tmp_path / 'home')})
    paths.ensure()
    paths.env_file.write_text('APP_ENV=production\n')
    executable = tmp_path / 'program' / 'service' / 'medverse_service.exe'
    executable.parent.mkdir(parents=True)
    executable.write_bytes(b'fixture')
    monkeypatch.setattr(guard, 'enabled', lambda: True)
    monkeypatch.setattr(guard, 'token_sid', lambda: SERVICE)
    monkeypatch.setattr(guard.sys, 'executable', str(executable))
    monkeypatch.setattr(guard, 'running_executable', lambda: executable)
    monkeypatch.setattr(guard.runtime, 'resolve_paths', lambda: paths)
    rules = rules or {}
    visited = []
    class Handle:
        def __init__(self, path): self.path = Path(path)
        def acl(self): return security.ADMIN, rules.get(self.path, [(0, 16, 0x1f01ff, security.TRUSTED_INSTALLER)])
        def check(self, **kwargs): security.validate_acl(*self.acl(), **kwargs)
    @contextmanager
    def locked(path, **kwargs):
        visited.append(Path(path))
        yield Handle(path)
    monkeypatch.setattr(security, 'locked', locked)
    return paths, visited


def test_service_accepts_exact_virtual_identity_and_missing_uninitialised_keys(monkeypatch, tmp_path):
    paths, visited = fixture(monkeypatch, tmp_path)
    guard.begin('service')
    guard.finish(paths)
    assert paths.env_file in visited and paths.config in visited
    assert not paths.secret_key_file.exists()


@pytest.mark.parametrize('rights', [1, 2, 0x10000, 0x40000])
def test_private_configuration_read_or_write_drift_is_refused(monkeypatch, tmp_path, rights):
    path = tmp_path / 'home' / 'config' / 'medverse.env'
    fixture(monkeypatch, tmp_path, {path: [(0, 0, rights, USER)]})
    with pytest.raises(security.UnsafePath):
        guard.begin('service')


def test_launcher_never_needs_listing_private_config_or_database(monkeypatch, tmp_path):
    paths, visited = fixture(monkeypatch, tmp_path)
    (paths.config / 'install.json').write_text('{}')
    guard.begin('launcher')
    assert paths.data not in visited and paths.config not in visited
    assert paths.env_file not in visited


@pytest.mark.parametrize('rights,allowed', [(0x1200a9, True), (2, False), (0x10000, False)])
def test_public_startup_status_directory_accepts_readers_but_refuses_writers(monkeypatch, tmp_path, rights, allowed):
    logs = tmp_path / 'home' / 'logs'
    paths, _ = fixture(monkeypatch, tmp_path, {logs: [(0, 0, rights, USER)]})
    if allowed:
        guard.finish(paths)
    else:
        with pytest.raises(security.UnsafePath):
            guard.finish(paths)


def test_private_database_directory_still_rejects_status_style_readers(monkeypatch, tmp_path):
    data = tmp_path / 'home' / 'data'
    paths, _ = fixture(monkeypatch, tmp_path, {data: [(0, 0, 0x1200a9, USER)]})
    with pytest.raises(security.UnsafePath, match='readable'):
        guard.finish(paths)


@pytest.mark.parametrize('unsafe_policy', [False, True])
def test_policy_file_has_stricter_writers_than_its_validated_service_config_parent(monkeypatch, tmp_path, unsafe_policy):
    config = tmp_path / 'home' / 'config'
    marker = config / 'install.json'
    rules = {config: [(0, 0, 0x1301bf, SERVICE)], marker: [(0, 0, 2 if unsafe_policy else 0x1200a9, SERVICE if unsafe_policy else USER)]}
    paths, _ = fixture(monkeypatch, tmp_path, rules)
    marker.write_text('{}')
    if unsafe_policy:
        with pytest.raises(security.UnsafePath, match='writable'):
            guard.finish(paths)
    else:
        guard.finish(paths)


def test_service_preflight_failure_precedes_environment_and_database(monkeypatch):
    from app.desktop import medverse_service as service
    def reject(role): raise security.UnsafePath('fixture denied')
    monkeypatch.setattr(guard, 'begin', reject)
    monkeypatch.setattr(service.runtime, 'load_desktop_environment', lambda **kwargs: pytest.fail('untrusted env must not be read'))
    assert service.cmd_run(SimpleNamespace(pg_bin=None, console=False)) == service.sv.EXIT_CONFIG


def test_source_execution_does_not_gain_a_runtime_bypass_switch(monkeypatch):
    monkeypatch.setattr(guard.frozen, 'is_compiled', lambda: False)
    monkeypatch.setenv('MEDVERSE_SKIP_SECURITY', '1')
    assert not guard.enabled()
