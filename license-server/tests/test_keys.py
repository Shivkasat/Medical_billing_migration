"""Signers (env, KMS, Secrets Manager with FAKE clients), registry checks and the rotation plan."""
import base64
import json
import logging

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from license_server.config import ConfigError
from license_server.keys import (EnvSigner, KeyRegistry, KmsSigner, SecretsManagerSigner, SignerError, decode_private_key, encode_keyset_token,
                                 encode_licence_token, build_signer)
from license_server.verify import TokenError, verify_keyset, verify_licence_token

from .conftest import make_settings, pub_entry, write_keyfile


def seed_b64(key):
    return base64.b64encode(key.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption())).decode()


def test_env_signer_reads_base64_seed_and_pem(keypair):
    pem = keypair.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    for material in (seed_b64(keypair), pem):
        s = EnvSigner("k", decode_private_key(material))
        assert s.public_key_raw() == EnvSigner("k", keypair).public_key_raw()


@pytest.mark.parametrize("bad", ["", "not base64 !!", base64.b64encode(b"short").decode(), "-----BEGIN " + "PRIVATE KEY-----\nAAAA\n-----END " + "PRIVATE KEY-----"])
def test_bad_private_key_material_is_refused_without_echo(bad):
    with pytest.raises(SignerError) as e:
        decode_private_key(bad)
    assert bad.strip() == "" or bad not in str(e.value)


def test_signer_repr_and_settings_repr_hide_secrets(keypair, tmp_path, signer):
    secret = seed_b64(keypair)
    s = EnvSigner("k", keypair)
    assert secret not in repr(s) and secret not in str(s)
    st = make_settings(tmp_path, signer, LICENSE_SIGNING_KEY_B64=secret, LICENSE_DATABASE_URL="postgresql://u:pw-secret@h/db")
    assert secret not in repr(st) and "pw-secret" not in repr(st) and "pw-secret" not in json.dumps(st.safe_dict())


def test_env_signer_from_file_and_missing_config(tmp_path, keypair, signer):
    f = tmp_path / "k.private"; f.write_text(seed_b64(keypair))
    s = build_signer(make_settings(tmp_path, signer, LICENSE_SIGNING_KEY_FILE=f))
    assert s.public_key_raw() == EnvSigner("x", keypair).public_key_raw()
    with pytest.raises(SignerError):
        build_signer(make_settings(tmp_path, signer))          # neither B64 nor file


# ---------------------------------------------------------------- AWS KMS with a fake client
class FakeKms:
    """Behaves like the KMS calls we use: get_public_key (DER SPKI) and sign (ED25519_SHA_512, RAW, <= 4096 bytes)."""
    def __init__(self, key, key_spec="ECC_NIST_EDWARDS25519", usage="SIGN_VERIFY"):
        self.key, self.key_spec, self.usage, self.calls = key, key_spec, usage, []

    def get_public_key(self, KeyId):
        der = self.key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
        return {"PublicKey": der, "KeySpec": self.key_spec, "KeyUsage": self.usage, "SigningAlgorithms": ["ED25519_SHA_512", "ED25519_PH_SHA_512"]}

    def sign(self, KeyId, Message, MessageType, SigningAlgorithm):
        self.calls.append((MessageType, SigningAlgorithm, len(Message)))
        assert MessageType == "RAW" and SigningAlgorithm == "ED25519_SHA_512"
        assert 0 < len(Message) <= 4096
        return {"Signature": self.key.sign(Message)}


def test_kms_signer_signs_raw_with_ed25519_sha_512(keypair):
    kms = FakeKms(keypair)
    s = KmsSigner("lic-kms-1", "alias/x", kms)
    token = encode_licence_token(s, {"nonce": "n" * 20, "issued_at": "2026-11-13T09:00:00Z"})
    assert verify_licence_token(token, {"lic-kms-1": s.public_key_raw()})["nonce"] == "n" * 20
    assert kms.calls == [("RAW", "ED25519_SHA_512", kms.calls[0][2])]


def test_kms_wrong_key_spec_or_usage_refused(keypair):
    with pytest.raises(SignerError, match="key spec"):
        KmsSigner("k", "alias/x", FakeKms(keypair, key_spec="ECC_NIST_P256"))
    with pytest.raises(SignerError, match="SIGN_VERIFY"):
        KmsSigner("k", "alias/x", FakeKms(keypair, usage="KEY_AGREEMENT"))


def test_kms_message_over_4096_bytes_refused(keypair):
    with pytest.raises(SignerError, match="4096"):
        KmsSigner("k", "alias/x", FakeKms(keypair)).sign(b"x" * 4097)


def test_kms_errors_do_not_leak(keypair):
    class Broken(FakeKms):
        def sign(self, **kw):
            raise RuntimeError("AccessDenied: arn:aws:kms:secret-looking-detail")
    s = KmsSigner("k", "alias/x", Broken(keypair))
    with pytest.raises(SignerError) as e:
        s.sign(b"x")
    assert "secret-looking" not in str(e.value)


def test_secrets_manager_signer_plain_and_json(keypair):
    class FakeSm:
        def __init__(self, value): self.value = value
        def get_secret_value(self, SecretId): return {"SecretString": self.value}
    for value in (seed_b64(keypair), json.dumps({"private_key_b64": seed_b64(keypair)})):
        s = SecretsManagerSigner.from_client("k", "medverse/licence", FakeSm(value))
        assert s.public_key_raw() == EnvSigner("k", keypair).public_key_raw()
    with pytest.raises(SignerError):
        SecretsManagerSigner.from_client("k", "medverse/licence", FakeSm('{"wrong": 1}'))


def test_build_signer_kms_and_secretsmanager_paths(tmp_path, keypair, signer):
    st = make_settings(tmp_path, signer, LICENSE_SIGNER="kms", LICENSE_KMS_KEY_ID="alias/x")
    assert build_signer(st, kms_client=FakeKms(keypair)).public_key_raw() == EnvSigner("x", keypair).public_key_raw()
    with pytest.raises(SignerError):
        build_signer(make_settings(tmp_path, signer, LICENSE_SIGNER="kms"))   # no key id


# ---------------------------------------------------------------- registry / start-up self check
def test_registry_requires_matching_signer(tmp_path, signer):
    reg = KeyRegistry.load(write_keyfile(tmp_path / "a.json", [pub_entry(signer)]))
    reg.check_signer(signer)                                       # fine
    other = EnvSigner(signer.kid, Ed25519PrivateKey.generate())    # same kid, different key: a swapped secret
    with pytest.raises(ConfigError, match="does not match"):
        reg.check_signer(other)
    with pytest.raises(ConfigError, match="not the active kid"):
        reg.check_signer(EnvSigner("lic-other", Ed25519PrivateKey.generate()))


def test_registry_rejects_update_key_file_and_bad_files(tmp_path, signer):
    p = tmp_path / "u.json"
    p.write_text(json.dumps({"schema": 1, "purpose": "update", "keys": [pub_entry(signer)]}))
    with pytest.raises(ConfigError, match="separate file"):          # D7: the update-manifest key is never loaded here
        KeyRegistry.load(p)
    write_keyfile(p, [pub_entry(signer), pub_entry(signer)])
    with pytest.raises(ConfigError, match="duplicate"):
        KeyRegistry.load(p)
    write_keyfile(p, [pub_entry(signer, status="next")])
    with pytest.raises(ConfigError, match="exactly one"):
        KeyRegistry.load(p)
    p.write_text("not json")
    with pytest.raises(ConfigError):
        KeyRegistry.load(p)


def test_registry_file_never_contains_private_material(tmp_path, signer):
    for field in ("private_key_b64", "seed", "client_secret"):
        entry = pub_entry(signer); entry[field] = "x"
        with pytest.raises(ConfigError, match="private, secret or seed"):
            KeyRegistry.load(write_keyfile(tmp_path / "p.json", [entry]))
    entry = pub_entry(signer); entry["note"] = "the private half lives in KMS"      # a note MAY mention the word: only field names are checked
    KeyRegistry.load(write_keyfile(tmp_path / "p.json", [entry]))


def test_shipped_public_key_file_loads(tmp_path):
    from license_server.config import DEFAULT_PUBLIC_KEYS_FILE
    reg = KeyRegistry.load(DEFAULT_PUBLIC_KEYS_FILE)
    assert reg.environment == "dev" and reg.active().kid == "lic-dev-1"


def test_prod_server_refuses_a_dev_key_file(tmp_path, signer, engine):
    from license_server.main import build_context
    keyfile = write_keyfile(tmp_path / "d.json", [pub_entry(signer)], environment="dev")
    st = make_settings(tmp_path, signer, LICENSE_ENV="prod", LICENSE_PUBLIC_KEYS_FILE=keyfile)
    with pytest.raises(ConfigError, match="environment"):
        build_context(st, signer=signer, engine=engine)


# ---------------------------------------------------------------- key rotation
def test_key_rotation_old_and_new_accepted_then_old_removed(tmp_path, clock):
    old = EnvSigner("lic-2026-1", Ed25519PrivateKey.generate())
    new = EnvSigner("lic-2027-1", Ed25519PrivateKey.generate())
    payload = {"nonce": "n" * 20, "issued_at": "2026-11-13T09:00:00Z"}
    t_old, t_new = encode_licence_token(old, payload), encode_licence_token(new, payload)

    # step 1: desktop release ships with old=active + new=next: tokens from the old key verify, the new key is already trusted
    phase1 = KeyRegistry.load(write_keyfile(tmp_path / "1.json", [pub_entry(old), pub_entry(new, status="next")]))
    assert set(phase1.accepted()) == {"lic-2026-1", "lic-2027-1"}
    verify_licence_token(t_old, phase1.accepted()); verify_licence_token(t_new, phase1.accepted())

    # step 2: the server switches: new=active, old=retiring. Both still accepted by every install
    phase2 = KeyRegistry.load(write_keyfile(tmp_path / "2.json", [pub_entry(old, status="retiring"), pub_entry(new)]))
    phase2.check_signer(new)
    with pytest.raises(ConfigError):
        phase2.check_signer(old)                                    # the old key may no longer sign
    verify_licence_token(t_old, phase2.accepted())

    # step 3: a later desktop release drops the old key: tokens from it are refused
    phase3 = KeyRegistry.load(write_keyfile(tmp_path / "3.json", [pub_entry(new)]))
    with pytest.raises(TokenError) as e:
        verify_licence_token(t_old, phase3.accepted())
    assert e.value.code == "unknown_kid"
    verify_licence_token(t_new, phase3.accepted())


def test_keyset_statement_signed_by_trusted_key_only(tmp_path):
    old = EnvSigner("lic-1", Ed25519PrivateKey.generate())
    new = EnvSigner("lic-2", Ed25519PrivateKey.generate())
    reg = KeyRegistry.load(write_keyfile(tmp_path / "k.json", [pub_entry(old, status="retiring"), pub_entry(new)]))
    statement = encode_keyset_token(new, reg, "2026-11-13T09:00:00Z")
    # an install that only knows the OLD key cannot trust a statement signed by the NEW key
    with pytest.raises(TokenError):
        verify_keyset(statement, {"lic-1": old.public_key_raw()})
    # signed by the old (trusted) key it is accepted and introduces the new key
    s2 = encode_keyset_token(old, reg, "2026-11-13T09:00:00Z")
    doc = verify_keyset(s2, {"lic-1": old.public_key_raw()})
    assert {k["kid"] for k in doc["keys"]} == {"lic-1", "lic-2"}
    # and a keyset statement is never accepted as a licence
    with pytest.raises(TokenError):
        verify_licence_token(s2, {"lic-1": old.public_key_raw()})


def test_no_private_key_in_log_output(caplog, keypair, tmp_path, signer):
    caplog.set_level(logging.DEBUG)
    secret = seed_b64(keypair)
    st = make_settings(tmp_path, signer, LICENSE_SIGNING_KEY_B64=secret)
    log = logging.getLogger("license_server")
    log.info("settings %s", st.safe_dict())
    with pytest.raises(SignerError):
        decode_private_key(secret[:-4] + "!!!!")
    assert secret not in caplog.text
