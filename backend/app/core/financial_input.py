"""Validate money at the request boundary before stock or ledger mutation."""
import math

from fastapi import HTTPException


def nonnegative(value, label: str, maximum: float | None = None) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        raise HTTPException(400, f"{label} must be a valid number.") from None
    if not math.isfinite(number) or number < 0 or (maximum is not None and number > maximum):
        raise HTTPException(400, f"{label} is outside the allowed range.")
    return number


def sale_inputs(discount, gst, discount_type, splits) -> None:
    if discount_type not in ("amount", "percent"):
        raise HTTPException(400, "Invalid discount type.")
    nonnegative(discount, "Discount", 100 if discount_type == "percent" else None)
    nonnegative(gst, "GST", 100)
    if not isinstance(splits, list) or len(splits) > 20:
        raise HTTPException(400, "Invalid split payments.")
    total = 0.0
    for split in splits:
        if not isinstance(split, dict):
            raise HTTPException(400, "Invalid split payment.")
        total += nonnegative(split.get("amount") or 0, "Split payment")
    nonnegative(total, "Split payment total")


def finite_totals(*values) -> None:
    if not all(math.isfinite(value) for value in values):
        raise HTTPException(400, "Bill totals are outside the supported numeric range.")
