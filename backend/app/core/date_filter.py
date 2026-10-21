"""
Date-range filter for the sales list / sales CSV (Sales History filters).

`Sale.sale_date` is stored as UTC. A shopkeeper's "today" is a *local* calendar day, so the browser sends the plain local
dates (`date_from`, `date_to`, both inclusive, YYYY-MM-DD) plus `tz_offset` = JavaScript `Date.getTimezoneOffset()`
(minutes, UTC minus local; India = -330). The local day [00:00, 24:00) is turned into a UTC half-open range
[start, end) here, so a bill made at 01:00 IST still counts for that IST day.

No date given = no filter on that side (both missing = all bills, the old behaviour).
"""
from datetime import date, datetime, timedelta, timezone
from typing import Optional

from fastapi import HTTPException

# Real-world UTC offsets run from UTC-12 to UTC+14.
MAX_TZ_OFFSET_MIN = 14 * 60


def sale_date_bounds(date_from: Optional[date], date_to: Optional[date], tz_offset: int = 0):
    """-> (start, end_exclusive) as aware UTC datetimes; either can be None. 400 on a bad range / offset."""
    if abs(tz_offset) > MAX_TZ_OFFSET_MIN:
        raise HTTPException(status_code=400, detail="Invalid time zone offset.")
    if date_from and date_to and date_from > date_to:
        raise HTTPException(status_code=400, detail="'From' date must not be after 'To' date.")
    shift = timedelta(minutes=tz_offset)

    def _utc(d: date) -> datetime:
        return (datetime(d.year, d.month, d.day) + shift).replace(tzinfo=timezone.utc)

    start = _utc(date_from) if date_from else None
    end = _utc(date_to + timedelta(days=1)) if date_to else None
    return start, end


def filter_sales_by_bounds(query, Sale, start: Optional[datetime], end: Optional[datetime]):
    """Add the sale_date range from `sale_date_bounds()` to a Sale query (no-op for a missing side)."""
    if start is not None:
        query = query.filter(Sale.sale_date >= start)
    if end is not None:
        query = query.filter(Sale.sale_date < end)
    return query
