"""
S2a - runtime directories, env-file loading per DEPLOY_MODE, SECRET_KEY persistence, cookie policy (ADR D3),
and the desktop launcher (app/serve.py).

config._prepare_environment() mutates os.environ (load_dotenv does), so every test that calls it first registers each
variable it may touch with monkeypatch (setenv then delenv = "restore to the original on teardown").
"""
from __future__ import annotations

import os
import stat
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from app import config, runtime, serve

BACKEND = Path(__file__).resolve().parent.parent
_TOUCHED = ("DEPLOY_MODE", "SECRET_KEY", "DATABASE_URL", "MEDVERSE_HOME", "MEDVERSE_CONFIG_DIR", "MEDVERSE_DATA_DIR",
            "MEDVERSE_LOGS_DIR", "MEDVERSE_BACKUP_DIR", "MEDVERSE_LICENSE_DIR", "PROGRAMDATA", "ProgramData",
            "CANARY_FROM_BACKEND_ENV", "CANARY_FROM_MEDVERSE_ENV", "APP_ENV", "WEB_CONCURRENCY", "MEDVERSE_PORT",
            "MEDVERSE_TLS_CERT", "MEDVERSE_TLS_KEY")


@pytest.fixture()
def env(monkeypatch, tmp_path):
    """A clean, restorable environment + a scratch Medverse home + a fake backend/ folder (so backend/.env is ours)."""
    for name in _TOUCHED:
        monkeypatch.setenv(name, "x")
        monkeypatch.delenv(name)
    home = tmp_path / "ProgramData" / "Medverse"
    fake_backend = tmp_path / "backend"
    fake_backend.mkdir()
    monkeypatch.setattr(config, "BASE_DIR", fake_backend)
    monkeypatch.setenv("MEDVERSE_HOME", str(home))

    class E:
        pass

    e = E()
    e.mp, e.home, e.backend = monkeypatch, home, fake_backend
    e.config_dir = home / "config"
    e.write_env_file = lambda text: (e.config_dir.mkdir(parents=True, exist_ok=True), (e.config_dir / "medverse.env").write_text(text, encoding="utf-8"))
    return e


# ── DEPLOY_MODE parsing ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("raw,expected", [
    (None, "cloud"), ("", "cloud"), ("  ", "cloud"), ("cloud", "cloud"), ("CLOUD", "cloud"),
    ("single", "single"), (" Single ", "single"), ("lan_server", "lan_server"), ("lan_client", "lan_client"), ("sync", "sync"),
])
def test_parse_mode(raw, expected):
    assert runtime.parse_mode(raw) == expected


@pytest.mark.parametrize("raw", ["desktop", "lan", "lan-server", "prod", "1"])
def test_parse_mode_rejects_unknown_values(raw):
    with pytest.raises(RuntimeError, match="Invalid DEPLOY_MODE"):
        runtime.parse_mode(raw)


def test_mode_groups():
    assert runtime.ALL_MODES == ("cloud", "single", "lan_server", "lan_client", "sync")
    assert not runtime.is_desktop("cloud")
    assert all(runtime.is_desktop(m) for m in ("single", "lan_server", "lan_client", "sync"))


# ── directories ──────────────────────────────────────────────────────────────────

def test_paths_default_to_programdata_medverse():
    p = runtime.resolve_paths({"PROGRAMDATA": r"C:\ProgramData"})
    root = Path(r"C:\ProgramData") / "Medverse"
    assert (p.root, p.config, p.data, p.logs, p.backups, p.license) == (
        root, root / "config", root / "data", root / "logs", root / "backups", root / "license")
    assert p.env_file == root / "config" / "medverse.env"
    assert p.secret_key_file == root / "config" / "secret.key"


def test_paths_home_override_and_single_directory_overrides(tmp_path):
    p = runtime.resolve_paths({"MEDVERSE_HOME": str(tmp_path / "h"), "PROGRAMDATA": "ignored",
                               "MEDVERSE_BACKUP_DIR": str(tmp_path / "bk")})
    assert p.root == tmp_path / "h" and p.config == tmp_path / "h" / "config"
    assert p.backups == tmp_path / "bk"                         # one directory moved, the rest follow the root
    assert p.logs == tmp_path / "h" / "logs"


def test_paths_fall_back_to_user_home_when_there_is_no_programdata(monkeypatch, tmp_path):
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
    assert runtime.resolve_paths({}).root == tmp_path / ".medverse"


def test_paths_ensure_creates_all_five_directories(tmp_path):
    p = runtime.resolve_paths({"MEDVERSE_HOME": str(tmp_path / "h")})
    p.ensure()
    assert all(d.is_dir() for d in (p.config, p.data, p.logs, p.backups, p.license))


# ── SECRET_KEY persistence ───────────────────────────────────────────────────────

def test_secret_key_is_generated_once_and_then_stable(tmp_path):
    f = tmp_path / "config" / "secret.key"
    k1 = runtime.load_or_create_secret_key(f)
    assert len(k1) == 64 and int(k1, 16) >= 0 and f.read_text().strip() == k1
    assert runtime.load_or_create_secret_key(f) == k1


@pytest.mark.skipif(os.name == "nt", reason="POSIX permission bits; Windows ACLs are set by the installer (NOT RUN here)")
def test_secret_key_file_is_owner_only_on_posix(tmp_path):
    f = tmp_path / "secret.key"
    runtime.load_or_create_secret_key(f)
    assert stat.S_IMODE(f.stat().st_mode) == 0o600


@pytest.mark.parametrize("content", ["", "\n", "short"])
def test_a_damaged_secret_key_file_is_an_error_not_a_new_key(tmp_path, content):
    f = tmp_path / "secret.key"
    f.write_text(content)
    with pytest.raises(RuntimeError, match="does not hold a valid SECRET_KEY"):
        runtime.load_or_create_secret_key(f)
    assert f.read_text() == content                             # untouched


def test_two_first_runs_at_the_same_moment_end_with_one_key(tmp_path):
    f = tmp_path / "secret.key"
    start, results, errors = threading.Barrier(8), [], []

    def run():
        try:
            start.wait()
            results.append(runtime.load_or_create_secret_key(f))
        except Exception as e:   # pragma: no cover - would fail the assert below
            errors.append(e)

    threads = [threading.Thread(target=run) for _ in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert errors == [] and len(set(results)) == 1 and len(results) == 8


# ── config._prepare_environment ─────────────────────────────────────────────────────

def test_cloud_loads_backend_env_and_touches_no_directory(env):
    (env.backend / ".env").write_text("SECRET_KEY=" + "c" * 40 + "\nDATABASE_URL=sqlite://\nCANARY_FROM_BACKEND_ENV=1\n")
    assert config._prepare_environment() == "cloud"
    assert os.environ["CANARY_FROM_BACKEND_ENV"] == "1"
    assert not env.home.exists()                                # cloud never creates ProgramData folders


def test_cloud_missing_variables_keeps_the_old_message(env):
    with pytest.raises(RuntimeError) as e:
        config._prepare_environment()
    assert "Missing required environment variables: SECRET_KEY, DATABASE_URL" in str(e.value)
    assert "Copy backend/.env.example to backend/.env" in str(e.value)


def test_cloud_refuses_deploy_mode_hidden_in_backend_env(env):
    (env.backend / ".env").write_text("SECRET_KEY=" + "c" * 40 + "\nDATABASE_URL=sqlite://\nDEPLOY_MODE=single\n")
    with pytest.raises(RuntimeError, match="DEPLOY_MODE is set in backend/.env"):
        config._prepare_environment()


@pytest.mark.parametrize("mode", ["single", "lan_server", "sync"])
def test_desktop_reads_the_config_dir_env_file_not_backend_env(env, mode):
    env.mp.setenv("DEPLOY_MODE", mode)
    (env.backend / ".env").write_text("CANARY_FROM_BACKEND_ENV=1\nDATABASE_URL=postgresql://cloud/leak\n")
    env.write_env_file("DATABASE_URL=sqlite://\nCANARY_FROM_MEDVERSE_ENV=1\n")
    assert config._prepare_environment() == mode
    assert os.environ["CANARY_FROM_MEDVERSE_ENV"] == "1"
    assert "CANARY_FROM_BACKEND_ENV" not in os.environ
    assert os.environ["DATABASE_URL"] == "sqlite://"


def test_desktop_generates_and_persists_secret_key_on_first_run(env):
    env.mp.setenv("DEPLOY_MODE", "single")
    env.write_env_file("DATABASE_URL=sqlite://\n")
    config._prepare_environment()
    key = os.environ["SECRET_KEY"]
    assert len(key) == 64 and (env.config_dir / "secret.key").read_text().strip() == key
    assert all(d.is_dir() for d in runtime.resolve_paths().all_dirs())
    # next start (fresh process = fresh environment): the SAME key comes back
    os.environ.pop("SECRET_KEY")
    config._prepare_environment()
    assert os.environ["SECRET_KEY"] == key


def test_desktop_does_not_generate_when_secret_key_is_in_the_environment(env):
    env.mp.setenv("DEPLOY_MODE", "single")
    env.mp.setenv("SECRET_KEY", "e" * 40)
    env.write_env_file("DATABASE_URL=sqlite://\n")
    config._prepare_environment()
    assert os.environ["SECRET_KEY"] == "e" * 40
    assert not (env.config_dir / "secret.key").exists()


def test_desktop_blank_secret_key_line_in_env_file_counts_as_missing(env):
    env.mp.setenv("DEPLOY_MODE", "single")
    env.write_env_file("SECRET_KEY=\nDATABASE_URL=sqlite://\n")
    config._prepare_environment()
    assert len(os.environ["SECRET_KEY"]) == 64


def test_real_environment_variable_wins_over_the_env_file(env):
    env.mp.setenv("DEPLOY_MODE", "single")
    env.mp.setenv("DATABASE_URL", "sqlite:///from-environment")
    env.write_env_file("DATABASE_URL=sqlite:///from-file\n")
    config._prepare_environment()
    assert os.environ["DATABASE_URL"] == "sqlite:///from-environment"


def test_desktop_missing_database_url_points_at_the_env_file(env):
    env.mp.setenv("DEPLOY_MODE", "single")
    with pytest.raises(RuntimeError) as e:
        config._prepare_environment()
    assert "Missing required environment variables: DATABASE_URL" in str(e.value)
    assert str(env.config_dir / "medverse.env") in str(e.value)


def test_lan_client_and_unknown_modes_stop_at_startup(env):
    env.mp.setenv("DEPLOY_MODE", "lan_client")
    with pytest.raises(RuntimeError, match="lan_client has no backend"):
        config._prepare_environment()
    assert not env.home.exists()                                # nothing was created on a client PC
    env.mp.setenv("DEPLOY_MODE", "bogus")
    with pytest.raises(RuntimeError, match="Invalid DEPLOY_MODE"):
        config._prepare_environment()


# ── Settings per mode (cookie policy, ADR D3) ─────────────────────────────────────────

def _settings(env, mode, app_env):
    env.mp.setenv("SECRET_KEY", "k" * 40)
    env.mp.setenv("DATABASE_URL", "sqlite://")
    env.mp.setenv("APP_ENV", app_env)
    if mode:
        env.mp.setenv("DEPLOY_MODE", mode)
    return config._load()


@pytest.mark.parametrize("app_env", ["production", "development", "testing"])
def test_cloud_cookie_and_hsts_policy_is_unchanged(env, app_env):
    s = _settings(env, None, app_env)
    debug = app_env != "production"
    assert s.deploy_mode == "cloud" and not s.is_desktop
    assert s.cookie_secure is (not debug)                       # the old rule: `not debug`
    assert s.hsts_enabled is (not debug)


@pytest.mark.parametrize("app_env", ["production", "development"])
@pytest.mark.parametrize("mode,cookie_secure", [("single", False), ("sync", False), ("lan_server", True)])
def test_desktop_cookie_policy_follows_the_mode_not_the_app_env(env, mode, cookie_secure, app_env):
    s = _settings(env, mode, app_env)
    assert s.deploy_mode == mode and s.is_desktop
    assert s.cookie_secure is cookie_secure
    assert s.hsts_enabled is False                              # HSTS is sticky on a LAN host name (D3)


# ── app/serve.py ────────────────────────────────────────────────────────────────

def test_serve_single_is_loopback_http_one_worker():
    k = serve.build_uvicorn_kwargs("single", {})
    assert (k["host"], k["port"], k["workers"]) == ("127.0.0.1", 8470, 1)
    assert "ssl_certfile" not in k and k["proxy_headers"] is False
    assert serve.build_uvicorn_kwargs("sync", {})["host"] == "127.0.0.1"


def test_serve_port_override_and_bad_port():
    assert serve.build_uvicorn_kwargs("single", {"MEDVERSE_PORT": "9001"})["port"] == 9001
    with pytest.raises(RuntimeError, match="not a number"):
        serve.build_uvicorn_kwargs("single", {"MEDVERSE_PORT": "abc"})


def test_serve_lan_server_needs_existing_tls_files(tmp_path):
    # S4a: with NO certificate setting the store's own CA is used (created in MEDVERSE_HOME\config\tls); a half-set pair is still refused
    own = serve.build_uvicorn_kwargs("lan_server", {"MEDVERSE_HOME": str(tmp_path / "home")})
    assert own["ssl_certfile"].endswith("server.pem") and (tmp_path / "home" / "config" / "tls" / "ca.pem").is_file()
    with pytest.raises(RuntimeError, match="needs HTTPS"):
        serve.build_uvicorn_kwargs("lan_server", {"MEDVERSE_TLS_CERT": str(tmp_path / "no.pem")})
    with pytest.raises(RuntimeError, match="needs HTTPS"):
        serve.build_uvicorn_kwargs("lan_server", {"MEDVERSE_TLS_CERT": str(tmp_path / "no.pem"), "MEDVERSE_TLS_KEY": str(tmp_path / "no.key")})
    cert, key = tmp_path / "c.pem", tmp_path / "k.pem"
    cert.write_text("x"), key.write_text("x")
    k = serve.build_uvicorn_kwargs("lan_server", {"MEDVERSE_TLS_CERT": str(cert), "MEDVERSE_TLS_KEY": str(key)})
    assert (k["host"], k["port"], k["workers"]) == ("0.0.0.0", 8443, 1)
    assert k["ssl_certfile"] == str(cert) and k["ssl_keyfile"] == str(key)


def test_serve_refuses_cloud_lan_client_and_many_workers():
    with pytest.raises(RuntimeError, match="desktop installs"):
        serve.build_uvicorn_kwargs("cloud", {})
    with pytest.raises(RuntimeError, match="lan_client has no backend"):
        serve.build_uvicorn_kwargs("lan_client", {})
    with pytest.raises(RuntimeError, match="ONE worker"):
        serve.build_uvicorn_kwargs("single", {"WEB_CONCURRENCY": "3"})


# ── worker ───────────────────────────────────────────────────────────────────

_WORKER_PROBE = (
    "import sys\n"
    "from app import worker\n"
    "rc = worker.main(['--once'])\n"
    "print('RC=%s WEBSITE_BUILD_LOADED=%s' % (rc, 'app.core.website_build' in sys.modules))\n"
)


def _worker(mode: str | None, tmp_path: Path) -> subprocess.CompletedProcess:
    base = {k: v for k, v in os.environ.items() if k not in _TOUCHED}
    base.update({"APP_ENV": "production", "DATABASE_URL": "sqlite:///:memory:", "SECRET_KEY": "s" * 40,
                 "MEDVERSE_HOME": str(tmp_path / "mv"), "PYTHONPATH": str(BACKEND), "ALLOW_MEMORY_RATELIMIT": "true"})
    if mode:
        base["DEPLOY_MODE"] = mode
    return subprocess.run([sys.executable, "-c", _WORKER_PROBE], cwd=BACKEND, env=base, capture_output=True, text=True, timeout=120)


def test_worker_in_desktop_mode_does_not_load_or_run_the_website_build(tmp_path):
    r = _worker("single", tmp_path)
    assert r.returncode == 0, r.stderr
    assert "RC=0 WEBSITE_BUILD_LOADED=False" in r.stdout
    assert "website build" not in r.stderr


def test_worker_in_cloud_mode_still_loads_the_website_build(tmp_path):
    r = _worker(None, tmp_path)
    assert r.returncode == 0, r.stderr
    assert "RC=0 WEBSITE_BUILD_LOADED=True" in r.stdout
