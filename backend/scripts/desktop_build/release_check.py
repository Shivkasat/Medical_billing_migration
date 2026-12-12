"""
The release check (TEST_MATRIX X-8, S2d-2): FAILS when a desktop build folder (or the staged source) holds anything of
the Super Admin / Sales Exec / Storefront / Website Manager / marketing code, a source or map file, a .env, a key or a secret.

    python -m scripts.desktop_build.release_check <build folder> [--report nuitka-report.xml] [--role service|launcher|updater|any]
    python -m scripts.desktop_build.release_check --stage <staged folder>

Exit code: 0 = clean, 1 = at least one FAIL, 2 = usage / unreadable folder. Output has one line per finding and NEVER prints
the matched secret text, only which file and which rule.
"""
from __future__ import annotations

import ast
import re
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional

from . import manifest as M

FAIL, WARN, INFO = "FAIL", "WARN", "INFO"
_CHUNK = 8 * 1024 * 1024


@dataclass(frozen=True)
class Finding:
    severity: str
    rule: str
    path: str
    detail: str

    def line(self) -> str:
        return f"{self.severity:<4} {self.rule:<5} {self.path}: {self.detail}"


def failures(findings: Iterable[Finding]) -> list[Finding]:
    return [f for f in findings if f.severity == FAIL]


def _rel(root: Path, f: Path) -> str:
    return str(f.relative_to(root)).replace("\\", "/")


def _allowed_prefix(rel: str) -> bool:
    return any(rel.startswith(p) for p in M.ALLOWED_PATH_PREFIXES)


# ── content scanning (bytes, in chunks so a 60 MB exe does not need 60 MB twice) ──────────────────────────────

_FORBIDDEN_RE = re.compile(b"|".join(re.escape(s.encode()) for s in M.FORBIDDEN_STRINGS))
_SECRET_RES = {name: re.compile(pat.encode()) for name, pat in M.SECRET_PATTERNS.items()}
_OVERLAP = 256
_UPDATER_RE = re.compile(b"|".join(re.escape(s.encode()) for s in M.UPDATER_FORBIDDEN_STRINGS))
# S6c: folders / programs that belong to the OTHER programs of the product; none of them may be inside the updater folder.
_UPDATER_FOREIGN_PARTS = ("alembic", "frontend", "pgsql", "service", "launcher", "winsw", "app")


def _scan_file(path: Path) -> tuple[set[str], set[str]]:
    """(forbidden strings found, secret pattern names found). Strings are decoded for the report; secrets only by name."""
    hits, secrets = set(), set()
    with open(path, "rb") as fh:
        tail = b""
        while True:
            block = fh.read(_CHUNK)
            if not block:
                break
            data = tail + block
            hits.update(m.group(0).decode("ascii", "replace") for m in _FORBIDDEN_RE.finditer(data))
            for name, rx in _SECRET_RES.items():
                if rx.search(data):
                    secrets.add(name)
            tail = data[-_OVERLAP:]
    return hits, secrets


def _scan_updater_file(path: Path) -> set[str]:
    """S6c: strings of M.UPDATER_FORBIDDEN_STRINGS found in a file of the compiled updater folder."""
    hits: set[str] = set()
    with open(path, "rb") as fh:
        tail = b""
        while True:
            block = fh.read(_CHUNK)
            if not block:
                break
            data = tail + block
            hits.update(m.group(0).decode("ascii", "replace") for m in _UPDATER_RE.finditer(data))
            tail = data[-_OVERLAP:]
    return hits


# ── the build folder ─────────────────────────────────────────────────────────────────────────────────────────

def _report_module_names(report: Path) -> list[str]:
    root = ET.parse(report).getroot()
    names: list[str] = []
    for el in root.iter():
        tag = el.tag.split("}")[-1]
        if tag == "module" and el.get("name"):
            names.append(el.get("name"))
    return names


def _is_excluded_module(name: str) -> bool:
    return any(name == m or name.startswith(m + ".") for m in M.EXCLUDED_MODULES)


def check_build(folder: Path, *, report: Optional[Path] = None, role: str = "any", production: bool = False) -> list[Finding]:
    folder = Path(folder)
    out: list[Finding] = []
    if not folder.is_dir():
        return [Finding(FAIL, "B0", str(folder), "build folder does not exist")]
    files = sorted(p for p in folder.rglob("*") if p.is_file())
    if not files:
        return [Finding(FAIL, "B0", str(folder), "build folder is empty")]

    # B0 the program itself must be there (an empty or half-copied folder must not pass)
    wanted = [t["exe"] for name, t in M.TARGETS.items() if role in ("any", name)]
    present = {f.name.lower() for f in files}
    candidates = lambda exe: {exe + ".exe", exe + ".bin", exe}
    if role == "any":
        if not any(present & candidates(exe) for exe in wanted):
            out.append(Finding(FAIL, "B0", str(folder), f"none of the programs {wanted} is in the folder"))
    else:
        for exe in wanted:
            if not present & candidates(exe):
                out.append(Finding(FAIL, "B0", str(folder), f"{exe}(.exe) is missing"))

    # B6 migrations ship as data
    if role in ("any", "service") and (folder / M.ALEMBIC_DATA_DIR).exists() or role == "service":
        env, versions = folder / "alembic" / "env.py", folder / "alembic" / "versions"
        if not env.is_file():
            out.append(Finding(FAIL, "B6", "alembic/env.py", "missing: migrations cannot run"))
        if not versions.is_dir() or not any(versions.glob("*.py")):
            out.append(Finding(FAIL, "B6", "alembic/versions", "no revision files: migrations cannot run"))

    for f in files:
        rel = _rel(folder, f)
        low = rel.lower()
        parts = [p.lower() for p in rel.split("/")]
        name = parts[-1]
        if production and (name.endswith((".c", ".cpp", ".h", ".obj", ".o", ".pdb", ".ilk", ".lib", ".exp", ".tmp"))
                           or name == "stage_manifest.json"
                           or any(part.endswith(".build") for part in parts[:-1])):
            out.append(Finding(FAIL, "B8", rel, "compiler, debug or staging artifact in a production distribution"))
        if parts[0] == "frontend":
            if role == "updater":
                out.append(Finding(FAIL, "B7", rel, "inside a 'frontend' folder: that belongs to another program, not the updater"))
            continue   # the bundle has its own, stricter rules F0..F6 (below): file names such as SaClientsPage need the stem patterns

        # B1 forbidden names (panel code in a path, e.g. superadmin.pyd, SuperAdminDashboard-ab12.js)
        if not _allowed_prefix(rel):
            for frag in M.FORBIDDEN_PATH_FRAGMENTS:
                if frag in low:
                    out.append(Finding(FAIL, "B1", rel, f"file or folder name contains '{frag}' (owner rule D6)"))
                    break

        # B7 (updater only): nothing of the backend, the database, the service, the launcher or the frontend inside the updater folder
        if role == "updater":
            foreign = next((d for d in parts[:-1] if d in _UPDATER_FOREIGN_PARTS), None)
            if foreign:
                out.append(Finding(FAIL, "B7", rel, f"inside a '{foreign}' folder: that belongs to another program, not the updater"))

        # B3 sources, maps, env files, keys, caches, tests
        if name.endswith(".py") and not any(rel == a or rel.startswith(a) for a in M.ALLOWED_SOURCE_FILES):
            out.append(Finding(FAIL, "B3", rel, "Python source file in a build (only alembic/env.py and alembic/versions are allowed)"))
        if name in M.FORBIDDEN_FILE_NAMES or name.startswith(".env"):
            out.append(Finding(FAIL, "B3", rel, "environment / key / repository file"))
        elif name.endswith(M.FORBIDDEN_SUFFIXES):
            out.append(Finding(FAIL, "B3", rel, f"file type {Path(name).suffix} must not be shipped (source map, key, cache or source)"))
        for d in parts[:-1]:
            if d in M.FORBIDDEN_DIR_NAMES:
                out.append(Finding(FAIL, "B3", rel, f"inside a '{d}' folder"))
                break

        # B2 + B4 contents
        try:
            hits, secrets = _scan_file(f)
        except OSError as exc:
            out.append(Finding(FAIL, "B2", rel, f"cannot read ({exc.__class__.__name__})"))
            continue
        if not _allowed_prefix(rel):
            for h in sorted(hits):
                out.append(Finding(FAIL, "B2", rel, f"contains panel-only text '{h}'"))
        for s in sorted(secrets):
            out.append(Finding(FAIL, "B4", rel, f"looks like a secret ({s})"))
        if role == "updater":
            try:
                for h in sorted(_scan_updater_file(f)):
                    out.append(Finding(FAIL, "B7", rel, f"contains '{h}': the updater must not carry the backend, a database driver or the signing side of the release tool"))
            except OSError as exc:
                out.append(Finding(FAIL, "B7", rel, f"cannot read ({exc.__class__.__name__})"))
        if "sourceMappingURL=" in _read_tail_text(f):
            out.append(Finding(FAIL, "B3", rel, "refers to a source map (sourceMappingURL)"))

    # F0..F6 the frontend bundle shipped next to the service (build_desktop.ps1 -FrontendDist copies it to <dist>/frontend)
    if (folder / "frontend").exists():
        out.extend(Finding(f.severity, f.rule, "frontend/" + f.path, f.detail) for f in check_frontend(folder / "frontend"))
    elif role == "service":
        out.append(Finding(WARN, "F0", "frontend", "no frontend folder in the service build: the program would serve no user interface (-FrontendDist)"))

    # B5 the compiler's own module list
    if report is not None:
        try:
            for name in _report_module_names(Path(report)):
                if _is_excluded_module(name):
                    out.append(Finding(FAIL, "B5", str(report), f"module {name} was compiled into the build"))
        except (OSError, ET.ParseError) as exc:
            out.append(Finding(FAIL, "B5", str(report), f"compilation report unreadable ({exc.__class__.__name__})"))
    return out


def _read_tail_text(path: Path) -> str:
    """Only text-like small files can hold a sourceMappingURL comment; read the last 2 KB."""
    if path.suffix.lower() not in (".js", ".css", ".mjs", ".html"):
        return ""
    with open(path, "rb") as fh:
        fh.seek(0, 2)
        size = fh.tell()
        fh.seek(max(0, size - 2048))
        return fh.read().decode("utf-8", "replace")


# ── the frontend bundle (S2e) ─────────────────────────────────────────────────────────────────────────────────

_FRONTEND_STEM_RES = [re.compile(r"^(?:%s)$" % p) for p in M.FRONTEND_PANEL_STEM_PATTERNS]
_HASHED = re.compile(r"^(?P<stem>.+)-[A-Za-z0-9_-]{8}$")
_FRONTEND_RE = re.compile(b"|".join(re.escape(s.encode()) for s in (*M.FORBIDDEN_STRINGS, *M.FRONTEND_FORBIDDEN_STRINGS)))
_ASSET_REF = re.compile(r'(?:src|href)="(/assets/[^"]+)"')


def panel_stem(file_name: str) -> Optional[str]:
    """The stem of a bundle file that belongs to a panel (`SaClientsPage-ab12cd34.js` -> `SaClientsPage`), else None."""
    stem = Path(file_name).stem
    m = _HASHED.match(stem)
    base = m.group("stem") if m else stem
    return base if any(rx.match(base) for rx in _FRONTEND_STEM_RES) else None


def check_frontend(folder: Path) -> list[Finding]:
    """Rules F0..F6 on a built frontend folder (index.html + assets/): no panel pages, no maps, minified, desktop edition."""
    folder = Path(folder)
    out: list[Finding] = []
    if not folder.is_dir():
        return [Finding(FAIL, "F0", str(folder), "frontend folder does not exist")]
    files = sorted(p for p in folder.rglob("*") if p.is_file())
    index = folder / "index.html"
    js_files = [f for f in files if f.suffix.lower() in (".js", ".mjs")]
    # F0 it is a real bundle (an empty or half-copied folder must not pass)
    if not index.is_file():
        out.append(Finding(FAIL, "F0", "index.html", "missing: the application cannot start"))
    if not js_files:
        out.append(Finding(FAIL, "F0", "assets", "no JavaScript file in the bundle"))
    html = index.read_text(encoding="utf-8", errors="replace") if index.is_file() else ""
    for ref in _ASSET_REF.findall(html):
        if not (folder / ref.lstrip("/")).is_file():
            out.append(Finding(FAIL, "F0", "index.html", f"refers to {ref} which is not in the bundle"))
    # F6 built for the desktop (a cloud bundle copied by mistake still holds every panel)
    if index.is_file() and M.FRONTEND_EDITION_META not in html:
        out.append(Finding(FAIL, "F6", "index.html", "no medverse-edition=desktop marker: this is not the desktop bundle (npm run build:desktop)"))

    for f in files:
        rel = _rel(folder, f)
        low, name = rel.lower(), f.name.lower()
        parts = [p.lower() for p in rel.split("/")]
        # F1 file names
        frag = next((x for x in M.FORBIDDEN_PATH_FRAGMENTS if x in low), None)
        stem = panel_stem(f.name)
        if frag:
            out.append(Finding(FAIL, "F1", rel, f"file or folder name contains '{frag}' (owner rule D6)"))
        elif stem:
            out.append(Finding(FAIL, "F1", rel, f"is the page/module '{stem}' of the Super Admin / Sales Exec / storefront code (owner rule D6)"))
        # F3 not for shipping
        if name in M.FORBIDDEN_FILE_NAMES or name.startswith(".env") or name in M.FRONTEND_FORBIDDEN_FILE_NAMES:
            out.append(Finding(FAIL, "F3", rel, "environment / key / project file"))
        elif name.endswith((*M.FORBIDDEN_SUFFIXES, *M.FRONTEND_FORBIDDEN_SUFFIXES)):
            out.append(Finding(FAIL, "F3", rel, f"file type {f.suffix} must not be shipped (source map, key, cache or source)"))
        if any(d in M.FORBIDDEN_DIR_NAMES or d == "src" for d in parts[:-1]):
            out.append(Finding(FAIL, "F3", rel, "inside a source / tests / node_modules folder"))
        if "sourceMappingURL=" in _read_tail_text(f):
            out.append(Finding(FAIL, "F3", rel, "refers to a source map (sourceMappingURL)"))
        # F2 + F4 contents
        try:
            data_hits, secrets = set(), set()
            with open(f, "rb") as fh:
                tail = b""
                while True:
                    block = fh.read(_CHUNK)
                    if not block:
                        break
                    data = tail + block
                    data_hits.update(m.group(0).decode("ascii", "replace") for m in _FRONTEND_RE.finditer(data))
                    secrets.update(n for n, rx in _SECRET_RES.items() if rx.search(data))
                    tail = data[-_OVERLAP:]
        except OSError as exc:
            out.append(Finding(FAIL, "F2", rel, f"cannot read ({exc.__class__.__name__})"))
            continue
        for h in sorted(data_hits):
            out.append(Finding(FAIL, "F2", rel, f"contains panel-only text '{h}'"))
        for s in sorted(secrets):
            out.append(Finding(FAIL, "F4", rel, f"looks like a secret ({s})"))
        # F5 minified
        if f.suffix.lower() in (".js", ".mjs") and f.stat().st_size >= M.FRONTEND_MIN_MINIFIED_BYTES:
            raw = f.read_bytes()
            avg = len(raw) / (raw.count(b"\n") + 1)
            if avg < M.FRONTEND_MIN_AVG_LINE:
                out.append(Finding(FAIL, "F5", rel, f"does not look minified (average line {avg:.0f} characters)"))
    return out


# ── the staged source (before Nuitka) ────────────────────────────────────────────────────────────────────────

def _string_and_name_tokens(source: bytes) -> list[str]:
    """What ends up inside a compiled module: string constants, identifiers and attribute names (comments never do)."""
    tree = ast.parse(source.decode("utf-8"))
    tokens: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            tokens.append(node.value)
        elif isinstance(node, ast.Name):
            tokens.append(node.id)
        elif isinstance(node, ast.Attribute):
            tokens.append(node.attr)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            tokens.append(node.name)
        elif isinstance(node, ast.alias):
            tokens.append(node.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            tokens.append(node.module)
    return tokens


def residual_references(stage_dir: Path) -> dict[str, list[str]]:
    """{staged file: sorted residual tokens found in its strings and names} for every file that has any."""
    found: dict[str, list[str]] = {}
    for f in sorted((Path(stage_dir) / "app").rglob("*.py")):
        rel = _rel(Path(stage_dir), f)
        text = " ".join(_string_and_name_tokens(f.read_bytes())).lower()
        hits = sorted(t for t in M.RESIDUAL_TOKENS if t in text)
        if hits:
            found[rel] = hits
    return found


def check_stage_updater(stage_dir: Path) -> list[Finding]:
    """S6c: the staged updater source (if there is one): no panel / backend / signing text in its strings and names, no secret anywhere in it."""
    out: list[Finding] = []
    src = Path(stage_dir) / M.UPDATER_PACKAGE
    if not src.is_dir():
        return out
    if not (src / "__main__.py").is_file():
        out.append(Finding(FAIL, "S5", M.UPDATER_PACKAGE, "no __main__.py: the updater cannot start"))
    banned = (*M.FORBIDDEN_STRINGS, *M.UPDATER_FORBIDDEN_STRINGS, *M.UPDATER_SOURCE_ONLY_FORBIDDEN_STRINGS)
    for f in sorted(src.rglob("*")):
        if not f.is_file():
            continue
        rel = _rel(Path(stage_dir), f)
        data = f.read_bytes()
        for name, rx in _SECRET_RES.items():
            if rx.search(data):
                out.append(Finding(FAIL, "S6", rel, f"looks like a secret ({name})"))
        if f.suffix != ".py":
            out.append(Finding(FAIL, "S5", rel, "only Python source belongs in the staged updater (no data, key or cache file)"))
            continue
        text = "\n".join(_string_and_name_tokens(data))
        for b in banned:
            if b in text:
                out.append(Finding(FAIL, "S5", rel, f"contains '{b}': the updater must not carry the backend, panel code or the signing side of the release tool"))
    return out


def check_stage(stage_dir: Path) -> list[Finding]:
    stage_dir = Path(stage_dir)
    out: list[Finding] = []
    app = stage_dir / "app"
    if not app.is_dir():
        return [Finding(FAIL, "S0", str(stage_dir), "no app/ folder")]
    for module in M.EXCLUDED_MODULES:
        f = stage_dir / (module.replace(".", "/") + ".py")
        if f.exists():
            out.append(Finding(FAIL, "S1", _rel(stage_dir, f), f"excluded module {module} is in the staged source"))
    for f in sorted(app.rglob("*.py")):
        rel = _rel(stage_dir, f)
        text = "\n".join(_string_and_name_tokens(f.read_bytes()))
        for s in M.FORBIDDEN_STRINGS:
            if s in text:
                out.append(Finding(FAIL, "S2", rel, f"contains panel-only text '{s}'"))
    out.extend(check_stage_updater(stage_dir))
    for rel, hits in residual_references(stage_dir).items():
        if rel in M.RESIDUAL_ALLOWED_FILES or rel.startswith(M.RESIDUAL_ALLOWED_PREFIXES):
            out.append(Finding(INFO, "S4", rel, f"known residual ({', '.join(hits)})"))
        else:
            out.append(Finding(FAIL, "S4", rel, f"new reference to {', '.join(hits)} outside the documented residual list"))
    return out


# ── command line ─────────────────────────────────────────────────────────────────────────────────────────────

def main(argv=None) -> int:
    import argparse

    p = argparse.ArgumentParser(prog="release_check")
    p.add_argument("folder", nargs="?")
    p.add_argument("--stage", help="check a staged source folder instead of a build folder")
    p.add_argument("--frontend", help="check a built frontend folder (frontend/dist-desktop) on its own")
    p.add_argument("--report", help="Nuitka --report XML (module list)")
    p.add_argument("--role", default="any", choices=["any", "service", "launcher", "updater"])
    p.add_argument("--quiet", action="store_true", help="hide INFO lines")
    p.add_argument("--production", action="store_true", help="reject compiler, debug and staging files in a production distribution")
    a = p.parse_args(argv)
    target = a.stage or a.frontend or a.folder
    if not target:
        p.print_usage(sys.stderr)
        return 2
    try:
        findings = check_stage(Path(target)) if a.stage else check_frontend(Path(target)) if a.frontend else check_build(Path(target), report=Path(a.report) if a.report else None, role=a.role, production=a.production)
    except OSError as exc:
        print(f"ERROR cannot read {target}: {exc}", file=sys.stderr)
        return 2
    for f in findings:
        if not (a.quiet and f.severity == INFO):
            print(f.line())
    bad = failures(findings)
    print(f"RELEASE CHECK {'FAILED' if bad else 'PASSED'}: {len(bad)} failure(s), {len(findings) - len(bad)} note(s) in {target}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
