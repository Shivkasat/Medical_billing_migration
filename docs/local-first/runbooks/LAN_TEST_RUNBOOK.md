# LAN physical test runbook (S4c): drills only you can do on real hardware

Status: written in the sandbox (15-16 Nov 2026). The software drills already ran on real PostgreSQL 16 on Linux (S4c in PROGRESS_HISTORY.md). What is left is
everything that needs real PCs, real cables, Wi-Fi and the Windows Firewall. Do Test 12 and Test 13 of PENDING_MANUAL_TESTS.md first (server install, second PC, certificate).

Words: **S** = the server PC (installed as LAN Server). **A, B** = client PCs (installed as LAN client). Each drill: do the steps, write the result in the
table at the bottom, and paste the table back. "SEE" = what must happen. If something else happens, STOP and paste what you saw; do not repeat it ten times.

## 0. Tools you need
* Notebook and a phone stopwatch. A router you can unplug and a PC you can pull the power cable from.
* On S, a way to count bills: open Medverse on S, Reports, or run in a Command Prompt on S:
  `"C:\Program Files\Medverse\service\medverse_service.exe" tool lan-check` (SEE `"ok": true`).
* Use ONE test product with plenty of stock (for example 500 strips) and a test customer name `LANTEST`, so every test bill is easy to find.

## 1. Setups (do each of 1a, 1b, 1c; the same bill test, see section 2)
| id | S | A | B | notes |
|---|---|---|---|---|
| 1a | Ethernet | Ethernet | Ethernet | all on the same router, same subnet |
| 1b | Wi-Fi | Wi-Fi | Wi-Fi | all on the SAME Wi-Fi name (not the guest network; many routers block PC-to-PC on guest Wi-Fi) |
| 1c | Ethernet | Ethernet | Wi-Fi | the mixed case shops really have |
For each: first open the connection window on A and B (Test 13 step 1) and press "Search the network". Write down whether the server was FOUND or you had to type the name.

## 2. The two-PC bill test (inside every setup)
1. A and B both signed in, both on the New Bill screen with the SAME product.
2. Count to 3 aloud together and press Save on both at the same moment. Repeat 20 times each (40 bills). Use quantity 1 and customer `LANTEST`.
3. SEE: no error message on either PC, 40 bills in the list, invoice numbers all different and in order (no repeats; gaps are not expected either), stock of the product down by exactly 40.
4. On A press Save TWICE quickly (double click) on one bill. SEE one bill, no error or a polite "still being processed" that clears by itself.
5. Write down: how long a Save takes (stopwatch, rough), any slow moment, anything odd.

## 3. Firewall and network profile (S only; B can stay switched off)
| drill | steps | SEE |
|---|---|---|
| 3a firewall rule present | on S: `medverse_service.exe tool firewall status` | both rules `true`, no Public network |
| 3b firewall OFF by hand | Windows Security > Firewall > Private network > turn OFF; A opens Medverse | still works (the rule was not needed); turn it back ON |
| 3c rule removed | `tool firewall remove`, then A tries to connect | A shows "cannot be reached" with the retry text; then `tool firewall add --port 8443`: A connects by itself within about 30 s |
| 3d WRONG profile | set S's network to **Public** (Settings > Network) | A cannot connect; on S `tool firewall status` prints the steps; set it back to Private and A connects again |
| 3e antivirus | if the shop PC has a third-party firewall or antivirus, repeat 3a and the bill test once | note the product name and whether it blocked anything |

## 4. Server shutdown and restart (S)
| drill | steps | SEE |
|---|---|---|
| 4a normal restart | A is working on a bill list. Restart S normally from the Start menu. | A shows the yellow then red strip, then recovers by itself 1 to 3 minutes after S is back at the Windows login (the service starts WITHOUT anyone signing in); sign-in on A still valid or asks to sign in; no bill lost or doubled |
| 4b stop only the service | on S: Services > Medverse > Stop, wait 1 minute, Start | strips as above; recovery within about 30 s after Start; `tool lan-check` ok |
| 4c POWER CUT | during a bill test (section 2, step 2) pull S's power cable. Plug it back, wait for Windows. | after boot Medverse comes back by itself; PostgreSQL may take 1 to 3 minutes to recover (the service waits, up to 15 minutes); A and B recover; bills: no duplicates (compare the bill list with what A and B showed as saved); the 1 or 2 bills that were "may or may not be saved" are resolved by looking at the list |
| 4d client power cut | pull the power of A in the middle of a Save | after A is back: look at the list on S: that bill is there once or not at all; never twice |

## 5. DHCP address change (S)
1. Write down S's IP (`ipconfig`). 2. In the router set S's address to a DIFFERENT free one, or release/renew the lease, restart S.
3. SEE on A and B: they reconnect by the PC NAME without anything typed (the certificate is re-issued for the new address at S's service start). If the client was set up with an IP address instead of the name, it will not find S: use the connection window (delete `%LOCALAPPDATA%\Medverse\lan\lan_client.json`) and type the NAME.
4. Then add a DHCP reservation for S (LAN_RUNBOOK section 2 step 3).

## 6. Results table (paste this back, filled in)
| drill | PC types / network | result (OK / what happened) | seconds to recover | bills shown saved | bills in list | duplicates | anything odd |
|---|---|---|---|---|---|---|---|
| 1a | | | | | | | |
| 1b | | | | | | | |
| 1c | | | | | | | |
| 3a..3e | | | | | | | |
| 4a | | | | | | | |
| 4b | | | | | | | |
| 4c | | | | | | | |
| 4d | | | | | | | |
| 5 | | | | | | | |

Also paste: the Windows version of S, A and B; router model; the file `C:\ProgramData\Medverse\logs\service.log` last 200 lines after drill 4c (it holds no passwords or customer data).
