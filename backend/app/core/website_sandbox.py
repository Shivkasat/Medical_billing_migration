"""
Source-project build runner for the Custom Website Manager (Next.js static export / Vite).

!! SECURITY MODEL - read this before enabling it !!
Building a source project means running code that came from an upload (the framework config file, plugins, loaders). This module
reduces the blast radius, it does NOT make that code trustworthy:
  * it runs only inside the WORKER process, never in a web request, and is OFF unless WEBSITE_BUILD_RUNNER=local;
  * the build runs in a throw-away temp directory, as an unprivileged user when the worker is root, in its own process group with a
    wall-clock timeout, CPU / file-size / process-count limits and a scrubbed environment (no DATABASE_URL, no secrets, own HOME);
  * dependencies are installed with lifecycle scripts DISABLED (--ignore-scripts); only proxy / CA settings are passed on for that step;
  * the build step itself runs in an empty network namespace (only loopback, no route out) when the OS allows it (reported in the build note);
  * the `build` script must be exactly `next build` / `vite build` (website_zip.BUILD_SCRIPT_OK);
  * the OUTPUT is not trusted either: it is zipped and goes back through the same inspector and static processing as an uploaded
    built ZIP, so only allow-listed web files reach the database.
On WINDOWS (typical local development) none of the isolation below is available: no privilege drop, no resource limits, no network isolation; only the
temp directory, scrubbed environment, install scripts disabled, timeouts and output re-inspection apply. The build note says "NOT isolated".
Production should run this in a real container / microVM without access to the application's database or filesystem. Local mode is for
development and trusted tenants only.
"""
from __future__ import annotations

import io
import logging
import os
import shutil
import signal
import subprocess
import tempfile
import time
import zipfile
from pathlib import Path
from posixpath import splitext

from app.config import settings
from app.core import website_zip as wz

try:                                  # POSIX only: on Windows the runner works without these protections (see the module docstring)
    import pwd
    import resource
except ImportError:                   # pragma: no cover
    pwd = resource = None

POSIX = os.name == "posix" and pwd is not None
logger = logging.getLogger("billing.website")

INSTALL_TIMEOUT = 300
BUILD_TIMEOUT = 300
SOURCE_TYPES = ("next_source", "react_vite_source")
OUTPUT_DIR = {"next_source": "out", "react_vite_source": "dist"}
_UNPRIV_USER = "nobody"


class SandboxError(Exception):
    pass


def runner_enabled() -> bool:
    return settings.website_build_runner == "local"


def extract_source(raw: bytes, insp: wz.Inspection, dest: Path) -> int:
    """Write the (already inspected) archive under `dest`. Every path is re-checked and must stay inside `dest`."""
    n = 0
    root = dest.resolve()
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        for info in zf.infolist():
            if info.is_dir() or info.filename.startswith("__MACOSX/"):
                continue
            rel = info.filename[len(insp.root_prefix):]
            if not rel or wz._bad_path(rel):
                continue
            target = (dest / rel).resolve()
            if root not in target.parents:
                raise SandboxError("Unsafe path in the archive.")
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out, 65536)
            n += 1
    return n


def _can_isolate(uid, gid) -> bool:
    """Can a child be started in a network namespace with only loopback (no route out)? Linux only."""
    if not POSIX:
        return False
    try:
        return subprocess.run(["true"], capture_output=True, timeout=10, preexec_fn=_drop_privileges(uid, gid, True)).returncode == 0
    except (OSError, subprocess.SubprocessError, ValueError):
        return False


def _scrubbed_env(home: Path, node_bin: str) -> dict:
    if os.name == "nt":
        keep = {k: os.environ[k] for k in ("SystemRoot", "SYSTEMROOT", "SystemDrive", "COMSPEC", "PATHEXT", "PROCESSOR_ARCHITECTURE",
                                           "NUMBER_OF_PROCESSORS", "OS", "windir") if k in os.environ}
        keep.update({"PATH": node_bin + os.pathsep + os.environ.get("PATH", ""), "USERPROFILE": str(home), "HOME": str(home),
                     "APPDATA": str(home / "AppData"), "LOCALAPPDATA": str(home / "AppData" / "Local"), "TEMP": str(home / "tmp"),
                     "TMP": str(home / "tmp"), "CI": "1", "NEXT_TELEMETRY_DISABLED": "1", "npm_config_update_notifier": "false",
                     "COREPACK_ENABLE_DOWNLOAD_PROMPT": "0", "NO_COLOR": "1"})
        return keep
    return {"PATH": f"{node_bin}:/usr/local/bin:/usr/bin:/bin", "HOME": str(home), "TMPDIR": str(home / "tmp"), "CI": "1",
            "NEXT_TELEMETRY_DISABLED": "1", "npm_config_update_notifier": "false", "COREPACK_ENABLE_DOWNLOAD_PROMPT": "0",
            "LANG": "C.UTF-8", "NO_COLOR": "1"}


# Network settings that the INSTALL step needs to reach the package registry (corporate proxy / custom CA). Never passed to the build step,
# and nothing else from the worker's environment is passed on.
_NET_PASS = ("HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy", "npm_config_proxy", "npm_config_https_proxy",
             "npm_config_noproxy", "npm_config_registry", "NODE_EXTRA_CA_CERTS", "SSL_CERT_FILE", "npm_config_cafile")


def _install_env(env: dict, home: Path) -> dict:
    out = dict(env)
    out.update({k: os.environ[k] for k in _NET_PASS if k in os.environ})
    for k in ("NODE_EXTRA_CA_CERTS", "SSL_CERT_FILE", "npm_config_cafile"):   # the unprivileged user may not be able to read the original path
        if k in out:
            try:
                dst = home / "ca-bundle.pem"
                shutil.copyfile(out[k], dst)
                os.chmod(dst, 0o644)
                out[k] = str(dst)
            except OSError:
                out.pop(k)
    return out


def _limits() -> None:
    if resource is None:
        return
    resource.setrlimit(resource.RLIMIT_CPU, (BUILD_TIMEOUT * 2, BUILD_TIMEOUT * 2))
    resource.setrlimit(resource.RLIMIT_FSIZE, (200 * 1024 * 1024, 200 * 1024 * 1024))
    resource.setrlimit(resource.RLIMIT_NPROC, (512, 512))


def _loopback_up() -> None:
    """A fresh network namespace has `lo` DOWN. Turbopack / PostCSS workers talk to the compiler over 127.0.0.1, so bring only loopback up."""
    import fcntl
    import socket
    import struct
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        req = struct.pack("16sh14x", b"lo", 0)
        flags = struct.unpack("16sh14x", fcntl.ioctl(s.fileno(), 0x8913, req))[1]          # SIOCGIFFLAGS
        fcntl.ioctl(s.fileno(), 0x8914, struct.pack("16sh14x", b"lo", flags | 0x1))       # SIOCSIFFLAGS, IFF_UP


def _drop_privileges(uid: int | None, gid: int | None, isolate_network: bool = False):
    def fn() -> None:
        os.setsid()
        if isolate_network:          # must happen BEFORE the privileges are dropped
            os.unshare(os.CLONE_NEWNET if os.geteuid() == 0 else os.CLONE_NEWUSER | os.CLONE_NEWNET)
            _loopback_up()
        if uid is not None and os.geteuid() == 0:
            os.setgroups([])
            os.setgid(gid)
            os.setuid(uid)
        _limits()
    return fn


def _run(cmd: list[str], cwd: Path, env: dict, timeout: int, uid, gid, isolate: bool = False) -> tuple[int, str]:
    exe = shutil.which(cmd[0], path=env.get("PATH")) or cmd[0]       # finds pnpm.cmd / npm.cmd on Windows
    kw: dict = {}
    if POSIX:
        kw["preexec_fn"] = _drop_privileges(uid, gid, isolate)
    else:
        kw["creationflags"] = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    p = subprocess.Popen([exe] + cmd[1:], cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **kw)
    try:
        out, _ = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            if POSIX:
                os.killpg(p.pid, signal.SIGKILL)
            else:
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True, timeout=30)
        except (OSError, subprocess.SubprocessError):
            pass
        p.communicate()
        raise SandboxError(f"`{' '.join(cmd[-3:])}` timed out after {timeout}s.")
    text = out.decode("utf-8", "replace")
    return p.returncode, text[-1500:]


def _lockfile_cmds(src: Path) -> tuple[list[str], list[str]]:
    if (src / "pnpm-lock.yaml").exists():
        return ["pnpm", "install", "--ignore-scripts", "--frozen-lockfile"], ["pnpm", "run", "build"]
    if (src / "package-lock.json").exists():
        return ["npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund"], ["npm", "run", "build"]
    return ["npm", "install", "--ignore-scripts", "--no-audit", "--no-fund"], ["npm", "run", "build"]


def _force_remove(func, path, exc_info) -> None:
    """Windows keeps node_modules files read-only: clear the flag and retry; never fail the build because cleanup failed."""
    try:
        os.chmod(path, 0o700)
        func(path)
    except OSError:
        pass


def build_source(raw: bytes, insp: wz.Inspection) -> tuple[bytes, str]:
    """Build an inspected source ZIP. Returns (zip of the build output, short human note). Raises SandboxError."""
    if not runner_enabled():
        raise SandboxError("Building source projects is switched off on this server (WEBSITE_BUILD_RUNNER). "
                           "Upload the exported static output instead, or ask the administrator to enable the build runner.")
    out_name = OUTPUT_DIR[insp.detected_type]
    uid = gid = None
    if POSIX and os.geteuid() == 0:
        try:
            pw = pwd.getpwnam(_UNPRIV_USER)
            uid, gid = pw.pw_uid, pw.pw_gid
        except KeyError:
            raise SandboxError("The build runner will not build as root and no unprivileged user exists.")
    node_bin = os.path.dirname(shutil.which("node") or "/usr/bin/node")
    if not shutil.which("node"):
        raise SandboxError("Node.js was not found on this machine (needed to build source projects).")
    started = time.time()
    work = Path(tempfile.mkdtemp(prefix="wsbuild-"))
    try:
        src = work / "src"
        home = work / "home"
        for d in (src, home, home / "tmp", home / "AppData" / "Local"):
            d.mkdir(parents=True)
        extract_source(raw, insp, src)
        if POSIX and uid is not None:
            for base, dirs, files in os.walk(work):
                os.chown(base, uid, gid)
                for f in files:
                    os.chown(os.path.join(base, f), uid, gid)
        env = _scrubbed_env(home, node_bin)
        install, build = _lockfile_cmds(src)
        code, log = _run(install, src, _install_env(env, home), INSTALL_TIMEOUT, uid, gid)
        if code != 0:
            raise SandboxError("Installing dependencies failed: " + log[-700:])
        isolated = _can_isolate(uid, gid)
        benv = dict(env, NODE_ENV="production")
        code, log = _run(build, src, benv, BUILD_TIMEOUT, uid, gid, isolated)
        if code != 0:
            raise SandboxError("The build failed: " + log[-900:])
        out = src / out_name
        if not out.is_dir():
            raise SandboxError(f"The build finished but produced no `{out_name}/` folder "
                               + ("(Next.js needs `output: \"export\"`)." if out_name == "out" else "(check Vite's outDir)."))
        buf = io.BytesIO()
        count = total = 0
        root = out.resolve()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for path in sorted(root.rglob("*")):
                if path.is_symlink() or not path.is_file():
                    continue
                rel = path.relative_to(root).as_posix()
                size = path.stat().st_size
                total += size
                count += 1
                if count > wz.MAX_FILES or total > wz.MAX_TOTAL_UNCOMPRESSED:
                    raise SandboxError("The build output is too large.")
                zf.write(path, rel)
        data = buf.getvalue()
        note = (f"Built from source in {int(time.time() - started)}s ({count} output files; "
                f"build network {'isolated' if isolated else 'NOT isolated on this host'}).")
        return data, note
    finally:
        shutil.rmtree(work, onerror=_force_remove)
