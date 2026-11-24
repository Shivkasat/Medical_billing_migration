"""
Step 10b - the deployment entry files point at FastAPI (uvicorn), not Flask (gunicorn / wsgi).

These tests only read the files at the repo root (Procfile, run_offline.ps1 / .bat, .gitattributes).
They do NOT run PowerShell, a Windows machine or a hosting platform.
"""
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent.parent  # repo root (backend/ sits inside it)


def _text(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def test_procfile_runs_uvicorn_from_backend_on_platform_port():
    lines = [ln for ln in _text("Procfile").splitlines() if ln.strip()]
    web = [ln for ln in lines if ln.startswith("web: ")]
    assert len(web) == 1          # a `worker:` line (python -m app.worker) is allowed since the background worker exists
    cmd = web[0]
    assert "cd backend" in cmd
    assert "uvicorn app.main:app" in cmd
    assert "--host 0.0.0.0" in cmd
    assert "--port $PORT" in cmd
    assert "--workers 4" in cmd          # same worker count as the old gunicorn line


def test_procfile_has_no_flask_leftovers_and_no_carriage_return():
    raw = (ROOT / "Procfile").read_bytes()
    assert b"\r" not in raw              # "uvicorn\r" would break on the platform
    assert b"gunicorn" not in raw and b"wsgi" not in raw


def test_procfile_target_is_the_real_asgi_app():
    from app.main import app             # module path used in the Procfile

    assert app.title == "Pharmacy Billing API"


def test_gitattributes_pins_line_endings():
    text = _text(".gitattributes")
    assert "Procfile text eol=lf" in text
    assert "*.bat text eol=crlf" in text
    assert "*.ps1 text eol=crlf" in text


@pytest.mark.parametrize("name", ["run_offline.ps1", "run_offline.bat"])
def test_launcher_files_exist_ascii_and_crlf(name):
    raw = (ROOT / name).read_bytes()
    raw.decode("ascii")                  # Windows PowerShell 5.1 reads BOM-less files as ANSI
    assert raw.count(b"\n") == raw.count(b"\r\n")


def test_launcher_runs_one_uvicorn_process_without_reload():
    ps1 = _text("run_offline.ps1")
    start = [ln for ln in ps1.splitlines() if "-m uvicorn" in ln]
    assert len(start) == 1 and "app.main:app" in start[0]
    assert "--reload" not in start[0] and "--workers" not in start[0]
    assert "127.0.0.1" in ps1 and "0.0.0.0" in ps1    # default local only, -Lan = all cards
    assert "npm run build" in ps1 and "frontend\\dist\\index.html" in ps1


def test_bat_wrapper_calls_the_ps1_and_forwards_arguments():
    bat = _text("run_offline.bat")
    assert 'run_offline.ps1" %*' in bat
    assert "-ExecutionPolicy Bypass" in bat
