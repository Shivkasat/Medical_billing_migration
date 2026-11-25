#!/usr/bin/env python3
"""Check every link and file reference in the repo's documents. Standard library only.

Run from the repo root:   python scripts/check_doc_links.py            (exit code 1 if anything is broken)
Options:                  --root PATH   repo root (default: the folder above scripts/)
                          --verbose     also list every OK reference count per file
                          --code-comments   ALSO list references to documents found in source code comments
                                            (informational only; never counted as broken)

What is checked (in every .md file under the repo, plus msg.txt):
  1. Markdown links  [text](target)  and  <target> autolinks to files: the target must exist (relative to the
     document); an #anchor into a .md file must match a heading of that file (GitHub slug rules).
  2. Document references written as plain text or in `backticks`: a path ending in .md (or a docs/... path) must exist.
       * with a folder part (docs/local-first/x/Y.md, sync-server/docs/API_CONTRACT.md): resolved against the repo root,
         the document's own folder, and the document's project folder (first path part of the document).
       * bare name (DECISIONS.md): fine when it exists in the document's own folder, or at the repo root, or when
         exactly one document with that name exists in the repo.
  3. Evidence files (name_volume.json, *_results.json ...) named in a document must exist under docs/.
Text inside <s>...</s> is skipped (used by docs/INVENTORY.md to show OLD paths struck through).
Backslashes in Windows paths are read as "/". A brace group such as docs/{A,B}.md is expanded to docs/A.md and docs/B.md.
Fenced code blocks are scanned for document references too (PLAN.md keeps its step prompts in fences) but not for markdown links.
Not checked: URLs (http, https, mailto) and references to source code files (a documents-only step does not move code).
Documents that are named on purpose but are not in this repo (another upload, or a file a later step will create) are listed with a
reason in scripts/check_doc_links_allowlist.txt; the run prints every allowlisted name and how often it was used.
"""
from __future__ import annotations

import argparse
import re
import sys
from collections import defaultdict
from pathlib import Path

SKIP_DIRS = {".git", "node_modules", "venv", ".venv", "__pycache__", "dist", "dist-desktop", "build", ".mypy_cache", ".pytest_cache"}
DOC_SUFFIXES = {".md"}
EXTRA_DOCS = {"msg.txt"}

MD_LINK = re.compile(r"(?<!\!)\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
IMG_LINK = re.compile(r"\!\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
AUTOLINK = re.compile(r"<((?:\.{0,2}/)?[\w./-]+\.md(?:#[\w-]+)?)>")
# a doc reference: optional folders + NAME.md   (letters digits _ - . and a few folder chars; spaces are not allowed)
DOC_REF = re.compile(r"(?<![\w./#:-])((?:[\w.-]+/)*[\w.-]+\.md)(?:#([\w-]+))?(?![\w-])")
BRACE_REF = re.compile(r"(?<![\w./#:-])((?:[\w.-]+/)*)\{([\w.,/ -]+)\}(\.md)")
EVIDENCE_REF = re.compile(r"(?<![\w./-])((?:[\w.-]+/)*[\w.-]*(?:_volume|_results|_breakages|_rehearsal)[\w.-]*\.json)(?![\w-])")
FENCE = re.compile(r"^\s*(```|~~~)")


def is_doc(p: Path) -> bool:
    return p.suffix in DOC_SUFFIXES or p.name in EXTRA_DOCS


def walk(root: Path):
    for p in sorted(root.rglob("*")):
        if any(part in SKIP_DIRS for part in p.relative_to(root).parts):
            continue
        if p.is_file():
            yield p


def slugify(heading: str) -> str:
    h = heading.strip().lower()
    h = re.sub(r"[`*_~]", "", h)
    h = re.sub(r"[^\w\- ]", "", h, flags=re.UNICODE)
    return h.replace(" ", "-")


def anchors_of(path: Path, cache: dict) -> set:
    if path in cache:
        return cache[path]
    seen, out, in_fence = defaultdict(int), set(), False
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if FENCE.match(line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        m = re.match(r"^(#{1,6})\s+(.*?)\s*#*\s*$", line)
        if m:
            s = slugify(m.group(2))
            n = seen[s]
            out.add(s if n == 0 else f"{s}-{n}")
            seen[s] += 1
    cache[path] = out
    return out


def load_allowlist(root: Path) -> dict:
    """scripts/check_doc_links_allowlist.txt: lines `name-or-path | reason`. Documents or files that are named in the docs on purpose
    but are NOT in this repo (they live in another upload, or a later step will create them). Every entry needs a reason."""
    out = {}
    f = root / "scripts" / "check_doc_links_allowlist.txt"
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            name, _, reason = line.partition("|")
            out[name.strip()] = reason.strip()           # "doc :: ref" or just "ref"
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", default=str(Path(__file__).resolve().parents[1]))
    ap.add_argument("--verbose", action="store_true")
    ap.add_argument("--code-comments", action="store_true")
    args = ap.parse_args()
    root = Path(args.root).resolve()

    all_files = list(walk(root))
    docs = [p for p in all_files if is_doc(p)]
    by_name = defaultdict(list)
    for p in docs:
        by_name[p.name].append(p)
    evidence_by_name = defaultdict(list)
    for p in all_files:
        if p.suffix == ".json" and "docs" in p.relative_to(root).parts:
            evidence_by_name[p.name].append(p)
    anchor_cache: dict = {}
    broken, ok = [], defaultdict(int)
    allow = load_allowlist(root)
    allowed_hits = defaultdict(int)

    def project_dir(doc: Path) -> Path:
        rel = doc.relative_to(root).parts
        return root / rel[0] if len(rel) > 1 else root

    def resolve_doc_ref(doc: Path, ref: str):
        if "/" in ref:
            for base in (root, doc.parent, project_dir(doc), project_dir(doc) / "docs"):
                c = (base / ref).resolve()
                if c.exists():
                    return c
            return None
        if (doc.parent / ref).exists():
            return doc.parent / ref
        if (root / ref).exists():
            return root / ref
        cands = by_name.get(ref, [])
        if len(cands) == 1:
            return cands[0]
        return None

    for doc in docs:
        rel = doc.relative_to(root)
        text = doc.read_text(encoding="utf-8", errors="replace")
        in_fence = False
        for lineno, line in enumerate(text.splitlines(), 1):
            if FENCE.match(line):
                in_fence = not in_fence
                continue
            handled_spans = []
            line = re.sub(r"<s>.*?</s>", lambda m: " " * len(m.group(0)), line)   # <s>old/path.md</s> = a path that no longer exists, shown on purpose (INVENTORY)
            mline = line.replace("\\", "/")          # Windows paths in the instructions: treat \ as a path separator (same length, spans stay valid)

            def bad(kind, what, why):
                for key in (f"{rel} :: {what}", what):
                    if key in allow:
                        allowed_hits[key] += 1
                        return
                broken.append((str(rel), lineno, kind, what, why))

            # 1. markdown links (also inside fences? no: fenced text is example output)
            if not in_fence:
                for m in list(MD_LINK.finditer(line)) + list(IMG_LINK.finditer(line)) + list(AUTOLINK.finditer(line)):
                    target = m.group(1)
                    handled_spans.append(m.span())
                    if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", target) or target.startswith("//"):
                        continue
                    path_part, _, frag = target.partition("#")
                    if not path_part:
                        if frag and frag not in anchors_of(doc, anchor_cache):
                            bad("anchor", target, "no such heading in this file")
                        else:
                            ok[str(rel)] += 1
                        continue
                    path_part = path_part.split("?")[0]
                    t = (doc.parent / path_part).resolve() if not path_part.startswith("/") else (root / path_part.lstrip("/")).resolve()
                    if not t.exists():
                        bad("link", target, "target does not exist")
                    elif frag and t.suffix == ".md" and frag not in anchors_of(t, anchor_cache):
                        bad("anchor", target, "no such heading in the target file")
                    else:
                        ok[str(rel)] += 1

            # 2. document references in text, also inside fenced blocks (PLAN.md keeps its step prompts in fences)
            if True:
                refs = [(m.group(1), m.group(2), m.start()) for m in DOC_REF.finditer(mline)]
                for m in BRACE_REF.finditer(mline):          # dir/{A,B,C}.md  ->  dir/A.md, dir/B.md, dir/C.md
                    refs += [(f"{m.group(1)}{part.strip()}{m.group(3)}", None, m.start()) for part in m.group(2).split(",")]
                for ref, frag, start in refs:
                    if any(s <= start < e for s, e in handled_spans):
                        continue
                    if ref.startswith(("http", "www.")) or "*" in ref:
                        continue
                    if ref.startswith("//") or "<" in ref or ">" in ref:
                        continue
                    t = resolve_doc_ref(doc, ref)
                    if t is None:
                        cands = by_name.get(Path(ref).name, [])
                        why = "not found" if not cands else f"not found at that path; same name exists at: {', '.join(str(c.relative_to(root)) for c in cands[:3])}"
                        if "/" not in ref and len(cands) > 1:
                            why = f"ambiguous bare name, exists at: {', '.join(str(c.relative_to(root)) for c in cands[:4])}"
                        bad("docref", ref, why)
                    elif frag and t.suffix == ".md" and frag not in anchors_of(t, anchor_cache):
                        bad("anchor", f"{ref}#{frag}", "no such heading in the target file")
                    else:
                        ok[str(rel)] += 1

                for m in EVIDENCE_REF.finditer(mline):
                    ref = m.group(1)
                    name = Path(ref).name
                    if "/" in ref:
                        found = any((b / ref).exists() for b in (root, doc.parent, project_dir(doc)))
                    else:
                        found = bool(evidence_by_name.get(name))
                    if not found and "*" not in ref:
                        bad("evidence", ref, "no such evidence file under docs/")
                    else:
                        ok[str(rel)] += 1

    # optional: references to documents from source code comments (informational)
    code_notes = []
    if args.code_comments:
        code_suffixes = {".py", ".ps1", ".bat", ".ts", ".tsx", ".js", ".mjs", ".iss", ".toml", ".ini", ".yml", ".yaml"}
        pat = re.compile(r"(?<![\w./-])((?:[\w.-]+/)*[\w.-]+\.(?:md|json))(?![\w-])")
        for p in all_files:
            if p.suffix not in code_suffixes or p.name == "check_doc_links.py":
                continue
            try:
                body = p.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                continue
            for i, line in enumerate(body, 1):
                for m in pat.finditer(line):
                    ref = m.group(1)
                    if not (ref.endswith(".md") or "/docs/" in "/" + ref or ref.startswith("docs/")):
                        continue
                    if "/" in ref:
                        found = any((b / ref).exists() for b in (root, p.parent, project_dir(p)))
                    else:
                        found = bool(by_name.get(ref))
                    if not found:
                        code_notes.append((str(p.relative_to(root)), i, ref))

    n_docs = len(docs)
    print(f"documents scanned: {n_docs}   references checked OK: {sum(ok.values())}   allowlisted: {sum(allowed_hits.values())}   broken: {len(broken)}")
    for k in sorted(allowed_hits):
        print(f"  allowlisted {allowed_hits[k]:3d}x  {k}  ({allow.get(k)})")
    if args.verbose:
        for k in sorted(ok):
            print(f"  ok {ok[k]:4d}  {k}")
    for f, ln, kind, what, why in broken:
        print(f"BROKEN {kind:8s} {f}:{ln}  {what}  ({why})")
    if args.code_comments:
        print(f"\nsource-code comments that name a document which does not exist at that name/path: {len(code_notes)} (informational)")
        for f, ln, ref in code_notes:
            print(f"  code-ref {f}:{ln}  {ref}")
    print("RESULT:", "0 broken" if not broken else f"{len(broken)} BROKEN")
    return 1 if broken else 0


if __name__ == "__main__":
    sys.exit(main())
