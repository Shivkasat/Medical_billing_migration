"""Builds the one GatewayClient of this process from settings and the licence manager. Tests replace it with `install()`."""
from __future__ import annotations

from app.config import settings
from app.gateway.client import GatewayClient, HttpTransport
from app.gateway.errors import GatewayError

_client: GatewayClient | None = None


def install(client: GatewayClient | None) -> None:
    global _client
    _client = client


def _credentials() -> tuple[str, str]:
    from app.licensing.gate import get_manager
    m = get_manager()
    if m is None:
        raise GatewayError("licence_unavailable")
    return m.gateway_credentials()


def _refresh() -> None:
    from app.licensing.gate import get_manager
    m = get_manager()
    if m is not None:
        m.refresh()


def get_client() -> GatewayClient:
    if _client is not None:
        return _client
    return GatewayClient(transport_factory=lambda: HttpTransport(settings.gateway_url), credentials=_credentials, refresh=_refresh)
