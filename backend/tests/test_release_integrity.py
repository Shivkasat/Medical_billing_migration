import base64
import json
import os
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app.desktop import payload_inventory as inventory
from app.desktop import release_integrity as integrity
from app.desktop import release_cleanup as cleanup


@pytest.mark.skipif(os.name != 'nt', reason='Windows image path API')
def test_actual_windows_image_path_does_not_depend_on_python_interpreter_metadata(monkeypatch):
    monkeypatch.setattr(integrity.sys, 'executable', r'C:\does-not-exist\python.exe')
    executable = integrity.running_executable()
    assert executable.is_file() and executable.suffix.lower() == '.exe'


def catalogue(tmp_path, role='service'):
    root = tmp_path / role
    root.mkdir(parents=True)
    (root / 'engine.exe').write_bytes(b'approved executable')
    (root / 'frontend/assets').mkdir(parents=True)
    (root / 'frontend/assets/Billing-abcdefgh.js').write_text('approved asset')
    (root / 'alembic/versions').mkdir(parents=True)
    external = {}
    for name in (('tools', 'winsw', 'pgsql') if role == 'service' else ('tools',) if role == 'launcher' else ()):
        folder = tmp_path / name
        folder.mkdir(exist_ok=True)
        (folder / 'payload').write_bytes(b'approved external')
        external[name] = inventory.inventory(folder)
    key = Ed25519PrivateKey.generate()
    keys = {'fixture': base64.b64encode(key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)).decode()}
    payload = {'typ': integrity.TYPE, 'role': role, 'version': '1.0.13', 'component': inventory.inventory(root), 'external': external}
    document = {'payload': payload, 'signature': {'alg': 'Ed25519', 'kid': 'fixture',
                'sig': base64.urlsafe_b64encode(key.sign(integrity.signing_input(payload))).rstrip(b'=').decode()}}
    inventory.save(root / integrity.CATALOG, document)
    return root, keys, document


def verify(root, keys, role='service'):
    return integrity.verify_component(root, role, keys=keys, version='1.0.13')


def test_valid_offline_payload_and_external_tools_verified(tmp_path):
    root, keys, _ = catalogue(tmp_path)
    verify(root, keys)
    (tmp_path / 'tools/payload').write_bytes(b'changed tool')
    with pytest.raises(integrity.IntegrityError, match='files differ'):
        verify(root, keys)


@pytest.mark.parametrize('change', ['same-size', 'missing', 'extra', 'signature', 'version', 'role'])
def test_invalid_release_is_refused(tmp_path, change):
    root, keys, document = catalogue(tmp_path)
    if change == 'same-size':
        (root / 'engine.exe').write_bytes(b'X' * (root / 'engine.exe').stat().st_size)
    elif change == 'missing':
        (root / 'engine.exe').unlink()
    elif change == 'extra':
        (root / 'unexpected.dll').write_bytes(b'extra')
    elif change == 'signature':
        document['payload']['version'] = '1.0.14'
        inventory.save(root / integrity.CATALOG, document)
    elif change == 'version':
        with pytest.raises(integrity.IntegrityError):
            integrity.verify_component(root, 'service', keys=keys, version='1.0.14')
        return
    else:
        with pytest.raises(integrity.IntegrityError):
            integrity.verify_component(root, 'launcher', keys=keys, version='1.0.13')
        return
    with pytest.raises(integrity.IntegrityError):
        verify(root, keys)


def test_installer_prunes_only_old_hashed_assets_and_migration_bytecode(tmp_path):
    root, keys, _ = catalogue(tmp_path)
    old = root / 'frontend/assets/Billing-oldhash1.js'
    old.write_text('old asset')
    cache = root / 'alembic/versions/__pycache__'
    cache.mkdir(parents=True)
    (cache / '0034.cpython-312.pyc').write_bytes(b'obsolete cache')
    assert cleanup.prune_obsolete_assets(root, 'service', keys=keys, version='1.0.13') == 2
    assert not old.exists() and not cache.exists()
    verify(root, keys)


def test_unknown_extra_or_changed_required_file_prevents_all_cleanup(tmp_path):
    root, keys, _ = catalogue(tmp_path)
    old = root / 'frontend/assets/Billing-oldhash1.js'
    old.write_text('old asset')
    unknown = root / 'unapproved.dll'
    unknown.write_bytes(b'unknown')
    with pytest.raises(integrity.IntegrityError, match='cleanup refused'):
        cleanup.prune_obsolete_assets(root, 'service', keys=keys, version='1.0.13')
    assert old.exists() and unknown.exists()
    unknown.unlink()
    (root / 'engine.exe').write_bytes(b'changed')
    with pytest.raises(integrity.IntegrityError, match='cleanup refused'):
        cleanup.prune_obsolete_assets(root, 'service', keys=keys, version='1.0.13')
    assert old.exists()


def test_runtime_mirrors_are_identical():
    repo = Path(__file__).resolve().parents[2]
    for name in ('payload_inventory.py', 'release_integrity.py', 'embedded_integrity_keys.py'):
        assert (repo / 'backend/app/desktop' / name).read_bytes() == (repo / 'updater/medverse_updater' / name).read_bytes()


def test_builder_signs_only_public_catalogue_and_runtime_checks_it(tmp_path, monkeypatch):
    from scripts.desktop_build.catalog import sign_component, verify_inputs
    key = Ed25519PrivateKey.generate()
    seed = key.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption())
    public = base64.b64encode(key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)).decode()
    registry = tmp_path / 'public.json'
    registry.write_text(json.dumps({'purpose': 'update', 'environment': 'prod', 'keys': [
        {'kid': 'fixture', 'alg': 'Ed25519', 'status': 'active', 'public_key_b64': public}]}))
    monkeypatch.setenv('MEDVERSE_UPDATE_PUBLIC_KEYS_FILE', str(registry))
    monkeypatch.setenv('MEDVERSE_UPDATE_SIGNING_KEY_B64', base64.urlsafe_b64encode(seed).decode())
    root = tmp_path / 'updater'
    root.mkdir()
    (root / 'updater.exe').write_bytes(b'fixture program')
    sign_component(root, 'updater', '1.0.13')
    verify(root, {'fixture': public}, 'updater')
    verify_inputs(root, 'updater', '1.0.13')
    assert (root / 'update_public_keys.json').read_bytes() == registry.read_bytes()
    assert not any(path.suffix in ('.key', '.pem') for path in root.iterdir())
    (root / 'update_public_keys.json').write_text('{}')
    with pytest.raises(integrity.IntegrityError):
        verify_inputs(root, 'updater', '1.0.13')


def test_production_stage_refuses_development_release_registry(tmp_path, monkeypatch):
    from scripts.desktop_build.stage import integrity_registry, StageError
    registry = tmp_path / 'development.json'
    registry.write_text(json.dumps({'purpose': 'update', 'environment': 'dev', 'keys': []}))
    monkeypatch.setenv('MEDVERSE_UPDATE_PUBLIC_KEYS_FILE', str(registry))
    with pytest.raises(StageError):
        integrity_registry()


def test_installer_verification_allows_installer_owned_uninstall_metadata(tmp_path, monkeypatch):
    from app.desktop import installer_tool, windows_security
    root, keys, _ = catalogue(tmp_path)
    monkeypatch.setattr(integrity.trust, 'PRODUCTION', True)
    monkeypatch.setattr(integrity.trust, 'VERSION', '1.0.13')
    monkeypatch.setattr(integrity.trust, 'KEYS', keys)
    monkeypatch.setattr(integrity, 'running_executable', lambda: root / 'engine.exe')
    checked = []
    def inspect(path, *, deny_writers=True):
        if deny_writers:
            raise OSError('installer still has uninstall metadata open')
        checked.append(path)
    monkeypatch.setattr(windows_security, 'check_tree', inspect)
    assert installer_tool.main(['verify-release']) == 0
    assert checked == [root.parent]
