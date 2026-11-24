"""Device fingerprint (S3b): 64 lower-case hex characters, sent to the licence server instead of any hardware id.

    fingerprint = HMAC-SHA256( key = PEPPER, message = "v1" | machine id | cpu name | board | architecture )

* Raw ids never leave this module: only the hash is returned, stored or logged.
* "Not derivable from public information" (S3a open item): the hash needs the machine id (Windows MachineGuid, Linux
  /etc/machine-id; not shown anywhere public) plus the PEPPER, so it is not sha256(anything an outsider can look up). The PEPPER
  is part of the program, not a secret against a local administrator: the real authenticator of an install is the
  device_secret from the server, the fingerprint only identifies the computer.
* No machine id = no fingerprint (FingerprintError). There is NO weak fallback such as the host name.
* Tolerance (PLAN: "one hardware change") is NOT implemented: owner left the question open, the strict single hash was assumed.
  After a hardware change the server answers fingerprint_mismatch and the owner re-activates with the same key.
  The parts are collected separately (`collect_components`) so a later 2-of-3 scheme only needs a server change.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import platform
import re
from pathlib import Path
from typing import Callable, Mapping

PEPPER = b"medverse-device-fingerprint-v1:5b0e8c1f3a7d44e2a9c6"
_HEX64 = re.compile(r"^[0-9a-f]{64}$")


class FingerprintError(RuntimeError):
    pass


def _read(path: str) -> str:
    try:
        return Path(path).read_text(encoding="utf-8", errors="ignore").strip()
    except OSError:
        return ""


def _winreg_value(subkey: str, name: str) -> str:
    try:
        import winreg  # type: ignore[import-not-found]
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, subkey, 0, winreg.KEY_READ | getattr(winreg, "KEY_WOW64_64KEY", 0)) as k:
            return str(winreg.QueryValueEx(k, name)[0]).strip()
    except Exception:
        return ""


def collect_components() -> dict[str, str]:
    """Raw parts of this computer. Never log or send this dictionary."""
    if os.name == "nt":
        mid = _winreg_value(r"SOFTWARE\Microsoft\Cryptography", "MachineGuid")
        cpu = _winreg_value(r"HARDWARE\DESCRIPTION\System\CentralProcessor\0", "ProcessorNameString")
        board = "|".join(_winreg_value(r"HARDWARE\DESCRIPTION\System\BIOS", n)
                         for n in ("BaseBoardManufacturer", "BaseBoardProduct", "SystemProductName"))
    else:
        mid = _read("/etc/machine-id") or _read("/var/lib/dbus/machine-id")
        cpu = next((ln.split(":", 1)[1].strip() for ln in _read("/proc/cpuinfo").splitlines() if ln.lower().startswith("model name")), "")
        board = "|".join(_read(f"/sys/class/dmi/id/{n}") for n in ("board_name", "product_name"))
    return {"machine_id": mid, "cpu": cpu, "board": board, "arch": platform.machine()}


def compute_fingerprint(components: Mapping[str, str]) -> str:
    mid = (components.get("machine_id") or "").strip().lower()
    if len(mid) < 8:
        raise FingerprintError("This computer has no readable machine id, so it cannot be licensed.")
    parts = ["v1", mid, (components.get("cpu") or "").strip().lower(), (components.get("board") or "").strip().lower(),
             (components.get("arch") or "").strip().lower()]
    return hmac.new(PEPPER, "\x1f".join(parts).encode("utf-8"), hashlib.sha256).hexdigest()


def device_fingerprint(collector: Callable[[], Mapping[str, str]] = collect_components) -> str:
    value = compute_fingerprint(collector())
    assert _HEX64.match(value)
    return value


def is_fingerprint(value: object) -> bool:
    return isinstance(value, str) and bool(_HEX64.match(value))
