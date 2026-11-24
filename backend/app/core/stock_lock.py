"""Shop-level stock lock for the writers that had none (S4c). DESKTOP MODES ONLY; the cloud product keeps its documented behaviour (K26).

Billing, refunds, sale edits, purchase edits and stock transfers already take `SELECT ... FROM clients WHERE id = :shop FOR UPDATE` FIRST (D25) and
then lock the product rows, so two bills of one shop run one after the other. Purchases (single and bulk), purchase returns and the product edit that
changes stock did NOT: with several PCs on a LAN server (S4a) a purchase racing a sale lost updates (real PostgreSQL drill S4: stock 52 instead of
110, batches 80, no error shown to anyone). Taking the SAME lock first, in the SAME order, closes that without a new lock order (no deadlock).
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from app.config import settings
from app.models.platform import Client


def lock_shop_for_stock(db: Session, client_id: int) -> None:
    if settings.is_desktop:
        db.query(Client).filter_by(id=client_id).with_for_update().first()
