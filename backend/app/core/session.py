"""
Per-portal signed-cookie sessions (port of PortalAwareSessionInterface + Flask's session).

Decision D1: every portal has its OWN httpOnly signed cookie, chosen from the API path prefix:

    /api/superadmin/...   -> sa_session
    /api/sales-exec/...   -> sales_session
    everything else       -> client_session

so a Super Admin cookie is structurally invisible to client / sales endpoints and vice versa.
Each cookie is signed with a salt that includes its own name, so even a cookie value copied from
one portal's cookie into another's name fails signature verification.

Usage: `session_middleware` (installed in main.py) loads the cookie into `request.state.session`
before the endpoint runs and writes it back after, but only if it was modified.
"""
from __future__ import annotations

from itsdangerous import BadSignature, URLSafeTimedSerializer
from starlette.requests import Request
from starlette.responses import Response

from app.config import settings

COOKIE_SUPERADMIN = "sa_session"
COOKIE_SALES = "sales_session"
COOKIE_CLIENT = "client_session"

PREFIX_SUPERADMIN = "/api/superadmin"
PREFIX_SALES = "/api/sales-exec"


def _under(path: str, prefix: str) -> bool:
    # Segment-aware: "/api/superadmin-x" must NOT count as being under "/api/superadmin".
    return path == prefix or path.startswith(prefix + "/")


def cookie_name_for_path(path: str) -> str:
    if _under(path, PREFIX_SUPERADMIN):
        return COOKIE_SUPERADMIN
    if _under(path, PREFIX_SALES):
        return COOKIE_SALES
    return COOKIE_CLIENT


def _serializer(cookie_name: str) -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(settings.secret_key, salt=f"portal-session:{cookie_name}")


class SessionData(dict):
    """A dict that remembers whether it was changed (so unchanged sessions don't re-set the cookie)."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.modified = False

    def __setitem__(self, key, value):
        super().__setitem__(key, value)
        self.modified = True

    def __delitem__(self, key):
        super().__delitem__(key)
        self.modified = True

    def pop(self, *args):
        self.modified = True
        return super().pop(*args)

    def popitem(self):
        self.modified = True
        return super().popitem()

    def clear(self):
        super().clear()
        self.modified = True

    def update(self, *args, **kwargs):
        super().update(*args, **kwargs)
        self.modified = True

    def setdefault(self, key, default=None):
        self.modified = True
        return super().setdefault(key, default)


def load_session(request: Request) -> SessionData:
    name = cookie_name_for_path(request.url.path)
    raw = request.cookies.get(name)
    data: dict = {}
    if raw:
        try:
            loaded = _serializer(name).loads(raw, max_age=settings.session_lifetime_seconds)
            if isinstance(loaded, dict):
                data = loaded
        except BadSignature:   # also covers SignatureExpired
            data = {}
    return SessionData(data)


def save_session(request: Request, response: Response, session: SessionData) -> None:
    if not session.modified:
        return
    name = cookie_name_for_path(request.url.path)
    if not session:
        response.delete_cookie(name, path="/")
        return
    response.set_cookie(
        name,
        _serializer(name).dumps(dict(session)),
        max_age=settings.session_lifetime_seconds,
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        path="/",
    )


async def session_middleware(request: Request, call_next):
    request.state.session = load_session(request)
    response = await call_next(request)
    save_session(request, response, request.state.session)
    return response
