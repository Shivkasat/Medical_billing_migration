"""
Hostname -> shop resolution for the shared storefront application.

Rules (all fail CLOSED - an unknown / unusable host never reveals anything):
  * The host comes from the `Host` header. `X-Forwarded-Host` is IGNORED unless STOREFRONT_TRUST_FORWARDED_HOST=true AND the
    direct peer is in STOREFRONT_TRUSTED_PROXIES (anyone can send that header, so trusting it blindly lets a visitor of
    shop1 pose as shop2). Note: with uvicorn --proxy-headers the peer address may already be rewritten; the safe default
    for nginx / Caddy is simply to forward the original Host header (proxy_set_header Host $host).
  * A host resolves ONLY through a `storefront_domains` row with status='active'. There is no wildcard guessing: a free
    sub-domain exists only because the owner claimed a slug (unique, validated, reserved words refused).
  * The shop must also be published, not suspended and not expired. Everything else is the same generic 404.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from fastapi import HTTPException, Request
from sqlalchemy.orm import Session

from app.config import settings
from app.models.platform import Client
from app.models.storefront import StorefrontConfig, StorefrontDomain

NOT_FOUND = "Store not found."
_HOST_RE = re.compile(r"^(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*$")
_SLUG_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{1,28}[a-z0-9])$")
_IPV4_RE = re.compile(r"^\d{1,3}(\.\d{1,3}){3}$")


def clean_hostname(raw: str | None) -> str | None:
    """'Shop1.LVH.me:5173' -> 'shop1.lvh.me'. None for anything that is not a plain DNS name (IPs, junk, empty)."""
    if not raw:
        return None
    host = raw.split(",")[0].strip().lower()
    if host.startswith("["):   # IPv6 literal
        return None
    host = host.rsplit(":", 1)[0] if ":" in host else host
    host = host.rstrip(".")
    if not host or _IPV4_RE.match(host) or not _HOST_RE.match(host):
        return None
    return host


def request_host(request: Request) -> str | None:
    raw = request.headers.get("host")
    if settings.storefront_trust_forwarded_host:
        peer = request.client.host if request.client else ""
        fwd = request.headers.get("x-forwarded-host")
        if fwd and peer in settings.storefront_trusted_proxies:
            raw = fwd
    return clean_hostname(raw)


def valid_slug(slug: str) -> bool:
    return bool(_SLUG_RE.match(slug or "")) and slug not in settings.storefront_reserved_labels and "--" not in slug


def subdomain_label(host: str) -> str | None:
    """'shop1.lvh.me' -> 'shop1' when host is exactly one label under the base domain, else None."""
    base = settings.storefront_base_domain
    if not base or not host.endswith("." + base):
        return None
    label = host[: -(len(base) + 1)]
    return label if "." not in label and label else None


def subdomain_hostname(slug: str) -> str | None:
    return f"{slug}.{settings.storefront_base_domain}" if settings.storefront_base_domain else None


def public_url(hostname: str) -> str:
    port = settings.storefront_public_port
    on_base = settings.storefront_base_domain and hostname.endswith("." + settings.storefront_base_domain)
    suffix = f":{port}" if (port and on_base) else ""
    return f"{settings.storefront_public_scheme}://{hostname}{suffix}"


def host_kind(db: Session, host: str | None) -> str:
    """'storefront' when this host is (or looks like) a shop address, else 'app'. Used by the SPA to pick which UI to boot."""
    if not host:
        return "app"
    if db.query(StorefrontDomain.id).filter_by(hostname=host, status="active").first():
        return "storefront"
    label = subdomain_label(host)
    if label and label not in settings.storefront_reserved_labels:
        return "storefront"   # unclaimed shop address -> the SPA shows "store not found" instead of the billing login
    return "app"


@dataclass
class ResolvedStore:
    config: StorefrontConfig
    client: Client
    domain: StorefrontDomain
    host: str


def resolve_store(request: Request, db: Session) -> ResolvedStore:
    host = request_host(request)
    if not host:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    dom = db.query(StorefrontDomain).filter_by(hostname=host, status="active").first()
    if not dom:
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    cfg = db.query(StorefrontConfig).filter_by(client_id=dom.client_id).first()
    client = db.get(Client, dom.client_id)
    if (not cfg or not client or cfg.status != "published" or not cfg.published_settings
            or client.status == "suspended" or client.is_expired):
        raise HTTPException(status_code=404, detail=NOT_FOUND)
    return ResolvedStore(config=cfg, client=client, domain=dom, host=host)
