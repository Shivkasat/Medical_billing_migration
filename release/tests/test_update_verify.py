import ast
import copy
import json
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from medverse_release import signing
from medverse_release import update_verify as V

PAYLOAD = {"typ": V.TYP_UPDATE, "product": "medverse-desktop", "version": "1.1", "channel": "stable", "min_supported_version": "1.0",
           "db_schema_revision": "0027", "notes": "n", "released_at": "2026-12-01T00:00:00Z", "fake": False, "authenticode": "signed",
           "installer": {"file": "Medverse_Setup.exe", "path": "releases/v1.1/Medverse_Setup.exe", "size": 5, "sha256": "a" * 64}}


def signed(key, payload=None, kid="upd-t"):
    return json.dumps(signing.sign_payload(copy.deepcopy(payload or PAYLOAD), key, kid))


def test_good_manifest_verifies(key, keys):
    assert V.verify_manifest_document(signed(key), keys, expected_channel="stable")["version"] == "1.1"


@pytest.mark.parametrize("field,value", [("version", "9.9"), ("notes", "evil"), ("min_supported_version", "0.1"), ("channel", "beta"), ("db_schema_revision", "0001")])
def test_tampered_payload_rejected(key, keys, field, value):
    doc = json.loads(signed(key)); doc["payload"][field] = value
    with pytest.raises(V.UpdateError) as e:
        V.verify_manifest_document(json.dumps(doc), keys)
    assert e.value.code == "bad_signature"


def test_tampered_installer_hash_in_manifest_rejected(key, keys):
    doc = json.loads(signed(key)); doc["payload"]["installer"]["sha256"] = "b" * 64
    with pytest.raises(V.UpdateError) as e:
        V.verify_manifest_document(json.dumps(doc), keys)
    assert e.value.code == "bad_signature"


def test_wrong_key_same_kid(key, keys):
    other = Ed25519PrivateKey.generate()
    with pytest.raises(V.UpdateError) as e:
        V.verify_manifest_document(signed(other), keys)
    assert e.value.code == "bad_signature"


def test_unknown_kid(key, keys):
    with pytest.raises(V.UpdateError) as e:
        V.verify_manifest_document(signed(key, kid="nope"), keys)
    assert e.value.code == "unknown_kid"


def test_alg_none_and_missing_sig(key, keys):
    doc = json.loads(signed(key)); doc["signature"]["alg"] = "none"
    with pytest.raises(V.UpdateError) as e:
        V.verify_manifest_document(json.dumps(doc), keys)
    assert e.value.code == "unsupported_alg"
    doc["signature"]["alg"] = "Ed25519"; doc["signature"]["sig"] = ""
    with pytest.raises(V.UpdateError):
        V.verify_manifest_document(json.dumps(doc), keys)


def test_licence_domain_signature_is_not_an_update_signature(key, keys):
    payload = copy.deepcopy(PAYLOAD)
    licence_sig = key.sign(b"medverse-licence-v1\x00" + V.canonical_bytes(payload))
    doc = {"payload": payload, "signature": {"alg": "Ed25519", "kid": "upd-t", "sig": V.b64u_encode(licence_sig)}}
    with pytest.raises(V.UpdateError) as e:
        V.verify_manifest_document(json.dumps(doc), keys)
    assert e.value.code == "bad_signature"


def test_signature_over_the_payload_without_the_domain_prefix_is_rejected(key, keys):
    payload = copy.deepcopy(PAYLOAD)
    bare = key.sign(V.canonical_bytes(payload))            # same key, same payload, but no 'medverse-update-v1' domain
    doc = {"payload": payload, "signature": {"alg": "Ed25519", "kid": "upd-t", "sig": V.b64u_encode(bare)}}
    with pytest.raises(V.UpdateError) as e:
        V.verify_manifest_document(json.dumps(doc), keys)
    assert e.value.code == "bad_signature"


def test_wrong_hash_and_size(tmp_path):
    f = tmp_path / "s.exe"; f.write_bytes(b"hello")
    import hashlib
    p = copy.deepcopy(PAYLOAD); p["installer"]["sha256"] = hashlib.sha256(b"hello").hexdigest()
    V.verify_installer_bytes(f, p)
    p["installer"]["sha256"] = hashlib.sha256(b"hellp").hexdigest()
    with pytest.raises(V.UpdateError) as e:
        V.verify_installer_bytes(f, p)
    assert e.value.code == "bad_hash"
    p["installer"]["size"] = 6
    with pytest.raises(V.UpdateError) as e:
        V.verify_installer_bytes(f, p)
    assert e.value.code == "bad_size"


def test_downgrade_and_same_and_min_supported():
    p = copy.deepcopy(PAYLOAD)
    assert V.check_update(p, "1.0") == "update_available"
    assert V.check_update(p, "1.1") == "up_to_date"
    with pytest.raises(V.UpdateError) as e:
        V.check_update(p, "1.2")
    assert e.value.code == "not_newer"
    p["min_supported_version"] = "1.1"; p["version"] = "1.2"
    with pytest.raises(V.UpdateError) as e:
        V.check_update(p, "1.0")
    assert e.value.code == "installed_below_min_supported"
    assert V.check_update(p, "1.1") == "update_available"


def test_prerelease_ordering():
    v = V.parse_version
    assert v("1.0") < v("1.0.1") < v("1.1-beta.1") < v("1.1-rc.1") < v("1.1") < v("1.10")
    for bad in ("1", "v1.0", "1.0.0.0", "1.0-alpha", "", "1.0 ", None):
        with pytest.raises(V.UpdateError):
            V.parse_version(bad)


def test_wrong_channel_and_fake(key, keys):
    with pytest.raises(V.UpdateError) as e:
        V.verify_manifest_document(signed(key), keys, expected_channel="beta")
    assert e.value.code == "wrong_channel"
    p = copy.deepcopy(PAYLOAD); p["fake"] = True
    with pytest.raises(V.UpdateError) as e:
        V.verify_manifest_document(signed(key, p), keys)
    assert e.value.code == "fake_release"
    assert V.verify_manifest_document(signed(key, p), keys, allow_fake=True)["fake"] is True


def test_min_supported_newer_than_version_rejected(key, keys):
    p = copy.deepcopy(PAYLOAD); p["min_supported_version"] = "2.0"
    with pytest.raises(V.UpdateError):
        V.verify_manifest_document(signed(key, p), keys)


def test_malformed_inputs(keys):
    for bad in ("", "[]", "{}", '{"payload":1,"signature":2}', "x" * 70000):
        with pytest.raises(V.UpdateError):
            V.verify_manifest_document(bad, keys)


def test_registry_purpose_must_be_update():
    lic = json.loads((Path(__file__).resolve().parents[2] / "license-server" / "keys" / "license_public_keys.json").read_text())
    with pytest.raises(V.UpdateError) as e:
        V.load_public_keys(lic)
    assert e.value.code == "wrong_registry"


def test_shipped_update_key_differs_from_every_licence_key():
    root = Path(__file__).resolve().parents[2]
    upd = json.loads((root / "release" / "keys" / "update_public_keys.json").read_text())
    lic = json.loads((root / "license-server" / "keys" / "license_public_keys.json").read_text())
    assert {k["public_key_b64"] for k in upd["keys"]}.isdisjoint({k["public_key_b64"] for k in lic["keys"]})
    assert V.load_public_keys(upd)


def test_verifier_is_standalone():
    tree = ast.parse(Path(V.__file__).read_text())
    mods = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)} | {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    assert not any(m and m.startswith("medverse_release") for m in mods) and not any(m == "" for m in mods)
