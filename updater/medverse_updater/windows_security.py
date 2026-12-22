"""Windows execution-directory boundary, using handles rather than resolved links.

Mirrored into app.desktop.windows_security (a drift test keeps the copies equal).
No Windows security APIs are loaded on other operating systems.
"""
from __future__ import annotations

import ctypes
import os
import uuid
from contextlib import contextmanager, ExitStack
from pathlib import Path

ADMIN = "S-1-5-32-544"
SYSTEM = "S-1-5-18"
# Windows servicing legitimately owns/writes inherited Program Files content.
# This exact OS identity does not grant trust to arbitrary service accounts.
TRUSTED_INSTALLER = "S-1-5-80-956008885-3418522649-1831038044-1853292631-2271478464"
TRUSTED = {ADMIN, SYSTEM, TRUSTED_INSTALLER}
WRITE_MASK = 0x500D0156  # generic write/all, DELETE/WRITE_DAC/WRITE_OWNER, file/dir writes


class UnsafePath(RuntimeError):
    pass


def validate_acl(owner, rules, *, writers=(), owners=(), ancestor=False):
    if owner not in TRUSTED | set(owners):
        raise UnsafePath("Execution directory has an untrusted owner; reinstall using an administrator.")
    mask = (0x500D0040 if ancestor else WRITE_MASK)
    for kind, flags, rights, sid in rules:
        if flags & 8:  # INHERIT_ONLY does not grant access to this object
            continue
        if kind == 1:  # ordinary deny ACE
            continue
        if kind != 0:  # refuse callback/object/unknown ACE forms rather than guessing
            raise UnsafePath("Unsupported execution-directory access rule.")
        if rights & mask and sid not in TRUSTED | set(writers):
            raise UnsafePath("Execution files are writable by an untrusted account; rerun the full installer.")


def _api():
    from ctypes import wintypes as W
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    a = ctypes.WinDLL("advapi32", use_last_error=True)
    k.CreateFileW.argtypes = [W.LPCWSTR, W.DWORD, W.DWORD, W.LPVOID, W.DWORD, W.DWORD, W.HANDLE]
    k.CreateFileW.restype = W.HANDLE
    k.CloseHandle.argtypes = [W.HANDLE]
    k.LocalFree.argtypes = [W.LPVOID]
    k.LocalFree.restype = W.LPVOID
    a.GetSecurityInfo.argtypes = [W.HANDLE, W.DWORD, W.DWORD, ctypes.POINTER(W.LPVOID), W.LPVOID,
                                  ctypes.POINTER(W.LPVOID), W.LPVOID, ctypes.POINTER(W.LPVOID)]
    a.GetSecurityInfo.restype = W.DWORD
    a.ConvertSidToStringSidW.argtypes = [W.LPVOID, ctypes.POINTER(W.LPWSTR)]
    a.GetAce.argtypes = [W.LPVOID, W.DWORD, ctypes.POINTER(W.LPVOID)]
    a.ConvertStringSecurityDescriptorToSecurityDescriptorW.argtypes = [W.LPCWSTR, W.DWORD, ctypes.POINTER(W.LPVOID), W.LPVOID]
    a.GetSecurityDescriptorDacl.argtypes = [W.LPVOID, ctypes.POINTER(W.BOOL), ctypes.POINTER(W.LPVOID), ctypes.POINTER(W.BOOL)]
    a.SetSecurityInfo.argtypes = [W.HANDLE, W.DWORD, W.DWORD, W.LPVOID, W.LPVOID, W.LPVOID, W.LPVOID]
    a.SetSecurityInfo.restype = W.DWORD
    return k, a


def _fail(message):
    raise UnsafePath(message + f" (Windows error {ctypes.get_last_error()})")


class Handle:
    def __init__(self, path, *, writable=False, deny_writers=True):
        from ctypes import wintypes as W
        self.path = Path(path)
        self.k, self.a = _api()
        # Exclude write/delete sharing: reject pre-existing writable handles too,
        # rather than assuming changing an ACL revokes already granted access.
        access = 0x20080 | (1 if deny_writers else 0) | (0x40000 if writable else 0)
        self.handle = self.k.CreateFileW(str(self.path), access, 1 if deny_writers else 3, None, 3, 0x02200000, None)
        if self.handle == ctypes.c_void_p(-1).value:
            _fail("Cannot lock execution path")
        try:
            # FILE_ATTRIBUTE_TAG_INFO: inspect the opened object, not a followed link.
            info = (W.DWORD * 2)()
            self.k.GetFileInformationByHandleEx.argtypes = [W.HANDLE, ctypes.c_int, W.LPVOID, W.DWORD]
            if not self.k.GetFileInformationByHandleEx(self.handle, 9, ctypes.byref(info), ctypes.sizeof(info)):
                _fail("Cannot inspect execution path")
            if info[0] & 0x400:
                raise UnsafePath("Reparse points are not allowed in execution paths.")
        except BaseException:
            self.close()
            raise

    def close(self):
        if self.handle is not None:
            self.k.CloseHandle(self.handle)
            self.handle = None

    def acl(self):
        from ctypes import wintypes as W
        owner, dacl, sd = W.LPVOID(), W.LPVOID(), W.LPVOID()
        error = self.a.GetSecurityInfo(self.handle, 1, 5, ctypes.byref(owner), None, ctypes.byref(dacl), None, ctypes.byref(sd))
        if error:
            raise UnsafePath(f"Cannot inspect execution ACL (Windows error {error}).")
        def sid_text(ptr):
            text = W.LPWSTR()
            if not self.a.ConvertSidToStringSidW(ptr, ctypes.byref(text)):
                _fail("Cannot inspect ACL identity")
            try:
                return text.value
            finally:
                self.k.LocalFree(ctypes.cast(text, W.LPVOID))
        try:
            if not dacl:
                raise UnsafePath("An execution path has no restrictive ACL.")
            count = ctypes.c_ushort.from_address(dacl.value + 4).value
            rules = []
            for index in range(count):
                ace = W.LPVOID()
                if not self.a.GetAce(dacl, index, ctypes.byref(ace)):
                    _fail("Cannot inspect ACL entry")
                kind, flags = (ctypes.c_ubyte.from_address(ace.value + n).value for n in (0, 1))
                rights = W.DWORD.from_address(ace.value + 4).value
                sid = sid_text(ace.value + 8) if kind in (0, 1) else "unsupported"
                rules.append((kind, flags, rights, sid))
            return sid_text(owner), rules
        finally:
            self.k.LocalFree(sd)

    def check(self, **kw):
        validate_acl(*self.acl(), **kw)

    def replace_acl(self, *, readers=(), writers=(), readers_inherit=True):
        from ctypes import wintypes as W
        grants = [(SYSTEM, "FA", 'OICI'), (ADMIN, "FA", 'OICI'), *[(s, "FRFX", 'OICI' if readers_inherit else '') for s in readers], *[(s, "0x1301bf", 'OICI') for s in writers]]
        for sid, _, _ in grants:
            if not sid.startswith("S-") or any(c not in "S-0123456789" for c in sid):
                raise UnsafePath("Invalid ACL identity")
        sddl = "D:P" + "".join(f"(A;{flags};{rights};;;{sid})" for sid, rights, flags in grants)
        sd = W.LPVOID()
        if not self.a.ConvertStringSecurityDescriptorToSecurityDescriptorW(sddl, 1, ctypes.byref(sd), None):
            _fail("Cannot build execution ACL")
        try:
            present, defaulted, dacl = W.BOOL(), W.BOOL(), W.LPVOID()
            if not self.a.GetSecurityDescriptorDacl(sd, ctypes.byref(present), ctypes.byref(dacl), ctypes.byref(defaulted)):
                _fail("Cannot read replacement ACL")
            error = self.a.SetSecurityInfo(self.handle, 1, 0x80000004, None, None, dacl, None)
            if error:
                raise UnsafePath(f"Cannot protect execution directory (Windows error {error}).")
        finally:
            self.k.LocalFree(sd)


@contextmanager
def locked(path, **kw):
    handle = Handle(path, **kw)
    try:
        yield handle
    finally:
        handle.close()


@contextmanager
def execution_boundary(home):
    """Hold the protected home/updates roots for the entire updater run."""
    if os.name != "nt":
        yield
        return
    home = Path(home).absolute()
    with ExitStack() as stack:
        for parent in reversed(home.parents):
            stack.enter_context(locked(parent))  # pin ancestors; reject junctions before following descendants
        root = stack.enter_context(locked(home))
        root.check()
        updates = stack.enter_context(locked(home / "updates"))
        updates.check()
        check_tree(home / "updates")
        yield


def check_tree(path, *, deny_writers=True):
    with locked(path, deny_writers=deny_writers) as root:
        root.check()
    for directory, names, files in os.walk(path, followlinks=False):
        for name in (*names, *files):
            with locked(Path(directory) / name, deny_writers=deny_writers) as item:
                item.check()


def _create_directory(path):
    from ctypes import wintypes as W
    k, a = _api()
    sd = W.LPVOID()
    if not a.ConvertStringSecurityDescriptorToSecurityDescriptorW(
            "O:BAG:BAD:P(A;OICI;FA;;;SY)(A;OICI;FA;;;BA)(A;OICI;FRFX;;;AU)", 1, ctypes.byref(sd), None):
        _fail("Cannot create protected directory descriptor")
    class Attributes(ctypes.Structure):
        _fields_ = [("length", W.DWORD), ("descriptor", W.LPVOID), ("inherit", W.BOOL)]
    attributes = Attributes(ctypes.sizeof(Attributes), sd, False)
    k.CreateDirectoryW.argtypes = [W.LPCWSTR, ctypes.POINTER(Attributes)]
    try:
        if not k.CreateDirectoryW(str(path), ctypes.byref(attributes)):
            _fail("Cannot create protected execution directory")
    finally:
        k.LocalFree(sd)


def prepare_execution_dirs(home, service_account="NT SERVICE\\Medverse"):
    """Installer-only: protect the parent before writing any executable content.

    Unsafe execution subtrees are renamed as opaque quarantine directories. They
    are never traversed, copied or executed. Shop data/config/backups are retained.
    An untrusted/reparse home itself is refused rather than taken over.
    """
    if os.name != "nt":
        return []
    home = Path(home).absolute()
    quarantine = []
    with ExitStack() as stack:
        for parent in reversed(home.parents):
            stack.enter_context(locked(parent))
        if not home.exists():
            _create_directory(home)
        root = stack.enter_context(locked(home, writable=True))
        owner, _ = root.acl()
        if owner not in TRUSTED:
            raise UnsafePath("Medverse home has an untrusted owner. Move the existing installation aside with administrator assistance; its shop data was not changed.")
        root.replace_acl(readers=("S-1-5-11",), readers_inherit=False)
        for name in ("config", "data", "license", "backups"):
            path = home / name
            if path.exists() or path.is_symlink():
                with locked(path) as private:
                    owner, _ = private.acl()
                    if owner not in TRUSTED:
                        raise UnsafePath("A shop-data directory has an untrusted owner; it was not modified.")
            else:
                _create_directory(path)
                with locked(path, writable=True) as private:
                    private.replace_acl()
        for name in ("updates", "service"):
            path = home / name
            if path.exists() or path.is_symlink():
                try:
                    # Setup itself has its /LOG file open under updates. This
                    # pass checks ownership/ACL/link metadata; the updater uses
                    # deny_writers=True before copying/running any executable.
                    check_tree(path, deny_writers=False)
                except UnsafePath:
                    # The protected parent prevents a standard account creating a
                    # replacement between inspection and rename. No links followed.
                    saved = home / ("quarantine-" + name + "-" + uuid.uuid4().hex)
                    os.replace(path, saved)
                    quarantine.append(str(saved))
            if not path.exists():
                _create_directory(path)
        # Logs are service-writable runtime data, never executable payloads.
        # Keep link/owner/ACL validation, but admit this service's legitimate
        # runtime files instead of quarantining them on every upgrade.
        logs = home / "logs"
        if not logs.exists() and not logs.is_symlink():
            _create_directory(logs)
        runtime_writers = ()
        try:
            runtime_writers = (account_sid(service_account),)
        except UnsafePath:
            pass  # Fresh install: the virtual account may not exist yet.
        with locked(logs, deny_writers=False) as root_logs:
            root_logs.check(writers=runtime_writers)
        for directory, names, files in os.walk(logs, followlinks=False):
            for name in (*names, *files):
                with locked(Path(directory) / name, deny_writers=False) as item:
                    item.check(writers=runtime_writers, owners=runtime_writers)
    return quarantine


def protect_policy_files(home):
    if os.name != "nt":
        return
    for name in ("install.json", "updater.json"):
        path = Path(home) / "config" / name
        if path.exists():
            with locked(path, writable=True) as file:
                owner, _ = file.acl()
                if owner not in TRUSTED:
                    raise UnsafePath("Update policy has an untrusted owner; it was not adopted.")
                file.replace_acl(readers=("S-1-5-11",))


@contextmanager
def trusted_file(path):
    if os.name != "nt":
        yield
        return
    path = Path(path).absolute()
    with ExitStack() as stack:
        for parent in reversed(path.parents):
            stack.enter_context(locked(parent))
        file = stack.enter_context(locked(path))
        file.check()
        yield


def account_sid(account):
    from ctypes import wintypes as W
    k, a = _api()
    a.LookupAccountNameW.argtypes = [W.LPCWSTR, W.LPCWSTR, W.LPVOID, ctypes.POINTER(W.DWORD), W.LPWSTR, ctypes.POINTER(W.DWORD), ctypes.POINTER(W.DWORD)]
    size, domain_size, kind = W.DWORD(), W.DWORD(), W.DWORD()
    a.LookupAccountNameW(None, account, None, ctypes.byref(size), None, ctypes.byref(domain_size), ctypes.byref(kind))
    if not size.value:
        if account.casefold().startswith("nt service\\"):
            # Uninstall removes name lookup registration, not the deterministic
            # virtual identity on retained files. Ask Windows to resolve that
            # identity; never infer a trusted writer from an existing ACL.
            import re
            import subprocess
            name = account[len("NT SERVICE\\"):]
            if not name or len(name) > 256 or any(c in name for c in "\\/\r\n\x00"):
                raise UnsafePath("Invalid virtual service name")
            k.GetSystemDirectoryW.argtypes = [W.LPWSTR, W.UINT]
            k.GetSystemDirectoryW.restype = W.UINT
            system = ctypes.create_unicode_buffer(32768)
            length = k.GetSystemDirectoryW(system, len(system))
            if not length or length >= len(system):
                _fail("Cannot locate Windows service manager")
            try:
                result = subprocess.run([str(Path(system.value) / "sc.exe"), "showsid", name],
                    capture_output=True, text=True, errors="replace", timeout=15,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            except (OSError, subprocess.TimeoutExpired) as exc:
                raise UnsafePath("Cannot resolve retained virtual service identity") from exc
            found = re.findall(r"\bS-1-5-80-(?:\d+-){4}\d+\b", result.stdout)
            if result.returncode == 0 and found:
                return found[-1]
            raise UnsafePath("Cannot resolve retained virtual service identity")
        _fail("Cannot resolve service account")
    sid = ctypes.create_string_buffer(size.value)
    domain = ctypes.create_unicode_buffer(domain_size.value)
    if not a.LookupAccountNameW(None, account, sid, ctypes.byref(size), domain, ctypes.byref(domain_size), ctypes.byref(kind)):
        _fail("Cannot resolve service account")
    text = W.LPWSTR()
    if not a.ConvertSidToStringSidW(sid, ctypes.byref(text)):
        _fail("Cannot read service identity")
    try:
        return text.value
    finally:
        k.LocalFree(ctypes.cast(text, W.LPVOID))


def protect_private_tree(path, accounts=()):
    """Replace all explicit ACLs too; never follow reparse points or take ownership."""
    writers = tuple(account_sid(account) for account in accounts if account)
    path = Path(path)
    if not path.exists():
        _create_directory(path)
    def protect(item):
        with locked(item, writable=True) as handle:
            owner, _ = handle.acl()
            if owner not in TRUSTED | set(writers):
                raise UnsafePath("A private-data file has an untrusted owner; it was not adopted.")
            # Policy files stay admin-writable even though their containing config
            # directory allows the service to maintain other application settings.
            policy = item.parent.name == 'config' and item.name in ('updater.json', 'install.json')
            handle.replace_acl(readers=("S-1-5-11",) if policy else (), writers=() if policy else writers)
    protect(path)
    for directory, names, files in os.walk(path, followlinks=False):
        for name in (*names, *files):
            protect(Path(directory) / name)
