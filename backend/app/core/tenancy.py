"""
Tenant scoping helper (port of app/core/tenancy.py) — makes it structurally hard to query another
tenant's data by forgetting `.filter_by(client_id=...)`.

Flask used `flask.g.current_client`; here the tenant is passed explicitly, normally through the
`TenantScope` object that `core/deps.py: get_tenant` builds for the logged-in user:

    def list_products(t: TenantScope = Depends(get_tenant)):
        rows = t.query(Product).order_by(Product.id.desc()).all()   # auto WHERE client_id = current
        item = t.create(Product, name="Paracetamol", ...)           # client_id stamped automatically
"""
from __future__ import annotations

from sqlalchemy.orm import Query, Session


class TenancyError(Exception):
    pass


def _check_model(model) -> None:
    if not hasattr(model, "client_id"):
        raise TenancyError(f"{model.__name__} has no client_id column — not a tenant model.")


def scoped(db: Session, client_id: int, model) -> Query:
    """db.query(model) already filtered to this tenant. Raises TenancyError for non-tenant models."""
    if client_id is None:
        raise TenancyError("scoped() called without a client_id — refusing to run an unscoped query.")
    _check_model(model)
    return db.query(model).filter_by(client_id=client_id)


def create_for_tenant(db: Session, client_id: int, model, **fields):
    """Insert helper that stamps client_id itself, so a row for the wrong tenant can't be created."""
    if client_id is None:
        raise TenancyError("create_for_tenant() called without a client_id.")
    _check_model(model)
    instance = model(client_id=client_id, **fields)
    db.add(instance)
    return instance


class TenantScope:
    """The db session + current tenant, bundled so routers don't pass both around."""

    def __init__(self, db: Session, client_id: int):
        self.db = db
        self.client_id = client_id

    def query(self, model) -> Query:
        return scoped(self.db, self.client_id, model)

    def create(self, model, **fields):
        return create_for_tenant(self.db, self.client_id, model, **fields)
