"""Plan catalogue used as DEFAULTS when an admin creates a licence. The numbers are PLACEHOLDERS: the owner decides real plans (open question H6).
After creation the licence carries its own limits, so a catalogue change never alters an issued licence."""
from __future__ import annotations

PLANS: dict[str, dict[str, int]] = {
    "starter": {"device_limit": 1, "max_users": 3, "max_branches": 1},
    "standard": {"device_limit": 2, "max_users": 10, "max_branches": 2},
    "pro": {"device_limit": 5, "max_users": 50, "max_branches": 5},
}
DEFAULT_OFFLINE_GRACE_DAYS = 10     # PLAN S3b: default 10, range 7..15
GRACE_RANGE = (7, 15)
