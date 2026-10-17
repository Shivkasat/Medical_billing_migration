"""
Phase 3 - mutation check for decision D31 (manufacturers router + the new products parts).

What it does: for each deliberate bug below it edits the real source file, runs the two new test files
(tests/test_client_manufacturers.py + tests/test_client_products_config.py) with `-x`, and reports
  CAUGHT    = at least one test failed  (good: the tests notice this bug)
  SURVIVED  = every test still passed   (bad: a rule is not pinned by any test)
and ALWAYS puts the original file back (also on Ctrl+C). Before touching a file it writes `<file>.mutbak`; if a run was
killed hard, the next start restores those backups first, so a stray mutation can never stay in the code.

Run from `backend/` (venv active, same place you run pytest):

    python -m scripts.mutation_d31 --check          # no pytest: only checks every mutation applies exactly once and still compiles
    python -m scripts.mutation_d31                  # baseline (tests must pass) + all mutations
    python -m scripts.mutation_d31 --only M3 P4     # just these ids
    python -m scripts.mutation_d31 --list

Never run it on a file you have not committed or backed up if you are unsure; it only changes
app/routers/manufacturers.py and app/routers/products.py, and restores them.
"""
import argparse
import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
MAN = "app/routers/manufacturers.py"
PROD = "app/routers/products.py"
TEST_FILES = ["tests/test_client_manufacturers.py", "tests/test_client_products_config.py"]

# (id, file, what the bug is, exact text to find (once), replacement)
MUTATIONS = [
    ("M1", MAN, "code is no longer stored UPPER-case",
     '    code = _text(data, "code").upper()\n',
     '    code = _text(data, "code")\n'),
    ("M2", MAN, "create: the unique-constraint race is no longer caught",
     '    except IntegrityError:   # two requests with the same code at once: the unique constraint is the real guard\n',
     '    except KeyError:   # MUTANT\n'),
    ("M3", MAN, "update: the row itself counts as a duplicate of its own code",
     '    if _code_taken(t, clean["code"], exclude_id=m.id):\n',
     '    if _code_taken(t, clean["code"]):\n'),
    ("M4", MAN, "update: the unique-constraint race is no longer caught",
     '    except IntegrityError:\n        db.rollback()\n        raise HTTPException(status_code=400, detail=_DUPLICATE)\n    return {"success": True, "message": "Manufacturer updated."}\n',
     '    except KeyError:\n        db.rollback()\n        raise HTTPException(status_code=400, detail=_DUPLICATE)\n    return {"success": True, "message": "Manufacturer updated."}\n'),
    ("M5", MAN, "list is ordered by id instead of code",
     '    rows = query.order_by(Manufacturer.code, Manufacturer.id).all()\n',
     '    rows = query.order_by(Manufacturer.id).all()\n'),
    ("M6", MAN, "list search ignores the name",
     'Manufacturer.code.ilike(like), Manufacturer.name.ilike(like), Manufacturer.contact_person.ilike(like),',
     'Manufacturer.code.ilike(like), Manufacturer.contact_person.ilike(like),'),
    ("M7", MAN, "too-long values are no longer rejected",
     '        if len(clean[key]) > limit:\n',
     '        if False:\n'),
    ("M8", MAN, "create needs supplier.create instead of inventory.add",
     'ctx: ClientContext = Depends(require_permission("inventory.add")),',
     'ctx: ClientContext = Depends(require_permission("supplier.create")),'),
    ("M9", MAN, "update needs inventory.add instead of inventory.edit",
     'ctx: ClientContext = Depends(require_permission("inventory.edit")),',
     'ctx: ClientContext = Depends(require_permission("inventory.add")),'),
    ("M10", MAN, "delete needs inventory.edit instead of inventory.delete",
     'ctx: ClientContext = Depends(require_permission("inventory.delete")),',
     'ctx: ClientContext = Depends(require_permission("inventory.edit")),'),
    ("M11", MAN, "update writes no audit row",
     '    log_tenant_action(db, ctx, request, "manufacturer.edit", detail)   # D20 pattern: before commit\n',
     '    pass   # MUTANT\n'),
    ("M12", MAN, "delete: audit row added AFTER the commit (the old Flask bug - row is lost)",
     '    db.delete(m)\n    log_tenant_action(db, ctx, request, "manufacturer.delete", f"Deleted manufacturer \'{code}\' (id={mid})")   # before commit\n    db.commit()\n',
     '    db.delete(m)\n    db.commit()\n    log_tenant_action(db, ctx, request, "manufacturer.delete", f"Deleted manufacturer \'{code}\' (id={mid})")   # MUTANT\n'),
    ("M13", MAN, "delete of an unknown id is no longer a 404",
     '    if not m:   # D14 style: another shop\'s id / no such id -> 404, does not reveal whether it exists elsewhere\n',
     '    if False:   # MUTANT\n'),
    ("M14", MAN, "get-one is no longer scoped to this shop",
     '    m = t.query(Manufacturer).filter_by(id=mid).first()\n    if not m:\n        raise HTTPException(status_code=404, detail="Manufacturer not found.")\n    return {"success": True, "manufacturer": _man(m)}\n',
     '    m = t.db.query(Manufacturer).filter_by(id=mid).first()\n    if not m:\n        raise HTTPException(status_code=404, detail="Manufacturer not found.")\n    return {"success": True, "manufacturer": _man(m)}\n'),
    ("P1", PROD, "create no longer rejects a duplicate medicine name",
     '    if _name_taken(t, clean["name"]):   # Config B3: new medicine names are unique per shop (old duplicates are left alone)\n',
     '    if False:   # MUTANT\n'),
    ("P2", PROD, "duplicate check is case-sensitive",
     'func.lower(func.trim(Product.name)) == _norm_name(name)',
     'func.trim(Product.name) == _norm_name(name)'),
    ("P3", PROD, "duplicate check does not trim the stored name",
     'func.lower(func.trim(Product.name)) == _norm_name(name)',
     'func.lower(Product.name) == _norm_name(name)'),
    ("P4", PROD, "update checks the name even when it is not renamed (old duplicates become uneditable)",
     '    if _norm_name(clean["name"]) != _norm_name(p.name) and _name_taken(t, clean["name"]):\n',
     '    if _name_taken(t, clean["name"]):\n'),
    ("P5", PROD, "medical fields are applied even when the key is missing (Inventory PUT blanks them)",
     '        if key in data:\n',
     '        if True:\n'),
    ("P6", PROD, "medical fields are not cut to 40 / 40 / 20",
     '            v = "" if v is None else str(v).strip()[:limit]\n',
     '            v = "" if v is None else str(v).strip()\n'),
    ("P7", PROD, "mfg_code is upper-cased on save (contract says: as typed)",
     '            v = "" if v is None else str(v).strip()[:limit]\n',
     '            v = "" if v is None else str(v).strip().upper()[:limit]\n'),
    ("P8", PROD, "create ignores the medical fields",
     '    p = t.create(Product, **clean, **_medical_fields(data))\n',
     '    p = t.create(Product, **clean)\n'),
    ("P9", PROD, "update ignores the medical fields",
     '    for k, v in _medical_fields(data).items():   # only keys present in the body; Inventory\'s PUT sends none -> untouched\n',
     '    for k, v in {}.items():   # MUTANT\n'),
    ("P10", PROD, "import-codes ignores purchases",
     '    for model in (Product, Purchase):\n',
     '    for model in (Product,):\n'),
    ("P11", PROD, "import-codes does not skip codes that already exist",
     '    created = sorted(c for c in seen if c not in existing)\n',
     '    created = sorted(seen)\n'),
    ("P12", PROD, "import-codes needs inventory.view instead of inventory.add",
     'def import_manufacturer_codes(\n    ctx: ClientContext = Depends(require_permission("inventory.add")),\n',
     'def import_manufacturer_codes(\n    ctx: ClientContext = Depends(require_permission("inventory.view")),\n'),
    ("P13", PROD, "import-codes does not upper-case the codes",
     '            code = (raw or "").strip().upper()[:40]\n',
     '            code = (raw or "").strip()[:40]\n'),
    ("P14", PROD, "import-codes does not cut a code to 40 characters",
     '            code = (raw or "").strip().upper()[:40]\n',
     '            code = (raw or "").strip().upper()\n'),
    ("P15", PROD, "import-codes reports skipped = 0 always",
     '"skipped": len(seen) - len(created)',
     '"skipped": 0'),
    ("P16", PROD, "import-codes checks existing manufacturers of ALL shops",
     '    existing = {c for (c,) in t.query(Manufacturer).with_entities(Manufacturer.code).all()}\n',
     '    existing = {c for (c,) in t.db.query(Manufacturer).with_entities(Manufacturer.code).all()}\n'),
    ("P17", PROD, "import-codes keeps blank codes",
     '            if code:\n                seen.setdefault(code, None)\n',
     '            if True:\n                seen.setdefault(code, None)\n'),
]


def _fit(text: str, snippet: str) -> str:
    """The source files use CRLF; the snippets above use \\n."""
    return snippet.replace("\n", "\r\n") if "\r\n" in text else snippet


def _read(rel: str) -> str:
    with open(BACKEND / rel, newline="", encoding="utf-8") as f:
        return f.read()


def _write(rel: str, text: str) -> None:
    with open(BACKEND / rel, "w", newline="", encoding="utf-8") as f:
        f.write(text)


def _restore_stray_backups() -> None:
    for rel in {m[1] for m in MUTATIONS}:
        bak = BACKEND / (rel + ".mutbak")
        if bak.exists():
            print(f"!! found {bak.name}: a previous run was killed - restoring the original {rel}")
            with open(bak, newline="", encoding="utf-8") as f:
                _write(rel, f.read())
            bak.unlink()


def _mutate(mut) -> str:
    _id, rel, _what, old, new = mut
    text = _read(rel)
    old, new = _fit(text, old), _fit(text, new)
    n = text.count(old)
    if n != 1:
        raise SystemExit(f"{_id}: the text to replace was found {n} times in {rel} (expected exactly 1) - the source changed, update this script.")
    mutated = text.replace(old, new)
    if mutated == text:
        raise SystemExit(f"{_id}: replacement is identical to the original.")
    compile(mutated, rel, "exec")   # must still be valid Python, otherwise a 'failure' would prove nothing
    return mutated


def _pytest() -> subprocess.CompletedProcess:
    cmd = [sys.executable, "-m", "pytest", *TEST_FILES, "-x", "-q", "-p", "no:cacheprovider"]
    return subprocess.run(cmd, cwd=BACKEND, capture_output=True, text=True)


def _tail(proc: subprocess.CompletedProcess) -> str:
    lines = [ln for ln in (proc.stdout + proc.stderr).strip().splitlines() if ln.strip()]
    return lines[-1] if lines else "(no output)"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true", help="only verify every mutation applies once and compiles (no pytest)")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--only", nargs="+", metavar="ID")
    args = ap.parse_args()

    if args.list:
        for _id, rel, what, _o, _n in MUTATIONS:
            print(f"{_id:<4} {rel:<32} {what}")
        return 0

    chosen = [m for m in MUTATIONS if not args.only or m[0] in args.only]
    if not chosen:
        raise SystemExit("no mutation matches --only")

    if args.check:
        for m in chosen:
            _mutate(m)
            print(f"ok   {m[0]:<4} applies once, still compiles  - {m[2]}")
        print(f"\n{len(chosen)} mutation(s) checked, nothing was run and no file was changed.")
        return 0

    _restore_stray_backups()
    print("Baseline: the unchanged code must pass the new tests first ...")
    base = _pytest()
    print("  ", _tail(base))
    if base.returncode != 0:
        print("Baseline FAILED - fix the tests / code first (a mutation result means nothing otherwise).")
        print(base.stdout[-3000:])
        return 2

    results = []
    for m in chosen:
        _id, rel, what, _o, _n = m
        mutated = _mutate(m)
        original = _read(rel)
        bak = BACKEND / (rel + ".mutbak")
        with open(bak, "w", newline="", encoding="utf-8") as f:
            f.write(original)
        try:
            _write(rel, mutated)
            proc = _pytest()
        finally:
            _write(rel, original)
            bak.unlink(missing_ok=True)
        verdict = "CAUGHT  " if proc.returncode != 0 else "SURVIVED"
        results.append((_id, verdict, what))
        print(f"{verdict} {_id:<4} {what}")
        if proc.returncode == 0:
            print("         (all tests still passed with this bug)")

    survived = [r for r in results if r[1].strip() == "SURVIVED"]
    print(f"\n{len(results) - len(survived)} of {len(results)} caught; survived: {', '.join(r[0] for r in survived) or 'none'}")
    return 1 if survived else 0


if __name__ == "__main__":
    raise SystemExit(main())
