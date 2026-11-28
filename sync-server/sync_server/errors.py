"""One error type for the whole API. Every error answers {"error": {"code", "message", "details"}}."""
from __future__ import annotations

from typing import Any


class ApiError(Exception):
    status = 400
    code = "error"
    message = "Request failed."

    def __init__(self, message: str | None = None, *, details: dict[str, Any] | None = None, headers: dict[str, str] | None = None):
        super().__init__(message or self.message)
        self.message = message or self.message
        self.details = details or {}
        self.headers = headers or {}


def _make(name: str, status: int, code: str, message: str) -> type[ApiError]:
    return type(name, (ApiError,), {"status": status, "code": code, "message": message})


# authentication / authorisation (device API)
AuthRequired = _make("AuthRequired", 401, "auth_required", "A device token is required.")
TokenInvalid = _make("TokenInvalid", 401, "token_invalid", "The token is not valid.")
TokenExpired = _make("TokenExpired", 401, "token_expired", "The token has expired. Refresh it at the licence server.")
LicenceExpired = _make("LicenceExpired", 403, "licence_expired", "The licence of this store has expired.")
TenantSuspended = _make("TenantSuspended", 403, "tenant_suspended", "Sync is suspended for this store.")
DeviceRevoked = _make("DeviceRevoked", 403, "device_revoked", "This device has been revoked.")
DeviceNotRegistered = _make("DeviceNotRegistered", 403, "device_not_registered", "Register this device first (POST /v1/devices/register).")
DeviceConflict = _make("DeviceConflict", 409, "device_conflict", "This licence device is already registered with a different device id.")
DeviceIdTaken = _make("DeviceIdTaken", 409, "device_id_taken", "This device id belongs to another registered device.")
PairingRequired = _make("PairingRequired", 403, "pairing_required", "This store requires the pairing code to add a device. Enter the code the owner set.")
PairingInvalid = _make("PairingInvalid", 403, "pairing_invalid", "The pairing code is not correct.")
PairingLocked = _make("PairingLocked", 429, "pairing_locked", "Too many wrong pairing codes. Wait and ask the owner for the code.")
# requests
InvalidRequest = _make("InvalidRequest", 422, "invalid_request", "The request is not valid.")
BatchTooLarge = _make("BatchTooLarge", 413, "batch_too_large", "The batch is too large.")
Forbidden = _make("Forbidden", 403, "forbidden", "This credential may not do this.")
NotFound = _make("NotFound", 404, "not_found", "Not found.")
Busy = _make("Busy", 503, "busy", "The store's log is busy. Retry shortly.")
OpsDisabled = _make("OpsDisabled", 503, "ops_disabled", "The operations API is not configured on this server.")

RateLimited = _make("RateLimited", 429, "rate_limited", "Too many events too fast. Wait and retry; nothing was lost.")
