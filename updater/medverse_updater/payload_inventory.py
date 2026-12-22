"""Bounded file inventories for protected program/rollback trees, never shop data."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import stat
import time
import uuid

MAX_FILES = 100_000
MAX_MANIFEST_BYTES = 16 * 1024 * 1024


class InventoryError(RuntimeError):
    pass


def _plain(path):
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
        raise InventoryError("Program inventory refuses linked/reparse paths.")
    return info


def inventory(root, *, exclude=()):
    root = Path(root)
    if not stat.S_ISDIR(_plain(root).st_mode):
        raise InventoryError("Program inventory root must be a directory.")
    files, directories, names = {}, [], set()
    for directory, folders, entries in os.walk(root, followlinks=False):
        for name in sorted(folders + entries):
            path = Path(directory) / name
            info = _plain(path)
            relative = path.relative_to(root).as_posix()
            if relative in exclude and stat.S_ISREG(info.st_mode):
                continue
            key = relative.casefold()
            if key in names or ':' in relative or '\\' in relative:
                raise InventoryError("Ambiguous program inventory path.")
            names.add(key)
            if len(names) > MAX_FILES:
                raise InventoryError("Program inventory exceeds its entry limit.")
            if stat.S_ISDIR(info.st_mode):
                directories.append(relative)
                continue
            if not stat.S_ISREG(info.st_mode):
                raise InventoryError("Program inventory contains an unsupported file type.")
            with path.open('rb') as stream:
                opened = os.fstat(stream.fileno())
                digest = hashlib.file_digest(stream, 'sha256').hexdigest()
                after = os.fstat(stream.fileno())
            final = _plain(path)
            identity = lambda value: (value.st_dev, value.st_ino, value.st_size, value.st_mtime_ns)
            if not identity(info) == identity(opened) == identity(after) == identity(final):
                raise InventoryError("Program file changed during inventory capture.")
            files[relative] = {'size': info.st_size, 'sha256': digest}
    return {'schema': 1, 'directories': sorted(directories), 'files': dict(sorted(files.items()))}


def verify(root, expected, *, exclude=()):
    if not isinstance(expected, dict) or expected.get('schema') != 1 or not isinstance(expected.get('files'), dict) or not isinstance(expected.get('directories'), list):
        raise InventoryError("Program inventory is missing or malformed.")
    if len(expected['files']) + len(expected['directories']) > MAX_FILES:
        raise InventoryError("Program inventory exceeds its entry limit.")
    for name in [*expected['files'], *expected['directories']]:
        if not isinstance(name, str) or not name or PurePosixPath(name).is_absolute() or any(p in ('', '.', '..') for p in name.split('/')) or ':' in name or '\\' in name:
            raise InventoryError("Invalid program inventory path.")
    if inventory(root, exclude=exclude) != expected:
        raise InventoryError("Program inventory mismatch; preserve the recovery set for support review.")


def save(path, document):
    path = Path(path)
    temporary = path.with_name(path.name + '.' + uuid.uuid4().hex + '.part')
    try:
        with temporary.open('x', encoding='utf-8') as stream:
            json.dump(document, stream, sort_keys=True)
            stream.flush()
            os.fsync(stream.fileno())
        for attempt in range(6):
            try:
                os.replace(temporary, path)
                break
            except PermissionError:
                if attempt == 5:
                    raise
                time.sleep(0.05 * 2 ** attempt)
    finally:
        temporary.unlink(missing_ok=True)


def load(path):
    path = Path(path)
    if not stat.S_ISREG(_plain(path).st_mode) or path.stat().st_size > MAX_MANIFEST_BYTES:
        raise InventoryError("Program inventory file is unavailable or too large.")
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (ValueError, UnicodeError) as exc:
        raise InventoryError("Program inventory file is malformed.") from exc
