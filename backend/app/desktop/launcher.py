"""
The Medverse launcher (local-first step S2c): the program a shop owner double-clicks.

    python -m app.desktop.launcher [--url URL] [--timeout SECONDS] [--browser] [--no-wait]

1. Only ONE launcher per Windows user session (a named mutex on Windows, a file lock elsewhere). A second double-click
   restores the existing window, or shows a startup message if no window is ready.
2. Waits until the service answers /healthz with status ok. While waiting it reads the service status file
   (<logs>\\service_status.json, readable by every user). If the service says "blocked" or "error" it stops waiting at
   once and shows that message instead of a spinner that never ends.
3. Opens the app in an Edge WebView2 window (pywebview, Windows). If WebView2 or pywebview is missing or fails, it opens
   the default browser instead. `--browser` forces the browser.
4. Which address: --url, else env MEDVERSE_URL, else http://127.0.0.1:<MEDVERSE_PORT or 8470>. (LAN client PCs get the
   server address in their shortcut: S4b.)

No tray icon in S2c (pystray would add two more libraries for little gain); decided in DECISIONS.md D2 addendum.
The window / mutex / message-box parts need Windows: written, NOT RUN in the assistant's sandbox. The waiting, the status
handling, the fallback order and the single-instance rule are unit tested with fakes (tests/test_desktop_launcher.py).
It never sends or logs a credential: it only does GET /healthz.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone, timedelta
import logging
import logging.handlers
import os
import ssl
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from urllib.parse import urlsplit
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from app import runtime
from app.desktop import svc_files as sv

log = logging.getLogger("medverse.launcher")

DEFAULT_PORT = 8470
DEFAULT_TIMEOUT = 120.0
MUTEX_NAME = "Local\\MedverseLauncher"
WINDOW_TITLE = "Medivere"
ERROR_ALREADY_EXISTS = 183

EXIT_OK = 0
EXIT_NOT_READY = 1
EXIT_BAD_USAGE = 2


# ── address ─────────────────────────────────────────────────────────────────────

def resolve_url(explicit: Optional[str] = None, environ=None) -> str:
    env = os.environ if environ is None else environ
    url = (explicit or env.get("MEDVERSE_URL") or "").strip()
    if not url:
        mode = (env.get("DEPLOY_MODE") or "").strip()
        status = sv.StatusFile.read(sv.status_path(runtime.resolve_paths())) if environ is None else None
        status_mode = (status or {}).get("mode")
        if not mode and status_mode in ("single", "sync", "lan_server"):
            mode = status_mode
        raw = (env.get("MEDVERSE_PORT") or "").strip()
        if not raw and status_mode == mode:
            value = (status or {}).get("port")
            if isinstance(value, int) and not isinstance(value, bool) and 1024 <= value <= 65535:
                raw = str(value)
        try:
            port = int(raw) if raw else (8443 if mode == "lan_server" else DEFAULT_PORT)
        except ValueError:
            raise ValueError(f"MEDVERSE_PORT={raw!r} is not a number.") from None
        scheme = "https" if mode == "lan_server" else "http"
        url = f"{scheme}://127.0.0.1:{port}"
    if not url.lower().startswith(("http://", "https://")):
        raise ValueError(f"The address {url!r} must start with http:// or https://")
    return url.rstrip("/")


# ── waiting for the service ───────────────────────────────────────────────────

Fetch = Callable[[str], "tuple[Optional[int], Optional[dict]]"]


def fetch_health(base_url: str, timeout: float = 2.0) -> "tuple[Optional[int], Optional[dict]]":
    """GET <base>/healthz. Returns (status code, parsed JSON or None); (None, None) when nothing answers.
    HTTPS uses this installation's CA when available, otherwise the operating system trust store."""
    import json

    ctx = None
    if base_url.lower().startswith("https://"):
        # Windows roots remain authoritative when the protected config folder
        # cannot be read by a normal launcher user. Never disable verification.
        ctx = ssl.create_default_context()
        ca = runtime.resolve_paths().config / "tls" / "ca.pem"
        try:
            if ca.is_file():
                ctx.load_verify_locations(cafile=str(ca))
        except OSError:
            log.debug("Local CA file unavailable; using the operating-system trust store")
    try:
        with urllib.request.urlopen(base_url + "/healthz", timeout=timeout, context=ctx) as r:
            raw = r.read(65536)
            code = r.status
    except urllib.error.HTTPError as exc:
        code, raw = exc.code, exc.read(65536) if exc.fp else b""
    except (OSError, ValueError):
        return None, None
    try:
        body = json.loads(raw or b"{}")
    except ValueError:
        body = None
    return code, body if isinstance(body, dict) else None


@dataclass(frozen=True)
class WaitResult:
    ok: bool
    reason: str            # "ready" | "blocked" | "error" | "timeout"
    message: str = ""


def wait_for_health(base_url: str, *, timeout: float = DEFAULT_TIMEOUT, interval: float = 1.0, fetch: Optional[Fetch] = None,
                    read_status: Optional[Callable[[], Optional[dict]]] = None, sleep=time.sleep, clock=time.monotonic,
                    on_wait: Optional[Callable[[Optional[dict]], None]] = None) -> WaitResult:
    fetch = fetch or (lambda u: fetch_health(u))
    deadline = clock() + timeout
    last_status: Optional[dict] = None
    while True:
        code, body = fetch(base_url)
        if code == 200 and isinstance(body, dict) and body.get("status") == "ok":
            return WaitResult(True, "ready")
        last_status = read_status() if read_status else None
        state = (last_status or {}).get("state")
        recent = True
        stamp = (last_status or {}).get("updated_utc")
        if stamp:
            try:
                age = datetime.now(timezone.utc) - datetime.fromisoformat(stamp.replace("Z", "+00:00"))
                recent = -timedelta(minutes=1) <= age <= timedelta(minutes=5)
            except (TypeError, ValueError, AttributeError):
                recent = False
        if recent and state in ("blocked", "error"):
            return WaitResult(False, state, str(last_status.get("message") or "The Medverse service reported a problem."))
        if on_wait:
            on_wait(last_status)
        if clock() >= deadline:
            hint = (last_status or {}).get("message") or "The Medverse service did not answer."
            return WaitResult(False, "timeout", str(hint))
        sleep(interval)


# ── opening the app ───────────────────────────────────────────────────────────

class GoogleConsentBrowser:
    def open_google_consent(self, url: str) -> bool:
        try:
            target = urlsplit(url)
        except (TypeError, ValueError):
            return False
        if (target.scheme, target.netloc, target.path) != ("https", "accounts.google.com", "/o/oauth2/v2/auth"):
            return False
        return open_in_browser(url)


def open_in_webview(url: str, title: str = WINDOW_TITLE, storage_dir: Optional[Path] = None) -> None:
    """Edge WebView2 window through pywebview. Blocks until the window is closed. Raises when WebView2 / pywebview
    is not usable (the caller then falls back to the browser). WINDOWS: NOT RUN in the sandbox."""
    import webview  # type: ignore[import-not-found]

    storage_dir = storage_dir or user_data_dir() / "webview"      # per-user profile folder: keeps the login across launches
    storage_dir.mkdir(parents=True, exist_ok=True)
    webview.settings["ALLOW_DOWNLOADS"] = True                    # invoice PDFs / exports
    webview.create_window(title, url, width=1280, height=800, min_size=(960, 600), js_api=GoogleConsentBrowser())
    # edgechromium only: never fall back to the old Internet Explorer engine
    webview.start(gui="edgechromium", private_mode=False, storage_path=str(storage_dir))


def open_in_browser(url: str) -> bool:
    return bool(webbrowser.open(url))


def open_app(url: str, *, prefer_browser: bool = False, webview_fn: Callable[[str], None] = open_in_webview,
             browser_fn: Callable[[str], bool] = open_in_browser) -> str:
    """WebView2 first, the default browser when that fails. Returns "webview" or "browser"; raises when both fail."""
    if not prefer_browser:
        try:
            webview_fn(url)
            return "webview"
        except Exception as exc:          # missing runtime, missing pywebview, window creation error: all mean "use the browser"
            log.warning("WebView2 window not available (%s: %s); using the default browser.", type(exc).__name__, exc)
    if not browser_fn(url):
        raise RuntimeError("Could not open the default browser. Open this address yourself: " + url)
    return "browser"


# ── single instance ───────────────────────────────────────────────────────────

class LauncherInstance:
    """One launcher per Windows user session. Windows: named mutex. Other systems (development): a file lock."""

    def __init__(self, lock_dir: Optional[Path] = None):
        self._handle = None
        self._file_lock: Optional[sv.InstanceLock] = None
        self._lock_dir = lock_dir

    def acquire(self) -> bool:
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
            kernel32.CreateMutexW.restype = wintypes.HANDLE
            kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
            handle = kernel32.CreateMutexW(None, False, MUTEX_NAME)
            error = ctypes.get_last_error()
            if not handle:
                raise RuntimeError("The launcher could not reserve its window. Close existing Medverse windows and retry.")
            if error == ERROR_ALREADY_EXISTS:
                kernel32.CloseHandle(ctypes.c_void_p(handle))
                return False
            self._handle = handle
            return True
        base = self._lock_dir or Path(os.environ.get("XDG_RUNTIME_DIR") or os.path.expanduser("~/.medverse-launcher"))
        self._file_lock = sv.InstanceLock(base / "launcher.lock")
        return self._file_lock.acquire()

    def release(self) -> None:
        if self._handle is not None:
            import ctypes
            ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(self._handle))   # type: ignore[attr-defined]
            self._handle = None
        if self._file_lock is not None:
            self._file_lock.release()
            self._file_lock = None


def focus_existing_window() -> bool:
    """Restore only a window belonging to this launcher executable, never kill it."""
    if os.name != "nt":
        return False
    try:
        import ctypes
        from ctypes import wintypes
        user = ctypes.WinDLL("user32", use_last_error=True)
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        user.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
        user.FindWindowW.restype = wintypes.HWND
        user.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        user.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        user.SetForegroundWindow.argtypes = [wintypes.HWND]
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
        kernel.GetModuleFileNameW.argtypes = [wintypes.HMODULE, wintypes.LPWSTR, wintypes.DWORD]
        kernel.GetModuleFileNameW.restype = wintypes.DWORD
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        own_image = ctypes.create_unicode_buffer(32768)
        if not kernel.GetModuleFileNameW(None, own_image, len(own_image)):
            return False
        own_path = os.path.normcase(os.path.realpath(own_image.value))
        for title in (WINDOW_TITLE, "Medverse", "Mediverese"):
            hwnd = user.FindWindowW(None, title)
            if not hwnd:
                continue
            pid = wintypes.DWORD()
            user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            handle = kernel.OpenProcess(0x1000, False, pid.value)
            if not handle:
                continue
            try:
                name = ctypes.create_unicode_buffer(32768)
                size = wintypes.DWORD(len(name))
                if not kernel.QueryFullProcessImageNameW(handle, 0, name, ctypes.byref(size)):
                    continue
                # A frozen Python runtime may expose an interpreter path as
                # sys.executable. Compare OS-reported process images instead.
                if os.path.normcase(os.path.realpath(name.value)) != own_path:
                    continue
                user.ShowWindow(hwnd, 9)
                # Windows may refuse foreground activation even after restoring
                # the window (foreground-lock policy). The existing instance
                # handled this request; do not open a blocking warning dialog.
                user.SetForegroundWindow(hwnd)
                return True
            finally:
                kernel.CloseHandle(handle)
    except (OSError, AttributeError):
        log.warning("Existing Medverse window could not be restored")
    return False


def show_message(title: str, text: str) -> None:
    """A dialog on Windows (the launcher has no console); stderr elsewhere."""
    if os.name == "nt":
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, text, title, 0x10)      # type: ignore[attr-defined]   # MB_ICONERROR
            return
        except Exception:
            pass
    print(f"{title}: {text}", file=sys.stderr)


def user_data_dir(environ=None) -> Path:
    env = os.environ if environ is None else environ
    base = (env.get("LOCALAPPDATA") or "").strip()
    return (Path(base) if base else Path.home() / ".medverse-launcher") / "Medverse"


def setup_logging(directory: Path) -> None:
    try:
        directory.mkdir(parents=True, exist_ok=True)
        h = logging.handlers.RotatingFileHandler(directory / "launcher.log", maxBytes=1024 * 1024, backupCount=3, encoding="utf-8")
        h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        logging.getLogger().addHandler(h)
        logging.getLogger().setLevel(logging.INFO)
    except OSError:
        pass            # no log is better than no launcher


# ── main ──────────────────────────────────────────────────────────────────────

def run(args, *, activator=None, instance: Optional[LauncherInstance] = None, wait=wait_for_health, opener=open_app,
        message: Callable[[str, str], None] = show_message, status_reader: Optional[Callable[[], Optional[dict]]] = None) -> int:
    try:
        url = resolve_url(args.url)
    except (OSError, RuntimeError, ValueError) as exc:
        message("Medverse", str(exc))
        return EXIT_BAD_USAGE
    instance = instance or LauncherInstance()
    try:
        acquired = instance.acquire()
    except (OSError, RuntimeError) as exc:
        message("Medverse", f"Medverse could not start: {exc}")
        return EXIT_NOT_READY
    if not acquired:
        log.info("Another Medverse launcher is running; requesting its window")
        if not (activator or focus_existing_window)():
            message("Medverse", "Medverse is already starting or open. Check its taskbar window. If it is still starting, wait for the startup result before opening it again.")
        return EXIT_OK
    try:
        if not args.no_wait:
            reader = status_reader or (lambda: sv.StatusFile.read(sv.status_path(runtime.resolve_paths())))
            result = wait(url, timeout=args.timeout, read_status=reader)
            if not result.ok:
                log.error("Not ready (%s): %s", result.reason, result.message)
                if result.reason == "timeout":
                    text = ("Medverse is not answering yet. Please wait a minute and open it again. If this keeps happening, "
                            f"restart the PC.\n\nDetails: {result.message}")
                else:
                    text = f"Medverse could not start.\n\n{result.message}\n\nPlease contact your Medverse support."
                message("Medverse", text)
                return EXIT_NOT_READY
        how = opener(url, prefer_browser=args.browser)
        log.info("Opened %s in the %s", url, how)
        return EXIT_OK
    except Exception as exc:
        log.exception("Launcher failed")
        message("Medverse", f"Medverse could not be opened: {exc}")
        return EXIT_NOT_READY
    finally:
        instance.release()


def run_client(initial_url: Optional[str], *, base: Optional[Path] = None, instance: Optional[LauncherInstance] = None, activator=None,
               probe=None, shell=None, opener=open_app, message: Callable[[str, str], None] = show_message) -> int:
    """LAN client PC (S4b): saved server (or the installer's) -> verified check -> open it; otherwise the setup window. No backend, no database."""
    from app.desktop import lan_client as lc
    from app.desktop import lan_shell

    probe = probe or lc.probe
    shell = shell or lan_shell.open_shell
    base = base or user_data_dir()
    instance = instance or LauncherInstance()
    try:
        acquired = instance.acquire()
    except (OSError, RuntimeError) as exc:
        message("Medverse", f"Medverse could not start: {exc}")
        return EXIT_NOT_READY
    if not acquired:
        if not (activator or focus_existing_window)():
            message("Medverse", "Medverse is already starting or open. Check its taskbar window.")
        return EXIT_OK
    try:
        saved = lc.Settings.load(base).server_url
        try:
            url = saved or (lc.normalize_address(initial_url) if initial_url else "")
        except lc.AddressError:
            url = ""
        status = None
        if url:
            status = probe(url, base)
            if status.ok:
                if not saved:
                    lc.save_server(url, base)
                how = opener(url, prefer_browser=False)
                log.info("Opened the LAN server in the %s", how)
                return EXIT_OK
            log.info("Saved server not usable now: %s", status.code)
        try:
            shell(base, prefill=url, status=status)
            return EXIT_OK
        except Exception as exc:                     # no WebView2 / pywebview: say it plainly, never a traceback
            log.warning("Setup window unavailable (%s)", type(exc).__name__)
            message("Medverse", (status.message if status else "This PC is not connected to a Medverse server yet.")
                    + "\n\nThe Medverse window could not be opened. Install the Microsoft Edge WebView2 runtime, or ask your Medverse support.")
            return EXIT_NOT_READY
    except Exception as exc:
        log.exception("LAN launcher failed")
        message("Medverse", f"Medverse could not be opened: {exc}")
        return EXIT_NOT_READY
    finally:
        instance.release()


def main(argv: Optional[list] = None) -> int:
    args_in = sys.argv[1:] if argv is None else list(argv)
    if args_in[:1] == ["tool"]:
        # Installer helper (S3c). A LAN client PC has only this exe, so the installer's `configure` step runs from here.
        from app.desktop import installer_tool
        return installer_tool.main(args_in[1:])
    p = argparse.ArgumentParser(prog="medverse-launcher", description="Open Medverse")
    p.add_argument("--url", help="address of the Medverse server (default: this PC, port 8470)")
    p.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT, help="seconds to wait for the service")
    p.add_argument("--browser", action="store_true", help="use the default browser instead of the Medverse window")
    p.add_argument("--no-wait", action="store_true", help="do not wait for the service (development)")
    p.add_argument("--lan-client", action="store_true", help="LAN client PC: connect to the shop's server (saved address, or --url the first time)")
    args = p.parse_args(argv)
    from app.desktop import startup_guard
    try:
        startup_guard.begin('launcher')
    except (OSError, RuntimeError) as exc:
        show_message('Medverse', f'Installation security check failed. Ask support to repair the installation.\n\n{exc}')
        return EXIT_NOT_READY
    setup_logging(user_data_dir())
    if args.lan_client:
        return run_client(args.url)
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
