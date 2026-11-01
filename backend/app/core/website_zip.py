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
  * type detection + required entry point (index.html at the root; React/Vite source needs a package.json that depends on vite).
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

DETECTED_TYPES = ("built_static", "static_site", "react_vite_source", "next_source")

# The ONLY build commands a source project may declare. The build runner executes `<package manager> run build`, so the script itself
# must be a plain framework build, not an arbitrary shell line.
BUILD_SCRIPT_OK = re.compile(r"^(next build( --(turbopack|webpack))?|vite build|tsc( -b| --noEmit)? && vite build)$")
_NEXT_EXPORT = re.compile(r"""output\s*:\s*["']export["']""")

ALLOWED_EXT = {
    ".html", ".htm", ".css", ".js", ".mjs", ".cjs", ".json", ".map", ".txt", ".md", ".xml", ".webmanifest",
    ".svg", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".avif", ".ico",
    ".woff", ".woff2", ".ttf", ".otf", ".eot",
    ".mp4", ".webm",
    ".ts", ".tsx", ".jsx", ".scss", ".sass", ".less", ".vue", ".lock", ".yaml", ".yml",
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
SCAN_EXT = {".html", ".htm", ".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx", ".vue", ".json", ".svg"}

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
    package: dict = field(default_factory=dict)   # {"name", "has_vite", "build_script"} for React/Vite source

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
            _classify_next(r, paths, texts, pkg, deps, scripts)
            return
        if "vite" not in deps:
            r.err("package.json found but it is not a Vite project. Supported: Vite React source, built static output, or plain HTML/CSS/JS.")
            return
        if not has_index:
            r.err("A Vite project needs index.html at the project root.")
            return
        if not any(p.startswith("src/") for p in paths):
            r.err("A Vite project needs a src/ folder.")
            return
        r.detected_type = "react_vite_source"
        r.entry = "index.html"
        r.package = {"name": str(pkg.get("name") or "")[:80], "has_vite": True, "has_react": "react" in deps,
                     "build_script": str(scripts.get("build") or "")[:120]}
        if not scripts.get("build"):
            r.err("package.json has no \"build\" script.")
        if not r.package["has_react"]:
            r.warn("React is not listed as a dependency (Vite project without React).")
        for hook in ("preinstall", "install", "postinstall", "prepare"):
            if hook in scripts:
                r.warn(f"package.json has a \"{hook}\" script. The build step must install with scripts disabled; this script will not be run.")
        return
    if not has_index:
        r.err("No index.html at the root of the ZIP (zip the contents of the site folder, or a single top-level folder).")
        return
    r.entry = "index.html"
    html = texts.get("index.html", "")
    if re.search(r"""<script[^>]+src=["']/?src/""", html, re.I):
        r.err("index.html points to /src/ source files but there is no package.json. Upload the full Vite project, or the built output.")
        return
    built = re.search(r"""<script[^>]+type=["']module["'][^>]+src=["']/?assets/""", html, re.I) or \
        re.search(r"""<script[^>]+src=["']/?assets/[^"']+-[A-Za-z0-9_-]{6,}\.m?js""", html, re.I)
    r.detected_type = "built_static" if built else "static_site"


def _classify_next(r: Inspection, paths: set[str], texts: dict[str, str], pkg: dict, deps: dict, scripts: dict) -> None:
    """A Next.js project is accepted as SOURCE only when it is a static export (no Node server is ever run for a published site)."""
    r.detected_type = "next_source"
    r.entry = "package.json"
    build = str(scripts.get("build") or "").strip()
    r.package = {"name": str(pkg.get("name") or "")[:80], "framework": "next", "has_react": "react" in deps, "build_script": build[:120]}
    if not build:
        r.err('package.json has no "build" script.')
    elif not BUILD_SCRIPT_OK.match(build):
        r.err(f'The "build" script must be exactly `next build` (found `{build[:60]}`). Custom build commands are not run.')
    cfg = next((p for p in ("next.config.ts", "next.config.mjs", "next.config.js", "next.config.cjs") if p in paths), None)
    if cfg is None or not _NEXT_EXPORT.search(texts.get(cfg, "")):
        r.err('A Next.js site must be a static export: next.config must set `output: "export"` (there is no Node server for published sites).')
    if not any(p.startswith(("app/", "src/app/", "pages/", "src/pages/")) for p in paths):
        r.err("A Next.js project needs an app/ (or pages/) folder.")
    for hook in ("preinstall", "install", "postinstall", "prepare"):
        if hook in scripts:
            r.warn(f'package.json has a "{hook}" script. Dependencies are installed with scripts disabled; this script will not be run.')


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
