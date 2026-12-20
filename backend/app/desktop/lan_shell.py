"""The LAN client's setup window (S4b): a small local page inside the Medverse window, talking to Python through pywebview's js_api.
It shows up when no server is saved, when the saved one cannot be used (unreachable, certificate not trusted, versions differ) and lets the owner:
find the server (UDP discovery) or type its PC name, test it (name, version, shop id, compatibility), trust its certificate after comparing the
fingerprint, remember it, and open the server's own screen in the same window. While the server is unreachable it keeps retrying by itself with
back-off (5, 10, 20, 30 s). Nothing here stores a password, a customer or a bill; nothing queues work for later.
"""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Callable

from app.desktop import lan_client as lc

log = logging.getLogger("medverse.lanshell")


def _summary(p: lc.Probe) -> dict:
    i = p.identity or {}
    return {"ok": p.ok, "code": p.code, "message": p.message, "name": i.get("hostname"), "version": i.get("app_version"), "store_id": i.get("store_id"),
            "ips": i.get("ips") or [], "ca_sha256": (i.get("tls") or {}).get("ca_sha256")}


from app.desktop.launcher import GoogleConsentBrowser


class ShellApi(GoogleConsentBrowser):
    """Every method returns a plain dict and never raises: the page only has to show `message`."""

    def __init__(self, base: Path, *, prefill: str = "", status: lc.Probe | None = None, probe=lc.probe, fetch_ca=lc.fetch_ca, trust=lc.trust_ca,
                 find=lc.discover_servers, open_url: Callable[[str], None] | None = None):
        self.base, self.prefill, self.status_probe = base, prefill, status
        self._probe, self._fetch_ca, self._trust, self._find, self._open = probe, fetch_ca, trust, find, open_url

    def start(self) -> dict:
        s = self.status_probe
        return {"prefill": self.prefill.replace("https://", "") if self.prefill else "", "code": s.code if s else "", "message": s.message if s else ""}

    def discover(self) -> dict:
        try:
            return {"ok": True, "servers": self._find()}
        except Exception:
            log.warning("discovery failed")
            return {"ok": True, "servers": []}

    def test(self, address: str) -> dict:
        try:
            url = lc.normalize_address(address)
        except lc.AddressError as exc:
            return {"ok": False, "code": "bad_address", "message": str(exc)}
        out = _summary(self._probe(url, self.base))
        if out["code"] == "untrusted_certificate":
            try:
                _pem, full = self._fetch_ca(url)
                out["fingerprint"] = " ".join(full[i:i + 4] for i in range(0, len(full), 4))
            except lc.AddressError as exc:
                out["message"] = str(exc)
        return out

    def trust(self, address: str, typed_fingerprint: str) -> dict:
        try:
            url = lc.normalize_address(address)
            return _summary(self._trust(url, typed_fingerprint, self.base))
        except lc.AddressError as exc:
            return {"ok": False, "code": "bad_address", "message": str(exc)}

    def save_and_open(self, address: str) -> dict:
        try:
            url = lc.normalize_address(address)
        except lc.AddressError as exc:
            return {"ok": False, "code": "bad_address", "message": str(exc)}
        p = self._probe(url, self.base)
        if not p.ok:
            return _summary(p)
        try:
            lc.save_server(url, self.base)
            if self._open:
                self._open(url)
        except (OSError, RuntimeError):
            return {"ok": False, "code": "save_failed", "message": "The server address could not be saved or opened. Check folder permissions and retry."}
        return {"ok": True, "code": "ok", "message": "Saved.", "url": url}


def open_shell(base: Path, *, prefill: str, status: lc.Probe | None, title: str = "Medverse") -> None:
    """Blocks until the window is closed. Raises when pywebview / WebView2 is missing (the launcher then falls back to a message)."""
    import webview  # type: ignore[import-not-found]

    holder: dict = {}
    def show_app(url):
        holder["w"].resize(1280, 800)
        holder["w"].load_url(url)
    api = ShellApi(base, prefill=prefill, status=status, open_url=show_app)
    holder["w"] = webview.create_window(title, html=SHELL_HTML, js_api=api, width=760, height=620, min_size=(560, 480))
    webview.settings["ALLOW_DOWNLOADS"] = True
    webview.start(gui="edgechromium", private_mode=False, storage_path=str(base / "webview"))


SHELL_HTML = """<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Medverse</title>
<style>
body{font:15px/1.45 Segoe UI,system-ui,sans-serif;margin:0;background:#f4f6f9;color:#1d2733}
main{max-width:640px;margin:28px auto;padding:0 20px}
h1{font-size:22px;margin:0 0 4px}p.sub{margin:0 0 18px;color:#4a5a6a}
.card{background:#fff;border:1px solid #d9e0e8;border-radius:10px;padding:16px;margin-bottom:14px}
label{display:block;font-weight:600;margin-bottom:6px}
input{width:100%;box-sizing:border-box;padding:9px 10px;border:1px solid #b9c4d0;border-radius:6px;font-size:15px}
button{padding:9px 14px;border:0;border-radius:6px;background:#1f6feb;color:#fff;font-size:15px;cursor:pointer;margin:8px 8px 0 0}
button.alt{background:#e7ecf2;color:#1d2733}button:disabled{opacity:.5;cursor:default}
.msg{margin-top:10px;padding:9px 11px;border-radius:6px;background:#eef3f9}.msg.bad{background:#fdecec;color:#8a1c1c}.msg.good{background:#e7f6ec;color:#17602e}
.srv{padding:8px 0;border-top:1px solid #edf0f4;display:flex;justify-content:space-between;align-items:center}.srv:first-child{border-top:0}
code{background:#eef3f9;padding:2px 5px;border-radius:4px;font-size:14px}
</style></head><body><main>
<h1>Connect to your Medverse server</h1>
<p class="sub">This PC shows the screens of the shop's server PC. Nothing is stored on this PC except the server's address.</p>
<div id="status" class="msg" style="display:none"></div>
<div class="card"><label for="addr">Server PC name or address</label>
<input id="addr" placeholder="for example SHOP-PC or 192.168.1.20" autocomplete="off">
<button id="test">Test connection</button><button id="find" class="alt">Search the network</button>
<div id="found"></div><div id="result" class="msg" style="display:none"></div></div>
<div id="trust" class="card" style="display:none"><b>Trust this server</b>
<p>This PC does not know the server's certificate yet. On the <b>server PC</b> open <code>Medverse &gt; LAN server details</code> (or the address
<code>https://localhost:8443/api/lan/identity</code>) and read the certificate fingerprint. It must start like this:</p>
<p><code id="fp"></code></p><label for="typed">Type the first 20 characters from the server PC</label><input id="typed" autocomplete="off">
<button id="trustbtn">Trust and continue</button></div>
<div id="open" class="card" style="display:none"><div id="info"></div><button id="openbtn">Open Medverse</button></div>
</main><script>
const $=id=>document.getElementById(id);let backoff=[5,10,20,30],tries=0,timer=null,ok=null;
function show(el,text,cls){el.style.display='block';el.className='msg '+(cls||'');el.textContent=text}
function api(){return window.pywebview&&window.pywebview.api}
async function test(){const a=$('addr').value;clearTimeout(timer);show($('result'),'Testing...');const r=await api().test(a);$('trust').style.display='none';$('open').style.display='none';ok=null;
 if(r.ok){show($('result'),'Found '+(r.name||'server')+' (Medverse '+(r.version||'?')+', shop '+(r.store_id||'?')+'). Compatible.','good');ok=a;$('info').textContent='Server '+(r.name||'')+' is ready.';$('open').style.display='block'}
 else{show($('result'),r.message,'bad');if(r.code==='untrusted_certificate'){$('fp').textContent=r.fingerprint||'';$('trust').style.display='block'}
  if(r.code==='unreachable'&&a){const s=backoff[Math.min(tries++,backoff.length-1)];$('result').textContent+=' Trying again in '+s+' seconds.';timer=setTimeout(test,s*1000)}}}
$('test').onclick=()=>{tries=0;test()};
$('find').onclick=async()=>{show($('result'),'Searching...');const r=await api().discover();$('found').innerHTML='';
 if(!r.servers.length){show($('result'),'No server answered. Type the server PC name instead (some Wi-Fi routers block the search).','bad');return}
 $('result').style.display='none';r.servers.forEach(s=>{const d=document.createElement('div');d.className='srv';d.textContent=s.name+' ('+(s.ips[0]||s.address)+')';
 const b=document.createElement('button');b.textContent='Use';b.className='alt';b.onclick=()=>{$('addr').value=s.address;test()};d.appendChild(b);$('found').appendChild(d)})};
$('trustbtn').onclick=async()=>{const r=await api().trust($('addr').value,$('typed').value);if(r.ok){test()}else show($('result'),r.message,'bad')};
$('openbtn').onclick=async()=>{const r=await api().save_and_open($('addr').value);if(!r.ok)show($('result'),r.message,'bad')};
window.addEventListener('pywebviewready',async()=>{const s=await api().start();if(s.prefill){$('addr').value=s.prefill;if(s.message)show($('status'),s.message,'bad');test()}});
</script></body></html>
"""
