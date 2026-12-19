"""Builds the real LicenceManager of a desktop process (config from medverse.env / environment) and installs it into the app (S3b).

MEDVERSE_LICENSE_SERVER_URL        https://... (http only for localhost). Empty = activation says "address not set".
MEDVERSE_LICENSE_BACKGROUND=0      do not start the daily refresher (tests, one-off scripts). It never starts when APP_ENV=testing.
MEDVERSE_LICENSE_REFRESH_HOURS     refresh period, 1..24, default 24.
MEDVERSE_LICENSE_PUBLIC_KEYS_FILE  development key override (see keys.py).
"""
from __future__ import annotations

import logging
import os
import platform
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

from app import runtime
from app.licensing import gate, localshop
from app.licensing.fingerprint import device_fingerprint
from app.licensing.keys import resolve_keys
from app.licensing.manager import LicenceManager
from app.licensing.store import LicenceStore, mac_key_from_secret
from app.licensing.transport import HttpTransport
from app.version import app_version

log = logging.getLogger("medverse.licence")


def _hours(raw: str | None) -> float:
    try:
        return max(1.0, min(24.0, float(raw))) if raw else 24.0
    except ValueError:
        return 24.0


def build_manager(*, settings, session_factory, environ=None) -> LicenceManager:
    from app.licensing.state_guard import DatabaseStateGuard
    env = os.environ if environ is None else environ
    paths = runtime.resolve_paths(env)
    keys = resolve_keys(env, debug=settings.debug)
    url = (env.get("MEDVERSE_LICENSE_SERVER_URL") or "").strip()

    def on_token(payload: dict) -> None:
        with session_factory() as db:
            localshop.apply_licence(db, payload)

    return LicenceManager(
        store=LicenceStore(paths.license, mac_key_from_secret(settings.secret_key), guard=DatabaseStateGuard(session_factory)),
        keys=keys,
        transport_factory=lambda: HttpTransport(url, user_agent=f"Medverse-Desktop/{app_version()}"),
        clock=lambda: datetime.now(timezone.utc),
        fingerprint=device_fingerprint,
        app_version=app_version(),
        device_name=(env.get("COMPUTERNAME") or platform.node() or "this computer")[:120],
        local_tenant=lambda: localshop.local_tenant_id(session_factory),
        on_token=on_token,
        refresh_interval=timedelta(hours=_hours(env.get("MEDVERSE_LICENSE_REFRESH_HOURS"))),
    )


def install(app, *, settings, session_factory) -> None:
    """Called by create_app in desktop modes only: routes + lifespan hook. The manager is built on first use / at start-up, so
    building an app (tests, scripts) touches no folder and no network."""
    from app.licensing.router import router

    app.include_router(router)
    holder: dict = {}

    def ensure() -> LicenceManager:
        if "m" not in holder:
            holder["m"] = build_manager(settings=settings, session_factory=session_factory)
        if gate.get_manager() is None:
            gate.set_manager(holder["m"])
        return holder["m"]

    app.state.licence_ensure = ensure
    original = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(a):
        m = ensure()
        background = not settings.testing and os.environ.get("MEDVERSE_LICENSE_BACKGROUND", "1") != "0"
        if background:
            m.start_background()
        try:
            async with original(a) as state:
                yield state
        finally:
            if background:
                m.stop_background()

    app.router.lifespan_context = lifespan
