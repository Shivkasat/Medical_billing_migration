"""
Per-tenant BUILD-TIME environment variables for React + Vite sites (Custom Website Manager).

Vite inlines every `VITE_*` variable into the browser bundle while it builds, so these values are PUBLIC the moment a site is built:
anyone can read them in the page's JavaScript. That is why:
  * only names that start with `VITE_` are accepted (Vite itself ignores the rest, and nothing else may reach the build);
  * names that look like secrets (SECRET, PASSWORD, PRIVATE, TOKEN, DATABASE ...) are refused, so a private key is not pasted by mistake;
  * values are short single-line text;
  * the variables of a client are used only for builds of THAT client and are passed only to the build step (never the dependency install);
  * a change does NOT touch a published site: the site must be built again (the overview marks builds made with older values as stale).
Backend secrets (database URL, session keys ...) are never offered to a build: the sandbox starts from a scrubbed environment.
"""
from __future__ import annotations

import hashlib
import json
import re

MAX_VARS = 30
MAX_VALUE = 500
NAME_RE = re.compile(r"^VITE_[A-Z][A-Z0-9_]{0,58}$")
SECRET_LOOKING = re.compile(r"SECRET|PASSWORD|PASSWD|PRIVATE|TOKEN|DATABASE|DB_URL|CREDENTIAL|SESSION|SIGNING|ENCRYPT", re.I)
_CTRL = re.compile(r"[\x00-\x1f\x7f]")

PUBLIC_NOTE = ("These variables are compiled into the website's JavaScript and are public once the site is built. Never put a secret, a private API key "
               "or a password here. Rebuild the site after changing them.")


class EnvError(ValueError):
    pass


def check_pair(name: str, value: str) -> tuple[str, str]:
    name = (name or "").strip()
    if not NAME_RE.match(name):
        raise EnvError(f"`{name[:40]}` is not allowed: names must be upper-case, start with VITE_ and use only letters, digits and underscores.")
    if SECRET_LOOKING.search(name):
        raise EnvError(f"`{name}` looks like a secret. Build variables are public in the browser; do not store secrets here.")
    value = "" if value is None else str(value)
    if len(value) > MAX_VALUE or _CTRL.search(value):
        raise EnvError(f"The value of `{name}` must be single-line text of at most {MAX_VALUE} characters.")
    return name, value


def clean_env(env: dict) -> dict:
    """Re-validate (the build runner never trusts what it is handed). Returns a new dict of valid pairs; raises EnvError on a bad one."""
    out = {}
    for k, v in env.items():
        k, v = check_pair(k, v)
        out[k] = v
    if len(out) > MAX_VARS:
        raise EnvError(f"At most {MAX_VARS} variables.")
    return out


def env_hash(env: dict) -> str:
    """Stable fingerprint of a variable set - recorded on every build, so the UI can tell that the live build predates a change."""
    return hashlib.sha256(json.dumps(sorted(env.items()), separators=(",", ":")).encode()).hexdigest()
