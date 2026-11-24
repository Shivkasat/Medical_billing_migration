"""python -m sync_server.cli <command>

  migrate                    upgrade the database to the newest schema (needs SYNC_DATABASE_URL)
  gen-keypair --kid K --purpose licence|sync-ops --out-public FILE --out-private FILE
                             DEV ONLY: make a key pair (the production private keys live in the licence server's KMS / the owner's vault, never here)
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import sys
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from .keys import LocalSigner


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="sync_server")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("migrate")
    g = sub.add_parser("gen-keypair")
    g.add_argument("--kid", required=True)
    g.add_argument("--purpose", choices=("licence", "sync-ops"), required=True)
    g.add_argument("--out-public", required=True)
    g.add_argument("--out-private", required=True)
    a = ap.parse_args(argv)
    if a.cmd == "migrate":
        from .migrate import upgrade
        url = os.environ.get("SYNC_DATABASE_URL")
        if not url:
            print("SYNC_DATABASE_URL is not set", file=sys.stderr)
            return 2
        upgrade(url)
        print("database is at head")
        return 0
    if a.cmd == "gen-keypair":
        pub, priv = Path(a.out_public), Path(a.out_private)
        if priv.exists() or pub.exists():
            print("refusing to overwrite an existing key file", file=sys.stderr)
            return 2
        key = Ed25519PrivateKey.generate()
        signer = LocalSigner(a.kid, key)
        pub.write_text(json.dumps(signer.public_key_file_doc(a.purpose), indent=2) + "\n", encoding="utf-8")
        seed = key.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption())
        fd = os.open(priv, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as fh:
            fh.write(base64.b64encode(seed).decode("ascii") + "\n")
        print(f"public: {pub}\nprivate seed: {priv}  (DEV ONLY: keep it out of the repo)")
        return 0
    return 2
