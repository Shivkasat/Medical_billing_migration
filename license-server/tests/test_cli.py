import base64
import json
import os
import stat

import pytest

from license_server import cli
from license_server.keys import EnvSigner, decode_private_key
from license_server.verify import TokenError, verify_licence_token


def test_gen_keypair_writes_private_seed_outside_repo_and_never_prints_it(tmp_path, capsys):
    out = tmp_path / "secrets"
    assert cli.main(["gen-keypair", "--kid", "lic-x-1", "--out-dir", str(out)]) == 0
    seed_file = out / "lic-x-1.private"
    seed = seed_file.read_text().strip()
    captured = capsys.readouterr()
    assert seed not in captured.out and seed not in captured.err           # the secret is in the file only
    public = json.loads(captured.out)
    assert public["kid"] == "lic-x-1" and public["alg"] == "Ed25519" and "private" not in captured.out.lower()
    if os.name == "posix":
        assert stat.S_IMODE(seed_file.stat().st_mode) == 0o600
    signer = EnvSigner("lic-x-1", decode_private_key(seed))
    assert base64.b64encode(signer.public_key_raw()).decode() == public["public_key_b64"]
    assert cli.main(["gen-keypair", "--kid", "lic-x-1", "--out-dir", str(out)]) == 2     # never overwrite a key


def test_gen_keypair_refuses_a_folder_inside_the_repository(capsys):
    inside = cli.REPO_ROOT / "license-server" / "should_not_exist"
    assert cli.main(["gen-keypair", "--kid", "bad", "--out-dir", str(inside)]) == 2
    assert not inside.exists()
    assert "REFUSED" in capsys.readouterr().err


def test_public_key_add_keeps_exactly_one_active_and_validates(tmp_path):
    f = tmp_path / "pub.json"
    out = tmp_path / "keys"
    for kid in ("lic-a", "lic-b"):
        cli.main(["gen-keypair", "--kid", kid, "--out-dir", str(out)])
    pubs = {}
    from cryptography.hazmat.primitives import serialization
    for kid in ("lic-a", "lic-b"):
        k = decode_private_key((out / f"{kid}.private").read_text()).public_key()
        pubs[kid] = base64.b64encode(k.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)).decode()
    assert cli.main(["public-key-add", "--file", str(f), "--kid", "lic-a", "--public-key-b64", pubs["lic-a"], "--status", "active", "--environment", "dev"]) == 0
    assert cli.main(["public-key-add", "--file", str(f), "--kid", "lic-b", "--public-key-b64", pubs["lic-b"], "--status", "active"]) == 0
    doc = json.loads(f.read_text())
    assert {k["kid"]: k["status"] for k in doc["keys"]} == {"lic-a": "retiring", "lic-b": "active"}      # promoting b retires a, a stays accepted


def test_verify_token_command(tmp_path, signer, capsys):
    from license_server.keys import encode_licence_token
    from .conftest import pub_entry, write_keyfile
    f = write_keyfile(tmp_path / "p.json", [pub_entry(signer)])
    tok = encode_licence_token(signer, {"nonce": "n" * 20, "issued_at": "2026-11-13T09:00:00Z"})
    assert cli.main(["verify-token", tok, "--file", str(f)]) == 0
    assert cli.main(["verify-token", tok[:-3] + "AAA", "--file", str(f)]) == 1
    assert "INVALID" in capsys.readouterr().err


def test_export_public_keys_checks_signer_and_writes_file(tmp_path, signer, monkeypatch):
    from .conftest import make_settings
    out = tmp_path / "desktop_keys.json"
    st = make_settings(tmp_path, signer)
    monkeypatch.setattr(cli, "load_settings", lambda: st)
    monkeypatch.setattr("license_server.keys.build_signer", lambda s: signer)
    assert cli.main(["export-public-keys", "--out", str(out)]) == 0
    doc = json.loads(out.read_text())
    assert doc["purpose"] == "licence" and doc["keys"][0]["kid"] == "lic-test-1" and "generated_at" in doc
    assert "private" not in out.read_text().lower()


def test_create_admin_uses_env_password_and_enforces_policy(tmp_path, signer, engine, monkeypatch):
    from .conftest import make_settings
    st = make_settings(tmp_path, signer)
    monkeypatch.setattr(cli, "load_settings", lambda: st)
    monkeypatch.setattr("license_server.cli.make_engine", lambda url: engine, raising=False)
    monkeypatch.setattr("license_server.db.make_engine", lambda url: engine)
    monkeypatch.setenv("LICENSE_ADMIN_PASSWORD", "short")
    from license_server.errors import InvalidRequest
    with pytest.raises(InvalidRequest):
        cli.main(["create-admin", "--username", "first"])
    monkeypatch.setenv("LICENSE_ADMIN_PASSWORD", "long-enough-password")
    assert cli.main(["create-admin", "--username", "first"]) == 0


def test_public_key_add_accepts_kms_der_format(tmp_path, keypair):
    from cryptography.hazmat.primitives import serialization
    der = keypair.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    f = tmp_path / "pub.json"
    assert cli.main(["public-key-add", "--file", str(f), "--kid", "lic-kms-1", "--public-key-spki-b64", base64.b64encode(der).decode(), "--status", "active"]) == 0
    raw = keypair.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    assert json.loads(f.read_text())["keys"][0]["public_key_b64"] == base64.b64encode(raw).decode()
    assert cli.main(["public-key-add", "--file", str(f), "--kid", "x", "--status", "next"]) == 2
