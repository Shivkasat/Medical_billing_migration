"""WhatsApp send through Meta's Cloud API with ONE platform token; the sender number is the store's own number when the operator mapped
one, else the platform number. The desktop sends a template KEY and the parameters, never a token, never a template name.

A business-initiated message (no customer message in the last 24 h) must be a pre-approved TEMPLATE. A free-form text is accepted only
when the caller says so, and Meta refuses it outside the 24 h window (mapped to whatsapp_window_closed).
"""
from __future__ import annotations

import json
import re
import uuid

from .. import errors as E
from ..config import Settings
from .base import HttpFn, NetworkError

GRAPH = "https://graph.facebook.com"
_TO_RE = re.compile(r"^\d{8,15}$")
MAX_TEXT = 4000
MAX_PARAM = 1000


def clean_param(v: object) -> str:
    # Meta refuses newlines, tabs and runs of 4+ spaces inside template parameters.
    s = re.sub(r"[\r\n\t]+", " ", str(v)).strip()
    return re.sub(r" {4,}", "   ", s)[:MAX_PARAM] or "-"


class WhatsAppSender:
    def __init__(self, settings: Settings, http: HttpFn):
        self.s, self.http = settings, http

    def configured(self, tenant_id: str) -> bool:
        return bool(self.s.whatsapp_token and self._sender(tenant_id))

    def _sender(self, tenant_id: str) -> str:
        return self.s.whatsapp_tenant_senders.get(tenant_id) or self.s.whatsapp_phone_number_id

    def send(self, tenant_id: str, req: dict) -> dict:
        to = str(req.get("to") or "")
        if not _TO_RE.match(to):
            raise E.InvalidRequest("The phone number must be digits with country code (8 to 15 digits).", details={"fields": ["to"]})
        kind = req.get("kind")
        if kind == "template":
            tpl = self.s.whatsapp_templates.get(str(req.get("template") or ""))
            if tpl is None:
                raise E.InvalidRequest("Unknown template.", details={"fields": ["template"]})
            params = req.get("params")
            if not (isinstance(params, list) and len(params) == tpl["params"]):
                raise E.InvalidRequest(f"This template needs exactly {tpl['params']} parameters.", details={"fields": ["params"]})
            body = {"messaging_product": "whatsapp", "recipient_type": "individual", "to": to, "type": "template",
                    "template": {"name": tpl["name"], "language": {"code": tpl["lang"]},
                                 "components": [{"type": "body", "parameters": [{"type": "text", "text": clean_param(p)} for p in params]}]}}
        elif kind == "text":
            text = str(req.get("text") or "")
            if not text.strip() or len(text) > MAX_TEXT:
                raise E.InvalidRequest("The text is empty or too long.", details={"fields": ["text"]})
            body = {"messaging_product": "whatsapp", "recipient_type": "individual", "to": to, "type": "text",
                    "text": {"preview_url": False, "body": text}}
        else:
            raise E.InvalidRequest("kind must be 'template' or 'text'.", details={"fields": ["kind"]})
        if self.s.whatsapp_dry_run:
            return {"status": "skipped", "reason": "dry_run", "message": "Dry run: nothing was sent."}
        sender = self._sender(tenant_id)
        if not (self.s.whatsapp_token and sender):
            raise E.VendorNotConfigured()
        url = f"{GRAPH}/{self.s.whatsapp_graph_version}/{sender}/messages"
        headers = {"Authorization": f"Bearer {self.s.whatsapp_token}", "Content-Type": "application/json"}
        try:
            res = self.http("POST", url, headers, json.dumps(body).encode("utf-8"), self.s.whatsapp_timeout_seconds)
        except NetworkError:
            raise E.VendorUnavailable("WhatsApp could not be reached.") from None
        if not 200 <= res.status < 300:
            raise self._map_error(res.status, res.body)
        try:
            msgs = json.loads(res.body.decode("utf-8")).get("messages") or []
            mid = (msgs[0].get("id") if msgs else None) or ""
        except (ValueError, AttributeError, IndexError):
            mid = ""
        return {"status": "sent", "id": mid or f"unknown-{uuid.uuid4().hex[:12]}"}

    @staticmethod
    def _map_error(status: int, raw: bytes) -> E.ApiError:
        code = 0
        try:
            code = int((json.loads(raw.decode("utf-8")).get("error") or {}).get("code") or 0)
        except (ValueError, AttributeError, TypeError):
            pass
        if code == 131047:
            return E.WhatsappWindowClosed(details={"http": status})
        if code in (131026, 131030, 131021, 131051):
            return E.RecipientUnreachable(details={"http": status})
        if code in (132000, 132001, 132005, 132007, 132012, 132015, 132016):
            return E.TemplateUnavailable(details={"http": status})
        if code in (130429, 131056, 80007, 4, 17, 613) or status == 429:
            return E.VendorBusy("WhatsApp is busy. Try again later.", details={"http": status})
        if code in (190, 10, 200) or status in (401, 403):
            return E.VendorNotConfigured(details={"http": status})
        if status >= 500:
            return E.VendorUnavailable("WhatsApp had a problem. Try again later.", details={"http": status})
        return E.VendorRejected("WhatsApp refused this message.", details={"http": status})
