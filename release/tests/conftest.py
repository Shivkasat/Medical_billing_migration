import json
import shutil
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from medverse_release import build as B
from medverse_release import signing
from medverse_release import update_verify as V

REPO = Path(__file__).resolve().parents[2]


def make_pe(signed: bool, extra: bytes = b"payload") -> bytes:
    """A minimal PE32+ header; `signed` puts a non-empty Certificate Table entry (data directory 4). Not a runnable program."""
    dos = bytearray(0x80)
    dos[0:2] = b"MZ"
    dos[0x3C:0x40] = (0x80).to_bytes(4, "little")
    nt = bytearray(264)
    nt[0:4] = b"PE\0\0"
    nt[24:26] = (0x20B).to_bytes(2, "little")
    if signed:
        off = 24 + 112 + 4 * 8
        nt[off:off + 4] = (0x2000).to_bytes(4, "little")
        nt[off + 4:off + 8] = (0x200).to_bytes(4, "little")
    return bytes(dos + nt) + extra * 50


@pytest.fixture()
def key():
    return Ed25519PrivateKey.generate()


@pytest.fixture()
def keys(key):
    return {"upd-t": signing.public_raw(key)}


def make_release(tmp_path: Path, key, *, version="1.0", channel="beta", min_supported="1.0", signed=True, fake=False, name="rel", production_licensing=True) -> Path:
    out = tmp_path / name
    exe_src = tmp_path / f"in_{name}.exe"
    exe_src.write_bytes(make_pe(signed, version.encode()))
    rep = B.Report()
    B.finalize_release(out, exe_src, version=version, channel=channel, min_supported=min_supported, notes="notes", key=key, kid="upd-t",
                       fake=fake, repo=REPO, report=rep, production_licensing=production_licensing)
    return out


@pytest.fixture()
def release(tmp_path, key):
    return make_release(tmp_path, key)


class FakeS3:
    def __init__(self, existing=()):
        self.objects = {k: b"x" for k in existing}
        self.puts, self.copies = [], []

    def head_object(self, Bucket, Key):
        if Key in self.objects:
            return {}
        err = Exception("nf"); err.response = {"Error": {"Code": "404"}}
        raise err

    def put_object(self, Bucket, Key, Body, **kw):
        self.puts.append(Key); self.objects[Key] = Body.read()

    def copy_object(self, Bucket, Key, CopySource, **kw):
        self.copies.append((Key, CopySource["Key"]))


class FakeCF:
    def __init__(self):
        self.paths = []

    def create_invalidation(self, DistributionId, InvalidationBatch):
        self.paths += InvalidationBatch["Paths"]["Items"]
