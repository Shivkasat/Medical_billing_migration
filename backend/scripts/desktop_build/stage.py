"""
Stage the source for a desktop build (S2d).

`stage(backend_dir, out_dir, version)` copies `app/` and `alembic/` to a clean folder and, ONLY in that copy:
  1. deletes every module of manifest.EXCLUDED_MODULES (superadmin, sales_exec, storefront, website, marketing, gateway);
  2. removes the cloud-only rows and the cloud-only middleware block from `app/main.py`;
  3. removes the Super Admin functions of manifest.STRIPPED_FUNCTIONS;
  4. removes every docstring of `app/` (they describe the panels' routes and would end up as strings in the binary);
  5. writes `app/_build_info.py` (the version) and the two entry scripts for Nuitka.
The repository is never touched. Line endings (CRLF) are kept: files are handled as bytes and cut by line.
Every rule must find what it removes, or the stage fails loudly (a source change must not turn a rule into a silent no-op).
"""
from __future__ import annotations

import ast
import hashlib
import json
import os
import pprint
import shutil
import sys
from pathlib import Path

from . import manifest as M


class StageError(RuntimeError):
    pass


# ── byte-exact line surgery ───────────────────────────────────────────────────────────────────────────────────

def _lines(data: bytes) -> list[bytes]:
    return data.splitlines(keepends=True)


def _delete_ranges(data: bytes, ranges: list[tuple[int, int]]) -> bytes:
    """Delete 1-based inclusive line ranges. Ranges must not overlap."""
    lines = _lines(data)
    drop: set[int] = set()
    for a, b in ranges:
        drop.update(range(a - 1, b))
    return b"".join(line for i, line in enumerate(lines) if i not in drop)


def _tree(data: bytes, name: str) -> ast.Module:
    try:
        return ast.parse(data.decode("utf-8"), filename=name)
    except SyntaxError as exc:           # pragma: no cover - the repository's own files always parse
        raise StageError(f"{name}: cannot parse ({exc})") from exc


def strip_functions(data: bytes, names: tuple[str, ...], where: str) -> bytes:
    """Remove top-level functions (decorators included). Every name must exist exactly once."""
    tree = _tree(data, where)
    ranges, found = [], set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in names:
            first = min([node.lineno] + [d.lineno for d in node.decorator_list])
            ranges.append((first, node.end_lineno))
            found.add(node.name)
    missing = set(names) - found
    if missing:
        raise StageError(f"{where}: function(s) {sorted(missing)} not found; update manifest.STRIPPED_FUNCTIONS")
    return _delete_ranges(data, ranges)


def strip_docstrings(data: bytes, where: str = "<module>") -> bytes:
    """Replace every docstring by nothing (or `pass` when it was the only statement of its block)."""
    tree = _tree(data, where)
    lines = _lines(data)
    edits: list[tuple[int, int, bool, str]] = []            # (first line, last line, replace_with_pass, indent)

    def visit(node):
        body = getattr(node, "body", None)
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and body:
            first = body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                indent = " " * first.col_offset
                edits.append((first.lineno, first.end_lineno, len(body) == 1, indent))
        for child in ast.iter_child_nodes(node):
            visit(child)

    visit(tree)
    if not edits:
        return data
    eol = b"\r\n" if b"\r\n" in data else b"\n"
    for first, last, need_pass, indent in sorted(edits, reverse=True):
        replacement = [indent.encode() + b"pass" + eol] if need_pass else []
        lines[first - 1:last] = replacement
    return b"".join(lines)


def _assigned_tuple(tree: ast.Module, name: str) -> ast.Tuple:
    for node in tree.body:
        value = None
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.target.id == name:
            value = node.value
        elif isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == name for t in node.targets):
            value = node.value
        if isinstance(value, ast.Tuple):
            return value
    raise StageError(f"app/main.py: tuple {name} not found")


def transform_main(data: bytes) -> bytes:
    """app/main.py: drop the cloud-only rows of _ROUTERS, the cloud-only middleware block and the excluded-routes entries."""
    tree = _tree(data, "app/main.py")
    ranges: list[tuple[int, int]] = []

    rows = _assigned_tuple(tree, "_ROUTERS")
    dropped_rows = 0
    for elt in rows.elts:
        if (isinstance(elt, ast.Tuple) and len(elt.elts) >= 2 and isinstance(elt.elts[1], ast.Constant) and elt.elts[1].value is True):
            ranges.append((elt.lineno, elt.end_lineno))
            dropped_rows += 1
    if dropped_rows == 0:
        raise StageError("app/main.py: no cloud-only row found in _ROUTERS; the staging rule is out of date")

    gateway_blocks = 0
    for node in ast.walk(tree):
        if isinstance(node, ast.If) and isinstance(node.test, ast.UnaryOp) and isinstance(node.test.op, ast.Not) \
                and isinstance(node.test.operand, ast.Name) and node.test.operand.id == "desktop":
            src = ast.dump(node)
            if "site_gateway" in src or "marketing_site" in src:
                ranges.append((node.lineno, node.end_lineno))
                gateway_blocks += 1
    if gateway_blocks != 1:
        raise StageError(f"app/main.py: expected exactly one `if not desktop:` gateway block, found {gateway_blocks}")

    entries_removed = 0
    for node in tree.body:
        target = None
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            target = node.target.id
        elif isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            target = node.targets[0].id
        if target == "_DESKTOP_EXCLUDED_ROUTES" and isinstance(node.value, ast.Dict):
            for k in node.value.keys:
                ranges.append((k.lineno, _dict_entry_end(node.value, k)))
                entries_removed += 1
    if entries_removed == 0:
        raise StageError("app/main.py: _DESKTOP_EXCLUDED_ROUTES entries not found")
    # an entry spans from its key line to the end of its value
    return _delete_ranges(data, _merge(ranges))


def _dict_entry_end(d: ast.Dict, key: ast.AST) -> int:
    value = d.values[d.keys.index(key)]
    return value.end_lineno


def _merge(ranges: list[tuple[int, int]]) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for a, b in sorted(ranges):
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], max(out[-1][1], b))
        else:
            out.append((a, b))
    return out


def transform_worker(data: bytes) -> bytes:
    """app/worker.py: the website build pass is cloud only. Remove both `if not desktop:` statements that use website_build
    (the lazy import and the build pass inside the loop); the reminder pass is untouched."""
    tree = _tree(data, "app/worker.py")
    ranges: list[tuple[int, int]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.If) and "website_build" in ast.dump(node):
            ranges.append((node.lineno, node.end_lineno))
    if len(ranges) != 2:
        raise StageError(f"app/worker.py: expected 2 website_build blocks, found {len(ranges)}; the staging rule is out of date")
    return _delete_ranges(data, _merge(ranges))


# ── the stage itself ──────────────────────────────────────────────────────────────────────────────────────────

def _module_file(module: str) -> str:
    return module.replace(".", "/") + ".py"


def _production_registry() -> dict:
    from app.licensing.embedded_keys import KEY_FILE
    from app.licensing.keys import KeyFileError, parse_key_file

    filename = os.environ.get("MEDVERSE_PRODUCTION_LICENSE_PUBLIC_KEYS_FILE")
    if not filename:
        raise StageError("Set MEDVERSE_PRODUCTION_LICENSE_PUBLIC_KEYS_FILE to the production public-key registry.")
    try:
        document = json.loads(Path(filename).read_text(encoding="utf-8-sig"))
        if not isinstance(document, dict) or set(document) - {"schema", "purpose", "environment", "token_alg", "token_typ", "keys"}:
            raise KeyFileError("unexpected registry fields")
        for entry in document.get("keys", []):
            if not isinstance(entry, dict) or set(entry) - {"kid", "alg", "public_key_b64", "status"}:
                raise KeyFileError("expected only Ed25519 public-key fields")
        parsed = parse_key_file(document)
    except (OSError, ValueError, TypeError, KeyFileError) as exc:
        raise StageError(f"Invalid production licence public-key registry ({type(exc).__name__}).") from None
    dev = parse_key_file(KEY_FILE)
    if (parsed.environment != "prod" or set(parsed.keys) & set(dev.keys)
            or set(parsed.keys.values()) & set(dev.keys.values())):
        raise StageError("Production builds require production licence keys distinct from the development keys.")
    return document


def integrity_registry() -> dict:
    import base64
    try:
        filename = os.environ['MEDVERSE_UPDATE_PUBLIC_KEYS_FILE']
        document = json.loads(Path(filename).read_text(encoding='utf-8-sig'))
        if (document.get('purpose') != 'update' or document.get('environment') != 'prod'
                or set(document) - {'schema', 'purpose', 'environment', 'token_alg', 'token_typ', 'keys'}):
            raise ValueError()
        result = {}
        for entry in document['keys']:
            if set(entry) - {'kid', 'alg', 'status', 'public_key_b64'} or entry['alg'] != 'Ed25519':
                raise ValueError()
            if entry['status'] != 'active':
                continue
            kid, public = entry['kid'], entry['public_key_b64']
            if not isinstance(kid, str) or not kid or kid in result or len(base64.b64decode(public, validate=True)) != 32:
                raise ValueError()
            result[kid] = public
        if not result:
            raise ValueError()
        return result
    except (OSError, ValueError, TypeError, KeyError) as exc:
        raise StageError('Set MEDVERSE_UPDATE_PUBLIC_KEYS_FILE to a valid production UPDATE public-key registry (public material only).') from None


def stage(backend_dir: Path, out_dir: Path, version: str = "0.0.0-spike", *, updater_src: Path | None = None, require_updater: bool = False, production: bool = False) -> dict:
    backend_dir, out_dir = Path(backend_dir), Path(out_dir)
    registry = _production_registry() if production else None
    integrity_keys = integrity_registry() if production else None
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)

    src_app, src_alembic = backend_dir / "app", backend_dir / M.ALEMBIC_DATA_DIR
    if not src_app.is_dir() or not src_alembic.is_dir():
        raise StageError(f"{backend_dir} has no app/ or alembic/ folder")

    def ignore(_dir, names):
        return [n for n in names if n in ("__pycache__", ".pytest_cache") or n.endswith((".pyc", ".pyo"))]

    shutil.copytree(src_app, out_dir / "app", ignore=ignore)
    shutil.copytree(src_alembic, out_dir / M.ALEMBIC_DATA_DIR, ignore=ignore)

    applied: list[str] = []
    if registry is not None:
        (out_dir / "app/licensing/embedded_keys.py").write_text("KEY_FILE = " + pprint.pformat(registry) + "\n", encoding="utf-8")
        applied.append("embedded production licence public-key registry in temporary stage")
    # S6c: the updater package (a separate program, not part of app/) is copied next to app/ so Nuitka can compile the `updater` target from the same stage.
    usrc = Path(updater_src) if updater_src else backend_dir.resolve().parent.joinpath(*M.UPDATER_SOURCE_REL)
    if usrc.is_dir() and (usrc / "__main__.py").is_file():
        shutil.copytree(usrc, out_dir / M.UPDATER_PACKAGE, ignore=ignore)
        applied.append(f"{M.UPDATER_PACKAGE}/ copied from {'/'.join(M.UPDATER_SOURCE_REL)} ({sum(1 for _ in (out_dir / M.UPDATER_PACKAGE).rglob('*.py'))} files)")
    elif require_updater:
        raise StageError(f"the updater source {usrc} was not found (it is needed for the updater target)")
    if production:
        content = 'PRODUCTION = True\nVERSION = ' + repr(version) + '\nKEYS = ' + pprint.pformat(integrity_keys) + '\n'
        for package in ('app/desktop', M.UPDATER_PACKAGE):
            if (out_dir / package).is_dir():
                (out_dir / package / 'embedded_integrity_keys.py').write_text(content, encoding='utf-8')
        applied.append('embedded production release-integrity public keys and version')
    for module in M.EXCLUDED_MODULES:
        f = out_dir / _module_file(module)
        if not f.exists():
            raise StageError(f"excluded module {module} does not exist in the source; update manifest.EXCLUDED_MODULES")
        f.unlink()
        applied.append(f"removed {module}")

    for rel, names in M.STRIPPED_FUNCTIONS.items():
        f = out_dir / rel
        f.write_bytes(strip_functions(f.read_bytes(), names, rel))
        applied.append(f"stripped {rel}: {', '.join(names)}")

    f = out_dir / "app/main.py"
    f.write_bytes(transform_main(f.read_bytes()))
    applied.append("app/main.py: cloud-only router rows, gateway block, excluded-route entries removed")
    f = out_dir / "app/worker.py"
    f.write_bytes(transform_worker(f.read_bytes()))
    applied.append("app/worker.py: website build pass removed")

    n_doc = 0
    for f in sorted((out_dir / "app").rglob("*.py")):
        before = f.read_bytes()
        after = strip_docstrings(before, str(f.relative_to(out_dir)))
        if after != before:
            f.write_bytes(after)
            n_doc += 1
    applied.append(f"docstrings removed from {n_doc} files")

    obfuscation = {'functions': 0, 'identifiers': 0, 'mode': 'production-local-bindings'}
    if production:
        from .obfuscate import transform
        roots = [out_dir / 'app', out_dir / M.UPDATER_PACKAGE]
        for root in roots:
            for file in sorted(root.rglob('*.py')) if root.is_dir() else []:
                original = file.read_bytes()
                transformed, counts = transform(original, module=file.relative_to(out_dir).as_posix(), release=version)
                if transformed != original:
                    file.write_bytes(transformed)
                obfuscation['functions'] += counts['functions']
                obfuscation['identifiers'] += counts['identifiers']
        applied.append(f"release-only local identifier obfuscation: {obfuscation['functions']} helpers, {obfuscation['identifiers']} bindings; public contracts preserved")

    (out_dir / "app" / "_build_info.py").write_bytes(
        (f'VERSION = {version!r}\r\nBUILD_KIND = "desktop"\r\nPRODUCTION_LICENSING = {production!r}\r\n').encode("utf-8"))
    applied.append(f"app/_build_info.py written (VERSION={version})")
    for name, text in M.ENTRY_SOURCES.items():
        (out_dir / name).write_bytes(text.replace("\n", "\r\n").encode("utf-8"))

    files = {}
    for f in sorted(p for p in out_dir.rglob("*") if p.is_file()):
        files[str(f.relative_to(out_dir)).replace("\\", "/")] = hashlib.sha256(f.read_bytes()).hexdigest()
    info = {"version": version, "nuitka": M.NUITKA_VERSION, "transforms": applied, "files": files, "obfuscation": obfuscation if production else None}
    (out_dir / "stage_manifest.json").write_text(json.dumps(info, indent=1), encoding="utf-8")
    return info


def main(argv=None) -> int:
    import argparse

    p = argparse.ArgumentParser(prog="stage")
    p.add_argument("--backend", default=".", help="the backend folder (default: current)")
    p.add_argument("--out", required=True)
    p.add_argument("--version", default="0.0.0-spike")
    p.add_argument("--updater-src", help="folder medverse_updater (default: ../updater/medverse_updater next to the backend)")
    p.add_argument("--require-updater", action="store_true", help="fail when the updater source is missing (building the updater target)")
    p.add_argument("--production", action="store_true", help="require production licence keys and disable development overrides")
    a = p.parse_args(argv)
    try:
        info = stage(Path(a.backend), Path(a.out), a.version, updater_src=Path(a.updater_src) if a.updater_src else None,
                     require_updater=a.require_updater, production=a.production)
    except StageError as exc:
        print(f"STAGE FAILED: {exc}", file=sys.stderr)
        return 1
    for line in info["transforms"]:
        print(" -", line)
    print(f"staged {len(info['files'])} files into {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
