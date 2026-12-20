"""
Application version (local-first step S2c), shown by /healthz in desktop modes and written into the service status file.

The release build (S2d/S6a) writes `app/_build_info.py` containing `VERSION = "x.y.z"`; a source checkout reports DEV_VERSION.
No environment variable can change it: the number is a fact about the files on disk, not a setting.
"""
from __future__ import annotations

DEV_VERSION = "0.0.0-dev"
# Public release number shared by the cloud UI and the matching desktop release.
RELEASE_VERSION = "1.0.10"


def app_version() -> str:
    try:
        from app._build_info import VERSION   # type: ignore[import-not-found]
    except ImportError:
        return DEV_VERSION
    value = str(VERSION).strip()
    return value or DEV_VERSION
