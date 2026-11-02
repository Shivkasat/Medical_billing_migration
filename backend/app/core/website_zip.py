"""
Secure inspection of an uploaded custom-website ZIP (Custom Website Manager).

NOTHING is ever extracted to disk and NOTHING from the archive is executed: the ZIP is read in memory, member by member, in
bounded chunks. The result says what the archive is (built static output / static HTML-CSS-JS site / React-Vite source) and
whether it is acceptable. Any error => the upload is refused (the caller keeps the previous version untouched).

What is checked (errors refuse the upload, warnings are advisory):
  * real ZIP signature, size cap on the archive, file-count cap, per-file and total uncompressed caps;
  * every member's bytes are really counted while reading and must match the size the archive declares (a lying header = zip bomb
    trick), plus a compression-ratio guard; CRC errors surface as a corrupt archive;
  * path safety: absolute paths, drive letters, `..`, backslashes, NUL / control characters, symlinks, case-insensitive duplicates;
  * encrypted members, nested archives, server-side / executable file types, secrets (.env, keys), .git, node_modules;
  * only an allow-list of web file types is accepted;
  * type detection + required entry point (index.html at the root; React/Vite source needs a package.json that depends on vite);
  * Next.js is REFUSED outright (SSR, static export, App / Pages Router, source or exported output): nothing is built or published.
    Supported: React + Vite (source or built output) and plain HTML/CSS/JavaScript. A deployment manifest is added to the report.
Warnings (heuristic, NOT a guarantee): no use of the ShivBilling public API, calls to other hosts, possible hard-coded product data,
tenant ids in source, install lifecycle scripts in package.json, scripts inside SVG.

The business rules stay on the server: whatever a frontend does, prices / stock / discounts / tenant / branch are re-validated by the
existing backend. This inspection is a hygiene gate, not the security boundary. The deployment phase MUST re-validate and must not run
uploaded code on the application server.
"""
from __future__ import annotations

import io
import json
import re
import stat
import zipfile
from dataclasses import dataclass, field
from posixpath import basename, splitext

MAX_ZIP_BYTES = 25 * 1024 * 1024            # the archive itself
MAX_TOTAL_UNCOMPRESSED = 150 * 1024 * 1024
MAX_FILE_BYTES = 30 * 1024 * 1024
MAX_FILES = 3000
MAX_PATH_LEN = 240
MAX_RATIO = 200                              # uncompressed / compressed, only judged for files > 1 MB
SCAN_BYTES = 2 * 1024 * 1024                 # text kept per file for the advisory scans
MAX_REPORTED = 40                            # errors / warnings kept in the report

DETECTED_TYPES = ("built_static", "static_site", "react_vite_source", "next_unsupported")
# Old rows written before Next.js was dropped keep this value. They are never deleted, but they can no longer be built or re-published.
LEGACY_NEXT_TYPE = "next_source"
UNSUPPORTED_TYPES = ("next_unsupported", LEGACY_NEXT_TYPE)

NEXT_MESSAGE = ("Next.js projects are currently not supported. Please upload a React + Vite project or a plain HTML/CSS/JavaScript website.")

# The ONLY build commands a source project may declare. The build runner executes `<package manager> run build`, so the script itself
# must be a plain Vite build (optionally type-checked first), not an arbitrary shell line.
BUILD_SCRIPT_OK = re.compile(r"^(tsc( -b| --noEmit| -p [A-Za-z0-9_./-]+)? && )?vite build( --mode [A-Za-z0-9_-]+)?$")
VITE_CONFIGS = ("vite.config.js", "vite.config.ts", "vite.config.mjs", "vite.config.mts", "vite.config.cjs", "vite.config.cts")
_NEXT_CONFIG = re.compile(r"^next\.config\.(js|mjs|cjs|ts|mts|cts)$")
_NEXT_HTML = re.compile(r"""id=["']__next["']|__NEXT_DATA__|self\.__next_f|/_next/static/""", re.I)
_OUT_DIR = re.compile(r"""\boutDir\s*:\s*(["'`])([^"'`]*)\1""")
_OUT_DIR_ANY = re.compile(r"\boutDir\s*:")
_BASE = re.compile(r"""\bbase\s*:\s*(["'`])([^"'`]*)\1""")
_MODULE_SCRIPT = re.compile(r"""<script[^>]+type=["']module["'][^>]*\ssrc=["']([^"']+)["']""", re.I)
_MODULE_SCRIPT2 = re.compile(r"""<script[^>]+\ssrc=["']([^"']+)["'][^>]*type=["']module["']""", re.I)
ROUTER_PACKAGES = ("react-router-dom", "react-router", "@tanstack/react-router", "wouter")

ALLOWED_EXT = {
    ".html", ".htm", ".css", ".js", ".mjs", ".cjs", ".json", ".map", ".txt", ".md", ".xml", ".webmanifest",
    ".svg", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif", ".ico",
    ".woff", ".woff2", ".ttf", ".otf", ".eot",
    ".mp4", ".webm",
    ".ts", ".tsx", ".mts", ".cts", ".jsx", ".scss", ".sass", ".less", ".vue", ".lock", ".yaml", ".yml",
}
ALLOWED_NAMES = {"license", "readme", ".gitignore", ".nvmrc", ".editorconfig", ".prettierrc", ".browserslistrc", "yarn.lock",
                 ".env.example", ".env.sample"}
DENIED_EXT = {
    ".php", ".phtml", ".php3", ".php4", ".php5", ".phar", ".py", ".pyc", ".pyw", ".rb", ".pl", ".cgi", ".sh", ".bash", ".zsh",
    ".bat", ".cmd", ".ps1", ".psm1", ".vbs", ".wsf", ".exe", ".dll", ".so", ".dylib", ".bin", ".com", ".scr", ".msi", ".jar", ".war",
    ".asp", ".aspx", ".jsp", ".jspx", ".cfm", ".lnk", ".apk", ".dmg",
}
ARCHIVE_EXT = {".zip", ".tar", ".gz", ".tgz", ".bz2", ".xz", ".7z", ".rar", ".z"}
SECRET_EXT = {".pem", ".key", ".p12", ".pfx", ".crt", ".cer", ".keystore", ".jks"}
SECRET_NAMES = {".npmrc", ".yarnrc", ".netrc", ".htpasswd", ".htaccess", "id_rsa", "id_ed25519", "credentials"}
IGNORED_NAMES = {".ds_store", "thumbs.db"}
SCAN_EXT = {".html", ".htm", ".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx", ".mts", ".cts", ".vue", ".json", ".svg"}

_CTRL = re.compile(r"[\x00-\x1f\x7f]")
_DRIVE = re.compile(r"^[a-zA-Z]:")
_URL_HOST = re.compile(r"https?://([a-z0-9.-]+\.[a-z]{2,})", re.I)
_TENANT_ID = re.compile(r"""["'`]?(client_?id|tenant_?id|clientId|tenantId)["'`]?\s*[:=]""")
_SVG_SCRIPT = re.compile(r"<script|\son[a-z]+\s*=", re.I)
_DATA_KEYS = re.compile(r'"(price|mrp|selling_price|stock|stock_qty|discount)"\s*:', re.I)
_PUBLIC_API = "/api/storefront/public"
# hosts that are normal inside a page and are not a data dependency
_BENIGN_HOSTS = {"www.w3.org", "w3.org", "schema.org", "www.schema.org", "fonts.googleapis.com", "fonts.gstatic.com", "reactjs.org",
                 "react.dev", "github.com", "developer.mozilla.org", "xmlns.com", "purl.org", "ogp.me"}


@dataclass
class Inspection:
    ok: bool = False
    detected_type: str = "unknown"
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    file_count: int = 0
    total_bytes: int = 0
    root_prefix: str = ""
    entry: str | None = None
    uses_public_api: bool = False
    external_hosts: list[str] = field(default_factory=list)
    package: dict = field(default_factory=dict)   # {"name", "has_vite", "build_script", ...} for React/Vite source
    manifest: dict = field(default_factory=dict)  # deployment manifest: framework, versions, package manager, build, output, mode

    def err(self, msg: str) -> None:
        if len(self.errors) < MAX_REPORTED and msg not in self.errors:
            self.errors.append(msg)

    def warn(self, msg: str) -> None:
        if len(self.warnings) < MAX_REPORTED and msg not in self.warnings:
            self.warnings.append(msg)

    def to_report(self) -> dict:
        return {
            "detected_type": self.detected_type, "file_count": self.file_count, "total_bytes": self.total_bytes,
            "root_prefix": self.root_prefix, "entry": self.entry, "errors": self.errors, "warnings": self.warnings,
            "uses_public_api": self.uses_public_api, "external_hosts": self.external_hosts, "package": self.package,
            "manifest": self.manifest,
            "limits": {"max_zip_mb": MAX_ZIP_BYTES // (1024 * 1024), "max_files": MAX_FILES,
                       "max_unpacked_mb": MAX_TOTAL_UNCOMPRESSED // (1024 * 1024)},
        }


def _bad_path(name: str) -> str | None:
    """Reason a member path is unsafe, else None. Names are judged exactly as stored in the archive."""
    if not name or len(name) > MAX_PATH_LEN:
        return "path is empty or too long"
    if _CTRL.search(name):
        return "path contains control characters"
    if "\\" in name:
        return "path uses backslashes"
    if name.startswith("/") or _DRIVE.match(name):
        return "absolute path"
    if any(part == ".." for part in name.split("/")):
        return "path escapes the archive folder (..)"
    return None


def _is_symlink(info: zipfile.ZipInfo) -> bool:
    mode = info.external_attr >> 16
    return bool(mode) and stat.S_ISLNK(mode)


def _common_root(names: list[str]) -> str:
    """'site/' when every file sits inside one top-level folder (a zipped folder), else ''."""
    tops = {n.split("/", 1)[0] for n in names if "/" in n}
    if len(tops) == 1 and all("/" in n for n in names):
        return next(iter(tops)) + "/"
    return ""


def inspect_zip(raw: bytes) -> Inspection:
    r = Inspection()
    if len(raw) > MAX_ZIP_BYTES:
        r.err(f"The ZIP is larger than {MAX_ZIP_BYTES // (1024 * 1024)} MB.")
        return r
    if len(raw) < 22 or not raw.startswith(b"PK\x03\x04"):
        r.err("This is not a ZIP file.")
        return r
    try:
        zf = zipfile.ZipFile(io.BytesIO(raw))
    except (zipfile.BadZipFile, NotImplementedError, ValueError):
        r.err("The ZIP file is corrupt or unsupported.")
        return r

    with zf:
        infos = [i for i in zf.infolist() if not i.is_dir()]
        if len(zf.infolist()) > MAX_FILES * 2 or len(infos) > MAX_FILES:
            r.err(f"The ZIP has more than {MAX_FILES} files.")
            return r
        if not infos:
            r.err("The ZIP is empty.")
            return r

        kept: list[zipfile.ZipInfo] = []
        seen: set[str] = set()
        for info in infos:
            name = info.filename
            base = basename(name).lower()
            if name.startswith("__MACOSX/") or base in IGNORED_NAMES:
                continue
            reason = _bad_path(name)
            if reason:
                r.err(f"Unsafe file path '{name[:80]}': {reason}.")
                continue
            low = name.lower()
            if low in seen:
                r.err(f"Duplicate file name '{name[:80]}'.")
                continue
            seen.add(low)
            kept.append(info)
        r.file_count = len(kept)
        if r.errors:
            return r

        root = _common_root([i.filename for i in kept])
        r.root_prefix = root
        rel = {i.filename: i.filename[len(root):] for i in kept}
        why = _next_path_reason(set(rel.values()))
        if why:
            _reject_next(r, why)
            return r

        texts: dict[str, str] = {}
        total = 0
        for info in kept:
            path = rel[info.filename]
            parts = path.split("/")
            base = parts[-1].lower()
            ext = splitext(base)[1]
            shown = path[:80]
            if info.flag_bits & 0x1:
                r.err(f"'{shown}' is password-protected.")
                continue
            if _is_symlink(info):
                r.err(f"'{shown}' is a symbolic link.")
                continue
            if ".git" in parts[:-1] or base == ".git":
                r.err("The ZIP contains a .git folder - remove it.")
                continue
            if "node_modules" in parts[:-1]:
                r.err("The ZIP contains node_modules - remove it (dependencies are installed by the build, not uploaded).")
                continue
            if (base.startswith(".env") and base not in (".env.example", ".env.sample")) or base in SECRET_NAMES or ext in SECRET_EXT:
                r.err(f"'{shown}' looks like a secret / credential file - remove it.")
                continue
            if ext in ARCHIVE_EXT:
                r.err(f"'{shown}' is an archive inside the ZIP (nested archives are not allowed).")
                continue
            if ext in DENIED_EXT:
                r.err(f"'{shown}' is a server-side or executable file type ({ext}).")
                continue
            if ext not in ALLOWED_EXT and base not in ALLOWED_NAMES:
                r.err(f"'{shown}' has a file type that is not allowed ({ext or 'no extension'}).")
                continue
            if info.file_size > MAX_FILE_BYTES:
                r.err(f"'{shown}' is larger than {MAX_FILE_BYTES // (1024 * 1024)} MB.")
                continue
            if info.compress_size > 0 and info.file_size > 1024 * 1024 and info.file_size / info.compress_size > MAX_RATIO:
                r.err(f"'{shown}' has a suspicious compression ratio.")
                continue
            total += info.file_size
            if total > MAX_TOTAL_UNCOMPRESSED:
                r.err(f"The unpacked size is larger than {MAX_TOTAL_UNCOMPRESSED // (1024 * 1024)} MB.")
                break
        r.total_bytes = total
        if r.errors:
            return r

        # Second pass: really count every member's bytes (declared sizes are not trusted) and keep bounded text for the scans.
        counted = 0
        for info in kept:
            path = rel[info.filename]
            ext = splitext(path.lower())[1]
            want_text = ext in SCAN_EXT
            buf = bytearray()
            n = 0
            try:
                with zf.open(info) as fh:
                    while True:
                        chunk = fh.read(65536)
                        if not chunk:
                            break
                        n += len(chunk)
                        counted += len(chunk)
                        if n > info.file_size or counted > MAX_TOTAL_UNCOMPRESSED:
                            raise ValueError("size")
                        if want_text and len(buf) < SCAN_BYTES:
                            buf += chunk[: SCAN_BYTES - len(buf)]
            except ValueError:
                r.err(f"'{path[:80]}' is larger than the size the ZIP declares (tampered archive).")
                return r
            except (zipfile.BadZipFile, RuntimeError, NotImplementedError, OSError, EOFError):
                r.err(f"'{path[:80]}' is corrupt inside the ZIP.")
                return r
            if n != info.file_size:
                r.err(f"'{path[:80]}' does not match the size the ZIP declares (corrupt or tampered).")
                return r
            if want_text:
                texts[path] = buf.decode("utf-8", "replace")

    _classify(r, set(rel.values()), texts)
    _advisory_scans(r, texts)
    r.ok = not r.errors
    return r


def _next_path_reason(paths: set[str]) -> str | None:
    """Next.js is recognised by its own files, never by a folder name alone: next.config.*, or the `_next/` / `.next/` output folders."""
    for p in paths:
        parts = p.split("/")
        if len(parts) <= 2 and _NEXT_CONFIG.match(parts[-1]):
            return f"{parts[-1]} found"
        if "_next" in parts[:-1] or ".next" in parts[:-1]:
            return "a _next/ or .next/ build folder was found"
    return None


def _reject_next(r: Inspection, why: str) -> None:
    """Next.js (SSR, static export, App Router, Pages Router, source or exported output) is refused. Nothing is built, converted or published."""
    r.detected_type = "next_unsupported"
    r.entry = None
    r.package = {"framework": "next"}
    r.manifest = {"framework": "nextjs", "framework_label": "Next.js", "supported": False, "detected_because": why,
                  "deployment_type": None, "deployment_label": "Not supported"}
    r.err(NEXT_MESSAGE)


def _package_manager(paths: set[str], pkg: dict, r: Inspection) -> tuple[str, str | None, bool]:
    """(manager, lockfile, yarn_berry). The lockfile decides; the package.json `packageManager` field breaks a tie."""
    found = [(m, f) for m, f in (("pnpm", "pnpm-lock.yaml"), ("yarn", "yarn.lock"), ("npm", "package-lock.json")) if f in paths]
    declared = str(pkg.get("packageManager") or "").split("@")[0].strip().lower()
    berry = False
    pm_field = str(pkg.get("packageManager") or "")
    if pm_field.lower().startswith("yarn@"):
        try:
            berry = int(pm_field.split("@", 1)[1].split(".", 1)[0]) >= 2
        except ValueError:
            berry = False
    if ".yarnrc.yml" in paths:
        berry = True
    if len(found) > 1:
        r.warn("More than one lockfile was found (" + ", ".join(f for _, f in found) + "). Keep only the one of the package manager you use.")
        pick = next((x for x in found if x[0] == declared), found[0])
    elif found:
        pick = found[0]
    else:
        r.warn("No lockfile (package-lock.json, pnpm-lock.yaml or yarn.lock). The install is not reproducible: add your lockfile to the ZIP.")
        return (declared if declared in ("npm", "pnpm", "yarn") else "npm"), None, berry
    return pick[0], pick[1], (berry and pick[0] == "yarn")


def _classify(r: Inspection, paths: set[str], texts: dict[str, str]) -> None:
    has_index = "index.html" in paths
    if "package.json" in paths:
        try:
            pkg = json.loads(texts.get("package.json", "{}") or "{}")
            if not isinstance(pkg, dict):
                raise ValueError
        except ValueError:
            r.err("package.json is not valid JSON.")
            return
        deps: dict = {}
        for key in ("dependencies", "devDependencies"):
            if isinstance(pkg.get(key), dict):
                deps.update(pkg[key])
        scripts = pkg.get("scripts") if isinstance(pkg.get("scripts"), dict) else {}
        if "next" in deps:
            _reject_next(r, "package.json depends on `next`")
            return
        if "vite" not in deps:
            r.err("package.json found but it is not a Vite project. Supported: a React + Vite source project, built static output, or plain HTML/CSS/JS.")
            return
        _classify_vite(r, paths, texts, pkg, deps, scripts)
        return
    if not has_index:
        r.err("No index.html at the root of the ZIP (zip the contents of the site folder, or a single top-level folder).")
        return
    r.entry = "index.html"
    html = texts.get("index.html", "")
    if _NEXT_HTML.search(html):
        _reject_next(r, "index.html carries Next.js markers (__next / /_next/static/)")
        return
    if re.search(r"""<script[^>]+src=["']/?src/""", html, re.I):
        r.err("index.html points to /src/ source files but there is no package.json. Upload the full Vite project, or the built output.")
        return
    built = re.search(r"""<script[^>]+type=["']module["'][^>]+src=["']/?assets/""", html, re.I) or \
        re.search(r"""<script[^>]+src=["']/?assets/[^"']+-[A-Za-z0-9_-]{6,}\.m?js""", html, re.I)
    r.detected_type = "built_static" if built else "static_site"
    if built:
        r.manifest = {"framework": "static-output", "framework_label": "Built static output", "supported": True,
                      "deployment_type": "static_website", "deployment_label": "Static Website", "needs_build": False,
                      "build_command": None, "output_dir": ".", "entry": "index.html"}
    else:
        r.manifest = {"framework": "html", "framework_label": "HTML/CSS/JavaScript", "supported": True,
                      "deployment_type": "static_website", "deployment_label": "Static Website", "needs_build": False,
                      "build_command": None, "output_dir": ".", "entry": "index.html"}


def _vite_config(paths: set[str], texts: dict[str, str]) -> tuple[str | None, str]:
    for name in VITE_CONFIGS:
        if name in paths:
            return name, texts.get(name, "")
    return None, ""


def _classify_vite(r: Inspection, paths: set[str], texts: dict[str, str], pkg: dict, deps: dict, scripts: dict) -> None:
    """React + Vite SOURCE project: must stay a React project. It is built by `<pm> run build` and its output folder is published as static files."""
    if "index.html" not in paths:
        r.err("A Vite project needs index.html at the project root.")
        return
    if not any(p.startswith("src/") for p in paths):
        r.err("A Vite project needs a src/ folder.")
        return
    r.detected_type = "react_vite_source"
    r.entry = "index.html"
    build = str(scripts.get("build") or "").strip()
    has_react = "react" in deps
    r.package = {"name": str(pkg.get("name") or "")[:80], "has_vite": True, "has_react": has_react, "build_script": build[:120]}
    if not build:
        r.err('package.json has no "build" script.')
    elif not BUILD_SCRIPT_OK.match(build):
        r.err(f'The "build" script must be a plain Vite build (`vite build`, optionally `tsc -b && vite build`). Found `{build[:60]}`. Custom build commands are not run.')
    if not has_react:
        r.warn("React is not listed as a dependency (Vite project without React).")

    # entry point: the module script index.html loads must exist in the ZIP
    html = texts.get("index.html", "")
    m = _MODULE_SCRIPT.search(html) or _MODULE_SCRIPT2.search(html)
    entry_src = None
    if m:
        entry_src = m.group(1).split("?")[0].lstrip("/")
        if not entry_src.startswith(("http:", "https:", "//")) and entry_src not in paths:
            r.err(f"index.html loads `{entry_src}` but that file is not in the ZIP.")
    else:
        r.warn('index.html has no <script type="module" src="..."> entry point.')

    # Vite config: output directory (default dist) and base path
    cfg_name, cfg = _vite_config(paths, texts)
    out_dir = "dist"
    if cfg_name:
        mo = _OUT_DIR.search(cfg)
        if mo:
            raw_out = mo.group(2).strip()
            out_dir = raw_out[2:] if raw_out.startswith("./") else raw_out
            out_dir = out_dir.rstrip("/")
            if (not out_dir or out_dir.startswith(("/", ".")) or ".." in out_dir.split("/") or "\\" in out_dir or _DRIVE.match(out_dir)
                    or out_dir.split("/")[0] in ("src", "public", "node_modules", ".git")):
                r.err(f"vite.config sets build.outDir to `{mo.group(2)[:60]}`. Use a plain folder name such as `dist` (not the project root, `src`, `public` or a path outside the project).")
                out_dir = "dist"
        elif _OUT_DIR_ANY.search(cfg):
            r.warn("build.outDir in vite.config is not a plain string, so it could not be read. `dist` is assumed; the build fails if Vite writes elsewhere.")
        mb = _BASE.search(cfg)
        if mb and mb.group(2) not in ("", "/", "./", "."):
            r.err(f"vite.config sets `base: '{mb.group(2)[:60]}'`. ShivBilling serves each website at the root of its own domain, so asset URLs would break. "
                  "Set base to '/' (or remove it) and upload again.")
    elif any(p.startswith("vite.config.") for p in paths):
        r.warn("A vite.config file with an unusual extension was found and was not read; `dist` is assumed as the output folder.")

    pm, lockfile, berry = _package_manager(paths, pkg, r)
    router = next((n for n in ROUTER_PACKAGES if n in deps), None)
    engines = pkg.get("engines") if isinstance(pkg.get("engines"), dict) else {}
    node_req = str(engines.get("node") or "")[:40] or None
    for hook in ("preinstall", "install", "postinstall", "prepare"):
        if hook in scripts:
            r.warn(f'package.json has a "{hook}" script. Dependencies are installed with scripts disabled; this script will not be run.')
    r.package.update({"package_manager": pm, "lockfile": lockfile, "yarn_berry": berry, "output_dir": out_dir})
    r.manifest = {
        "framework": "react-vite" if has_react else "vite", "framework_label": "React + Vite" if has_react else "Vite (no React found)",
        "supported": True, "deployment_type": "static_react_application" if has_react else "static_website",
        "deployment_label": "Static React Application" if has_react else "Static Website",
        "react_version": str(deps.get("react") or "")[:30] or None, "vite_version": str(deps.get("vite") or "")[:30] or None,
        "router": router, "package_manager": pm, "lockfile": lockfile, "reproducible_install": bool(lockfile),
        "install_command": install_command(pm, lockfile, berry), "build_command": f"{pm} run build", "build_script": build[:120],
        "output_dir": out_dir, "needs_build": True, "node_requirement": node_req, "entry": entry_src or "index.html",
        "vite_config": cfg_name, "env_note": "Only VITE_* variables reach the browser bundle. They are public once built.",
    }


def describe(detected_type: str, manifest: dict | None) -> dict:
    """Framework facts for the UI. Rows stored before manifests existed (and legacy Next.js rows) are described from their detected type."""
    m = dict(manifest or {})
    if m.get("framework_label"):
        m["supported"] = bool(m.get("supported", detected_type not in UNSUPPORTED_TYPES)) and detected_type not in UNSUPPORTED_TYPES
        return m
    legacy = {
        "built_static": ("static-output", "Built static output", "static_website", "Static Website", True),
        "static_site": ("html", "HTML/CSS/JavaScript", "static_website", "Static Website", True),
        "react_vite_source": ("react-vite", "React + Vite", "static_react_application", "Static React Application", True),
        LEGACY_NEXT_TYPE: ("nextjs", "Next.js", None, "Not supported", False),
        "next_unsupported": ("nextjs", "Next.js", None, "Not supported", False),
    }.get(detected_type, ("unknown", "Unknown", None, "-", False))
    m.update({"framework": legacy[0], "framework_label": legacy[1], "deployment_type": legacy[2], "deployment_label": legacy[3], "supported": legacy[4]})
    return m


def install_command(pm: str, lockfile: str | None, berry: bool = False) -> list[str]:
    """Dependency install, ALWAYS with lifecycle scripts disabled. Reproducible (frozen lockfile) whenever a lockfile exists."""
    if pm == "pnpm":
        return ["pnpm", "install", "--ignore-scripts"] + (["--frozen-lockfile"] if lockfile else [])
    if pm == "yarn":
        if berry:
            return ["yarn", "install"] + (["--immutable"] if lockfile else []) + ["--mode=skip-build"]
        return ["yarn", "install", "--ignore-scripts", "--non-interactive"] + (["--frozen-lockfile"] if lockfile else [])
    if lockfile:
        return ["npm", "ci", "--ignore-scripts", "--no-audit", "--no-fund"]
    return ["npm", "install", "--ignore-scripts", "--no-audit", "--no-fund"]


def _advisory_scans(r: Inspection, texts: dict[str, str]) -> None:
    hosts: set[str] = set()
    for path, text in texts.items():
        ext = splitext(path.lower())[1]
        if _PUBLIC_API in text:
            r.uses_public_api = True
        if ext == ".svg" and _SVG_SCRIPT.search(text):
            r.warn(f"'{path[:80]}' contains script or event handlers (SVG scripts are not allowed to run when this site is served).")
        if ext in (".html", ".htm", ".js", ".mjs", ".jsx", ".ts", ".tsx", ".vue") and not path.endswith(".map"):
            for m in _URL_HOST.finditer(text):
                h = m.group(1).lower()
                if h not in _BENIGN_HOSTS:
                    hosts.add(h)
            if _TENANT_ID.search(text) and not path.startswith("node_modules/"):
                r.warn(f"'{path[:80]}' mentions client_id / tenant_id. The shop is identified by the server from the host name - never send it from the browser.")
        if ext == ".json" and path != "package.json" and not path.endswith(("package-lock.json", "tsconfig.json")) and _DATA_KEYS.search(text):
            r.warn(f"'{path[:80]}' may contain hard-coded product / price / stock data. Production data must come from the ShivBilling API.")
    r.external_hosts = sorted(hosts)[:15]
    if hosts:
        r.warn("The site references other hosts (" + ", ".join(sorted(hosts)[:5]) + "). Only this platform's own API is available to a published site.")
    if not r.uses_public_api and r.detected_type != "unknown":
        r.warn(f"No use of {_PUBLIC_API} found. Products, prices, stock, offers and orders must be loaded from the ShivBilling API, not hard-coded.")
