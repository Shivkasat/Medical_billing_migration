"""Self-replacement (S6c, D21 A). The installer replaces `{app}\\updater\\` (this program's own folder) during the silent upgrade, and the roll back
renames the whole program folder. Windows refuses both while a program of that folder is running (or has it as its working folder).
So `apply` never runs from `{app}\\updater\\`:

  stage 1  (started from {app}\\updater\\ by the Start menu or a person) copies its own folder to <home>\\updates\\runner\\<stamp>-<pid>\\, starts the
           copy with the same arguments plus --from-runner, and EXITS at once. No process of {app}\\updater\\ is alive when the installer runs.
  stage 2  (the copy) does the real update, with its working folder under <home>\\updates\\.

`check` and `status` change nothing and are short, so they run in place (a scheduled check must not leave a child behind).
Not relaunched: a run that is already a copy (--from-runner: a loop guard), and a run whose program is not inside the program folder (python -m ...).
If the copy cannot be made the update is NOT run in place: it stops with nothing changed.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable

RUNNER_DIR = "runner"
EXE_NAME = "medverse_updater.exe"


class RunnerError(Exception):
    pass


def own_exe(argv0: str | None = None, executable: str | None = None) -> Path:
    """The program file that is running. A Nuitka standalone exe is `sys.executable`; under `python -m` that is the interpreter."""
    exe = Path(executable or sys.executable)
    if exe.name.lower() == EXE_NAME:
        return exe
    return Path(os.path.abspath(argv0 or sys.argv[0]))


def is_within(path: Path, folder: Path) -> bool:
    try:
        Path(os.path.realpath(path)).relative_to(Path(os.path.realpath(folder)))
        return True
    except ValueError:
        return False


def should_relaunch(exe: Path, app_dir: Path, *, from_runner: bool) -> bool:
    """True only when this run lives inside the folder the installer will replace, and is not itself the copy."""
    if from_runner:
        return False
    return is_within(Path(exe).parent, app_dir)


def _listing(root: Path) -> dict[str, int]:
    return {str(p.relative_to(root)): p.stat().st_size for p in sorted(root.rglob("*")) if p.is_file()}


def clean_old_runners(runner_root: Path) -> None:
    """Remove copies of earlier runs. A copy that is still in use (Windows refuses) is left alone; it is tried again next time."""
    if not runner_root.is_dir():
        return
    for d in runner_root.iterdir():
        shutil.rmtree(d, ignore_errors=True)


def make_runner_copy(src_dir: Path, runner_root: Path, *, pid: int | None = None, clock: Callable[[], float] = time.time) -> Path:
    """Copy the whole updater folder (exe, DLLs, update_public_keys.json) and check that every file arrived with its size."""
    src_dir, runner_root = Path(src_dir), Path(runner_root)
    if not src_dir.is_dir():
        raise RunnerError(f"the updater folder {src_dir} was not found")
    clean_old_runners(runner_root)
    dest = runner_root / f"{int(clock())}-{pid if pid is not None else os.getpid()}"
    try:
        shutil.copytree(src_dir, dest)
        if _listing(dest) != _listing(src_dir):
            raise OSError("the copy differs from the original")
    except OSError as exc:
        shutil.rmtree(dest, ignore_errors=True)
        raise RunnerError(f"could not copy the updater to {dest}: {exc}") from None
    return dest


def spawn_runner(runner_dir: Path, args: list[str], cwd: Path, *, exe_name: str | None = None, popen: Callable | None = None) -> None:
    """Start the copy and do NOT wait for it (a waiting stage 1 would keep {app}\\updater\\ in use). The copy inherits the console."""
    exe = Path(runner_dir) / (exe_name or EXE_NAME)
    Path(cwd).mkdir(parents=True, exist_ok=True)
    try:
        (popen or subprocess.Popen)([str(exe), *args], cwd=str(cwd), close_fds=True)
    except OSError as exc:
        shutil.rmtree(runner_dir, ignore_errors=True)
        raise RunnerError(f"could not start the updater copy: {exc}") from None


def runner_args(argv: list[str]) -> list[str]:
    """The arguments of stage 2: the same as stage 1 plus the loop guard."""
    return [*argv, "--from-runner"]
