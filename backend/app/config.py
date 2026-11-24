"""
Central configuration (FastAPI port of the Flask config.py).

All secrets / DB info come from environment variables. Missing required vars
crash the process at import time — a safe crash beats silently starting with
insecure defaults (same rule as the Flask version).
"""
import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

from app import runtime

BASE_DIR = Path(__file__).resolve().parent.parent  # backend/

_REQUIRED_ENV = ["SECRET_KEY", "DATABASE_URL"]


def _prepare_environment() -> str:
    """Load the right env file for the DEPLOY_MODE, make sure SECRET_KEY exists, return the mode.

    * cloud (default, no DEPLOY_MODE): EXACTLY the old behaviour - load backend/.env, crash if a required variable is missing.
    * desktop modes: load <config dir>/medverse.env instead (real environment variables still win), and on the first run
      generate + persist SECRET_KEY in <config dir>/secret.key. backend/.env is NOT read, so a developer's cloud secrets
      can never leak into a desktop run.
    DEPLOY_MODE itself must come from the real process environment (the service sets it), never from backend/.env.
    """
    mode = runtime.parse_mode(os.environ.get("DEPLOY_MODE"))
    if mode == runtime.CLOUD:
        load_dotenv(BASE_DIR / ".env")
        if runtime.parse_mode(os.environ.get("DEPLOY_MODE")) != runtime.CLOUD:
            raise RuntimeError(
                "DEPLOY_MODE is set in backend/.env. Set it in the process environment (or the service settings) instead: "
                "the env file to load depends on the mode."
            )
        where = "Copy backend/.env.example to backend/.env and fill in the values."
    else:
        runtime.require_backend_mode(mode)
        paths = runtime.resolve_paths()
        paths.ensure()
        load_dotenv(paths.env_file)
        if not os.environ.get("SECRET_KEY"):
            os.environ["SECRET_KEY"] = runtime.load_or_create_secret_key(paths.secret_key_file)
        if not os.environ.get("DATABASE_URL"):
            # The managed local PostgreSQL (app/desktop/pg_manager.py, S2b) keeps its password in <config dir>/db.key.
            # An explicit DATABASE_URL (environment or medverse.env) still wins. Read-only: nothing is created here.
            from app.desktop.pg_manager import read_database_url

            managed_url = read_database_url(paths)
            if managed_url:
                os.environ["DATABASE_URL"] = managed_url
        where = f"Set them in {paths.env_file} (see backend/medverse.env.example) or in the service environment."
    missing = [k for k in _REQUIRED_ENV if not os.environ.get(k)]
    if missing:
        raise RuntimeError(f"Missing required environment variables: {', '.join(missing)}\n{where}")
    return mode


_prepare_environment()


def _normalize_db_url(url: str) -> str:
    # SQLAlchemy 1.4+ rejects the old "postgres://" scheme some hosts still hand out.
    if url.startswith("postgres://"):
        return "postgresql://" + url[len("postgres://"):]
    return url


@dataclass(frozen=True)
class Settings:
    env: str                 # development | production | testing
    debug: bool              # True for development AND testing (same as Flask TestingConfig)
    testing: bool
    secret_key: str
    database_url: str

    # DB pool — max connections this ONE process opens = pool_size + max_overflow.
    # Real ceiling = that * worker processes * app instances. Defaults (5+10) are
    # deliberately conservative to stay under Postgres' typical max_connections=100.
    db_pool_size: int
    db_max_overflow: int

    # Cookies. dev/testing = plain HTTP ok, production = Secure only.
    cookie_secure: bool

    # Rate limiting storage (slowapi, wired in Step 3f).
    ratelimit_storage_url: str
    allow_memory_ratelimit: bool
    ratelimit_enabled: bool

    # Sentry (optional)
    sentry_dsn: str
    sentry_environment: str
    sentry_traces_sample_rate: float

    # Deployment mode (app/runtime.py). cloud = the SaaS, unchanged. HSTS is sent only in cloud (see runtime.hsts_for).
    deploy_mode: str = "cloud"
    hsts_enabled: bool = True

    cookie_samesite: str = "lax"
    session_lifetime_seconds: int = 60 * 60 * 8   # 8 hours absolute
    session_timeout_seconds: int = 60 * 30        # 30 min idle timeout
    expiry_notify_days: tuple = (7, 3, 0)         # subscription expiry notification thresholds
    ratelimit_default: str = "200 per hour"
    ratelimit_login: str = "10 per minute"
    csrf_enabled: bool = True                     # switched off for APP_ENV=testing (same as Flask WTF_CSRF_ENABLED=False)
    # Purchase bill scan (Gemini). Key stays on the server (backend/.env), never sent to the browser. Empty key = scan returns 503.
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.8-flash"        # override with GEMINI_MODEL in .env if your key has another model
    gemini_timeout_seconds: int = 90
    # Cost / testing knobs (all optional). GEMINI_MODELS = comma list the Bill Entry dropdown may pick from (blank = built-in list).
    # GEMINI_FALLBACK_MODELS = tried in order when the default model is busy. GEMINI_THINKING = default | low | minimal
    # (less thinking = fewer billed output tokens; "default" = model decides = old behaviour).
    gemini_models: str = ""
    gemini_fallback_models: str = "gemini-3.6-flash"
    gemini_thinking: str = "default"
    gemini_max_output_tokens: int = 32768
    # WhatsApp enquiry bot (one Meta app for the whole platform; each shop connects its own number in the UI).
    # verify token = the string you type into Meta's "Verify token" box; app secret = Meta app -> Settings -> Basic.
    # Blank app secret = webhook POSTs are rejected (fail closed). Dry run = log replies instead of calling Meta.
    whatsapp_verify_token: str = ""
    whatsapp_app_secret: str = ""
    whatsapp_graph_version: str = "v23.0"
    whatsapp_token_key: str = ""                  # optional; token-encryption key source, else derived from SECRET_KEY
    whatsapp_dry_run: bool = False
    whatsapp_timeout_seconds: int = 10
    whatsapp_default_country_code: str = "91"     # prefixed to 10-digit customer numbers when a bill is sent on WhatsApp
    # Website builder / storefront (multi-tenant public shops on <slug>.<base domain>). See STOREFRONT.md.
    # Blank base domain = no subdomain storefronts (only verified custom domains resolve).
    storefront_base_domain: str = ""              # dev: lvh.me   prod: shivkasat.com (no scheme, no port)
    storefront_public_scheme: str = "http"        # used ONLY to build the link shown in the dashboard
    storefront_public_port: str = ""              # dev: 5173 (Vite); blank in production
    storefront_reserved_labels: tuple = ("www", "app", "api", "admin", "mail", "static", "assets", "superadmin", "sales", "login", "status")
    storefront_trust_forwarded_host: bool = False  # default: X-Forwarded-Host is IGNORED (spoofable). See core/storefront_host.py
    storefront_trusted_proxies: tuple = ("127.0.0.1", "::1")
    # Email (Resend): invoice emails + payment reminders. The API key stays on the server (backend/.env), never in the browser / DB.
    email_enabled: bool = False                   # master switch; false = every email endpoint answers "email is switched off"
    resend_api_key: str = ""
    email_from_address: str = ""                  # must be on a domain verified in Resend
    email_from_name: str = ""
    email_reply_to: str = ""
    email_test_recipients: tuple = ()             # when set (or when APP_ENV != production) ONLY these addresses can receive mail
    email_dry_run: bool = False                   # true = log + record as "skipped", call nothing at Resend
    email_timeout_seconds: int = 15
    email_send_interval_seconds: float = 0.6      # Resend allows ~2 requests / second per account
    email_max_attempts: int = 4                   # transient failures retried with exponential backoff, then marked failed
    email_bulk_confirm_threshold: int = 25        # a campaign to more customers than this needs an explicit confirmation
    resend_webhook_secret: str = ""               # Resend -> Webhooks -> signing secret (whsec_...); blank = webhook rejected
    # Cloud gateway (desktop modes only, S3d): Gemini / Resend / WhatsApp are reached through it with the licence token. No vendor key here.
    gateway_url: str = ""                         # MEDVERSE_GATEWAY_URL, empty until the hosting is decided (H1/H2); https required
    public_base_url: str = ""                     # e.g. https://app.example.com ; used for the unsubscribe link in emails
    # Custom Website Manager - serving published uploaded sites (core/site_gateway.py). OFF unless WEBSITE_SERVING_ENABLED=true.
    website_serving_enabled: bool = False         # kill switch: false = every host keeps getting the built-in storefront / app
    website_max_served_bytes: int = 50 * 1024 * 1024   # cap on the served files of one built version
    website_host_cache_seconds: float = 3.0       # host -> published version lookup cache (publish / rollback is visible within this)
    website_verify_base_url: str = ""             # LOCAL TESTING ONLY: send the verify probe here (e.g. http://127.0.0.1:8000) with the shop Host header
    website_build_runner: str = "off"             # "local" = build uploaded React + Vite SOURCE in the worker (dev / trusted tenants; see core/website_sandbox.py)
    website_verify_allow_private: bool = False    # let the verify probe reach private / loopback addresses (development only)
    # Medverse marketing (landing) site - served by core/marketing_site.py. OFF unless MARKETING_HOSTS / MARKETING_GUEST_ROOT_HOSTS is set.
    marketing_hosts: tuple = ()                   # a dedicated marketing host (all paths); not needed for the app.<domain> setup; empty = off
    marketing_dist: str = ""                      # folder of the built landing site; empty = <repo>/website/dist
    marketing_guest_root_hosts: tuple = ()        # hosts where "/" shows the landing page to visitors WITHOUT a login session (e.g. localhost); logged-in users still get the app

    @property
    def is_desktop(self) -> bool:
        return runtime.is_desktop(self.deploy_mode)


def _vendor_env(mode: str, name: str, default: str = "") -> str:
    """Vendor credentials (Gemini, Resend, WhatsApp) are read ONLY in cloud mode. In every desktop mode this returns the default WITHOUT looking
    at the environment, so a stray key in the PC's environment or in medverse.env can never enable a direct vendor call (S3d, TEST G-12)."""
    if runtime.is_desktop(mode):
        return default
    return os.environ.get(name, default).strip()


def _csv(name: str, default: tuple) -> tuple:
    raw = os.environ.get(name, "")
    items = tuple(x.strip().lower() for x in raw.split(",") if x.strip())
    return items or default


def _load() -> Settings:
    # APP_ENV is the new name; FLASK_ENV is still honoured so the old .env keeps working.
    env = os.environ.get("APP_ENV", os.environ.get("FLASK_ENV", "production")).lower()
    if env not in ("development", "production", "testing"):
        env = "production"   # same fallback as the Flask config_by_name.get(...)
    testing = env == "testing"
    debug = env in ("development", "testing")
    mode = runtime.parse_mode(os.environ.get("DEPLOY_MODE"))
    # Storefront base domain: explicit env wins; development / testing default to the free wildcard lvh.me; production has NO default.
    base_domain = os.environ.get("STOREFRONT_BASE_DOMAIN", "").strip().lower().strip(".")
    if not base_domain and debug:
        base_domain = "lvh.me"
    return Settings(
        env=env,
        debug=debug,
        testing=testing,
        secret_key=os.environ["SECRET_KEY"],
        database_url=_normalize_db_url(os.environ["DATABASE_URL"]),
        db_pool_size=int(os.environ.get("DB_POOL_SIZE", "5")),
        db_max_overflow=int(os.environ.get("DB_MAX_OVERFLOW", "10")),
        cookie_secure=runtime.cookie_secure_for(mode, debug),
        deploy_mode=mode,
        hsts_enabled=runtime.hsts_for(mode, debug),
        ratelimit_storage_url=os.environ.get("REDIS_URL", "memory://"),
        allow_memory_ratelimit=os.environ.get("ALLOW_MEMORY_RATELIMIT", "").lower() == "true",
        ratelimit_enabled=not testing,
        csrf_enabled=not testing,
        sentry_dsn=os.environ.get("SENTRY_DSN", ""),
        sentry_environment=os.environ.get("SENTRY_ENVIRONMENT", "production"),
        sentry_traces_sample_rate=float(os.environ.get("SENTRY_TRACES_SAMPLE_RATE", "0.0")),
        gemini_api_key=_vendor_env(mode, "GEMINI_API_KEY"),
        gemini_model=os.environ.get("GEMINI_MODEL", "").strip() or "gemini-3.8-flash",
        gemini_timeout_seconds=int(os.environ.get("GEMINI_TIMEOUT_SECONDS", "90")),
        gemini_models=os.environ.get("GEMINI_MODELS", "").strip(),
        gemini_fallback_models=os.environ.get("GEMINI_FALLBACK_MODELS", "gemini-3.6-flash").strip(),
        gemini_thinking=os.environ.get("GEMINI_THINKING", "").strip().lower() or "default",
        gemini_max_output_tokens=int(os.environ.get("GEMINI_MAX_OUTPUT_TOKENS", "32768")),
        whatsapp_verify_token=_vendor_env(mode, "WHATSAPP_VERIFY_TOKEN"),
        whatsapp_app_secret=_vendor_env(mode, "WHATSAPP_APP_SECRET"),
        whatsapp_graph_version=os.environ.get("WHATSAPP_GRAPH_VERSION", "").strip() or "v23.0",
        whatsapp_token_key=_vendor_env(mode, "WHATSAPP_TOKEN_KEY"),
        whatsapp_dry_run=os.environ.get("WHATSAPP_DRY_RUN", "").strip().lower() in ("1", "true", "yes"),
        whatsapp_timeout_seconds=int(os.environ.get("WHATSAPP_TIMEOUT_SECONDS", "10")),
        whatsapp_default_country_code="".join(ch for ch in os.environ.get("WHATSAPP_DEFAULT_COUNTRY_CODE", "") if ch.isdigit()) or "91",
        storefront_base_domain=base_domain,
        storefront_public_scheme=os.environ.get("STOREFRONT_PUBLIC_SCHEME", "").strip().lower() or ("http" if debug else "https"),
        storefront_public_port=os.environ.get("STOREFRONT_PUBLIC_PORT", "").strip() or ("5173" if debug and not testing else ""),
        storefront_reserved_labels=_csv("STOREFRONT_RESERVED_LABELS", Settings.storefront_reserved_labels),
        storefront_trust_forwarded_host=os.environ.get("STOREFRONT_TRUST_FORWARDED_HOST", "").strip().lower() in ("1", "true", "yes"),
        storefront_trusted_proxies=_csv("STOREFRONT_TRUSTED_PROXIES", Settings.storefront_trusted_proxies),
        email_enabled=os.environ.get("EMAIL_ENABLED", "").strip().lower() in ("1", "true", "yes"),
        resend_api_key=_vendor_env(mode, "RESEND_API_KEY"),
        email_from_address=os.environ.get("EMAIL_FROM_ADDRESS", "").strip(),
        email_from_name=os.environ.get("EMAIL_FROM_NAME", "").strip(),
        email_reply_to=os.environ.get("EMAIL_REPLY_TO", "").strip(),
        email_test_recipients=tuple(a.strip().lower() for a in os.environ.get("EMAIL_TEST_RECIPIENTS", "").split(",") if a.strip()),
        email_dry_run=os.environ.get("EMAIL_DRY_RUN", "").strip().lower() in ("1", "true", "yes"),
        email_timeout_seconds=int(os.environ.get("EMAIL_TIMEOUT_SECONDS", "15")),
        email_send_interval_seconds=float(os.environ.get("EMAIL_SEND_INTERVAL_SECONDS", "0.6")),
        email_max_attempts=int(os.environ.get("EMAIL_MAX_ATTEMPTS", "4")),
        email_bulk_confirm_threshold=int(os.environ.get("EMAIL_BULK_CONFIRM_THRESHOLD", "25")),
        resend_webhook_secret=_vendor_env(mode, "RESEND_WEBHOOK_SECRET"),
        gateway_url=os.environ.get("MEDVERSE_GATEWAY_URL", "").strip().rstrip("/") if runtime.is_desktop(mode) else "",
        public_base_url=os.environ.get("PUBLIC_BASE_URL", "").strip().rstrip("/"),
        website_serving_enabled=os.environ.get("WEBSITE_SERVING_ENABLED", "").strip().lower() in ("1", "true", "yes"),
        website_max_served_bytes=int(float(os.environ.get("WEBSITE_MAX_SERVED_MB", "50")) * 1024 * 1024),
        website_host_cache_seconds=float(os.environ.get("WEBSITE_HOST_CACHE_SECONDS", "3")),
        website_verify_base_url=os.environ.get("WEBSITE_VERIFY_BASE_URL", "").strip().rstrip("/"),
        website_build_runner="local" if os.environ.get("WEBSITE_BUILD_RUNNER", "").strip().lower() == "local" else "off",
        marketing_hosts=_csv("MARKETING_HOSTS", ()),
        marketing_dist=os.environ.get("MARKETING_DIST", "").strip(),
        marketing_guest_root_hosts=_csv("MARKETING_GUEST_ROOT_HOSTS", ()),
        website_verify_allow_private=debug and os.environ.get("WEBSITE_VERIFY_ALLOW_PRIVATE", "").strip().lower() in ("1", "true", "yes"),
    )


settings = _load()
