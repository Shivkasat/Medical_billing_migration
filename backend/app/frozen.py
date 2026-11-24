"""
Where is the program? (local-first step S2d)

A source checkout runs from `backend/`; the Nuitka standalone build runs from one folder that holds `medverse_service.exe`
next to its `alembic/` data folder. Code that needs a data folder asks here instead of guessing from `__file__`.

Nuitka puts a name `__compiled__` into the globals of every module it compiles; a plain Python run has no such name.
`__compiled__.containing_dir` is the folder of the compiled program (for a standalone build: the dist folder).
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ALEMBIC_ENV = "MEDVERSE_ALEMBIC_DIR"        # explicit override (tests, special installs)
FRONTEND_ENV = "FRONTEND_DIST"


def is_compiled() -> bool:
    return "__compiled__" in globals()


def install_dir() -> Path:
    """Compiled: the folder with the program. Source: `backend/`."""
    if is_compiled():
        compiled = globals().get("__compiled__")
        containing = getattr(compiled, "containing_dir", None)
        if containing:
            return Path(containing).resolve()
        return Path(sys.argv[0]).resolve().parent
    return Path(__file__).resolve().parent.parent


def alembic_dir() -> Path:
    """Folder with env.py + versions/. Compiled: `<install>/alembic` (shipped as data). Source: `backend/alembic`."""
    override = (os.environ.get(ALEMBIC_ENV) or "").strip()
    if override:
        return Path(override)
    return install_dir() / "alembic"


def default_frontend_dist() -> Path:
    """Compiled: `<install>/frontend` (the S2e bundle). Source: `<repo>/frontend/dist` (backend/ sits next to frontend/)."""
    if is_compiled():
        return install_dir() / "frontend"
    return install_dir().parent / "frontend" / "dist"
