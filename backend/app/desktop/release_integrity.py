"""Vendor-authenticated release inventory. Mutable shop data is never scanned.

Uses established Ed25519 verification with the release public keys embedded in
the executable. An adjacent JSON file cannot supply its own trust anchor.
"""
from __future__ import annotations

import base64
import ctypes
import json
import os
from pathlib import Path
import re
import sys

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from . import embedded_integrity_keys as trust
from . import payload_inventory as inventory

CATALOG = '.medverse-files.json'
DOMAIN = b'medverse-release-files-v1\x00'
TYPE = 'medverse-release-files/1'


class IntegrityError(RuntimeError):
    pass


def signing_input(payload):
    return DOMAIN + json.dumps(payload, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode('ascii')


def read_catalog(root, role, *, keys=None, version=None):
    try:
        document = inventory.load(Path(root) / CATALOG)
        if not isinstance(document, dict) or set(document) != {'payload', 'signature'}:
            raise ValueError()
        signature, payload = document['signature'], document['payload']
        if not isinstance(signature, dict) or not isinstance(payload, dict) or signature.get('alg') != 'Ed25519':
            raise ValueError()
        registry = trust.KEYS if keys is None else keys
        public = registry.get(signature.get('kid'))
        encoded = signature.get('sig')
        if public is None or not isinstance(encoded, str) or not re.fullmatch(r'[A-Za-z0-9_-]{86}', encoded):
            raise ValueError()
        Ed25519PublicKey.from_public_bytes(base64.b64decode(public, validate=True)).verify(
            base64.b64decode(encoded + '==', altchars=b'-_', validate=True), signing_input(payload))
        expected_version = trust.VERSION if version is None else version
        if (set(payload) != {'typ', 'role', 'version', 'component', 'external'}
                or payload['typ'] != TYPE or payload['role'] != role
                or payload['version'] != expected_version or not isinstance(payload['external'], dict)):
            raise ValueError()
        permitted = {'tools', 'winsw', 'pgsql'} if role == 'service' else {'tools'} if role == 'launcher' else set()
        if set(payload['external']) != permitted:
            raise ValueError()
        return payload
    except (OSError, ValueError, TypeError, KeyError, InvalidSignature, inventory.InventoryError) as exc:
        raise IntegrityError('Release catalogue could not be authenticated. Repair using the official installer; shop data was preserved.') from exc


def verify_component(root, role, *, keys=None, version=None, external=True):
    root = Path(root)
    payload = read_catalog(root, role, keys=keys, version=version)
    try:
        inventory.verify(root, payload['component'], exclude=(CATALOG,))
        if external:
            for name, expected in payload['external'].items():
                inventory.verify(root.parent / name, expected)
    except (OSError, inventory.InventoryError) as exc:
        raise IntegrityError('Release files differ from the signed catalogue. Repair using the official installer; shop data was preserved.') from exc
    return payload


def check_running(role):
    if trust.PRODUCTION:
        verify_component(running_executable().parent, role)


def running_executable():
    """Use the Windows image path, not Python's interpreter metadata."""
    if os.name != 'nt':
        return Path(sys.executable).absolute()
    from ctypes import wintypes as W
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.GetModuleFileNameW.argtypes = (W.HMODULE, W.LPWSTR, W.DWORD)
    kernel.GetModuleFileNameW.restype = W.DWORD
    buffer = ctypes.create_unicode_buffer(32768)
    length = kernel.GetModuleFileNameW(None, buffer, len(buffer))
    if not length or length >= len(buffer) - 1:
        raise IntegrityError('Windows could not identify the running executable. Repair the installation.')
    return Path(buffer.value).absolute()
