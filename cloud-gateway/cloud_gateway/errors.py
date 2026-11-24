"""One error type for the whole API. Every error answers {"error": {"code", "message", "details"}}; details.retryable tells the client what to do."""
from __future__ import annotations

from typing import Any


class ApiError(Exception):
    status = 400
    code = "error"
    message = "Request failed."
    retryable = False

    def __init__(self, message: str | None = None, *, details: dict[str, Any] | None = None, headers: dict[str, str] | None = None):
        super().__init__(message or self.message)
        self.message = message or self.message
        self.details = dict(details or {})
        self.details.setdefault("retryable", self.retryable)
        self.headers = headers or {}


def _make(name: str, status: int, code: str, message: str, retryable: bool = False) -> type[ApiError]:
    return type(name, (ApiError,), {"status": status, "code": code, "message": message, "retryable": retryable})


# authentication (the licence token)
TokenMissing = _make("TokenMissing", 401, "token_missing", "Send the licence token as 'Authorization: Bearer <token>'.")
TokenInvalid = _make("TokenInvalid", 401, "token_invalid", "The licence token is not valid.")
TokenStale = _make("TokenStale", 401, "token_stale", "The licence token is too old. Refresh the licence (it refreshes daily when online) and try again.")
LicenceExpired = _make("LicenceExpired", 403, "licence_expired", "This licence has expired.")
LicenceNotStarted = _make("LicenceNotStarted", 403, "licence_not_started", "This licence is not valid yet.")
LicenceRevoked = _make("LicenceRevoked", 403, "licence_revoked", "This licence is blocked.")
WrongTenant = _make("WrongTenant", 403, "wrong_tenant", "The token belongs to a different store.")
# limits
RateLimited = _make("RateLimited", 429, "rate_limited", "Too many requests. Try again shortly.", True)
QuotaExceeded = _make("QuotaExceeded", 429, "quota_exceeded", "The usage limit for this store is reached.")
# request
InvalidRequest = _make("InvalidRequest", 422, "invalid_request", "The request is not valid.")
PayloadTooLarge = _make("PayloadTooLarge", 413, "payload_too_large", "The request is too large.")
# vendors (the vendor's own text is never forwarded: it can name keys, accounts or internal ids)
VendorNotConfigured = _make("VendorNotConfigured", 503, "vendor_not_configured", "This service is not available right now.")
VendorUnavailable = _make("VendorUnavailable", 503, "vendor_unavailable", "The provider is temporarily unreachable.", True)
VendorBusy = _make("VendorBusy", 503, "vendor_busy", "The provider is busy. Try again in a moment.", True)
VendorRejected = _make("VendorRejected", 502, "vendor_rejected", "The provider refused the request.")
ModelUnavailable = _make("ModelUnavailable", 502, "model_unavailable", "The reading model is not available.")
ScanTruncated = _make("ScanTruncated", 422, "scan_truncated", "The bill is too long for one photo.")
ScanEmpty = _make("ScanEmpty", 502, "scan_empty", "Nothing could be read from the photo.", True)
RecipientUnreachable = _make("RecipientUnreachable", 422, "recipient_unreachable", "The recipient cannot receive this message.")
WhatsappWindowClosed = _make("WhatsappWindowClosed", 409, "whatsapp_window_closed", "WhatsApp only allows a free-form message within 24 hours of the customer's own message.")
TemplateUnavailable = _make("TemplateUnavailable", 503, "template_unavailable", "The WhatsApp message template is not available.")
InternalError = _make("InternalError", 500, "internal_error", "Something went wrong on the server.", True)
