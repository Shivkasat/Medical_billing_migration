"""Headless Chromium smoke test of the desktop bundle on a disposable single-PC service.

No installed shop, browser profile or Windows certificate store is used. This is
not a native WebView2, printer-driver or physical network-adapter acceptance test.
Run from backend: python -m scripts.validate_desktop_ui --work ... --pg-bin ... --chrome ...
"""
from __future__ import annotations
import argparse
import base64
from contextlib import ExitStack
import json
import os
import subprocess
import sys
import time
import urllib.request
import urllib.parse
from pathlib import Path

os.environ.update(APP_ENV="testing", DATABASE_URL="sqlite:///:memory:", SECRET_KEY="isolated-browser-qa-only")

import httpx
from websockets.sync.client import connect
from scripts.lan_load.harness import Install, BACKEND, PW


class Single(Install):
    @property
    def base_url(self):
        return f"http://127.0.0.1:{self.app_port}"

    def health(self, timeout=2):
        try:
            response = httpx.get(self.base_url + "/healthz", timeout=timeout)
            return response.status_code, response.json()
        except (httpx.HTTPError, ValueError):
            return None, None


class CDP:
    def __init__(self, socket):
        self.socket, self.seq, self.errors = socket, 0, []
        self.network_errors = []

    def call(self, method, params=None):
        self.seq += 1
        key = self.seq
        self.socket.send(json.dumps({"id": key, "method": method, "params": params or {}}))
        while True:
            message = json.loads(self.socket.recv(timeout=20))
            if message.get("method") == "Runtime.exceptionThrown":
                detail = message["params"]["exceptionDetails"]
                self.errors.append(detail.get("text", "JavaScript exception"))
            if message.get("method") == "Network.responseReceived":
                response = message["params"]["response"]
                path = urllib.parse.urlsplit(response.get("url", "")).path
                if path.startswith("/api/") and response.get("status", 0) >= 500:
                    self.network_errors.append({"path": path, "status": response["status"]})
            if message.get("id") == key:
                if "error" in message:
                    raise RuntimeError(str(message["error"]))
                return message.get("result", {})

    def evaluate(self, expression):
        result = self.call("Runtime.evaluate", {"expression": expression, "returnByValue": True, "awaitPromise": True})
        if result.get("exceptionDetails"):
            raise RuntimeError("Browser evaluation failed")
        return result.get("result", {}).get("value")

    def until(self, expression, seconds=25):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if self.evaluate(expression):
                return
            time.sleep(.15)
        raise RuntimeError("Browser condition timed out: " + expression)



def exercise_backup_recovery(page, work, report):
    """Real owner UI + real supervisor restore on this disposable install only."""
    def click(text):
        page.until("Array.from(document.querySelectorAll('button')).some(b => b.textContent.trim() === " + json.dumps(text) + " && b.getBoundingClientRect().width > 0 && !b.disabled)")
        page.evaluate("Array.from(document.querySelectorAll('button')).find(b => b.textContent.trim() === " + json.dumps(text) + " && b.getBoundingClientRect().width > 0).click()")
    def fill(selector, value):
        page.evaluate("document.querySelector(" + json.dumps(selector) + ").focus()")
        page.call("Input.insertText", {"text": value})
    def create_product(name):
        payload = json.dumps({"name": name, "selling_price": 25, "purchase_price": 10, "stock_qty": 9})
        response = page.evaluate("(async()=>{const csrf=document.cookie.split('; ').find(c=>c.startsWith('csrf_token=')).split('=').slice(1).join('=');const r=await fetch('/api/products',{method:'POST',credentials:'include',headers:{'Content-Type':'application/json','X-CSRF-Token':decodeURIComponent(csrf)},body:" + json.dumps(payload) + "});return {status:r.status,body:await r.json()}})()")
        if response["status"] != 200:
            raise RuntimeError("QA product creation failed: " + str(response))
    page.call("Page.navigate", {"url": report["base_url"] + "/billing"})
    page.until("!!document.querySelector('a[href=\"/billing\"]')")
    create_product("QA Recovery Kept")
    click("Settings")
    page.until("!!document.querySelector('#settingShopName')")
    click("Backup & Recovery")
    page.until("document.body.innerText.includes('Back up now')")
    page.until("Array.from(document.querySelectorAll('button')).some(b=>b.textContent.trim()==='Back up now' && !b.disabled)", 90)
    fill("#backupOwnerPassword", PW)
    click("Create recovery key")
    page.until("document.body.innerText.includes('Save key file')")
    saved = work / "separate-recovery-material"
    saved.mkdir()
    page.call("Browser.setDownloadBehavior", {"behavior": "allow", "downloadPath": str(saved)})
    click("Save key file")
    end = time.monotonic() + 15
    while not (saved / "Mediverse-recovery-key.txt").exists() and time.monotonic() < end:
        time.sleep(.2)
    if not (saved / "Mediverse-recovery-key.txt").is_file():
        raise RuntimeError("Owner recovery key download did not complete")
    click("I saved a separate copy")
    click("Back up now")
    page.until("fetch('/api/desktop-backups/status').then(r=>r.json()).then(s=>s.jobs.some(j=>j.type==='backup' && j.state==='succeeded'))", 150)
    page.until("Array.from(document.querySelectorAll('a')).some(a=>a.textContent.trim()==='Encrypted copy')", 45)
    # New business work after the selected recovery point must disappear only
    # after the owner explicitly previews and confirms replacement.
    create_product("QA Recovery Discarded")
    click("Test restore")
    page.until("fetch('/api/desktop-backups/status').then(r=>r.json()).then(s=>s.jobs.some(j=>j.type==='drill' && j.state==='succeeded'))", 150)
    page.until("document.body.innerText.includes('Restore tested:')", 45)
    screenshot = page.call("Page.captureScreenshot", {"format": "png", "captureBeyondViewport": False})
    (work / "backup-recovery-pane.png").write_bytes(base64.b64decode(screenshot["data"]))
    click("Restore\u2026")
    fill("#restorePassword", PW)
    click("Preview recovery point")
    page.until("!!document.querySelector('#restoreConfirm')")
    confirmation = page.evaluate("document.querySelector('label[for=restoreConfirm] code').textContent")
    fill("#restoreConfirm", confirmation)
    click("Restore this backup")
    page.until("!!document.querySelector('#username')", 180)
    fill("#username", "owner"); fill("#password", PW)
    page.evaluate("document.querySelector('button[type=submit]').click()")
    page.until("!!document.querySelector('a[href=\"/billing\"]')")
    rows = page.evaluate("fetch('/api/products').then(r=>r.json()).then(b=>b.products.map(p=>p.name))")
    if "QA Recovery Kept" not in rows or "QA Recovery Discarded" in rows:
        raise RuntimeError("Owner-confirmed restore did not recover the selected point")
    state = page.evaluate("fetch('/api/desktop-backups/status').then(r=>r.json())")
    if state["maintenance"] or not any(j["type"] == "restore" and j["state"] == "succeeded" for j in state["jobs"]):
        raise RuntimeError("Recovery result was not persisted or billing remains paused")
    report["checks"].append({"name": "owner_backup_key_download_portable_bundle_drill_and_supervisor_restore", "ok": True, "old_sessions_signed_out": True, "selected_snapshot_restored": True})


def run(work: Path, pg_bin: str, chrome: str):
    work = work.resolve()
    if work.exists() and any(work.iterdir()):
        raise RuntimeError("Use a new empty work directory")
    work.mkdir(parents=True, exist_ok=True)
    install = Single(work / "home", pg_bin)
    # Keep test trust configuration outside the managed data inventory. This
    # scratch-only public key is not customer business data or a shipped secret.
    trust_file = work / "qa-licence-public.json"
    (install.home / "dev_licence_keys.json").rename(trust_file)
    install.env["MEDVERSE_LICENSE_PUBLIC_KEYS_FILE"] = str(trust_file)
    install.env.update(DEPLOY_MODE="single", APP_ENV="production", MEDVERSE_LICENSE_BACKGROUND="0",
                       FRONTEND_DIST=str(BACKEND.parent / "frontend" / "dist-desktop"))
    report = {"base_url": install.base_url, "native_webview": False, "pages": [], "checks": [], "ok": False}
    browser = socket = None
    resources = ExitStack()
    try:
        install.start(180)
        install.seed()
        profile = work / "browser-profile"
        with (work / "chrome.log").open("wb") as log:
            browser = subprocess.Popen([chrome, "--headless=new", "--disable-gpu", "--no-first-run",
                "--disable-background-networking", "--no-default-browser-check", "--remote-debugging-port=0",
                "--user-data-dir=" + str(profile), "about:blank"], stdout=log, stderr=subprocess.STDOUT,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        endpoint = profile / "DevToolsActivePort"
        end = time.monotonic() + 30
        while not endpoint.exists() and time.monotonic() < end:
            if browser.poll() is not None:
                raise RuntimeError("Headless browser exited")
            time.sleep(.1)
        port = endpoint.read_text().splitlines()[0]
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=5) as response:
            targets = json.load(response)
        socket = resources.enter_context(connect(next(t["webSocketDebuggerUrl"] for t in targets if t["type"] == "page"), open_timeout=10))
        page = CDP(socket)
        page.call("Page.enable"); page.call("Runtime.enable"); page.call("Network.enable")
        page.call("Emulation.setDeviceMetricsOverride", {"width": 1365, "height": 900, "deviceScaleFactor": 1, "mobile": False})
        page.call("Page.navigate", {"url": install.base_url + "/login"})
        page.until("!!document.querySelector('#username')")
        page.evaluate("document.querySelector('#username').focus()")
        page.call("Input.insertText", {"text": "owner"})
        page.evaluate("document.querySelector('#password').focus()")
        page.call("Input.insertText", {"text": PW})
        page.evaluate("document.querySelector('button[type=submit]').click()")
        page.until("!!document.querySelector('a[href=\"/billing\"]')")
        report["checks"].append({"name": "real_login_form", "ok": True})
        for route in ("/", "/inventory", "/billing", "/print", "/history", "/ledger", "/purchases", "/expenses", "/reports", "/reminders", "/config", "/licence", "/update", "/employees", "/branches", "/audit-logs"):
            page.call("Page.navigate", {"url": install.base_url + route})
            page.until("!!document.querySelector('a[href=\"/billing\"]')")
            page.until("!document.body.innerText.includes('Loading…') && !document.body.innerText.includes('Loading...')")
            text = page.evaluate("document.body.innerText")
            failures = [word for word in ("Something went wrong", "Access Denied", "Page not found") if word in text]
            report["pages"].append({"path": route, "ok": not failures, "errors": failures})
            print(route + (": PASS" if not failures else ": FAIL"), flush=True)
        exercise_backup_recovery(page, work, report)
        # Simulates navigator/online-manager state, not unplugging the PC adapter.
        page.evaluate("Object.defineProperty(navigator,'onLine',{configurable:true,get:()=>false}); window.dispatchEvent(new Event('offline'))")
        offline = page.evaluate("fetch('/api/settings',{credentials:'include'}).then(async r=>({status:r.status,body:await r.json()})).then(x=>({status:x.status,success:x.body.success}))")
        report["checks"].append({"name": "loopback_read_while_navigator_offline", "ok": offline.get("status") == 200})
        page.call("Page.addScriptToEvaluateOnNewDocument", {"source": "Object.defineProperty(navigator,'onLine',{configurable:true,get:()=>false})"})
        page.call("Page.navigate", {"url": install.base_url + "/billing"})
        page.until("!!document.querySelector('a[href=\"/billing\"]')")
        report["checks"].append({"name": "fresh_desktop_boot_with_navigator_offline", "ok": True})
        report["checks"].append({"name": "single_mode_hides_sync_and_lan_links", "ok": page.evaluate("!document.querySelector('a[href=\"/sync\"]') && !document.querySelector('a[href=\"/lan\"]')")})
        report["javascript_errors"] = page.errors
        report["server_errors"] = page.network_errors
        report["ok"] = all(p["ok"] for p in report["pages"]) and all(c["ok"] for c in report["checks"]) and not page.errors and not page.network_errors
        return report
    finally:
        if socket is not None:
            try:
                socket.send(json.dumps({"id": 99999, "method": "Browser.close"}))
                socket.close()
            except Exception:
                pass
        resources.close()
        if browser is not None:
            try:
                browser.wait(15)
            except subprocess.TimeoutExpired:
                browser.kill()
        if install.proc is not None and install.proc.poll() is None:
            stopped = subprocess.run([sys.executable, "-m", "app.desktop.medverse_service", "stop", "--timeout", "75"],
                cwd=BACKEND, env=install.env, capture_output=True, timeout=85)
            report["graceful_stop"] = stopped.returncode == 0
            if stopped.returncode == 0:
                install.proc.wait(15)
        install.cleanup()
        report["scratch_stopped"] = not install.manager().status().running
        (work / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--pg-bin", required=True)
    parser.add_argument("--chrome", required=True)
    args = parser.parse_args()
    result = run(args.work, args.pg_bin, args.chrome)
    raise SystemExit(0 if result["ok"] and result["scratch_stopped"] else 1)
