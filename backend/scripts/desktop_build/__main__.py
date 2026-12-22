"""python -m scripts.desktop_build  stage | check | plan | smoke | pin   (see build_desktop.ps1 for the Windows build)"""
from __future__ import annotations

import sys
from pathlib import Path


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    cmd = argv.pop(0) if argv else ""
    if cmd == "stage":
        from .stage import main as run
        return run(argv)
    if cmd == 'catalog':
        from .catalog import main as run
        return run(argv)
    if cmd == "check":
        from .release_check import main as run
        return run(argv)
    if cmd == "plan":
        import argparse

        from . import manifest as M
        from .nuitka_cmd import build_args, shell_line

        p = argparse.ArgumentParser(prog="plan", description="print the Nuitka command; compiles nothing")
        p.add_argument("--target", default="service", choices=sorted(M.TARGETS))
        p.add_argument("--stage", default="build/stage")
        p.add_argument("--out", default="build/nuitka")
        p.add_argument("--platform", default="windows", choices=["windows", "linux"])
        p.add_argument("--version", default="0.0.0-spike")
        p.add_argument("--compiler", default=M.WINDOWS_COMPILER, choices=["msvc", "mingw64"])
        p.add_argument("--jobs", type=int)
        p.add_argument("--icon", type=Path)
        p.add_argument("--json", action="store_true", help="print only the argument list as JSON (build_desktop.ps1 uses this)")
        a = p.parse_args(argv)
        args = build_args(a.target, Path(a.stage), Path(a.out), version=a.version, platform=a.platform, compiler=a.compiler,
                          jobs=a.jobs, report=Path(a.out) / f"{a.target}-compilation-report.xml", icon=a.icon)
        if a.json:
            import json
            print(json.dumps(args))
            return 0
        print(f"# Nuitka {M.NUITKA_VERSION}, target {a.target}, {a.platform}")
        print(shell_line(args))
        return 0
    if cmd == "smoke":
        from .smoke import main as run
        return run(argv)
    if cmd == "pin":
        from . import manifest as M
        print(M.NUITKA_VERSION)
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
