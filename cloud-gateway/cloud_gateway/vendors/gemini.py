"""Bill scan through Gemini. The prompt, schema and model list are ours (gemini_prompt.py); the caller sends only a photo.

The answer is the RAW parsed JSON of the model; cleaning (`normalize_scan`) stays in the desktop code, exactly as in the cloud product.
The Gemini key travels in the `x-goog-api-key` header, never in a URL, and Gemini's own error text is never forwarded or logged.
"""
from __future__ import annotations

import base64
import json
import re
import time
from typing import Any, Callable

from .. import errors as E
from ..config import Settings
from .base import HttpFn, NetworkError
from .gemini_prompt import MODEL_INFO, PROMPT, RESPONSE_SCHEMA, THINKING_CHOICES

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
RETRY_DELAYS = (2.0, 5.0)
RETRY_CODES = (429, 500, 502, 503, 504)
ALLOWED_MIME = ("image/jpeg", "image/png", "image/webp", "application/pdf")
MAX_IMAGE_BYTES = 8 * 1024 * 1024
MODEL_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


def allowed_models(s: Settings) -> list[str]:
    out = [s.gemini_model]
    for m in s.gemini_models or tuple(MODEL_INFO):
        if m not in out:
            out.append(m)
    return out


def decode_image(image_base64: str) -> bytes:
    raw = (image_base64 or "").strip()
    if raw.startswith("data:") and "," in raw:
        raw = raw.split(",", 1)[1]
    try:
        data = base64.b64decode(raw, validate=True)
    except (ValueError, TypeError):
        raise E.InvalidRequest("The photo is not valid base64.", details={"fields": ["image_base64"]}) from None
    if not data:
        raise E.InvalidRequest("The photo is empty.", details={"fields": ["image_base64"]})
    if len(data) > MAX_IMAGE_BYTES:
        raise E.PayloadTooLarge("The photo is larger than 8 MB.")
    return data


def _thinking_candidates(model: str, thinking: str) -> list:
    if thinking == "default":
        return [None]
    if "2.5" in model:
        budget = 0 if thinking == "minimal" else 1024
        if "pro" in model:
            budget = max(budget, 128)
        return [{"thinkingBudget": budget}, None]
    return [{"thinkingLevel": thinking}, {"thinkingLevel": thinking.upper()}, None]


def _cost_usd(model: str, usage: dict) -> float | None:
    info = MODEL_INFO.get(model)
    if not info or not usage:
        return None
    return round((usage.get("in", 0) * info[1] + (usage.get("out", 0) + usage.get("thinking", 0)) * info[2]) / 1e6, 5)


class GeminiScanner:
    def __init__(self, settings: Settings, http: HttpFn, sleep: Callable[[float], None] = time.sleep):
        self.s, self.http, self.sleep = settings, http, sleep
        self._think_ok: dict[tuple[str, str], int] = {}

    def configured(self) -> bool:
        return bool(self.s.gemini_api_key)

    def _post(self, model: str, payload: dict) -> bytes:
        data = json.dumps(payload).encode("utf-8")
        headers = {"Content-Type": "application/json", "x-goog-api-key": self.s.gemini_api_key}
        for attempt in range(len(RETRY_DELAYS) + 1):
            try:
                res = self.http("POST", GEMINI_URL.format(model=model), headers, data, self.s.gemini_timeout_seconds)
            except NetworkError:
                if attempt < len(RETRY_DELAYS):
                    self.sleep(RETRY_DELAYS[attempt])
                    continue
                raise E.VendorUnavailable("The bill reader could not be reached.") from None
            if 200 <= res.status < 300:
                return res.body
            if res.status in RETRY_CODES and attempt < len(RETRY_DELAYS):
                self.sleep(RETRY_DELAYS[attempt])
                continue
            if res.status == 429:
                raise E.VendorBusy("The bill reader is at its limit. Try again in a few minutes.", details={"http": 429})
            if res.status in (401, 403):
                raise E.VendorNotConfigured(details={"http": res.status})          # OUR key problem: the shop must not see details
            if res.status == 404:
                raise E.ModelUnavailable(details={"http": 404, "model": model})
            if res.status == 400:
                raise E.VendorRejected("The bill reader could not use this photo.", details={"http": 400})
            raise E.VendorUnavailable("The bill reader had a problem. Try again.", details={"http": res.status})
        raise E.VendorUnavailable()      # unreachable

    def _call(self, image: bytes, mime: str, model: str, thinking: str) -> tuple[dict, dict]:
        cands = _thinking_candidates(model, thinking)
        body = b""
        for ci in range(self._think_ok.get((model, thinking), 0), len(cands)):
            gen: dict[str, Any] = {"temperature": 0, "responseMimeType": "application/json", "responseSchema": RESPONSE_SCHEMA,
                                   "maxOutputTokens": self.s.gemini_max_output_tokens}
            if cands[ci] is not None:
                gen["thinkingConfig"] = cands[ci]
            payload = {"contents": [{"parts": [{"text": PROMPT},
                                               {"inline_data": {"mime_type": mime, "data": base64.b64encode(image).decode("ascii")}}]}],
                       "generationConfig": gen}
            try:
                body = self._post(model, payload)
                self._think_ok[(model, thinking)] = ci
                break
            except E.VendorRejected as exc:
                if exc.details.get("http") == 400 and cands[ci] is not None and ci < len(cands) - 1:
                    continue
                raise
        try:
            outer = json.loads(body.decode("utf-8"))
            cand = (outer.get("candidates") or [None])[0] or {}
            text = "".join(p.get("text", "") for p in (cand.get("content") or {}).get("parts", []))
            um = outer.get("usageMetadata") or {}
            usage = {"in": int(um.get("promptTokenCount") or 0), "out": int(um.get("candidatesTokenCount") or 0),
                     "thinking": int(um.get("thoughtsTokenCount") or 0), "total": int(um.get("totalTokenCount") or 0)}
        except (ValueError, AttributeError, TypeError):
            raise E.VendorUnavailable("The bill reader answered in an unexpected way. Try again.") from None
        if cand.get("finishReason") == "MAX_TOKENS":
            raise E.ScanTruncated()
        if not text.strip():
            raise E.ScanEmpty()
        t = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.IGNORECASE)
        try:
            data = json.loads(t)
        except ValueError:
            raise E.VendorUnavailable("The bill reader answered in an unexpected way. Try again.") from None
        if not isinstance(data, dict):
            raise E.VendorUnavailable("The bill reader answered in an unexpected way. Try again.")
        return data, usage

    def scan(self, image: bytes, mime: str, model: str | None, thinking: str | None) -> dict:
        if not self.configured():
            raise E.VendorNotConfigured()
        chosen = (model or "").strip() or self.s.gemini_model
        if not MODEL_RE.match(chosen) or chosen not in allowed_models(self.s):
            raise E.InvalidRequest("This model is not on the allowed list.", details={"fields": ["model"]})
        think = (thinking or "").strip().lower() or self.s.gemini_thinking
        if think not in THINKING_CHOICES:
            raise E.InvalidRequest("Thinking must be default, low or minimal.", details={"fields": ["thinking"]})
        chain = [chosen]
        if not (model or "").strip():
            chain += [m for m in self.s.gemini_fallback_models if m != chosen]
        first_err: E.ApiError | None = None
        for m in chain:
            t0 = time.monotonic()
            try:
                raw, usage = self._call(image, mime, m, think)
            except (E.VendorBusy, E.VendorUnavailable, E.ModelUnavailable) as exc:
                first_err = first_err or exc
                if m != chain[-1]:
                    continue
                raise first_err
            return {"raw": raw, "model": m, "thinking": think, "fallback_used": m != chosen, "seconds": round(time.monotonic() - t0, 1),
                    "usage": usage, "cost_usd": _cost_usd(m, usage)}
        raise first_err or E.VendorUnavailable()       # unreachable
