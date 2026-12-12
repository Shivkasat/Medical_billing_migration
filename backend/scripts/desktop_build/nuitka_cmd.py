"""
Build the exact Nuitka command line for one target (S2d). Pure function, no Nuitka needed: `python -m scripts.desktop_build plan`
prints it, tests check it, build_desktop.ps1 runs it on Windows.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

from . import manifest as M


def numeric_version(version: str) -> str:
    """Windows file/product version must be a.b.c.d (numbers only): '1.2.3-beta' -> '1.2.3.0'."""
    nums = [int(n) for n in re.findall(r"\d+", version.split("-")[0])][:4]
    while len(nums) < 4:
        nums.append(0)
    return ".".join(str(n) for n in nums)


def build_args(target: str, stage_dir: Path, out_dir: Path, *, version: str = "0.0.0-spike", platform: str = "windows",
               compiler: str = M.WINDOWS_COMPILER, jobs: Optional[int] = None, lto: str = "no",
               report: Optional[Path] = None, assume_yes: bool = True, icon: Optional[Path] = None) -> list[str]:
    """Arguments AFTER `python -m nuitka`."""
    if target not in M.TARGETS:
        raise ValueError(f"unknown target {target!r}; expected one of {sorted(M.TARGETS)}")
    if platform not in ("windows", "linux"):
        raise ValueError("platform must be windows or linux")
    t = M.TARGETS[target]
    stage_dir, out_dir = Path(stage_dir), Path(out_dir)
    exe = t["exe"] + (".exe" if platform == "windows" else ".bin")
    a: list[str] = [
        "--mode=standalone",                                  # a folder, NOT onefile (PLAN risk R2: antivirus; onefile is a later spike)
        f"--main={stage_dir / t['entry']}",
        f"--output-dir={out_dir}",
        f"--output-filename={exe}",
        "--remove-output",
        f"--lto={lto}",
        "--follow-imports",
        "--noinclude-pytest-mode=nofollow", "--noinclude-setuptools-mode=nofollow", "--noinclude-unittest-mode=nofollow",
        "--noinclude-IPython-mode=nofollow",
    ]
    if jobs:
        a.append(f"--jobs={jobs}")
    if assume_yes:
        a.append("--assume-yes-for-downloads")
    for pkg in t["packages"]:
        a.append(f"--include-package={pkg}")
    for mod in t["modules"]:
        a.append(f"--include-module={mod}")
    for pkg in t["package_data"]:
        a.append(f"--include-package-data={pkg}")
    for src, dst in t["data_dirs"]:
        a.append(f"--include-data-dir={stage_dir / src}={dst}")
    # owner rule D6: even if something imports them by name, the compiler is told not to follow them (they are also not on disk)
    for mod in list(M.EXCLUDED_MODULES) + list(t["nofollow"]):
        a.append(f"--nofollow-import-to={mod}")
    if report:
        a.append(f"--report={report}")
    if platform == "windows":
        if icon is not None:
            from PIL import Image
            try:
                with Image.open(icon) as image:
                    required = {(n, n) for n in (16, 24, 32, 48, 64, 128, 256)}
                    if image.format != "ICO" or not required.issubset(image.ico.sizes()):
                        raise ValueError("required ICO sizes are 16, 24, 32, 48, 64, 128 and 256 px")
            except (OSError, ValueError) as exc:
                raise ValueError(f"Invalid application icon {icon}: {exc}") from exc
            a.append(f"--windows-icon-from-ico={icon}")
        a += [f"--windows-console-mode={t['console']}",
              "--windows-company-name=Medverse", f"--windows-product-name={t['product']}",
              f"--windows-file-version={numeric_version(version)}", f"--windows-product-version={numeric_version(version)}",
              f"--windows-file-description={t['product']}"]
        a.append("--mingw64" if compiler == "mingw64" else "--msvc=latest")
    return a


def shell_line(args: list[str]) -> str:
    def q(s: str) -> str:
        return f'"{s}"' if (" " in s or "=" in s and " " in s) else s
    return "python -m nuitka " + " ".join(q(x) for x in args)
