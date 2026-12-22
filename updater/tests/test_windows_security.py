from contextlib import contextmanager
from pathlib import Path
import os
import subprocess

import pytest

from medverse_updater import windows_security as security


def test_shared_windows_security_contract_matches_backend_copy():
    root = Path(__file__).resolve().parents[2]
    assert (root / 'backend/app/desktop/windows_security.py').read_bytes() == (root / 'updater/medverse_updater/windows_security.py').read_bytes()


@pytest.mark.parametrize('mask', [2, 4, 16, 64, 256, 0x10000, 0x40000, 0x80000, 0x10000000, 0x40000000])
def test_any_untrusted_write_right_is_refused(mask):
    with pytest.raises(security.UnsafePath, match='writable'):
        security.validate_acl(security.ADMIN, [(0, 0, mask, 'S-1-5-11')])


def test_explicit_user_ace_cannot_be_hidden_by_admin_full_control():
    with pytest.raises(security.UnsafePath):
        security.validate_acl(security.ADMIN, [(0, 0, 0x1f01ff, security.ADMIN), (0, 0, 2, 'S-1-5-21-123')])
    with pytest.raises(security.UnsafePath, match='owner'):
        security.validate_acl('S-1-5-21-123', [(0, 0, 0x1f01ff, security.ADMIN)])


@pytest.mark.parametrize('owner', [security.ADMIN, security.TRUSTED_INSTALLER])
def test_windows_servicing_acl_accepts_trustedinstaller_without_trusting_users(owner):
    inherited = [(0, 16, 0x1f01ff, security.TRUSTED_INSTALLER),
                 (0, 16, 0x1f01ff, security.SYSTEM),
                 (0, 16, 0x1f01ff, security.ADMIN),
                 (0, 16, 0x1200a9, 'S-1-5-32-545')]
    security.validate_acl(owner, inherited)
    for sid in ('S-1-5-11', 'S-1-5-32-545', 'S-1-5-80-123-456'):
        with pytest.raises(security.UnsafePath, match='writable'):
            security.validate_acl(owner, inherited + [(0, 0, 2, sid)])


def test_read_only_and_inherit_only_aces_are_safe():
    security.validate_acl(security.ADMIN, [(0, 0, 0x1200a9, 'S-1-5-11'), (0, 8, 0x1f01ff, 'S-1-3-0')])


def test_unsupported_ace_fails_closed():
    with pytest.raises(security.UnsafePath, match='Unsupported'):
        security.validate_acl(security.SYSTEM, [(9, 0, 0, 'callback')])


def test_runtime_log_service_identity_does_not_relax_execution_policy():
    service = 'S-1-5-80-123-456'
    rules = [(0, 0, 0x1301bf, service)]
    security.validate_acl(service, rules, writers=(service,), owners=(service,))
    with pytest.raises(security.UnsafePath):
        security.validate_acl(service, rules)
    with pytest.raises(security.UnsafePath):
        security.validate_acl(service, [(0, 0, 2, 'S-1-5-11')], writers=(service,), owners=(service,))


def test_existing_service_logs_are_preserved_during_upgrade(monkeypatch, tmp_path):
    from types import SimpleNamespace
    service = 'S-1-5-80-123-456'
    home = tmp_path / 'home'
    for name in ('config', 'data', 'license', 'backups', 'updates', 'service', 'logs'):
        (home / name).mkdir(parents=True, exist_ok=True)
    log = home / 'logs' / 'service.log'
    log.write_text('retained diagnostic history')
    class FixtureHandle:
        def __init__(self, path): self.path = Path(path)
        def acl(self):
            runtime = self.path == home / 'logs' or self.path == log
            return (service if self.path == log else security.ADMIN,
                    [(0, 0, 0x1301bf, service)] if runtime else [])
        def check(self, **kwargs): security.validate_acl(*self.acl(), **kwargs)
        def replace_acl(self, **kwargs): pass
    @contextmanager
    def fixture_locked(path, **kwargs): yield FixtureHandle(path)
    monkeypatch.setattr(security, 'locked', fixture_locked)
    monkeypatch.setattr(security, 'account_sid', lambda account: service)
    monkeypatch.setattr(security, '_create_directory', lambda path: Path(path).mkdir())
    monkeypatch.setattr(security, 'os', SimpleNamespace(name='nt', walk=os.walk, replace=os.replace))
    assert security.prepare_execution_dirs(home) == []
    assert log.read_text() == 'retained diagnostic history'


@pytest.mark.skipif(os.name != 'nt', reason='Windows virtual service identity')
def test_retained_service_identity_resolves_without_a_registration():
    import uuid
    account = 'NT SERVICE\\MedverseUnregistered' + uuid.uuid4().hex
    first = security.account_sid(account)
    assert first.startswith('S-1-5-80-')
    assert security.account_sid(account) == first


def test_main_refuses_before_build_copy_or_result_write(monkeypatch, tmp_path, capsys):
    from medverse_updater import __main__ as cli
    @contextmanager
    def refuse(home):
        raise security.UnsafePath('test unsafe folder')
        yield
    monkeypatch.setattr(cli, 'execution_boundary', refuse)
    monkeypatch.setattr(cli, 'build', lambda *a: pytest.fail('must not read config or copy runner'))
    assert cli.main(['apply', '--home', str(tmp_path), '--yes']) == 1
    assert 'test unsafe folder' in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == []


@pytest.mark.skipif(os.name != 'nt', reason='native Windows metadata test')
def test_native_handle_reads_real_owner_and_aces_without_modifying_them(tmp_path):
    file = tmp_path / 'read-only-probe.txt'
    file.write_text('test fixture')
    with security.locked(file) as handle:
        owner, rules = handle.acl()
        assert owner.startswith('S-1-') and rules
        assert all(isinstance(rights, int) and sid.startswith('S-') for kind, flags, rights, sid in rules if kind in (0, 1))
    assert file.read_text() == 'test fixture'


@pytest.mark.skipif(os.name != 'nt', reason='native ACL replacement in disposable fixture')
def test_native_acl_replacement_removes_other_explicit_rules(tmp_path):
    # Only a newly created, non-sensitive fixture is changed; no machine paths.
    file = tmp_path/'acl-fixture.txt'
    file.write_text('fixture only')
    with security.locked(file, writable=True) as handle:
        owner, _ = handle.acl()
        handle.replace_acl(writers=(owner,))
        after_owner, rules = handle.acl()
        assert after_owner == owner
        assert {sid for kind, flags, rights, sid in rules if kind == 0} == {owner, security.ADMIN, security.SYSTEM}
    assert file.read_text() == 'fixture only'


@pytest.mark.skipif(os.name != 'nt', reason='native directory handle semantics')
def test_pinned_directory_allows_own_child_creation_but_blocks_rename(tmp_path):
    directory = tmp_path/'pinned'
    directory.mkdir()
    with security.locked(directory):
        (directory/'child').mkdir()
        (directory/'child'/'result.txt').write_text('ok')
        with pytest.raises(OSError):
            directory.rename(tmp_path/'replaced')
    assert (directory/'child'/'result.txt').read_text() == 'ok'


@pytest.mark.skipif(os.name != 'nt', reason='native share-access validation')
def test_execution_lock_refuses_open_writer_but_setup_can_inspect_log_metadata(tmp_path):
    file = tmp_path/'setup.log'
    with file.open('w') as writer:
        writer.write('setup is running')
        writer.flush()
        with pytest.raises(security.UnsafePath, match='lock execution path'):
            with security.locked(file):
                pytest.fail('existing writable handles must prevent execution')
        with security.locked(file, deny_writers=False) as metadata:
            owner, rules = metadata.acl()
            assert owner.startswith('S-') and rules


@pytest.mark.skipif(os.name != 'nt', reason='native Windows junction validation')
def test_native_boundary_rejects_junction_without_following_or_deleting_target(tmp_path):
    target, link = tmp_path/'target', tmp_path/'junction'
    target.mkdir()
    marker = target/'shop-data.txt'
    marker.write_text('keep')
    script = 'New-Item -ItemType Junction -Path $env:MEDVERSE_TEST_LINK -Target $env:MEDVERSE_TEST_TARGET | Out-Null'
    result = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', script], env={**os.environ, 'MEDVERSE_TEST_LINK': str(link), 'MEDVERSE_TEST_TARGET': str(target)}, capture_output=True, text=True)
    if result.returncode:
        pytest.skip('Junction creation unavailable in this test environment')
    try:
        with pytest.raises(security.UnsafePath, match='Reparse'):
            with security.locked(link):
                pytest.fail('junction must not open as a trusted directory')
        assert marker.read_text() == 'keep'
    finally:
        os.rmdir(link)  # removes the junction itself, never recursively visits target
