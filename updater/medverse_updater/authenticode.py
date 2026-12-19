"""Authenticode check of the downloaded installer (Windows only). The updater refuses an installer whose signature is not `Valid` or whose
signer is not one of the pinned certificate thumbprints (a valid signature of SOME publisher is not enough)."""
from __future__ import annotations

import json
import os
import re
import subprocess
from typing import Callable, Protocol

_THUMB = re.compile(r"^[0-9A-Fa-f]{40}$")
PS_SCRIPT = ("$s = Get-AuthenticodeSignature -LiteralPath $env:MEDVERSE_VERIFY_PATH; "
             "@{Status=$s.Status.ToString(); Thumbprint=[string]$s.SignerCertificate.Thumbprint} | ConvertTo-Json -Compress")


class AuthenticodeError(Exception):
    pass


class Verifier(Protocol):
    def verify(self, path: str) -> None: ...


def check_result(doc: dict, trusted_thumbprints: list[str]) -> None:
    if doc.get("Status") != "Valid":
        raise AuthenticodeError(f"installer signature status is {doc.get('Status')!r}, not 'Valid'")
    pins = {t.upper() for t in trusted_thumbprints if _THUMB.match(t or "")}
    if not pins:
        raise AuthenticodeError("no trusted publisher thumbprint is configured; refusing to install")
    if str(doc.get("Thumbprint", "")).upper() not in pins:
        raise AuthenticodeError("installer is signed by an unexpected publisher")


class PowerShellVerifier:
    def __init__(self, trusted_thumbprints: list[str], run: Callable | None = None):
        self.trusted = list(trusted_thumbprints)
        self._run = run or subprocess.run

    def command(self) -> list[str]:
        return [os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "WindowsPowerShell", "v1.0", "powershell.exe") if os.name == "nt" else "powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", PS_SCRIPT]

    def verify(self, path: str) -> None:
        env = dict(os.environ, MEDVERSE_VERIFY_PATH=str(path))
        try:
            r = self._run(self.command(), capture_output=True, text=True, timeout=120, env=env)
        except (OSError, subprocess.SubprocessError) as exc:
            raise AuthenticodeError(f"could not run PowerShell: {type(exc).__name__}") from None
        if r.returncode != 0:
            raise AuthenticodeError("Get-AuthenticodeSignature failed")
        try:
            doc = json.loads(r.stdout.strip())
        except ValueError:
            raise AuthenticodeError("unreadable answer from Get-AuthenticodeSignature") from None
        check_result(doc, self.trusted)
