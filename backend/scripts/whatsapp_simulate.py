"""
Send a correctly SIGNED fake WhatsApp message to your running backend - tests the whole bot without Meta or a tunnel.

    cd backend
    python -m scripts.whatsapp_simulate --pnid 123456789012345 --text "dolo 650"
    python -m scripts.whatsapp_simulate --handshake            # the GET Meta does when you click "Verify and save"

Needs WHATSAPP_APP_SECRET (and WHATSAPP_VERIFY_TOKEN for --handshake) in backend/.env, the same values the server uses.
Run the server with WHATSAPP_DRY_RUN=true to see the reply in the server log instead of sending it to a real phone.
Writes nothing itself; it only calls POST /api/whatsapp/webhook like Meta would.
"""
import argparse
import hashlib
import hmac
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent.parent / ".env")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8000")
    ap.add_argument("--pnid", help="Phone Number ID of the shop's connection")
    ap.add_argument("--text", default="hi")
    ap.add_argument("--from", dest="sender", default="919999999999", help="customer's wa_id (digits)")
    ap.add_argument("--handshake", action="store_true")
    a = ap.parse_args()

    if a.handshake:
        q = urllib.parse.urlencode({"hub.mode": "subscribe", "hub.verify_token": os.environ.get("WHATSAPP_VERIFY_TOKEN", ""), "hub.challenge": "424242"})
        try:
            with urllib.request.urlopen(f"{a.url}/api/whatsapp/webhook?{q}") as r:
                print(r.status, r.read().decode(), "(expected: 200 424242)")
        except urllib.error.HTTPError as e:
            print(e.code, e.read().decode(), "(verify token wrong or not set on the server)")
        return 0

    secret = os.environ.get("WHATSAPP_APP_SECRET", "")
    if not secret or not a.pnid:
        print("Need WHATSAPP_APP_SECRET in backend/.env and --pnid")
        return 2
    msg = {"from": a.sender, "id": f"wamid.SIM{int(time.time() * 1000)}", "timestamp": str(int(time.time())), "type": "text", "text": {"body": a.text}}
    payload = {"object": "whatsapp_business_account", "entry": [{"id": "SIM", "changes": [{"field": "messages", "value": {
        "messaging_product": "whatsapp", "metadata": {"display_phone_number": "0", "phone_number_id": a.pnid},
        "contacts": [{"profile": {"name": "Simulated"}, "wa_id": a.sender}], "messages": [msg]}}]}]}
    raw = json.dumps(payload).encode()
    sig = "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    req = urllib.request.Request(f"{a.url}/api/whatsapp/webhook", data=raw, method="POST",
                                 headers={"Content-Type": "application/json", "X-Hub-Signature-256": sig})
    try:
        with urllib.request.urlopen(req) as r:
            print(r.status, r.read().decode(), "- now check Config > WhatsApp > Recent messages (or the server log in dry-run mode)")
    except urllib.error.HTTPError as e:
        print(e.code, e.read().decode())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
