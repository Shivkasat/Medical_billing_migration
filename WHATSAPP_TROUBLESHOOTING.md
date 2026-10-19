# WhatsApp bot: kya hua tha aur kaise theek hua (troubleshooting)

Test number (+1 555 674 4946) par bot pehli baar 2026-10-18 ko chala. Is document mein wo saari dikkatein hain jo aayi, unki wajah, aur fix, taaki agli baar seedha pata chale. Pehle "Roz ka checklist", phir "Log ki lines ka matlab", phir "Jo dikkatein aayi".

> Token ko kabhi chat, screenshot ya git mein mat daalo. Is setup mein ek baar token chat mein chala gaya tha; test token tha isliye bacha, asli token hota to naya banana padta.

---

## 1. Roz ka checklist (test ke dauran)

Bot chalne ke liye ye 6 cheezein ek saath sahi honi chahiye:

| # | Cheez | Kaise dekhein |
|---|---|---|
| 1 | Server chal raha hai | Window 1: `cd backend`, venv activate, `uvicorn app.main:app --port 8000` |
| 2 | Tunnel chal raha hai | Window 2: `& "C:\Program Files (x86)\cloudflared\cloudflared.exe" tunnel --url http://localhost:8000` |
| 3 | Meta mein Callback URL = **aaj ka tunnel link** + `/api/whatsapp/webhook` | Tunnel har baar naya link deta hai. Link badla to Meta (Step 2. Production setup → Configure Webhooks) mein badlo aur **Verify and save** |
| 4 | Access token valid hai | Test token **24 ghante** chalta hai. Roz naya Generate karo → Config → WhatsApp → Access token → Save |
| 5 | Bot is ON | Config → WhatsApp mein switch ON + Save |
| 6 | Inventory mein medicine hai, stock > 0 aur price daala hai | Warna reply "Not found" ya "Out of stock" aayega |

Tunnel check: browser mein `https://<tunnel>/healthz` kholo, `{"status":"ok"}` aana chahiye.

---

## 2. Log ki lines ka matlab (uvicorn window)

| Line | Matlab | Kya karein |
|---|---|---|
| `GET /api/whatsapp/webhook?hub.mode=subscribe... 200 OK` (Facebook IP se) | Meta ka verify pass hua | Kuch nahi |
| `POST /api/whatsapp/webhook ... 200 OK` | Meta ne event bheja aur signature sahi | Kuch nahi |
| `WHATSAPP INFO: webhook received for shop 1` | Message sahi dukaan tak pahuncha | Kuch nahi |
| `shop 1 \| from 91... \| 'dolo' -> answered` | Reply bhej diya | Phone dekho |
| `-> no_match` | Medicine nahi mili, "Not found" bheja | Naam / inventory check karo |
| `-> help` | "Hi", "help" jaisa message tha, madad ka text bheja | Kuch nahi |
| `-> error (Meta: Authentication Error (code 190))` | **Token expire / badal gaya** | Naya token Generate → Config mein Save (Dikkat 8) |
| `-> inactive (bot switched off)` | Bot is ON nahi hai | Switch ON + Save |
| `-> inactive (subscription expired / suspended)` | Dukaan ki subscription khatam | Subscription renew karo |
| `-> rate_limited` | Roz ki reply limit (default 200) ya ek customer ko 20/ghanta poori | Config mein limit badlo |
| `-> stale (message older than 1 hour)` | Message purana tha (Meta ne der se bheja) | Normal, naya bhejo |
| `webhook POST rejected: bad or missing signature` | `WHATSAPP_APP_SECRET` galat / `.env` badalke restart nahi kiya | `.env` theek karo, restart |
| `webhook for phone_number_id ... ignored: no shop has connected this number` | Is number ko kisi dukaan ne Config mein save nahi kiya | Config → WhatsApp mein Phone Number ID save karo |
| Koi `POST` line hi nahi | Meta server tak bhej hi nahi raha | Dikkat 6 aur 7 dekho |

Config → WhatsApp ke neeche **Recent messages** table mein bhi har message ka result likha hota hai.

---

## 3. Jo dikkatein aayi (us order mein jisme aayi)

### Dikkat 1: `ModuleNotFoundError: No module named 'cryptography'`
- Wajah: token encrypt karne ke liye `cryptography` library chahiye thi, par wo requirements mein nahi thi.
- Fix: `pip install cryptography`. Ab `requirements.txt` mein `cryptography>=42` hai.

### Dikkat 2: Config mein WhatsApp wala pill nahi dikha
- Wajah: screen `frontend/dist` (purana built frontend) se aati hai.
- Fix: `cd frontend`, `npm install`, `npm run build`, uvicorn restart, browser mein `Ctrl+Shift+R`.

### Dikkat 3: `cloudflared` "not recognized"
- Wajah: install ke baad purane PowerShell ko naya PATH nahi milta.
- Fix: naya PowerShell kholo, ya full path: `& "C:\Program Files (x86)\cloudflared\cloudflared.exe" tunnel --url http://localhost:8000`

### Dikkat 4: Tunnel link par `502 Bad gateway`
- Wajah: tunnel theek tha par uske peeche server (port 8000) chal nahi raha tha.
- Fix: pehle uvicorn chalao, phir tunnel / `/healthz` check.

### Dikkat 5: Config mein peela warning "platform webhook is not configured yet"
- Wajah: server ne `.env` se `WHATSAPP_VERIFY_TOKEN` / `WHATSAPP_APP_SECRET` nahi padhe. `.env` sirf server start par padhi jaati hai.
- Fix: `backend/.env` mein dono lines (bina quotes / space ke) daalo, **uvicorn restart karo**. Phir page refresh.

### Dikkat 6: Tunnel mar gaya ("This site can't be reached", DNS not found)
- Wajah: laptop ka internet gaya / sleep hua; cloudflared log mein `Unauthorized: Tunnel not found`. Free quick tunnel Cloudflare ne hata diya, wo link wapas nahi aata.
- Fix: cloudflared band karo (`Ctrl+C`), dobara chalao, **naya link** milega, Meta mein Callback URL badlo, Verify and save.
- Rok: testing ke dauran laptop ko sleep mat hone do. Pakka kaam ke liye Cloudflare named tunnel ya asli server use karo.

### Dikkat 7: Webhook link browser mein kholne par `{"success":false,"error":"Verification failed."}`
- Ye galti nahi hai. Browser verify token nahi bhejta isliye aisa aata hai. Isse ulta pata chalta hai ki tunnel, server aur route sahi hain.
- Meta ki asli verify request alag dikhti hai: `GET ...?hub.mode=subscribe&hub.verify_token=...` aur `200 OK`.

### Dikkat 8 (asli wajah): Meta ke dashboard par events dikhte the, par server ko kuch nahi milta tha
- Lakshan: Meta ke "Check test webhooks" table mein `messages` events aate rahe, par uvicorn mein koi `POST` nahi.
- Wajah: WhatsApp Business Account tumhare app **"Medical Billing"** se jura hi nahi tha. Check karne par `subscribed_apps` mein sirf **"WA DevX Webhook Events 1P App"** (Meta ka apna test-tool) tha. Events usi ko jaate the, aur wo unhe sirf dashboard par dikhata hai.
- Check:
  ```powershell
  $t = "TOKEN"
  curl.exe -s "https://graph.facebook.com/v25.0/1428944351951216/subscribed_apps" -H "Authorization: Bearer $t"
  ```
  List mein tumhara apna app dikhna chahiye.
- Fix (ek baar): 
  ```powershell
  curl.exe -s -X POST "https://graph.facebook.com/v25.0/1428944351951216/subscribed_apps" -H "Authorization: Bearer $t"
  ```
  Jawab `{"success":true}`. Isse tumhara app account se jud gaya aur messages server tak aane lage.
- Dhyan: `NEW_TOKEN` jaisa placeholder seedha mat likho, asli token do (nahi to `Cannot parse access token` / code 190 aata hai).
- Meta ke Configure Webhooks par orange warning ("unpublished app ke asli webhooks nahi aate") likha tha. **Test number par app publish kiye bina bhi asli messages aaye**, to us warning ki wajah se rok nahi thi. Production (asli customers) ke liye alag baat hai, wahan Meta ki shartein dekhni padengi.

### Dikkat 9: `Meta: Authentication Error (code 190)` jab bot reply bhejta tha
- Lakshan: message aata tha (`webhook received`), par reply nahi jata tha.
- Wajah: app mein save kiya hua token expire ho gaya tha ya naya Generate karte hi purana bekaar ho gaya.
- Fix: Meta par **Generate token** → Config → WhatsApp → Access token mein paste → **Save** → `Token ending` ke 4 characters badle dikhne chahiye.
- Test token 24 ghante mein expire hota hai. Real shops ke liye permanent System User token (ya Embedded Signup) chahiye.

### Dikkat 10: Meta ke Test button se `account_alerts` bheja, bot ne kuch nahi kiya
- Normal hai. Bot sirf `messages` field ke events par kaam karta hai. Test karne ho to `messages` row ka Test dabao (wo nakli sample hai, reply nahi aata).

### Dikkat 11: "Send via bot" dabaya par "customer has not messaged in the last 24 hours" aaya
- Normal hai, galti nahi. Meta bina template ke sirf unhe free-form message bhejne deta hai jinhone pichle 24 ghante mein shop ke WhatsApp number ko khud message kiya ho.
- Fix: invoice par **WhatsApp** button (apna chat khulta hai, Send aap dabate ho). Test number par customer ka number Meta ki Recipient list mein bhi hona chahiye.
- Dusre messages: `not connected` (Config > WhatsApp mein number save karo), `rate limit` (Config mein daily limit badhao), Meta ka `code 190` (token badlo, Dikkat 9).

---

## 4. Zaruri IDs (secret nahi, par token / app secret kabhi mat likhna)

- Test number: +1 (555) 674-4946
- Phone Number ID: `1365897156608544`
- WhatsApp Business Account ID: `1428944351951216`
- Webhook path: `/api/whatsapp/webhook`
- Graph API version: `v25.0` (`WHATSAPP_GRAPH_VERSION` in `backend/.env`)
- Verify token: jo `backend/.env` mein `WHATSAPP_VERIFY_TOKEN` hai (wahi Meta mein)

## 5. Ek nazar mein: message ka raasta

```
Phone -> Meta -> (WABA tumhare app se jura hona chahiye = Dikkat 8)
      -> Callback URL (tunnel = Dikkat 6)
      -> uvicorn  (server chalu = Dikkat 4)
      -> signature check (APP_SECRET = Dikkat 5)
      -> dukaan ka inventory
      -> reply Meta ko (valid token = Dikkat 9) -> Phone
```

Jo bhi step tute, upar ki line ka log batata hai kahan atka.

## 6. Abhi baaki / yaad rakhne wali baatein

- Real shops ke liye: permanent token, apna WhatsApp number, Meta business verification, aur app Live karne ki shartein alag se dekhni hain.
- **Replies paid hain:** 1 Oct 2026 se har bot reply Meta par billed message hai (utility rate). India ka rate Meta ke rate card mein dekho. Config → WhatsApp mein "Max replies per 24 h" limit ye kharcha rokti hai.
- `whatsapp_messages` table mein customer ke number aur messages store hote hain; real use se pehle purane messages hatane ka rule banao.
