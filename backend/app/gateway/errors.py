from __future__ import annotations

# Codes where trying again later can help. Everything else needs the user (or the vendor) to change something.
TRANSIENT = {"no_internet", "bad_response", "vendor_unavailable", "vendor_busy", "rate_limited", "internal_error", "token_stale", "scan_empty"}

MESSAGES = {
    "not_configured": "The Medverse cloud address is not set on this installation (MEDVERSE_GATEWAY_URL).",
    "licence_unavailable": "The licence is not active, so cloud services are paused.",
    "no_internet": "No internet connection, or the Medverse cloud cannot be reached right now. Billing is not affected.",
    "bad_response": "The Medverse cloud gave an unexpected answer. Try again later.",
    "token_missing": "This installation could not identify itself to the Medverse cloud. Re-check the licence page.",
    "token_invalid": "The licence could not be verified by the Medverse cloud. Check the licence page.",
    "token_stale": "The licence has not been refreshed recently. Connect to the internet and check the licence page.",
    "licence_expired": "The licence has expired, so cloud services are paused.",
    "licence_not_started": "The licence is not valid yet.",
    "licence_revoked": "The licence was withdrawn. Contact support.",
    "wrong_tenant": "This licence belongs to a different shop.",
    "rate_limited": "Too many requests in a minute. Wait a moment and try again.",
    "quota_exceeded": "The usage limit of the Medverse cloud for this shop is reached.",
    "invalid_request": "The Medverse cloud refused this request as invalid.",
    "payload_too_large": "The file or message is too large.",
    "vendor_not_configured": "This cloud service is not available right now. Contact support.",
    "vendor_unavailable": "The provider is temporarily unreachable. Try again later.",
    "vendor_busy": "The provider is busy. Try again in a moment.",
    "vendor_rejected": "The provider refused the request.",
    "model_unavailable": "The reading service is not available right now. Contact support.",
    "scan_truncated": "The bill is too long for one photo. Scan it in two photos.",
    "scan_empty": "Nothing could be read from the photo. Take a clearer photo.",
    "recipient_unreachable": "The recipient cannot receive this message.",
    "whatsapp_window_closed": "WhatsApp only allows a free-form message within 24 hours of the customer's message.",
    "template_unavailable": "The WhatsApp message template is not available yet. Contact support.",
    "internal_error": "The Medverse cloud had a problem. Try again later.",
}


class GatewayError(Exception):
    def __init__(self, code: str, message: str | None = None, *, http: int = 0, details: dict | None = None):
        self.code = code
        self.http = http
        self.details = details or {}
        self.message = message or MESSAGES.get(code) or "The Medverse cloud refused the request."
        super().__init__(self.message)

    @property
    def transient(self) -> bool:
        return self.code in TRANSIENT

    def quota_text(self) -> str:
        d = self.details
        if self.code == "quota_exceeded" and d.get("limit"):
            return f"{self.message} (limit {d['limit']} per {d.get('period', 'period')}; resets {d.get('resets_at', 'later')})"
        return self.message
