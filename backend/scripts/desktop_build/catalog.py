"""Build-machine-only release catalogue signing; private keys never staged."""
from __future__ import annotations

import argparse
import base64
from pathlib import Path
import shutil
import sys
import tempfile

from app.desktop import payload_inventory as inventory
from app.desktop import release_integrity as integrity
from .stage import integrity_registry


def sign_component(root, role, version, *, pg_root=None, winsw=None, repo=None):
    repo = Path(repo or Path(__file__).resolve().parents[3])
    root = Path(root)
    sys.path.insert(0, str(repo / 'release'))
    from medverse_release.signing import load_private_key, public_raw
    registry = integrity_registry()
    key = load_private_key(repo_root=repo)
    public = base64.b64encode(public_raw(key)).decode('ascii')
    matches = [kid for kid, value in registry.items() if value == public]
    if len(matches) != 1:
        raise ValueError('Release signing key must match exactly one embedded active UPDATE public key.')
    if role == 'updater':
        import os
        shutil.copyfile(os.environ['MEDVERSE_UPDATE_PUBLIC_KEYS_FILE'], root / 'update_public_keys.json')
    external = external_inventory(role, pg_root=pg_root, winsw=winsw, repo=repo)
    payload = {'typ': integrity.TYPE, 'role': role, 'version': version,
               'component': inventory.inventory(root, exclude=(integrity.CATALOG,)), 'external': external}
    document = {'payload': payload, 'signature': {'alg': 'Ed25519', 'kid': matches[0],
                'sig': base64.urlsafe_b64encode(key.sign(integrity.signing_input(payload))).rstrip(b'=').decode('ascii')}}
    inventory.save(root / integrity.CATALOG, document)
    integrity.verify_component(root, role, keys=registry, version=version, external=False)
    return document


def external_inventory(role, *, pg_root=None, winsw=None, repo):
    external = {}
    with tempfile.TemporaryDirectory(prefix='medverse-catalog-') as temporary:
        temporary = Path(temporary)
        if role in ('service', 'launcher'):
            tools = temporary / 'tools'
            tools.mkdir()
            for source in ('installer/service_setup.ps1', 'installer/trust_lan_certificate.ps1',
                           'backend/scripts/service/medverse-service-installed.xml.template'):
                shutil.copyfile(repo / source, tools / Path(source).name)
            external['tools'] = inventory.inventory(tools)
        if role == 'service':
            if not pg_root or not winsw:
                raise ValueError('Service catalogue requires PostgreSQL runtime and WinSW inputs.')
            external['pgsql'] = inventory.inventory(Path(pg_root))
            wrappers = temporary / 'winsw'
            wrappers.mkdir()
            shutil.copyfile(winsw, wrappers / 'WinSW-x64.exe')
            external['winsw'] = inventory.inventory(wrappers)
    return external


def verify_inputs(root, role, version, *, pg_root=None, winsw=None, repo=None):
    repo = Path(repo or Path(__file__).resolve().parents[3])
    payload = integrity.verify_component(root, role, keys=integrity_registry(), version=version, external=False)
    if payload["external"] != external_inventory(role, pg_root=pg_root, winsw=winsw, repo=repo):
        raise ValueError("Packaging dependencies changed after catalogue signing; rebuild from the reviewed source.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dist', required=True, type=Path)
    parser.add_argument('--role', required=True, choices=('service', 'launcher', 'updater'))
    parser.add_argument('--version', required=True)
    parser.add_argument('--pg-root', type=Path)
    parser.add_argument('--winsw', type=Path)
    parser.add_argument('--verify', action='store_true', help='verify existing signed payload and packaging inputs without signing')
    args = parser.parse_args(argv)
    try:
        operation = verify_inputs if args.verify else sign_component
        operation(args.dist, args.role, args.version, pg_root=args.pg_root, winsw=args.winsw)
    except Exception as exc:
        # Key handling errors must never echo key contents or caller arguments.
        print('Release catalogue signing failed (' + type(exc).__name__ + '); check production public/private key configuration and payload inputs.', file=sys.stderr)
        return 1
    print('Signed release catalogue verified: ' + args.role)
    return 0
