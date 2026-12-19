"""Content preconditions for edits. These identify a read snapshot, not authority."""
import hashlib
import json
from datetime import date, datetime, timezone
from decimal import Decimal

from fastapi import HTTPException


def _value(value):
    if isinstance(value, datetime):
        return (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).astimezone(timezone.utc).isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, (float, Decimal)):
        return str(Decimal(str(value)).normalize())
    return str(value) if value is not None and not isinstance(value, (str, bool, int)) else value


def row_state(row):
    return {c.name: _value(getattr(row, c.name)) for c in row.__table__.c}


def token(row, children=()):
    payload = {"row": row_state(row), "children": sorted((row_state(c) for c in children), key=lambda v: (str(v.get('sync_uuid')), str(v.get('id'))))}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def require_match(expected, actual):
    if not isinstance(expected, str) or len(expected) != 64:
        raise HTTPException(428, "Reload this bill before editing; its current edit token is required.")
    if expected != actual:
        raise HTTPException(409, "This bill changed after you opened it. Reload the latest bill and review your changes before saving again.")
