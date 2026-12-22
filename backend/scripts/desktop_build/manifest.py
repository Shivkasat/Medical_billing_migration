"""
The ONE place that says what a desktop build contains and what it must never contain (owner rule D6, TEST_MATRIX X-8).

Nothing in here is shipped: this file lives in `scripts/`, outside the `app` package, because it names the very things the
build must not contain.
"""
from __future__ import annotations

NUITKA_VERSION = "4.2.2"          # PyPI release of 22 Sep 2026 (7 weeks old when pinned); 4.3.x is newer than 2 weeks only
BUILD_PYTHON = "3.12"             # interpreter used for the Windows build (64-bit python.org, installed for all users)
WINDOWS_COMPILER = "msvc"         # Visual Studio 2022 Build Tools (C++ workload); "mingw64" is the fallback (-Compiler)

# ── what is NOT in a desktop build ─────────────────────────────────────────────────────────────────────────────
# Super Admin, Sales Executive, Storefront / website builder, Custom Website Manager, marketing site, site gateway.
# Routers (also listed as cloud-only in main.py _ROUTERS) plus every core module only they use.
EXCLUDED_MODULES: tuple[str, ...] = (
    "app.routers.superadmin", "app.routers.superadmin_branches", "app.routers.sales_exec",
    "app.routers.storefront_admin", "app.routers.storefront_public", "app.routers.storefront_superadmin",
    "app.routers.website_manager", "app.routers.website_publish",
    "app.core.site_gateway", "app.core.marketing_site",
    "app.core.storefront_billing", "app.core.storefront_catalog", "app.core.storefront_host",
    "app.core.storefront_orders", "app.core.storefront_settings", "app.core.storefront_views",
    "app.core.storefront_whatsapp",
    "app.core.website_build", "app.core.website_env", "app.core.website_publish", "app.core.website_sandbox",
    "app.core.website_verify", "app.core.website_zip",
)

# A new module whose file name starts with one of these must be added to EXCLUDED_MODULES (a test enforces it).
EXCLUDED_NAME_PREFIXES: tuple[str, ...] = ("superadmin", "sales_exec", "storefront", "website", "site_gateway", "marketing_site")

# Whole functions removed from the STAGED copy (never from the repository): module -> function names.
# They are the Super Admin end of features whose router is not in the desktop build.
STRIPPED_FUNCTIONS: dict[str, tuple[str, ...]] = {
    "app/routers/auth.py": ("consume_support_token",),                    # GET /api/auth/support-handoff/{token} (Super Admin "login as shop")
    "app/core/deps.py": ("require_superadmin", "require_sales_exec"),      # Super Admin / Sales Exec request guards
    "app/core/auth.py": ("start_superadmin_session", "start_sales_session"),
}

# ── what a finished build must NOT contain (release check, bytes of every file) ───────────────────────────────
# Panel-only strings: module names, panel route paths (with a sub-path), the support-handoff route and its handler.
# The bare prefixes "/api/superadmin" and "/api/sales-exec" are NOT here: core/session.py keeps them as a cookie-routing
# constant (documented residual, see RESIDUAL_ALLOWED_FILES); a panel ROUTE always has something after the slash.
FORBIDDEN_STRINGS: tuple[str, ...] = (
    "app.routers.superadmin", "app.routers.sales_exec", "app.routers.storefront", "app.routers.website",
    "app.core.storefront", "app.core.website", "app.core.site_gateway", "app.core.marketing_site",
    "/api/superadmin/", "/api/sales-exec/", "/api/storefront/",
    "support-handoff", "consume_support_token", "CustomSiteGateway", "MarketingSiteGateway",
)

# File / folder name fragments (case-insensitive) that must not appear in a build folder (frontend chunks included).
FORBIDDEN_PATH_FRAGMENTS: tuple[str, ...] = (
    "superadmin", "super_admin", "sales-exec", "sales_exec", "salesexec", "storefront", "site_gateway", "marketing_site",
    "website_manager", "website_publish", "website_build", "website_sandbox", "website_verify", "website_zip", "website_env",
)

# The Alembic chain is ONE chain for every mode (D6): its file names (0007_storefront.py ...) are allowed, nothing else is.
ALEMBIC_DATA_DIR = "alembic"
ALLOWED_SOURCE_FILES: tuple[str, ...] = ("alembic/env.py", "alembic/versions/")
ALLOWED_PATH_PREFIXES: tuple[str, ...] = ("alembic/versions/",)

FORBIDDEN_FILE_NAMES: tuple[str, ...] = (".env", "secret.key", "db.key", "pg_admin.key", "id_rsa", "id_ed25519", ".gitignore", ".git")
FORBIDDEN_SUFFIXES: tuple[str, ...] = (".map", ".pem", ".key", ".pfx", ".p12", ".jks", ".pyc", ".pyo", ".env", ".sqlite", ".sqlite3", ".tsx", ".jsx")
FORBIDDEN_DIR_NAMES: tuple[str, ...] = ("__pycache__", "tests", ".git", ".github", "node_modules")

# Patterns that look like a secret inside any file (regular expressions on bytes).
SECRET_PATTERNS: dict[str, str] = {
    # Cryptography embeds the OpenSSH header as a string constant. A PEM block adds a line break after it.
    "private key block": r"-----BEGIN (?:(?:RSA |EC |DSA |ENCRYPTED |PGP )?PRIVATE KEY|OPENSSH PRIVATE KEY-----(?:\r?\n|(?:\\r)?\\n))",
    "AWS access key id": r"AKIA[0-9A-Z]{16}",
    "Google API key": r"AIza[0-9A-Za-z_\-]{35}",
    "Anthropic API key": r"sk-ant-[A-Za-z0-9_\-]{20,}",
    "Slack token": r"xox[abprs]-[A-Za-z0-9\-]{10,}",
    "GitHub token": r"gh[pousr]_[A-Za-z0-9]{36,}",
}

# Residual references that stay in a desktop build ON PURPOSE (D6: tables and models stay, one schema), per staged file.
# A reference in any other staged file makes the stage check fail, so growth is noticed. Bare words, case-insensitive.
RESIDUAL_TOKENS: tuple[str, ...] = ("superadmin", "super_admin", "sales_exec", "sales-exec", "salesexec", "storefront", "website")
RESIDUAL_ALLOWED_FILES: dict[str, str] = {
    "app/config.py": "settings read from the environment (storefront / website / marketing options); no code behind them in a desktop build",
    "app/runtime.py": "DESKTOP_BLOCKED_SPA_PREFIXES: the defensive 404 for /superadmin and /sales pages",
    "app/core/session.py": "cookie-routing constants for the three portals (bare prefixes, no route)",
    "app/core/auth.py": "PORTAL_SUPERADMIN / PORTAL_SALES labels in the session tag",
    "app/core/deps.py": "model imports (SuperAdmin, SalesExecutive) left over after the guards are stripped",
    "app/core/provisioning.py": "sales_executive_id column of Client (model field, stays)",
    "app/core/audit.py": "support-mode label read from a session key; never set in a desktop install",
    "app/routers/auth.py": "logout reads the support-mode session keys (never set on a desktop)",
    "app/routers/categories.py": "category flag 'show on website' (model field, stays)",
}
RESIDUAL_ALLOWED_PREFIXES: tuple[str, ...] = ("app/models/", "app/desktop/")   # models of the cloud-only tables stay (D6)

# ── the frontend bundle (S2e, X-8 frontend part) ────────────────────────────────────────────────────────────────
# Built by `npm run build:desktop` (vite --mode desktop) into frontend/dist-desktop and copied to <dist>/frontend by build_desktop.ps1.
FRONTEND_BUILD_DIR = "dist-desktop"
FRONTEND_EDITION_META = '<meta name="medverse-edition" content="desktop">'   # injected by vite.config.ts; a cloud bundle has none

# Chunk names are the source file names plus a hash (SaClientsPage-ab12cd34.js), so the generic path fragments above do not catch
# `SaClientsPage` or `SalesApp`. These patterns match the STEM (name without hash) of every file of src/superadmin, src/sales,
# src/storefront and the website-builder panes of src/pages. A test lists those source folders and fails when a stem is not matched.
FRONTEND_PANEL_STEM_PATTERNS: tuple[str, ...] = (
    r"Sa[A-Z]\w*", r"sa[A-Z]\w*", r"SuperAdmin\w*",
    r"Sales(?:App|Auth|ClientDetailPage|ClientFormPage|CommissionPage|CredentialsPage|DashboardPage|LoginPage)", r"sales(?:Hooks|Types)",
    r"Storefront\w*", r"storeApi", r"storefront",
    r"Website\w*",
)
# The frontend has NO residual (no session.py): even the bare prefixes are forbidden there. Added to FORBIDDEN_STRINGS for bundle files.
FRONTEND_FORBIDDEN_STRINGS: tuple[str, ...] = (
    "/api/superadmin", "/api/sales-exec", "/api/storefront", "/superadmin/", "support-return", "host-kind",
)
FRONTEND_FORBIDDEN_SUFFIXES: tuple[str, ...] = (".ts", ".mts", ".cts", ".scss", ".less")
FRONTEND_FORBIDDEN_FILE_NAMES: tuple[str, ...] = ("package.json", "package-lock.json", "tsconfig.json", "vite.config.ts")
FRONTEND_MIN_MINIFIED_BYTES = 4096        # a .js file at least this big must look minified ...
FRONTEND_MIN_AVG_LINE = 200               # ... average line length at least this (real output: 700 to 20000; unminified code: about 30)

# ── Nuitka ───────────────────────────────────────────────────────────────────────────────────────────────────────
TARGETS: dict[str, dict] = {
    "service": {
        "entry": "entry_service.py", "exe": "medverse_service", "console": "force",
        "product": "Medverse service",
        "packages": ["app", "uvicorn", "sqlalchemy.dialects.postgresql", "psycopg2", "alembic", "slowapi", "limits",
                     "bcrypt", "cryptography", "reportlab", "tzdata", "itsdangerous", "pydantic"],
        "modules": ["sqlalchemy.dialects.postgresql.psycopg2", "h11", "httptools", "websockets", "zoneinfo"],
        "package_data": ["reportlab", "tzdata", "limits"],
        "data_dirs": [("alembic", "alembic")],
        "nofollow": ["sentry_sdk", "redis", "pytest", "unittest", "setuptools", "IPython"],
    },
    "launcher": {
        "entry": "entry_launcher.py", "exe": "medverse_launcher", "console": "disable",
        "product": "Medverse",
        # Nuitka's pywebview plugin selects the platform modules for the target Windows build.
        "packages": ["app.desktop", "app.runtime", "app.frozen"],
        "modules": ["app", "app.version"],
        "package_data": ["webview"],
        "data_dirs": [],
        "nofollow": ["sqlalchemy", "psycopg2", "alembic", "fastapi", "uvicorn", "pytest", "unittest", "setuptools", "app.main",
                     "app.desktop.supervisor", "app.desktop.pg_manager", "app.desktop.migrate", "app.desktop.backup", "app.desktop.cli"],
    },
    # S6c: the updater (D20 A: a separate program, standard library + cryptography). Its source is updater/medverse_updater, copied into the stage
    # next to app/. It must never carry the backend, a database driver or any part of the release tool's signing code.
    "updater": {
        "entry": "entry_updater.py", "exe": "medverse_updater", "console": "force",
        "product": "Medverse updater",
        "packages": ["medverse_updater", "cryptography"],
        "modules": [],
        "package_data": [],
        "data_dirs": [],
        "nofollow": ["app", "sqlalchemy", "psycopg2", "alembic", "fastapi", "uvicorn", "starlette", "pydantic", "slowapi", "reportlab", "webview",
                     "pytest", "unittest", "setuptools", "IPython"],
    },
}

# ── the updater build (S6c) ──────────────────────────────────────────────────────────────────────────────────────
UPDATER_PACKAGE = "medverse_updater"                      # folder name inside the stage; source: <repo>/updater/medverse_updater
UPDATER_SOURCE_REL = ("updater", "medverse_updater")
# Text that must not appear in the staged updater source nor in the compiled folder: the backend and database, and the signing side of the release tool
# (the updater holds only the PUBLIC update key; the private half and the code that uses it never leave the release PC).
UPDATER_FORBIDDEN_STRINGS: tuple[str, ...] = (
    "sqlalchemy", "psycopg2", "alembic", "fastapi", "uvicorn", "app.routers", "app.main", "app.core", "app.models",
    "medverse_release.signing", "MEDVERSE_UPDATE_SIGNING_KEY", "sign_payload", "generate_keypair", "MEDVERSE_SIGN_PASSWORD", "MEDVERSE_SIGN_PFX",
)
# OpenSSL and cryptography export this symbol even in a verification-only program.
UPDATER_SOURCE_ONLY_FORBIDDEN_STRINGS: tuple[str, ...] = ("load_private_key",)

ENTRY_SOURCES: dict[str, str] = {
    "entry_service.py": "import sys\nsys.dontwritebytecode = True\nfrom app.desktop.medverse_service import main\n\nif __name__ == \"__main__\":\n    sys.exit(main())\n",
    "entry_launcher.py": "import sys\nsys.dontwritebytecode = True\nfrom app.desktop.launcher import main\n\nif __name__ == \"__main__\":\n    sys.exit(main())\n",
    "entry_updater.py": "import sys\nsys.dontwritebytecode = True\nfrom medverse_updater.__main__ import main\n\nif __name__ == \"__main__\":\n    sys.exit(main())\n",
}
