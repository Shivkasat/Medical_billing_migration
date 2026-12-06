"""Installed-app OAuth callback and Windows service-user token protection."""

import base64
import ctypes
import hmac
import threading
import time
from ctypes import wintypes
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlsplit


class _Blob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_ubyte))]


class WindowsProtector:
    @staticmethod
    def _convert(data, protect):
        source = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
        incoming, outgoing = _Blob(len(data), source), _Blob()
        crypt = ctypes.WinDLL("crypt32", use_last_error=True)
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.LocalFree.argtypes = [ctypes.c_void_p]
        kernel.LocalFree.restype = ctypes.c_void_p
        operation = crypt.CryptProtectData if protect else crypt.CryptUnprotectData
        operation.argtypes = [ctypes.POINTER(_Blob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                              ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_Blob)]
        operation.restype = wintypes.BOOL
        if not operation(ctypes.byref(incoming), None, None, None, None, 1, ctypes.byref(outgoing)):
            raise OSError("Windows could not protect the Gmail credential for this service account.")
        try:
            return ctypes.string_at(outgoing.data, outgoing.size)
        finally:
            ctypes.memset(outgoing.data, 0, outgoing.size)
            kernel.LocalFree(outgoing.data)

    def encrypt(self, value):
        return base64.urlsafe_b64encode(self._convert(value, True))

    def decrypt(self, value):
        return self._convert(base64.urlsafe_b64decode(value), False)


_active = threading.Lock()


def start_listener(state, complete):
    if not _active.acquire(blocking=False):
        raise RuntimeError("A Gmail sign-in is already in progress on this computer.")
    finished = False

    class Callback(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(5)

        def log_message(self, *args):
            pass  # OAuth query values never go to the server log.

        def do_GET(self):
            nonlocal finished
            url = urlsplit(self.path)
            try:
                params = parse_qs(url.query, max_num_fields=12)
            except ValueError:
                params = {}
            received = params.get("state", [""])[0]
            valid = (url.path == "/oauth/gmail" and self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}"
                     and received.isascii() and hmac.compare_digest(received, state))
            success = False
            if valid:
                finished = True
                code = params.get("code", [""])[0]
                success = bool(0 < len(code) <= 2048 and complete(code, self.server.server_port))
            self.send_response(200 if valid else 400)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(b"Gmail connected. Return to Medverse." if success else b"Gmail connection did not complete. Return to Medverse and try again.")

    def serve():
        try:
            until = time.monotonic() + 600
            with server:
                while not finished and time.monotonic() < until:
                    server.handle_request()
        finally:
            _active.release()

    try:
        server = HTTPServer(("127.0.0.1", 0), Callback)
        server.timeout = 1
        threading.Thread(target=serve, daemon=True, name="gmail-oauth-loopback").start()
    except BaseException:
        _active.release()
        raise
    return server.server_port
