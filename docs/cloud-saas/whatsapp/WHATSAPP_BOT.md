# WhatsApp stock-enquiry bot

A customer messages a shop's WhatsApp Business number ("Dolo 650", "dolo 650, azithral 500", "crocin hai kya?"). The backend finds
the shop from the number, searches **that shop's** inventory and replies with In stock / Low stock / Out of stock and the price.
Enquiry only: no billing, no orders.

## How it works

```
Customer ─▶ WhatsApp ─▶ Meta ─▶ POST /api/whatsapp/webhook ─▶ (200 at once) ─▶ background task
                                   1. X-Hub-Signature-256 HMAC check (raw body, app secret)  → 403 if wrong
                                   2. metadata.phone_number_id ─▶ whatsapp_connections ─▶ client_id (the tenant)
                                   3. dedupe on message id (unique row, committed before replying)
                                   4. cost guards (daily cap, per-customer cap, shop on/off, subscription)
                                   5. TenantScope(client_id) search ─▶ reply via Graph API ─▶ logged
```

Files: `app/routers/whatsapp.py` (webhook + settings API), `app/core/whatsapp.py` (signature, token encryption, Graph calls),
`app/core/whatsapp_bot.py` (parsing, stock rules, reply text), `app/models/whatsapp.py`, migration `0006`,
`frontend/src/pages/WhatsAppPane.tsx` (Config → WhatsApp), `scripts/whatsapp_simulate.py`, `tests/test_whatsapp_bot.py`.

## Stock rules (read from this codebase)

* Base quantity is `products.stock_qty` (the figure billing itself checks).
* Units in **expired batches** are subtracted: `sellable = max(0, stock_qty − Σ qty_remaining where expiry < today)`.
  Billing does not look at expiry, so without this the bot would promise expired medicine.
* Price is `products.selling_price` (what a bill would charge). Duplicate medicine rows with the same name are merged.
* Exact quantities are hidden by default (shop setting "Show exact quantity").
* Matching: every typed word must appear in name/brand; handles `dolo650`, `Dolo-650`, filler words (English + Hinglish), up to 5
  medicines per message (one reply = one billed message), and "Did you mean…" for typos. LIKE wildcards are escaped.

## Things you must know before real shops

1. **Replies cost money since 1 Oct 2026.** Meta's own page says free-form replies inside the 24 h window, free until then, are charged
   per delivered message from 1 Oct 2026, at the same rate as utility messages in that country (no volume discount). The India rate is
   in Meta's rate card (WhatsApp Manager → Pricing); I could not read it. The bot therefore sends one reply per message, de-duplicates
   Meta retries, and has a per-shop "max replies per 24 h" cap. Each shop's own Meta account is billed, so each shop needs a payment method.
2. **Test number**: temporary token lasts ~24 h (re-paste it in Config → WhatsApp), only numbers you added as test recipients can chat with
   it. Production needs a System User permanent token or Embedded Signup (not built yet).
3. **Tokens** are stored encrypted (Fernet, key from `WHATSAPP_TOKEN_KEY` or `SECRET_KEY`). If you rotate that key, shops re-enter tokens.
4. A number can belong to one shop only, and saving a connection makes a live Graph API call with the token, so a shop cannot claim a
   Phone Number ID it does not own.
5. Subscription expired / suspended shops get no replies. Messages older than 1 hour (Meta retries after downtime) are not answered.
6. `whatsapp_messages` stores customers' numbers and texts. Add a retention rule (e.g. delete after 90 days) before going live.

## Local end-to-end test (free)

1. `backend/.env`: add `WHATSAPP_VERIFY_TOKEN=<any long random string>` and `WHATSAPP_APP_SECRET=<Meta app → App settings → Basic → App secret>`.
2. `cd backend && python -m alembic upgrade head` (creates 2 tables, touches nothing else) and `uvicorn app.main:app --reload --port 8000`.
3. Without Meta first: set `WHATSAPP_DRY_RUN=true`, restart, log in as a shop owner → **Config → WhatsApp**: enter the test **Phone Number ID**
   and token, switch the bot ON, Save. (Save calls Meta to check the token; needs internet.)
   Then `python -m scripts.whatsapp_simulate --pnid <PhoneNumberID> --text "dolo 650"`: the reply appears in the server log and under Recent messages.
4. With Meta: expose the server over HTTPS (free options: `cloudflared tunnel --url http://localhost:8000` or `ngrok http 8000`).
   Meta → your app → WhatsApp → Configuration → Callback URL `https://<tunnel>/api/whatsapp/webhook`, Verify token = your `WHATSAPP_VERIFY_TOKEN`
   → Verify and save → subscribe to the **messages** field. Remove `WHATSAPP_DRY_RUN`, restart, and message the test number from your own phone.
   (Test the handshake locally with `python -m scripts.whatsapp_simulate --handshake`.)

On the Meta test number the app worked while still unpublished (confirmed in testing). Before real customers of other businesses use it, check Meta's current rules for Live mode, business verification and a permanent token; those steps need the owner's decision.

## Sending a bill on WhatsApp (Billing / Sales > open invoice)

Two buttons on the invoice:
* **WhatsApp** (always worked): opens the staff's own WhatsApp with the bill text ready; staff presses Send. Free. A bare 10-digit number gets `91` in front (`WHATSAPP_DEFAULT_COUNTRY_CODE` for the server side).
* **Send via bot** (needs permission `billing.whatsapp_invoice` and a connected number): the server sends the bill from the shop's WhatsApp Business number.
  Meta allows a free-form message only within 24 hours of the CUSTOMER's own message to that number. If the customer has not messaged, nothing is sent and the screen says so (use the **WhatsApp** button).
  Reaching customers who never messaged needs an approved Meta *template*; that is not built (needs Meta approval, and templates are billed from the first message).
  Each bill sent counts against the shop's daily message limit and is a billed message (1,000 per number per month are free, then about 0.115 + GST in India). A double click sends once. Only "[Invoice no] amount" is logged, never the bill contents.

## Expiry list (Reports > Expiry)

The shop chooses the window (1 to 730 days, quick buttons 30/60/90/180/365 plus any number), the red/orange limits, one supplier or all, and whether to include already-expired batches. The choice is remembered in that browser and also drives the Dashboard "Expiring" card.
**By supplier** groups the batches into a return list per supplier: Copy list, WhatsApp (opens the pharmacist's own chat; free), CSV. Logging a real return is still one batch at a time through **Return** because it changes stock.

## Not built (deliberately)

Embedded Signup (shops connect themselves), permanent-token handling, templates / broadcasts, orders, billing from chat, voice notes, payments.
