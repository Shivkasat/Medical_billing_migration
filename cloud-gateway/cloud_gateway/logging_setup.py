"""Log hygiene: the gateway's own log lines never contain a secret by construction (only request id, tenant id, endpoint, status, timing,
byte counts, error code). This filter is the second wall: it blanks tokens, vendor keys and long base64 blobs in ANY record, including
third-party loggers, and the exact secret values this process holds.
"""
from __future__ import annotations

import logging
import re

_PATTERNS = [
    (re.compile(r"(?i)bearer\s+[A-Za-z0-9._~+/=-]{8,}"), "Bearer [redacted]"),
    (re.compile(r"\b[A-Za-z0-9_-]{16,}\.[A-Za-z0-9_-]{16,}\.[A-Za-z0-9_-]{16,}\b"), "[token]"),
    (re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b"), "[google-key]"),
    (re.compile(r"\bre_[A-Za-z0-9_]{16,}\b"), "[resend-key]"),
    (re.compile(r"\bEA[A-Za-z0-9]{30,}\b"), "[meta-token]"),
    (re.compile(r"[A-Za-z0-9+/]{200,}={0,2}"), "[blob]"),
]


class RedactFilter(logging.Filter):
    def __init__(self, secrets: list[str] | None = None):
        super().__init__()
        self.secrets = [s for s in (secrets or []) if len(s) >= 6]

    def scrub(self, text: str) -> str:
        for s in self.secrets:
            text = text.replace(s, "[redacted]")
        for pat, repl in _PATTERNS:
            text = pat.sub(repl, text)
        return text

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:
            message = str(record.msg)
        record.msg, record.args = self.scrub(message), None
        if record.exc_info:                                  # a traceback can carry request data: keep only the exception type
            record.exc_text = f"{record.exc_info[0].__name__ if record.exc_info[0] else 'Error'} (details withheld)"
            record.exc_info = None
        return True


def install(secrets: list[str]) -> RedactFilter:
    flt = RedactFilter(secrets)
    for name in ("", "cloud_gateway", "uvicorn", "uvicorn.error", "uvicorn.access", "sqlalchemy.engine"):
        lg = logging.getLogger(name)
        for h in lg.handlers:
            h.addFilter(flt)
        lg.addFilter(flt)
    root = logging.getLogger()
    if not root.handlers:
        h = logging.StreamHandler()
        h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        h.addFilter(flt)
        root.addHandler(h)
        root.setLevel(logging.INFO)
    return flt
