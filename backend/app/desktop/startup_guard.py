"""Fast, read-only preflight for production Windows executables.

Private data is inspected by the service identity, not by the normal-user GUI.
No repair, key rotation, recursive database scan or environment bypass switch.
"""
from __future__ import annotations

import ctypes
import os
from pathlib import Path
import sys

from app import frozen, runtime
from app.desktop import windows_security as security
from app.desktop.release_integrity import running_executable


def enabled():
    if os.name != 'nt' or not frozen.is_compiled():
        return False
    from app._build_info import PRODUCTION_LICENSING
    return PRODUCTION_LICENSING is True


def token_sid():
    from ctypes import wintypes as W
    kernel, advapi = security._api()
    kernel.GetCurrentProcess.restype = W.HANDLE
    advapi.OpenProcessToken.argtypes = [W.HANDLE, W.DWORD, ctypes.POINTER(W.HANDLE)]
    advapi.GetTokenInformation.argtypes = [W.HANDLE, ctypes.c_int, W.LPVOID, W.DWORD, ctypes.POINTER(W.DWORD)]
    token, size = W.HANDLE(), W.DWORD()
    if not advapi.OpenProcessToken(kernel.GetCurrentProcess(), 8, ctypes.byref(token)):
        raise security.UnsafePath('Cannot inspect the service identity.')
    try:
        advapi.GetTokenInformation(token, 1, None, 0, ctypes.byref(size))
        if not size.value:
            raise security.UnsafePath('Cannot inspect the service identity.')
        buffer = ctypes.create_string_buffer(size.value)
        if not advapi.GetTokenInformation(token, 1, buffer, len(buffer), ctypes.byref(size)):
            raise security.UnsafePath('Cannot inspect the service identity.')
        sid = W.LPVOID.from_buffer(buffer)
        text = W.LPWSTR()
        if not advapi.ConvertSidToStringSidW(sid, ctypes.byref(text)):
            raise security.UnsafePath('Cannot inspect the service identity.')
        try:
            return text.value
        finally:
            kernel.LocalFree(ctypes.cast(text, W.LPVOID))
    finally:
        kernel.CloseHandle(token)


def _check(path, *, writers=(), owners=(), ancestors=True, required=True, private=False):
    path = Path(path).absolute()
    if ancestors:
        for parent in reversed(path.parents):
            with security.locked(parent, deny_writers=False) as handle:
                handle.check(ancestor=True, owners=owners, writers=writers)
    if not path.exists() and not path.is_symlink():
        if required:
            raise security.UnsafePath(f'Required installation path is missing: {path}. Repair the installation.')
        return
    with security.locked(path, deny_writers=False) as handle:
        handle.check(writers=writers, owners=owners)
        if private:
            _, rules = handle.acl()
            trusted = security.TRUSTED | set(writers)
            for kind, flags, rights, identity in rules:
                if kind == 0 and not flags & 8 and rights & 0x80000001 and identity not in trusted:
                    raise security.UnsafePath('Private shop files are readable by an untrusted account; ask an administrator to repair permissions.')


def begin(role):
    if not enabled():
        return
    executable = running_executable()
    _check(executable)
    _check(executable.parent)
    _check(executable.parent.parent)
    from app.desktop.release_integrity import check_running
    check_running(role)
    anchor = runtime.resolve_paths()
    _check(anchor.root)
    if role == 'launcher':
        # Config directories intentionally deny ordinary users listing/control.
        # These two public metadata files have their own protected, readable ACLs.
        for name in ('install.json', 'updater.json'):
            _check(anchor.config / name, ancestors=False, required=False)
        return
    sid = token_sid()
    writer = sid if sid.startswith('S-1-5-80-') else security.account_sid('NT SERVICE\\Medverse')
    _check(anchor.config, writers=(writer,), owners=(writer,), private=True)
    _check(anchor.env_file, writers=(writer,), owners=(writer,), required=False, private=True)


def finish(paths, pg_bin=None):
    if not enabled():
        return
    sid = token_sid()
    writer = sid if sid.startswith('S-1-5-80-') else security.account_sid('NT SERVICE\\Medverse')
    _check(paths.root)
    for directory in paths.all_dirs():
        # logs/service_status.json is the documented normal-user startup feed.
        # Logs remain write-protected; the four secret/data trees stay private.
        _check(directory, writers=(writer,), owners=(writer,), private=directory != paths.logs)
    for name in ('secret.key', 'db.key', 'pg_admin.key', 'medverse.env', 'backup-recovery-key.json'):
        _check(paths.config / name, writers=(writer,), owners=(writer,), required=False, private=True)
    for name in ('install.json', 'updater.json'):
        # The config directory and its ancestors were checked above with the
        # service's required maintenance rights. These policy files themselves
        # must remain admin-writable only; do not apply their narrower writer
        # list to the already validated, service-writable parent a second time.
        _check(paths.config / name, required=False, ancestors=False)
    # Installer-provided process environment or the already checked env file.
    binaries = pg_bin or os.environ.get('MEDVERSE_PG_BIN')
    if binaries:
        _check(binaries)
        for name in ('postgres.exe', 'pg_ctl.exe', 'initdb.exe', 'pg_dump.exe', 'pg_restore.exe'):
            _check(Path(binaries) / name)
