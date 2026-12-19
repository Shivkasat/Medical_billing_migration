"""
Folder permissions for a desktop install (local-first step S2b, TEST_MATRIX X-5).

The config folder holds secret.key, db.key and pg_admin.key; the backups folder holds a full copy of the shop's data.
On Windows only SYSTEM, Administrators and the service account may read them. Native handle-based ACL replacement removes
explicit unsafe entries as well as inheritance, and rejects reparse points/untrusted owners. Injected command runners
retain the icacls argument contract for unit tests; production uses windows_security.

    SYSTEM          S-1-5-18        full control
    Administrators  S-1-5-32-544    full control
    service account (optional)      modify, e.g. "NT SERVICE\\Medverse" -- a virtual account only resolves AFTER the service
                                    exists, so the installer calls this again after installing the service.
Inheritance from the parent folder is switched off, so "Users" and "Authenticated Users" lose access.
Native handle/ACL/junction behavior is tested on disposable Windows fixtures. A clean elevated installer drill remains
a release check. On Linux/macOS this sets mode 0700.
"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Callable, Iterable

from app import runtime

SYSTEM_SID = "*S-1-5-18"
ADMINISTRATORS_SID = "*S-1-5-32-544"


class AclError(RuntimeError):
    pass


def icacls_arguments(path: Path, service_account: str | None = None, extra_accounts: Iterable[str] = ()) -> list[str]:
    grants = [f"{SYSTEM_SID}:(OI)(CI)F", f"{ADMINISTRATORS_SID}:(OI)(CI)F"]
    for account in ([service_account] if service_account else []) + list(extra_accounts):
        if any(ch in account for ch in '(),:*"\r\n') and not account.startswith("*S-"):
            raise AclError(f"Refusing an account name with special characters: {account!r}")
        grants.append(f"{account}:(OI)(CI)M")
    return ["icacls.exe", str(path), "/inheritance:r", "/grant:r", *grants]


def restrict_dir(path: Path, *, service_account: str | None = None, extra_accounts: Iterable[str] = (),
                 is_windows: bool | None = None,
                 run: Callable[..., subprocess.CompletedProcess] | None = None) -> list[str]:
    """Lock one folder down. Returns the command that was run (Windows) or ['chmod 0700'] (POSIX)."""
    windows = (os.name == "nt") if is_windows is None else is_windows
    path = Path(path)
    path.mkdir(parents=True, exist_ok=True)
    if not windows:
        os.chmod(path, 0o700)
        return ["chmod 0700", str(path)]
    argv = icacls_arguments(path, service_account, extra_accounts)
    if run is None:
        from app.desktop.windows_security import protect_private_tree, UnsafePath
        try:
            protect_private_tree(path, ([service_account] if service_account else []) + list(extra_accounts))
        except (UnsafePath, OSError) as exc:
            raise AclError(str(exc)) from None
        return ["Windows ACL replaced", str(path)]
    proc = (run or subprocess.run)(argv, capture_output=True, text=True, timeout=60,
                                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if proc.returncode != 0:
        raise AclError(f"icacls failed for {path} (exit code {proc.returncode}): {(proc.stderr or proc.stdout or '').strip()[-400:]}")
    return argv


def harden_install_dirs(paths: runtime.Paths, *, service_account: str | None = None, extra_accounts: Iterable[str] = (),
                        is_windows: bool | None = None, run=None) -> list[list[str]]:
    """config (keys), data (database files), backups (full data copies) and license."""
    return [restrict_dir(p, service_account=service_account, extra_accounts=extra_accounts, is_windows=is_windows, run=run)
            for p in (paths.config, paths.data, paths.backups, paths.license)]


def describe_acl(path: Path, *, run=None) -> str:
    """What `icacls <folder>` prints (Windows). Used by the manual test to show who can read the folder."""
    if os.name != "nt" and run is None:
        return f"mode {oct(Path(path).stat().st_mode & 0o777)}"
    proc = (run or subprocess.run)(["icacls.exe", str(path)], capture_output=True, text=True, timeout=60)
    return (proc.stdout or proc.stderr or "").strip()
