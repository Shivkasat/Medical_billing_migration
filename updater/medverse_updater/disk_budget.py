"""Aggregate update headroom by actual filesystem volume, not path/drive labels."""
from __future__ import annotations

import math
import os
from pathlib import Path

MIN_RESERVE = 64 * 1024 * 1024


def existing_parent(path):
    path = Path(path).absolute()
    while not path.exists():
        if path.parent == path:
            raise OSError("No existing volume for capacity check")
        path = path.parent
    return path


def volume(path):
    return os.stat(existing_parent(path)).st_dev


def check(charges, free, *, volume_of=volume):
    """Sum simultaneous allocations on a shared volume before comparing free space."""
    totals = {}
    for path, count in charges:
        if isinstance(count, bool) or not isinstance(count, (int, float)) or not math.isfinite(count) or count < 0:
            raise ValueError("Invalid capacity estimate")
        path = existing_parent(path)
        key = volume_of(path)
        sample, current = totals.get(key, (path, 0))
        totals[key] = (sample, current + math.ceil(count))
    for path, count in totals.values():
        needed = count + MIN_RESERVE
        if free(path) < needed:
            raise OSError(f"Not enough free space on the volume containing {path}; at least {needed} additional bytes are reserved for update and recovery.")
    return totals
