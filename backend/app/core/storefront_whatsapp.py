"""
WhatsApp enquiry / order-request helper for the storefront. SAFE MODE: nothing is sent by us. The server builds a
`https://wa.me/<store number>?text=...` link (store's OWN number from its settings, text built from server-priced data) that
opens WhatsApp on the customer's phone. No credentials, no payment links.

Later (WhatsApp Business Platform): implement `OrderNotifier.notify()` with the existing app.core.whatsapp.send_text +
approved templates and call it from the routers where `notifier.notify(...)` is already invoked. Today it only logs.
"""
from __future__ import annotations

import logging
from typing import Protocol
from urllib.parse import quote

logger = logging.getLogger("billing.storefront")
MAX_TEXT = 1500


def build_link(number: str, text: str) -> str:
    digits = "".join(ch for ch in (number or "") if ch.isdigit())
    return f"https://wa.me/{digits}?text={quote(text[:MAX_TEXT])}"


def enquiry_text(store_name: str, lines: list[dict] | None, totals: dict | None, product_name: str | None = None) -> str:
    if lines:
        body = "\n".join(f"- {l['name']} x {l['quantity']} = Rs {l['line_total']}" for l in lines)
        total = f"\nTotal: Rs {totals['grand_total']}" if totals else ""
        return f"Hello {store_name}, I would like to order:\n{body}{total}\n(Please confirm availability.)"
    if product_name:
        return f"Hello {store_name}, is '{product_name}' available?"
    return f"Hello {store_name}, I have an enquiry."


def order_reference_text(store_name: str, order_number: str, status_label: str) -> str:
    return f"Hello {store_name}, my website order is {order_number} ({status_label}). Please update me."


class OrderNotifier(Protocol):
    def notify(self, client_id: int, order_number: str, event: str) -> None: ...


class LogOnlyNotifier:
    """Placeholder for future automated WhatsApp notifications (needs Meta-approved templates + customer opt-in)."""

    def notify(self, client_id: int, order_number: str, event: str) -> None:
        logger.info("storefront order event client=%s order=%s event=%s (no automated notification configured)", client_id, order_number, event)


notifier: OrderNotifier = LogOnlyNotifier()
