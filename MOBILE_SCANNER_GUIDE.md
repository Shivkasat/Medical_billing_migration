# Mediverse – Mobile QR & Barcode Scanner Guide

## 1. Windows PowerShell Local IP & Wi-Fi/LAN Testing Guide

### Step 1: Identify Your Laptop's Local IPv4 Address
```powershell
ipconfig | Select-String -Pattern "IPv4"
# Note your Wi-Fi IPv4 address, e.g. 192.168.1.25
```

### Step 2: Allow Local Ports Through Windows Firewall (Admin PowerShell)
```powershell
New-NetFirewallRule -DisplayName "Mediverse Dev Backend 8000" -Direction Inbound -LocalPort 8000 -Protocol TCP -Action Allow -Profile Private
New-NetFirewallRule -DisplayName "Mediverse Mobile Frontend 5174" -Direction Inbound -LocalPort 5174 -Protocol TCP -Action Allow -Profile Private
```

### Step 3: Run Database Migration & Start Backend + Mobile-Friendly Frontend
```powershell
# Terminal 1 — Backend (from mobile-friendly-test/backend)
cd "c:\Billing Software Mediverese\mobile-friendly-test\backend"
.\venv\Scripts\python.exe -m alembic upgrade head
.\venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload

# Terminal 2 — Mobile-Friendly Frontend (from mobile-friendly-test/frontend)
cd "c:\Billing Software Mediverese\mobile-friendly-test\frontend"
npm run dev -- --host 0.0.0.0
```
Verify listening addresses:
```powershell
netstat -ano | Select-String ":8000|:5174"
```

### Step 4: HTTPS Camera Testing (Cloudflare Tunnel or LAN HTTPS)
Mobile browsers require a secure HTTPS context for live `getUserMedia()` camera access:
- **Development / Testing**: Run Cloudflare Tunnel against your Vite dev server (or built FastAPI server):
  ```powershell
  cloudflared tunnel --url http://localhost:5174
  ```
  In **Shop Settings → Mobile Scanner → Custom Pairing Server URL Override**, paste the `https://*.trycloudflare.com` URL so generated pairing QR codes point to the HTTPS tunnel!
- **Production Offline LAN Mode**: Use Mediverse's `DEPLOY_MODE=lan_server` local CA + TLS certificate (`app/desktop/lan_cert.py`). No external internet or Cloudflare Tunnel is required.
- **Plain HTTP Fallback**: On plain HTTP private IPs (`http://192.168.x.x:5174`), pairing, WebSocket sync, manual barcode entry, and **Scan from Photo / Image** work without HTTPS.

## 2. USB Type-C Mobile Scanner Setup (No Developer Mode / ADB)
- **Android**: Connect via a **USB data cable** (charging-only cables cannot carry network traffic). Enable **Settings → Network & internet → Hotspot & tethering → USB tethering**. Windows creates a local USB RNDIS adapter (no internet required). Select **USB Type-C Tethering** in the Connect Mobile Scanner modal.
- **iOS**: Connect via USB-C/Lightning cable, enable **Settings → Personal Hotspot → Allow Others to Join**, and tap **Trust** on the computer prompt.

## 3. Direct Mobile Billing
Log in to Mediverse on your smartphone at `/billing`, tap **📷 Camera** next to the Barcode Scanner field to scan medicines directly with the rear camera (supports GS1 DataMatrix, GS1-128, EAN-13, EAN-8, UPC-A, UPC-E, Code 128, Code 39, QR), adjust quantities/discounts/GST, and generate/share PDF invoices using the existing billing engine.

## 4. Security Architecture Summary
- **Scoped Scanner Tokens**: Paired devices receive an HMAC-signed `scanner_token` (stored as SHA-256 hash) scoped strictly to `/api/scanner/*` and `/ws/scanner/{session_id}`. Scanner-only devices cannot access financial reports, customer records, or admin settings.
- **Replay & Idempotency**: Every scan carries a unique `event_id` enforced by `uq_scanner_event_idempotency(session_id, event_id)` and `draft_token` validation prevents delayed scans from hitting a different bill.
- **QR Classification**: UPI payment QRs (`upi://`), arbitrary URLs (`http://`, `https://`), and pairing QRs are classified and rejected before billing lookup; Mediverse never auto-navigates to scanned URLs.
- **Multi-Tenant & Branch Isolation**: All lookups, stock checks, and device revocations are strictly scoped to `client_id` and `branch_id`.
