"""Installer-only cleanup of authenticated obsolete release assets."""
from pathlib import Path
import re
from .release_integrity import read_catalog, verify_component, CATALOG, IntegrityError
from . import payload_inventory as inventory

def prune_obsolete_assets(root, role, *, keys=None, version=None):
    """Installer-only: delete old hashed frontend assets, never arbitrary files.

    Validate signature, every required file and all extras before the first
    deletion. Unexpected executable/configuration files refuse the operation.
    """
    root = Path(root)
    payload = read_catalog(root, role, keys=keys, version=version)
    expected = payload['component']
    current = inventory.inventory(root, exclude=(CATALOG,))
    wanted, actual = expected['files'], current['files']
    if any(actual.get(name) != value for name, value in wanted.items()):
        raise IntegrityError('Required release files are missing or changed; cleanup refused.')
    extras = set(actual) - set(wanted)
    extra_dirs = set(current['directories']) - set(expected['directories'])
    allowed = re.compile(r'^frontend/assets/[^/]+-[A-Za-z0-9_-]{6,}\.(?:js|css|svg|png|jpe?g|webp|woff2?)$')
    cache_file = re.compile(r'^alembic/(?:versions/)?__pycache__/[^/]+\.cpython-312(?:\.opt-[12])?\.pyc$')
    cache_dirs = {'alembic/__pycache__', 'alembic/versions/__pycache__'}
    if role != 'service' and (extras or extra_dirs):
        raise IntegrityError('Unexpected release files; cleanup refused.')
    if (any(not (allowed.fullmatch(name) or cache_file.fullmatch(name)) for name in extras)
            or extra_dirs - cache_dirs):
        raise IntegrityError('Unexpected files outside obsolete frontend assets; cleanup refused.')
    for name in sorted(extras):
        (root / name).unlink()
    for name in sorted(extra_dirs, key=len, reverse=True):
        (root / name).rmdir()
    verify_component(root, role, keys=keys, version=version)
    return len(extras)
