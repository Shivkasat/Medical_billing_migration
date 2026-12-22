"""Open the frozen WebView2 launcher on a disposable frozen service/profile."""
from __future__ import annotations

import argparse
import base64
import ctypes
from ctypes import wintypes as W
import json
import hashlib
import os
from types import SimpleNamespace
from pathlib import Path
import subprocess
import time

import httpx
from websockets.sync.client import connect
from scripts.validate_desktop_ui import CDP
from scripts.validate_compiled_modes import FrozenInstall
from scripts.lan_load.harness import free_port


def window_for(pid):
    user = ctypes.WinDLL("user32", use_last_error=True)
    result = []
    callback_type = ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
    user.EnumWindows.argtypes = [callback_type, W.LPARAM]
    user.GetWindowThreadProcessId.argtypes = [W.HWND, ctypes.POINTER(W.DWORD)]
    user.IsWindowVisible.argtypes = [W.HWND]
    user.GetWindowTextW.argtypes = [W.HWND, W.LPWSTR, ctypes.c_int]
    @callback_type
    def visit(hwnd, _):
        owner = W.DWORD()
        user.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        title = ctypes.create_unicode_buffer(256)
        user.GetWindowTextW(hwnd, title, 256)
        if owner.value == pid and user.IsWindowVisible(hwnd) and title.value in ("Medivere", "Medverse", "Mediverese"):
            result.append(hwnd)
        return True
    user.EnumWindows(visit, 0)
    return result[0] if result else None


def window_diagnostics(launcher):
    user = ctypes.WinDLL("user32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    user.FindWindowW.argtypes = [W.LPCWSTR, W.LPCWSTR]
    user.FindWindowW.restype = W.HWND
    user.GetWindowThreadProcessId.argtypes = [W.HWND, ctypes.POINTER(W.DWORD)]
    user.IsIconic.argtypes = [W.HWND]
    kernel.OpenProcess.argtypes = [W.DWORD, W.BOOL, W.DWORD]
    kernel.OpenProcess.restype = W.HANDLE
    kernel.QueryFullProcessImageNameW.argtypes = [W.HANDLE, W.DWORD, W.LPWSTR, ctypes.POINTER(W.DWORD)]
    kernel.CloseHandle.argtypes = [W.HANDLE]
    items = []
    for title in ("Medivere", "Medverse", "Mediverese"):
        hwnd = user.FindWindowW(None, title)
        if not hwnd:
            continue
        pid = W.DWORD()
        user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        handle = kernel.OpenProcess(0x1000, False, pid.value)
        image = ctypes.create_unicode_buffer(32768)
        size = W.DWORD(len(image))
        try:
            known = bool(handle and kernel.QueryFullProcessImageNameW(handle, 0, image, ctypes.byref(size)))
            items.append({"title": title, "pid": pid.value, "image": image.value if known else None, "is_qa_pid": pid.value == launcher.pid, "minimized": bool(user.IsIconic(hwnd))})
        finally:
            if handle:
                kernel.CloseHandle(handle)
    return items


def run(options):
    work = options.work.resolve()
    if work.exists():
        raise RuntimeError("Use a fresh QA directory")
    work.mkdir(parents=True)
    external = bool(getattr(options, 'server_url', None))
    if external:
        if not options.home:
            raise RuntimeError('Protected external service testing requires --home.')
        install = SimpleNamespace(base_url=options.server_url,
                                  env={**os.environ, 'MEDVERSE_HOME': str(options.home.resolve())},
                                  start=lambda: None, graceful_stop=lambda: None, cleanup=lambda: None)
    else:
        install = FrozenInstall(work / "home", str(options.pg_bin.resolve()), options.service.resolve())
    install.env.update(DEPLOY_MODE="single", LOCALAPPDATA=str(work / "user-profile"))
    debug_port = free_port()
    install.env["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = f"--remote-debugging-port={debug_port} --no-first-run"
    with options.launcher.open("rb") as binary:
        launcher_hash = hashlib.file_digest(binary, "sha256").hexdigest()
    report = {"ok": False, "native_webview": True, "launcher_sha256": launcher_hash, "checks": []}
    launcher = duplicate = None
    user = ctypes.WinDLL("user32", use_last_error=True)
    user.ShowWindow.argtypes = [W.HWND, ctypes.c_int]
    user.IsIconic.argtypes = [W.HWND]
    user.PostMessageW.argtypes = [W.HWND, W.UINT, W.WPARAM, W.LPARAM]
    try:
        install.start()
        launcher = subprocess.Popen([str(options.launcher.resolve()), "--url", install.base_url], env=install.env)
        end = time.monotonic() + 60
        target = None
        while time.monotonic() < end:
            if launcher.poll() is not None:
                raise RuntimeError(f"Native launcher exited early: {launcher.returncode}")
            try:
                targets = httpx.get(f"http://127.0.0.1:{debug_port}/json/list", timeout=2).json()
                target = next((t for t in targets if t.get("type") == "page" and t.get("url", "").startswith(install.base_url)), None)
                if target and window_for(launcher.pid):
                    break
            except (httpx.HTTPError, ValueError):
                pass
            time.sleep(.25)
        if not target or not window_for(launcher.pid):
            raise RuntimeError("Native WebView2 page/window did not appear")
        with connect(target["webSocketDebuggerUrl"], open_timeout=10) as socket:
            page = CDP(socket)
            page.call("Runtime.enable")
            page.until("document.body.innerText.length > 40")
            text = page.evaluate("document.body.innerText")
            if "connection isn't private" in text.lower() or "ERR_CERT" in text:
                raise RuntimeError("Native page showed a certificate error")
            report["checks"].append({"name": "native_webview_render", "ok": True, "url": target["url"]})
            screenshot = page.call("Page.captureScreenshot", {"format": "png"})
            (work / "native-window.png").write_bytes(base64.b64decode(screenshot["data"]))
            hwnd = window_for(launcher.pid)
            user.ShowWindow(hwnd, 6)
            if not user.IsIconic(hwnd):
                raise RuntimeError("QA window did not minimize")
            report["windows_before_duplicate"] = window_diagnostics(launcher)
            duplicate = subprocess.Popen([str(options.launcher.resolve()), "--url", install.base_url], env=install.env)
            try:
                duplicate.wait(20)
            finally:
                report["windows_after_duplicate"] = window_diagnostics(launcher)
            if duplicate.returncode != 0 or user.IsIconic(hwnd):
                raise RuntimeError("Repeated launch did not restore the existing native window")
            report["checks"].append({"name": "repeat_launch_restores_minimized_window", "ok": True})
            user.PostMessageW(hwnd, 0x0010, 0, 0)
            launcher.wait(20)
            if launcher.returncode != 0:
                raise RuntimeError("Native launcher did not close cleanly")
            report["checks"].append({"name": "native_window_close", "ok": True})
        launcher = subprocess.Popen([str(options.launcher.resolve()), "--url", install.base_url], env=install.env)
        end = time.monotonic() + 45
        while not window_for(launcher.pid) and time.monotonic() < end:
            if launcher.poll() is not None:
                raise RuntimeError("Native launcher exited while reopening")
            time.sleep(.2)
        hwnd = window_for(launcher.pid)
        if not hwnd:
            raise RuntimeError("Native launcher could not reopen after closing")
        # A visible WinForms frame precedes asynchronous WebView2 initialization.
        # Wait for rendered content before closing; otherwise the drill itself
        # aborts initialization and cannot establish that reopening worked.
        reopened = False
        while time.monotonic() < end:
            try:
                targets = httpx.get(f"http://127.0.0.1:{debug_port}/json/list", timeout=2).json()
                target = next(t for t in targets if t.get("type") == "page" and t.get("url", "").startswith(install.base_url))
                with connect(target["webSocketDebuggerUrl"], open_timeout=3) as socket:
                    page = CDP(socket)
                    page.call("Runtime.enable")
                    page.until("!!document.querySelector('input')", seconds=5)
                reopened = True
                break
            except Exception:
                if launcher.poll() is not None:
                    raise RuntimeError("Native launcher exited before rendering on reopen")
                time.sleep(.2)
        if not reopened:
            raise RuntimeError("Reopened native window did not render its page")
        user.PostMessageW(hwnd, 0x0010, 0, 0)
        launcher.wait(20)
        if launcher.returncode != 0:
            raise RuntimeError("Reopened launcher did not close cleanly")
        report["checks"].append({"name": "reopen_after_close", "ok": True})
        launcher_log = work / "user-profile" / "Medverse" / "launcher.log"
        if launcher_log.exists() and "WebView2 initialization failed" in launcher_log.read_text(errors="replace"):
            raise RuntimeError("Native WebView2 initialization error was logged")
        install.graceful_stop()
        report["ok"] = True
    except Exception as exc:
        report["error"] = f"{type(exc).__name__}: {exc}"
        raise
    finally:
        for process in (duplicate, launcher):
            if process and process.poll() is None:
                hwnd = window_for(process.pid)
                if hwnd:
                    user.PostMessageW(hwnd, 0x0010, 0, 0)
                try:
                    process.wait(5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(10)
        install.cleanup()
        report["cleanup_ok"] = all(process is None or process.poll() is not None for process in (duplicate, launcher)) if external else not install.manager().status().running
        report['external_service_untouched'] = external
        if not report["cleanup_ok"]:
            report["ok"] = False
        (work / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    if not report["ok"]:
        raise RuntimeError("Native launcher acceptance or cleanup failed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("service", "launcher", "pg-bin", "work"):
        parser.add_argument("--" + option, required=True, type=Path)
    parser.add_argument('--server-url', help='Use an already running isolated protected QA service; never starts/stops it')
    parser.add_argument('--home', type=Path, help='Protected QA ProgramData directory, for external service mode')
    run(parser.parse_args())
