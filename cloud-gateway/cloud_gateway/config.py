"""Settings come from the process environment only (prefix GATEWAY_). Nothing secret has a default and nothing is read from the repo.

Vendor credentials (Gemini, Resend, WhatsApp) exist ONLY here, in the cloud. They are marked repr=False and never appear in safe_dict().
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PUBLIC_KEYS_FILE = PROJECT_ROOT / "keys" / "license_public_keys.json"


class ConfigError(RuntimeError):
    pass


def _int(env: Mapping[str, str], name: str, default: int, lo: int = 0, hi: int = 10_000_000) -> int:
    raw = env.get(name)
    if raw is None or raw == "":
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be a whole number") from exc
    if not lo <= value <= hi:
        raise ConfigError(f"{name} must be between {lo} and {hi}")
    return value


def _float(env: Mapping[str, str], name: str, default: float, lo: float, hi: float) -> float:
    raw = env.get(name)
    if raw is None or raw == "":
        return default
    try:
        value = float(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be a number") from exc
    if not lo <= value <= hi:
        raise ConfigError(f"{name} must be between {lo} and {hi}")
    return value


def _bool(env: Mapping[str, str], name: str) -> bool:
    return (env.get(name) or "").strip().lower() in ("1", "true", "yes")


def _csv(env: Mapping[str, str], name: str) -> tuple[str, ...]:
    return tuple(x.strip() for x in (env.get(name) or "").split(",") if x.strip())


def _json_obj(env: Mapping[str, str], name: str) -> dict:
    raw = (env.get(name) or "").strip()
    if not raw:
        return {}
    try:
        value = json.loads(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be a JSON object") from exc
    if not isinstance(value, dict):
        raise ConfigError(f"{name} must be a JSON object")
    return value


# ---- quota defaults (PROPOSAL, one default for every store; see docs/API_CONTRACT.md section 7) --------------------------------------
# endpoint -> (per minute, per day, per month). "Units" are requests that the provider accepted (a failed provider call is refunded).
DEFAULT_LIMITS: dict[str, tuple[int, int, int]] = {
    "bill_scan": (6, 30, 600),
    "email": (30, 300, 6000),
    "whatsapp": (30, 200, 4000),
}
ENDPOINTS = tuple(DEFAULT_LIMITS)

DEFAULT_WHATSAPP_TEMPLATES = {
    "invoice": {"name": "medverse_invoice", "lang": "en", "params": 3},
    "reminder": {"name": "medverse_payment_reminder", "lang": "en", "params": 3},
}


@dataclass(frozen=True)
class Settings:
    env: str                                           # dev | test | prod
    database_url: str = field(repr=False)
    public_keys_file: Path
    trust_proxy_hops: int = 0
    # --- authentication (stateless, from the licence token)
    token_max_age_hours: int = 72
    denylist_file: Path | None = None
    # --- limits
    limits: dict = field(default_factory=lambda: dict(DEFAULT_LIMITS))
    tenant_limit_overrides: dict = field(default_factory=dict)       # {"CL-XXXX": {"bill_scan": [per_min, per_day, per_month]}}
    auth_fail_per_min_per_ip: int = 30
    # --- Gemini
    gemini_api_key: str = field(default="", repr=False)
    gemini_model: str = "gemini-3.8-flash"
    gemini_models: tuple[str, ...] = ()
    gemini_fallback_models: tuple[str, ...] = ("gemini-3.6-flash",)
    gemini_thinking: str = "default"
    gemini_timeout_seconds: int = 90
    gemini_max_output_tokens: int = 32768
    # --- Resend
    resend_api_key: str = field(default="", repr=False)
    email_enabled: bool = False
    email_dry_run: bool = False
    email_from_address: str = ""
    email_from_name: str = ""
    email_test_recipients: tuple[str, ...] = ()
    email_timeout_seconds: int = 15
    # --- WhatsApp (one platform token; optional sender number per store)
    whatsapp_token: str = field(default="", repr=False)
    whatsapp_phone_number_id: str = ""
    whatsapp_tenant_senders: dict = field(default_factory=dict)       # {"CL-XXXX": "<phone_number_id>"}
    whatsapp_templates: dict = field(default_factory=lambda: {k: dict(v) for k, v in DEFAULT_WHATSAPP_TEMPLATES.items()})
    whatsapp_graph_version: str = "v23.0"
    whatsapp_dry_run: bool = False
    whatsapp_timeout_seconds: int = 10
    docs_enabled: bool = False

    def secrets(self) -> list[str]:
        """Every secret value this process holds (the log filter blanks them out)."""
        return [s for s in (self.gemini_api_key, self.resend_api_key, self.whatsapp_token) if s]

    def safe_dict(self) -> dict:
        return {
            "env": self.env, "trust_proxy_hops": self.trust_proxy_hops, "token_max_age_hours": self.token_max_age_hours,
            "gemini_configured": bool(self.gemini_api_key), "email_configured": bool(self.resend_api_key and self.email_from_address),
            "whatsapp_configured": bool(self.whatsapp_token and self.whatsapp_phone_number_id), "limits": self.limits,
            "tenant_overrides": len(self.tenant_limit_overrides), "docs_enabled": self.docs_enabled,
        }

    def limits_for(self, tenant_id: str, endpoint: str) -> tuple[int, int, int]:
        over = (self.tenant_limit_overrides.get(tenant_id) or {}).get(endpoint)
        return tuple(over) if over else self.limits[endpoint]       # type: ignore[return-value]


def _limits_from_env(env: Mapping[str, str]) -> dict:
    """GATEWAY_LIMITS_JSON = {"bill_scan": [per_min, per_day, per_month], ...} replaces the defaults per endpoint."""
    limits = dict(DEFAULT_LIMITS)
    for endpoint, triple in _json_obj(env, "GATEWAY_LIMITS_JSON").items():
        limits[endpoint] = _triple(endpoint, triple)
    return limits


def _triple(endpoint: str, value) -> tuple[int, int, int]:
    if endpoint not in DEFAULT_LIMITS:
        raise ConfigError(f"unknown endpoint {endpoint!r} in a limits setting")
    if not (isinstance(value, (list, tuple)) and len(value) == 3 and all(isinstance(x, int) and not isinstance(x, bool) and x >= 0 for x in value)):
        raise ConfigError("limits must be [per_minute, per_day, per_month] whole numbers")
    return (value[0], value[1], value[2])


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    env = os.environ if env is None else env
    run_env = (env.get("GATEWAY_ENV") or "prod").strip().lower()
    if run_env not in ("dev", "test", "prod"):
        raise ConfigError("GATEWAY_ENV must be dev, test or prod")
    database_url = (env.get("GATEWAY_DATABASE_URL") or "").strip()
    if not database_url:
        raise ConfigError("GATEWAY_DATABASE_URL is required")
    if database_url.startswith("postgres://"):
        database_url = "postgresql+psycopg2://" + database_url[len("postgres://"):]
    elif database_url.startswith("postgresql://"):
        database_url = "postgresql+psycopg2://" + database_url[len("postgresql://"):]
    keys_file = Path(env.get("GATEWAY_PUBLIC_KEYS_FILE") or DEFAULT_PUBLIC_KEYS_FILE)
    deny = (env.get("GATEWAY_DENYLIST_FILE") or "").strip()
    overrides = {}
    for tenant, per in _json_obj(env, "GATEWAY_TENANT_LIMITS_JSON").items():
        if not isinstance(per, dict):
            raise ConfigError("GATEWAY_TENANT_LIMITS_JSON must map a tenant id to {endpoint: [per_minute, per_day, per_month]}")
        overrides[str(tenant)] = {ep: _triple(ep, t) for ep, t in per.items()}
    templates = {k: dict(v) for k, v in DEFAULT_WHATSAPP_TEMPLATES.items()}
    for key, spec in _json_obj(env, "GATEWAY_WHATSAPP_TEMPLATES_JSON").items():
        if not (isinstance(spec, dict) and isinstance(spec.get("name"), str) and isinstance(spec.get("lang"), str) and isinstance(spec.get("params"), int)):
            raise ConfigError("GATEWAY_WHATSAPP_TEMPLATES_JSON entries need name, lang and params (a number)")
        templates[key] = {"name": spec["name"], "lang": spec["lang"], "params": spec["params"]}
    thinking = (env.get("GATEWAY_GEMINI_THINKING") or "default").strip().lower()
    if thinking not in ("default", "low", "minimal"):
        raise ConfigError("GATEWAY_GEMINI_THINKING must be default, low or minimal")
    return Settings(
        env=run_env,
        database_url=database_url,
        public_keys_file=keys_file,
        trust_proxy_hops=_int(env, "GATEWAY_TRUST_PROXY_HOPS", 0, 0, 5),
        token_max_age_hours=_int(env, "GATEWAY_TOKEN_MAX_AGE_HOURS", 72, 1, 24 * 15),
        denylist_file=Path(deny) if deny else None,
        limits=_limits_from_env(env),
        tenant_limit_overrides=overrides,
        auth_fail_per_min_per_ip=_int(env, "GATEWAY_AUTH_FAIL_PER_MIN_PER_IP", 30, 1, 100_000),
        gemini_api_key=(env.get("GATEWAY_GEMINI_API_KEY") or "").strip(),
        gemini_model=(env.get("GATEWAY_GEMINI_MODEL") or "gemini-3.8-flash").strip(),
        gemini_models=_csv(env, "GATEWAY_GEMINI_MODELS"),
        gemini_fallback_models=_csv(env, "GATEWAY_GEMINI_FALLBACK_MODELS") if "GATEWAY_GEMINI_FALLBACK_MODELS" in env else ("gemini-3.6-flash",),
        gemini_thinking=thinking,
        gemini_timeout_seconds=_int(env, "GATEWAY_GEMINI_TIMEOUT_SECONDS", 90, 5, 300),
        gemini_max_output_tokens=_int(env, "GATEWAY_GEMINI_MAX_OUTPUT_TOKENS", 32768, 1024, 65536),
        resend_api_key=(env.get("GATEWAY_RESEND_API_KEY") or "").strip(),
        email_enabled=_bool(env, "GATEWAY_EMAIL_ENABLED"),
        email_dry_run=_bool(env, "GATEWAY_EMAIL_DRY_RUN"),
        email_from_address=(env.get("GATEWAY_EMAIL_FROM_ADDRESS") or "").strip(),
        email_from_name=(env.get("GATEWAY_EMAIL_FROM_NAME") or "").strip(),
        email_test_recipients=tuple(x.lower() for x in _csv(env, "GATEWAY_EMAIL_TEST_RECIPIENTS")),
        email_timeout_seconds=_int(env, "GATEWAY_EMAIL_TIMEOUT_SECONDS", 15, 3, 120),
        whatsapp_token=(env.get("GATEWAY_WHATSAPP_TOKEN") or "").strip(),
        whatsapp_phone_number_id=(env.get("GATEWAY_WHATSAPP_PHONE_NUMBER_ID") or "").strip(),
        whatsapp_tenant_senders={str(k): str(v) for k, v in _json_obj(env, "GATEWAY_WHATSAPP_SENDERS_JSON").items()},
        whatsapp_templates=templates,
        whatsapp_graph_version=(env.get("GATEWAY_WHATSAPP_GRAPH_VERSION") or "v23.0").strip(),
        whatsapp_dry_run=_bool(env, "GATEWAY_WHATSAPP_DRY_RUN"),
        whatsapp_timeout_seconds=_int(env, "GATEWAY_WHATSAPP_TIMEOUT_SECONDS", 10, 3, 60),
        docs_enabled=_bool(env, "GATEWAY_DOCS"),
    )
