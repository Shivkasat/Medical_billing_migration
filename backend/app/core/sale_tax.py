"""Allocate invoice discounts in paise and calculate GST on saved sale lines."""

from decimal import Decimal, ROUND_HALF_UP
from sqlalchemy import func

from app.core.tenancy import TenantScope
from app.models.business import SaleItem


def _rounded(value) -> int:
    return int(Decimal(value).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _paise(value: float) -> int:
    return _rounded(Decimal(str(value)) * 100)


def prorate(amount: float, quantity: int, total_quantity: int, already: int = 0) -> float:
    """Cumulative allocation so multiple partial refunds add back to the original line."""
    cents = Decimal(_paise(amount))
    return (_rounded(cents * (already + quantity) / total_quantity)
            - _rounded(cents * already / total_quantity)) / 100


def calculate_lines(lines: list[tuple[float, float]], discount: float) -> list[tuple[float, float]]:
    amounts = [_paise(value) for value, _ in lines]
    subtotal = sum(amounts)
    discount_paise = min(subtotal, max(0, _paise(discount)))
    result = []
    running = 0
    allocated = 0
    for amount, (_, rate) in zip(amounts, lines):
        running += amount
        cumulative = _rounded(Decimal(discount_paise * running) / subtotal) if subtotal else 0
        taxable = amount - (cumulative - allocated)
        gst = _rounded(Decimal(taxable) * Decimal(str(rate)) / 100)
        result.append((taxable / 100, gst / 100))
        allocated = cumulative
    return result


def legacy_line_amounts(items, discount: float, gst_amount: float) -> dict:
    """Allocate saved bill-level totals without recalculating or losing a paisa."""
    allocated = calculate_lines([(item.total_price, 0) for item in items], discount)
    taxable_total = sum(_paise(taxable) for taxable, _ in allocated)
    running = 0
    result = {}
    for item, (taxable, _) in zip(items, allocated):
        weight = _paise(taxable)
        tax = prorate(gst_amount, weight, taxable_total, running) if taxable_total else 0.0
        result[item.id] = (taxable, tax)
        running += weight
    return result


def invoice_tax_rows(sale, items) -> list[tuple[int | float, float]]:
    """Labels and amounts shared by the PDF and the invoice email."""
    if not getattr(sale, "gst_by_item", False):
        return [(float(sale.gst_percent or 0), float(sale.gst_amount or 0))]
    by_rate: dict[float, int] = {}
    for item in items:
        rate = float(item.item_gst_percent or 0)
        by_rate[rate] = by_rate.get(rate, 0) + _paise(item.tax_amount or 0)
    return [(rate, amount / 100) for rate, amount in sorted(by_rate.items())]


def refunded_quantities(t: TenantScope, items: list[SaleItem]) -> dict:
    if not items:
        return {}
    return dict(t.query(SaleItem)
                .filter(SaleItem.refund_of_item_uuid.in_([item.sync_uuid for item in items]))
                .with_entities(SaleItem.refund_of_item_uuid, func.sum(SaleItem.quantity))
                .group_by(SaleItem.refund_of_item_uuid))
