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


# public API (desktop app)
LicenceUnknown = _make("LicenceUnknown", 404, "licence_unknown", "This licence key is not known.")
LicenceExpired = _make("LicenceExpired", 403, "licence_expired", "This licence has expired.")
LicenceNotStarted = _make("LicenceNotStarted", 403, "licence_not_started", "This licence is not valid yet.")
LicenceRevoked = _make("LicenceRevoked", 403, "licence_revoked", "This licence has been revoked.")
DeviceLimitReached = _make("DeviceLimitReached", 409, "device_limit_reached", "The device limit of this licence is reached.")
WrongTenant = _make("WrongTenant", 403, "wrong_tenant", "This licence belongs to a different store.")
DeviceUnknown = _make("DeviceUnknown", 404, "device_unknown", "This device is not registered.")
DeviceAuthFailed = _make("DeviceAuthFailed", 401, "device_auth_failed", "Device credentials are not valid.")
DeviceDeactivated = _make("DeviceDeactivated", 403, "device_deactivated", "This device has been deactivated.")
FingerprintMismatch = _make("FingerprintMismatch", 403, "fingerprint_mismatch", "This installation does not match the registered computer.")
NonceReplayed = _make("NonceReplayed", 409, "nonce_replayed", "This request nonce was already used.")
RateLimited = _make("RateLimited", 429, "rate_limited", "Too many requests. Try again later.")
InvalidRequest = _make("InvalidRequest", 422, "invalid_request", "The request is not valid.")

# admin API
AuthRequired = _make("AuthRequired", 401, "auth_required", "Sign in first.")
LoginFailed = _make("LoginFailed", 401, "login_failed", "Wrong username or password.")
AccountLocked = _make("AccountLocked", 423, "account_locked", "Too many failed sign-ins. Try again later.")
Forbidden = _make("Forbidden", 403, "forbidden", "Your role may not do this.")
NotFound = _make("NotFound", 404, "not_found", "Not found.")
# S7: second factor
MfaRequired = _make("MfaRequired", 401, "mfa_required", "Enter the 6-digit code of your authenticator app.")
MfaSetupRequired = _make("MfaSetupRequired", 403, "mfa_setup_required", "This server requires a second factor: set it up first (Account > Two-step sign-in).")
MfaNotConfigured = _make("MfaNotConfigured", 503, "mfa_not_configured", "Two-step sign-in is not configured on this server (LICENSE_MFA_KEY).")
MfaState = _make("MfaState", 409, "mfa_state", "Two-step sign-in is not in the right state for this.")
Conflict = _make("Conflict", 409, "conflict", "The request conflicts with the current state.")
