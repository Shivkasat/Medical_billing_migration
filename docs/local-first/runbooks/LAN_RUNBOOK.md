# LAN Server runbook (S4a): from a second PC to the server

Status: written in the sandbox; NOT yet followed on two real Windows PCs (Test 12 in PENDING_MANUAL_TESTS.md).
Words: **server PC** = the PC where Medverse was installed as "LAN Server". **second PC** = any other PC on the same shop network.

## 1. What the installer does on the server PC
1. Installs the Medverse service in `lan_server` mode. On its FIRST start the service creates the shop's own certificate authority and a server certificate in `C:\ProgramData\Medverse\config\tls\` (`ca.pem` public, `ca.key` and `server.key` secret, owner/service only).
2. Creates two Windows Firewall rules, inbound, **Private networks only**, **local subnet only**: TCP 8443 (the app) and UDP 8444 (finding the server). Removed again on uninstall.
3. PostgreSQL keeps listening on 127.0.0.1 only. It is never opened in the firewall.

## 2. Check the server PC (do this first)
1. Make sure the PC's network is **Private**. Windows 11: Settings > Network & internet > Wi-Fi (or Ethernet) > your network > Network profile type > **Private network**. Windows 10: Settings > Network & Internet > Wi-Fi (or Ethernet) > your network > Network profile > **Private**.
2. Open `https://localhost:8443/api/lan/identity` in the Medverse app window or a browser on the server PC. You should see JSON with `"mode":"lan_server"`, the PC name, its IP address(es) and a `tls.ca_sha256` value. **Write down the PC name and the first 8 characters of `ca_sha256`.**
3. Give the server PC a fixed address: in the shop's router, create a **DHCP reservation** for the server PC's MAC address (router menu: LAN > DHCP > Address reservation / Static lease). Reason: a DHCP address can change after a power cut. Medverse always prefers the PC NAME (`https://<pc-name>:8443`), which keeps working when the address changes, but a reservation avoids surprises.
4. Optional check from the server PC (administrator PowerShell): `medverse_service.exe tool firewall status` should show both rules `true` and no public network. `medverse_service.exe tool lan-check` must print `"ok": true` (PostgreSQL is not reachable on any LAN address of this PC).

## 3. Second PC, step by step (S4b will automate steps 2 and 3 in the client setup wizard)
1. On the second PC open a browser and go to `https://<pc-name>:8443/api/lan/identity`. The browser warns that the certificate is not trusted: expected, the PC does not know the shop's authority yet. **Do not click through for real use; continue to step 2.**
2. Download the authority certificate: `https://<pc-name>:8443/api/lan/ca.crt` (or copy `config\tls\ca.pem` from the server PC on a USB stick and rename it `medverse-lan-ca.crt`).
3. Check it is the right one: double-click the file > Details > Thumbprint algorithm sha256 (or run `certutil -hashfile medverse-lan-ca.crt SHA256` in a Command Prompt). It must start with the 8 characters you wrote down. If not, STOP: it is not your server's file.
4. Install it: as Administrator run `certutil -addstore -f Root medverse-lan-ca.crt` (or double-click > Install Certificate > Local Machine > "Place all certificates in the following store" > **Trusted Root Certification Authorities**). This is the step with the Windows security prompt.
5. Close and reopen the browser. `https://<pc-name>:8443/api/lan/identity` now opens with a padlock and no warning. Then open `https://<pc-name>:8443/` and sign in with a normal shop user.
6. If the PC name does not resolve, use the IP address shown in the identity page: `https://192.168.x.x:8443/`. (The certificate also lists the addresses it was issued for.)
7. Discovery test (optional, PowerShell on the second PC):
   `$u=New-Object Net.Sockets.UdpClient; $u.EnableBroadcast=$true; $b=[Text.Encoding]::ASCII.GetBytes('MEDVERSE-DISCOVER/1'); $u.Send($b,$b.Length,'255.255.255.255',8444)|Out-Null; $u.Client.ReceiveTimeout=3000; $e=New-Object Net.IPEndPoint([Net.IPAddress]::Any,0); [Text.Encoding]::UTF8.GetString($u.Receive([ref]$e))`
   It prints one JSON line with the PC name, port and versions. If it times out the router may block broadcast between Wi-Fi devices: type the PC name instead.

## 4. Owner: who is signed in
Signed in as the owner, call `GET /api/lan/sessions` (a React page for it comes with S4b): one row per PC/browser with user, device, address, last seen. `POST /api/lan/sessions/<id>/revoke` ends one; `POST /api/lan/sessions/logout-all` ends all except yours (`?include_me=true` ends yours too). An ended session is refused on its next request.

## 5. When things change
* **Server PC renamed:** the certificate authority only allows the old name. Run `medverse_service.exe tool lan-cert ensure --home C:\ProgramData\Medverse` (it makes a new authority) and repeat section 3 steps 2 to 5 on EVERY second PC.
* **Server PC address changed:** nothing to do on the clients; the service re-issues its certificate at the next start (the authority stays the same).
* **Certificate about to expire:** renewed automatically at the next start when fewer than 30 days remain (server certificate, valid 2 years; authority 10 years, renewed when fewer than 90 days remain).
* **Suspect the authority key was copied:** `medverse_service.exe tool lan-cert rotate --home ...`, restart the service, repeat section 3 on every second PC, and remove the old authority from each (certmgr.msc > Trusted Root > "Medverse LAN CA ...").

## 6. Output to paste back for S4a (Test 12)
Server PC: output of `identity` (section 2 step 2), `medverse_service.exe tool firewall status`, `lan-check`. Second PC: the browser padlock result, the thumbprint line, the discovery line, what happens when the server PC is switched to a Public network (the page must NOT open) and back to Private.

## 7. Second PC with the Medverse client (S4b): the connection window
Install `Medverse_Setup.exe` on the second PC and choose **LAN client** (it installs only the launcher: no database, no service). Opening Medverse then does this by itself:
1. **First time** (or when the saved server cannot be used) the **Connect to your Medverse server** window opens. Type the server PC's NAME (for example `SHOP-PC`) or press **Search the network** and **Use** the server that appears. Press **Test connection**: it shows the server's name, Medverse version and shop id, and says "Compatible" or tells you which PC to update.
2. If the window says the certificate is not trusted, a box appears with the server's certificate fingerprint. On the **server PC** open `https://localhost:8443/api/lan/identity`, find `ca_sha256`, and type its **first 12 characters** here. Only if they match is the certificate kept and added to this Windows user's trusted certificates (Windows asks you to confirm: answer **Yes**). If you cannot compare the fingerprint, STOP; do not trust it.
3. Press **Open Medverse**. The server's own screen opens in the same window and the address is remembered for the next start.
4. **While you work:** a coloured strip appears above the tabs when the connection changes. Yellow "reconnecting": billing and saving are paused. Red "cannot be reached": the same, check the server PC and the network. Red "the server was updated": press F5. Nothing is ever saved on this PC or kept for later; a paused save says "Nothing was saved".
5. **If the cable was unplugged during a save**, the screen says the bill may or may not have been saved. When the connection is back press **Save** once more: the same bill is sent with the same safety key, so the server creates it once. Check the bill list if in doubt.
6. To change the server later: delete `%LOCALAPPDATA%\Medverse\lan\lan_client.json` and open Medverse again (a "Change server" button comes with a later step).

## 8. After a power cut or a crash (what you will see)
* The server PC starts Medverse by itself when Windows starts (before anyone signs in). PostgreSQL first repairs itself from its log; on a slow disk this can take **a few minutes**, and the service waits for it (up to 15 minutes) instead of giving up. Client PCs show the yellow then red strip meanwhile.
* A bill that was being saved at the moment of the cut can be in one of two states, and the screen tells you which: **"Saved"** (nothing to do) or **"An earlier attempt with this key failed and its result is unknown. Check the bill list; if the bill is not there, press Save again as a new bill."** Open the bill list, look for the customer and time, and only press Save again when the bill is missing. Medverse never creates a second bill silently.
* Keep the server PC on a UPS (battery) if you can: it turns a power cut into a normal shutdown.

