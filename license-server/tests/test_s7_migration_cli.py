"""S7: migration 0003 (SQLite here; the PostgreSQL run of the whole suite is the owner's) and the gen-mfa-key command."""
import pytest
from cryptography.fernet import Fernet
from sqlalchemy import create_engine, inspect, text

from license_server import cli, migrate
from license_server.models import Base


def test_head_is_0003_and_models_match_the_migrated_schema(tmp_path):
    assert migrate.current_head() == "0003"
    url = f"sqlite:///{tmp_path / 'm.db'}"
    migrate.upgrade(url)
    mig, models = inspect(create_engine(url)), inspect(create_engine("sqlite://"))
    eng = create_engine("sqlite://"); Base.metadata.create_all(eng); models = inspect(eng)
    for table in ("admin_users", "releases"):
        assert {c["name"] for c in mig.get_columns(table)} == {c["name"] for c in models.get_columns(table)}, table
    assert {i["name"] for i in mig.get_unique_constraints("releases")} == {"uq_releases_version_channel"}


def test_upgrade_keeps_existing_admins_without_mfa_and_downgrade_works(tmp_path):
    url = f"sqlite:///{tmp_path / 'm.db'}"
    migrate.upgrade(url, "0002")
    eng = create_engine(url)
    with eng.begin() as c:
        c.execute(text("insert into admin_users (id, username, password_hash, role, is_active, failed_logins, created_at) values "
                       "('00000000000000000000000000000001', 'old', 'x', 'owner', 1, 0, '2026-01-01 00:00:00')"))
    migrate.upgrade(url)
    with eng.begin() as c:
        row = c.execute(text("select mfa_enabled, totp_secret_enc, mfa_last_step from admin_users")).one()
    assert row[0] in (0, False) and row[1] is None and row[2] is None
    migrate.downgrade(url, "0002")
    insp = inspect(create_engine(url))
    assert "releases" not in insp.get_table_names() and "mfa_enabled" not in {c["name"] for c in insp.get_columns("admin_users")}


def test_gen_mfa_key_prints_a_usable_fernet_key(capsys):
    assert cli.main(["gen-mfa-key"]) == 0
    key = capsys.readouterr().out.strip()
    Fernet(key.encode())
    assert len(key) == 44
