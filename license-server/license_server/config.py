"""Settings come from the process environment only. Nothing secret has a default and nothing is read from the repo."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PUBLIC_KEYS_FILE = PROJECT_ROOT / "keys" / "license_public_keys.json"
DEFAULT_UPDATE_KEYS_FILE = PROJECT_ROOT / "keys" / "update_public_keys.json"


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


@dataclass(frozen=True)
class Settings:
    env: str                                   # dev | test | prod
    database_url: str = field(repr=False)      # may contain a password
    signer: str                                # env | kms | secretsmanager
    key_id: str                                # kid of the key that signs now
    public_keys_file: Path
    signing_key_b64: str | None = field(default=None, repr=False)
    signing_key_file: Path | None = None
    kms_key_id: str | None = None
    secret_id: str | None = None
    aws_region: str | None = None
    trust_proxy_hops: int = 0
    # public API rate limits (fixed window, stored in the database so several instances share them)
    rl_activate_ip_per_min: int = 20
    rl_activate_key_per_10min: int = 10
    rl_refresh_ip_per_min: int = 120
    rl_refresh_device_per_min: int = 30
    rl_deactivate_ip_per_min: int = 20
    # admin API
    rl_admin_login_ip_per_min: int = 20
    rl_admin_api_per_min: int = 120
    admin_session_hours: int = 8
    admin_max_failed_logins: int = 5
    admin_lock_minutes: int = 15
    sync_token_ttl_seconds: int = 3600           # S5c: lifetime of a sync access token (the sync server refuses tokens over 24 h)
    sync_server_url: str | None = None           # S5c: where revocations are pushed (the sync server's base URL); None = queued only
    docs_enabled: bool = False
    # S7
    update_public_keys_file: Path = DEFAULT_UPDATE_KEYS_FILE      # PUBLIC update keys: releases are registered only when their signature verifies against these
    mfa_key: str | None = field(default=None, repr=False)         # Fernet key that encrypts the admin TOTP secrets
    admin_require_mfa: bool = False                              # 1 = an admin without MFA can only set it up (everything else answers mfa_setup_required)
    admin_ui_dir: Path | None = None                             # built admin dashboard (admin-dashboard/dist); None = API only

    def safe_dict(self) -> dict:
        """For logging: no database URL, no key material."""
        return {
            "env": self.env, "signer": self.signer, "key_id": self.key_id,
            "public_keys_file": str(self.public_keys_file), "trust_proxy_hops": self.trust_proxy_hops,
            "kms_key_id": self.kms_key_id, "secret_id": self.secret_id, "aws_region": self.aws_region,
        }


def load_settings(environ: Mapping[str, str] | None = None) -> Settings:
    env = os.environ if environ is None else environ
    mode = (env.get("LICENSE_ENV") or "prod").strip().lower()
    if mode not in {"dev", "test", "prod"}:
        raise ConfigError("LICENSE_ENV must be dev, test or prod")
    url = (env.get("LICENSE_DATABASE_URL") or "").strip()
    if not url:
        raise ConfigError("LICENSE_DATABASE_URL is required")
    signer = (env.get("LICENSE_SIGNER") or "env").strip().lower()
    if signer not in {"env", "kms", "secretsmanager"}:
        raise ConfigError("LICENSE_SIGNER must be env, kms or secretsmanager")
    key_id = (env.get("LICENSE_KEY_ID") or "").strip()
    if not key_id:
        raise ConfigError("LICENSE_KEY_ID is required (the kid that signs now)")
    key_file = env.get("LICENSE_SIGNING_KEY_FILE")
    keys_path = env.get("LICENSE_PUBLIC_KEYS_FILE")
    s = Settings(
        env=mode,
        database_url=url,
        signer=signer,
        key_id=key_id,
        public_keys_file=Path(keys_path) if keys_path else DEFAULT_PUBLIC_KEYS_FILE,
        signing_key_b64=(env.get("LICENSE_SIGNING_KEY_B64") or None),
        signing_key_file=Path(key_file) if key_file else None,
        kms_key_id=(env.get("LICENSE_KMS_KEY_ID") or None),
        secret_id=(env.get("LICENSE_SECRET_ID") or None),
        aws_region=(env.get("AWS_REGION") or env.get("AWS_DEFAULT_REGION") or None),
        trust_proxy_hops=_int(env, "LICENSE_TRUST_PROXY_HOPS", 0, 0, 5),
        rl_activate_ip_per_min=_int(env, "LICENSE_RL_ACTIVATE_IP_PER_MIN", 20, 1),
        rl_activate_key_per_10min=_int(env, "LICENSE_RL_ACTIVATE_KEY_PER_10MIN", 10, 1),
        rl_refresh_ip_per_min=_int(env, "LICENSE_RL_REFRESH_IP_PER_MIN", 120, 1),
        rl_refresh_device_per_min=_int(env, "LICENSE_RL_REFRESH_DEVICE_PER_MIN", 30, 1),
        rl_deactivate_ip_per_min=_int(env, "LICENSE_RL_DEACTIVATE_IP_PER_MIN", 20, 1),
        rl_admin_login_ip_per_min=_int(env, "LICENSE_RL_ADMIN_LOGIN_IP_PER_MIN", 20, 1),
        rl_admin_api_per_min=_int(env, "LICENSE_RL_ADMIN_API_PER_MIN", 120, 1),
        admin_session_hours=_int(env, "LICENSE_ADMIN_SESSION_HOURS", 8, 1, 72),
        admin_max_failed_logins=_int(env, "LICENSE_ADMIN_MAX_FAILED_LOGINS", 5, 3, 20),
        admin_lock_minutes=_int(env, "LICENSE_ADMIN_LOCK_MINUTES", 15, 1, 1440),
        sync_token_ttl_seconds=_int(env, "LICENSE_SYNC_TOKEN_TTL_SECONDS", 3600, 300, 86400),
        sync_server_url=(env.get("LICENSE_SYNC_SERVER_URL") or "").strip().rstrip("/") or None,
        docs_enabled=(mode != "prod" and (env.get("LICENSE_DOCS") or "") == "1"),
        update_public_keys_file=Path(env["LICENSE_UPDATE_PUBLIC_KEYS_FILE"]) if env.get("LICENSE_UPDATE_PUBLIC_KEYS_FILE") else DEFAULT_UPDATE_KEYS_FILE,
        mfa_key=(env.get("LICENSE_MFA_KEY") or "").strip() or None,
        admin_require_mfa=(env.get("LICENSE_ADMIN_REQUIRE_MFA") or "") == "1",
        admin_ui_dir=Path(env["LICENSE_ADMIN_UI_DIR"]) if env.get("LICENSE_ADMIN_UI_DIR") else None,
    )
    if s.admin_require_mfa and not s.mfa_key:
        raise ConfigError("LICENSE_ADMIN_REQUIRE_MFA=1 needs LICENSE_MFA_KEY (a Fernet key) to store the second-factor secrets")
    if s.mfa_key:
        try:
            from cryptography.fernet import Fernet
            Fernet(s.mfa_key.encode())
        except Exception:
            raise ConfigError("LICENSE_MFA_KEY is not a valid Fernet key (32 url-safe base64 bytes; python -m license_server.cli gen-mfa-key)") from None
    return s
