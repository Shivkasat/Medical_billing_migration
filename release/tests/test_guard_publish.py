import json
import shutil
import sys
from pathlib import Path

import pytest

from medverse_release import guard, publish, signing
from medverse_release import update_verify as V
from medverse_release.__main__ import main

from .conftest import FakeCF, FakeS3, make_pe, make_release


def refused(fn, *a, **kw):
    with pytest.raises(guard.PublishRefused) as e:
        fn(*a, **kw)
    return e.value.reason


def test_good_release_plans_exactly_three_puts_in_safe_order(release, keys):
    ops = publish.plan_upload(release, keys)
    assert [o.key for o in ops] == ["releases/v1.0/Medverse_Setup.exe", "releases/v1.0/manifest.json", "channels/beta.json"]
    assert [o.overwrite for o in ops] == [False, False, True]


@pytest.mark.parametrize("name,is_dir", [("medverse_service.dist", True), (".env", False), ("venv", True), ("node_modules", True), ("update_private.pem", False),
                                           ("signing.key", False), ("cert.pfx", False), ("__pycache__", True), (".git", True), ("backend.py", False), (".env.production", False),
                                           ("secret-key.txt", False), ("notes.txt", False)])
def test_folder_with_forbidden_item_is_refused_whole(release, keys, name, is_dir):
    p = release / name
    p.mkdir() if is_dir else p.write_text("x")
    refused(publish.plan_upload, release, keys)


def test_dotted_env_file_nested_is_refused(release, keys):
    (release / "releases" / "v1.0" / ".env.production").write_text("x")
    refused(publish.plan_upload, release, keys)


def test_two_releases_in_one_folder_are_refused(tmp_path, key, keys):
    a = make_release(tmp_path, key, version="1.0", name="a"); b = make_release(tmp_path, key, version="1.1", name="b")
    shutil.copytree(b / "releases" / "v1.1", a / "releases" / "v1.1")
    assert "exactly one" in refused(publish.plan_upload, a, keys)


def test_forbidden_item_nested_in_releases_refused(release, keys):
    d = release / "releases" / "v1.0" / "medverse_launcher.build"; d.mkdir(); (d / "a.c").write_text("x")
    refused(publish.plan_upload, release, keys)


def test_fake_marker_file_alone_refuses(tmp_path, key, keys):
    rel = make_release(tmp_path, key)
    (rel / "FAKE_DO_NOT_UPLOAD.txt").write_text("x")
    assert "FAKE" in refused(publish.plan_upload, rel, keys)


def test_fake_installer_bytes_alone_refuses(tmp_path, key, keys):
    rel = make_release(tmp_path, key)
    exe = rel / "releases" / "v1.0" / "Medverse_Setup.exe"
    exe.write_bytes(b"FAKE - DO NOT UPLOAD " + make_pe(True))
    assert "FAKE" in refused(publish.plan_upload, rel, keys)


def test_fake_flag_in_signed_manifest_alone_refuses(tmp_path, key, keys):
    rel = make_release(tmp_path, key, fake=True)         # signed manifest says fake; no marker file, exe is a PE
    (rel / "FAKE_DO_NOT_UPLOAD.txt").unlink()            # remove the marker so ONLY the signed flag can stop the upload
    assert "FAKE" in refused(publish.plan_upload, rel, keys)
    assert "FAKE" in refused(publish.plan_upload, rel, keys, require_authenticode=False)


def test_real_fake_build_is_refused_by_cli(tmp_path, capsys):
    out = tmp_path / "f"
    assert main(["build", "--version", "1.0", "--min-supported", "1.0", "--notes", "n", "--out", str(out), "--fake-windows"]) == 0
    assert main(["upload", str(out)]) == 1
    assert main(["promote", str(out)]) == 1
    assert "FAKE" in capsys.readouterr().err


def test_unsigned_installer_refused(tmp_path, key, keys):
    rel = make_release(tmp_path, key, signed=False)
    assert "Authenticode" in refused(publish.plan_upload, rel, keys)


def test_manifest_claims_signed_but_pe_has_no_table(tmp_path, key, keys):
    rel = make_release(tmp_path, key, signed=True)
    exe = rel / "releases" / "v1.0" / "Medverse_Setup.exe"
    exe.write_bytes(make_pe(False, b"1.0"))              # swapped installer: hash will differ too
    refused(publish.plan_upload, rel, keys)


def test_manifest_says_signed_but_pe_has_no_certificate_table(tmp_path, key, keys):
    """The manifest is validly signed, the hash matches, the field says 'signed', but the PE carries no signature block."""
    rel = make_release(tmp_path, key, signed=False)
    m = rel / "releases" / "v1.0" / "manifest.json"
    payload = json.loads(m.read_text())["payload"]
    payload["authenticode"] = "signed"
    m.write_text(json.dumps(signing.sign_payload(payload, key, "upd-t")))
    (rel / "channels" / "beta.json").write_text(m.read_text())
    assert "Authenticode" in refused(publish.plan_upload, rel, keys)


def test_tampered_installer_hash_refused(release, keys):
    exe = release / "releases" / "v1.0" / "Medverse_Setup.exe"
    exe.write_bytes(exe.read_bytes() + b"!")
    assert "installer does not match" in refused(publish.plan_upload, release, keys)


def test_tampered_manifest_refused(release, keys):
    m = release / "releases" / "v1.0" / "manifest.json"
    d = json.loads(m.read_text()); d["payload"]["notes"] = "changed"; m.write_text(json.dumps(d))
    assert "does not verify" in refused(publish.plan_upload, release, keys)


def test_manifest_signed_with_wrong_key_refused(release):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    other = {"upd-t": signing.public_raw(Ed25519PrivateKey.generate())}
    assert "does not verify" in refused(publish.plan_upload, release, other)


def test_channel_file_pointing_elsewhere_refused(tmp_path, key, keys):
    a = make_release(tmp_path, key, version="1.0", name="a"); b = make_release(tmp_path, key, version="1.1", name="b")
    shutil.copyfile(b / "channels" / "beta.json", a / "channels" / "beta.json")
    assert "different installer" in refused(publish.plan_upload, a, keys)


@pytest.mark.parametrize("key_", ["../x", "releases/v1.0/.env", "releases/v1.0/medverse_service.dll", "releases/v1.0/Medverse_Setup.exe.bak",
                                  "channels/other.json", "venv/x", "backend/app/main.py", "releases//Medverse_Setup.exe", "releases/v1.0/sub/Medverse_Setup.exe",
                                  "download/other.exe", "releases/v1.0/update_private.key"])
def test_key_allowlist_rejects(key_):
    assert not guard.is_allowed_key(key_)


@pytest.mark.parametrize("key_", ["releases/v1.0/Medverse_Setup.exe", "releases/v1.1-beta.1/manifest.json", "channels/latest-stable.json", "channels/beta.json", "download/Medverse_Setup.exe"])
def test_key_allowlist_accepts(key_):
    assert guard.is_allowed_key(key_)


def test_execute_sends_only_three_objects_and_refuses_overwrite(release, keys):
    ops = publish.plan_upload(release, keys)
    s3 = FakeS3()
    publish.execute_plan(ops, s3, None, "b", None)
    assert s3.puts == ["releases/v1.0/Medverse_Setup.exe", "releases/v1.0/manifest.json", "channels/beta.json"]
    s3b = FakeS3(existing=["releases/v1.0/Medverse_Setup.exe"])
    refused(publish.execute_plan, ops, s3b, None, "b", None)
    assert s3b.puts == []


def test_execute_rechecks_keys_even_for_a_hand_made_plan():
    bad = publish.Op("put", "backend/.env", __file__, "x", "x", "0" * 64)
    s3 = FakeS3()
    refused(publish.execute_plan, [bad], s3, None, "b", None)
    assert s3.puts == []


def test_cli_dry_run_and_execute_flag(tmp_path, key, monkeypatch, capsys):
    import base64
    rel = make_release(tmp_path, key)
    reg = tmp_path / "pub.json"
    reg.write_text(json.dumps({"purpose": "update", "keys": [{"kid": "upd-t", "alg": "Ed25519", "status": "active", "public_key_b64": base64.b64encode(signing.public_raw(key)).decode()}]}))
    monkeypatch.setitem(sys.modules, "boto3", None)
    assert main(["upload", str(rel), "--public-keys", str(reg)]) == 0
    assert "DRY RUN" in capsys.readouterr().out
    assert main(["upload", str(rel), "--public-keys", str(reg), "--execute"]) == 1          # no --bucket
    assert main(["upload", str(rel), "--public-keys", str(reg), "--execute", "--bucket", "b"]) == 1   # boto3 missing: stops, sends nothing
    assert "boto3" in capsys.readouterr().err


def test_promote_beta_to_stable_resigns_and_plans_copy(tmp_path, key, keys):
    rel = make_release(tmp_path, key)
    ops = publish.plan_promote(rel, keys, key, "upd-t", to_channel="stable")
    assert [(o.kind, o.key) for o in ops] == [("put", "channels/latest-stable.json"), ("copy", "download/Medverse_Setup.exe"),
                                              ("invalidate", "/download/Medverse_Setup.exe"), ("invalidate", "/channels/latest-stable.json")]
    p = V.verify_manifest_document((rel / "channels" / "latest-stable.json").read_bytes(), keys, expected_channel="stable")
    assert p["version"] == "1.0"
    s3, cf = FakeS3(), FakeCF()
    publish.execute_plan(ops, s3, cf, "b", "DIST")
    assert s3.puts == ["channels/latest-stable.json"] and s3.copies == [("download/Medverse_Setup.exe", "releases/v1.0/Medverse_Setup.exe")]
    assert cf.paths == ["/download/Medverse_Setup.exe", "/channels/latest-stable.json"]


def test_pilot_cannot_be_promoted_to_stable(tmp_path, key, keys):
    rel = make_release(tmp_path, key, production_licensing=False)
    assert "production-licensing" in refused(publish.plan_promote, rel, keys, key, "upd-t")


def test_promote_to_beta_has_no_download_copy(tmp_path, key, keys):
    rel = make_release(tmp_path, key, channel="stable")
    ops = publish.plan_promote(rel, keys, key, "upd-t", to_channel="beta")
    assert all(o.kind != "copy" for o in ops)


def test_promote_refuses_downgrade_unless_rollback(tmp_path, key, keys):
    rel = make_release(tmp_path, key, version="1.0")
    new = make_release(tmp_path, key, version="1.1", name="n", channel="stable")
    shutil.copyfile(new / "channels" / "latest-stable.json", rel / "channels" / "latest-stable.json")   # stable already points at 1.1
    assert "downgrade" in refused(publish.plan_promote, rel, keys, key, "upd-t")
    assert publish.plan_promote(rel, keys, key, "upd-t", allow_rollback=True)


def test_promote_refuses_broken_existing_channel_file(tmp_path, key, keys):
    rel = make_release(tmp_path, key)
    (rel / "channels" / "latest-stable.json").write_text("{}")
    assert "does not verify" in refused(publish.plan_promote, rel, keys, key, "upd-t")


def test_promote_refuses_fake_and_unsigned(tmp_path, key, keys):
    refused(publish.plan_promote, make_release(tmp_path, key, fake=True, name="f"), keys, key, "upd-t")
    refused(publish.plan_promote, make_release(tmp_path, key, signed=False, name="u"), keys, key, "upd-t")


def test_pe_certificate_table_detection(tmp_path):
    p = tmp_path / "a.exe"
    p.write_bytes(make_pe(True)); assert guard.has_pe_certificate_table(p)
    p.write_bytes(make_pe(False)); assert not guard.has_pe_certificate_table(p)
    p.write_bytes(b"MZ"); assert not guard.has_pe_certificate_table(p)
    p.write_bytes(b"FAKE - DO NOT UPLOAD"); assert not guard.has_pe_certificate_table(p)
