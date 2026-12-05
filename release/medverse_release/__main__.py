"""python -m medverse_release  gen-keypair | build | verify | upload | promote     (run from the release/ folder)"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from . import build as B
from . import guard, publish, signing
from . import update_verify as V

PUBLIC_KEYS = Path(__file__).resolve().parents[1] / "keys" / "update_public_keys.json"


def _keys(path: str | None) -> dict:
    return V.load_public_keys(json.loads(Path(path or PUBLIC_KEYS).read_text(encoding="utf-8")))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="medverse_release")
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("gen-keypair", help="make the UPDATE key pair; the private half goes to --private-out (outside the repo)")
    g.add_argument("--private-out", required=True)
    g.add_argument("--kid", default="upd-1")
    b = sub.add_parser("build")
    b.add_argument("--version", required=True); b.add_argument("--channel", default="beta", choices=V.CHANNELS)
    b.add_argument("--min-supported", required=True); b.add_argument("--notes", required=True); b.add_argument("--out", required=True)
    b.add_argument("--kid", default="upd-1"); b.add_argument("--fake-windows", action="store_true", help="Linux dry run: FAKE installer, never uploadable")
    b.add_argument("--service-dist"); b.add_argument("--launcher-dist"); b.add_argument("--pg-dist"); b.add_argument("--winsw")
    b.add_argument("--nuitka-done", action="store_true"); b.add_argument("--skip-frontend", action="store_true")
    b.add_argument("--updater-dist", help="Nuitka folder of medverse_updater (default: backend/build/dist/updater)")
    b.add_argument("--update-base-url", help="https address of the release downloads; written into the customer's updater.json (required on Windows)")
    b.add_argument("--trusted-thumbprints", help="SHA-1 thumbprint(s) of your code signing certificate, separated by ; (required on Windows)")
    b.add_argument("--license-server-url", help="https address of YOUR licence server; the installer writes it into the customer's medverse.env (required on Windows)")
    b.add_argument("--update-channel", default="stable", choices=V.CHANNELS, help="channel a NEW install follows (default stable)")
    v = sub.add_parser("verify"); v.add_argument("folder"); v.add_argument("--public-keys"); v.add_argument("--allow-fake", action="store_true")
    for name in ("upload", "promote"):
        u = sub.add_parser(name); u.add_argument("folder"); u.add_argument("--public-keys")
        u.add_argument("--execute", action="store_true", help="REAL run against AWS. Without it: dry run, nothing is sent")
        u.add_argument("--bucket"); u.add_argument("--distribution-id")
        if name == "promote":
            u.add_argument("--to", default="stable", choices=V.CHANNELS); u.add_argument("--kid", default="upd-1"); u.add_argument("--allow-rollback", action="store_true")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "gen-keypair":
            out = Path(a.private_out)
            if signing._inside(out, signing.REPO_ROOT):
                print("STOP: the private key must not be written inside the repository.", file=sys.stderr); return 1
            if out.exists():
                print("STOP: that file exists; never overwritten.", file=sys.stderr); return 1
            seed, pub = signing.generate_keypair()
            fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w") as fh:
                fh.write(seed + "\n")
            print(json.dumps({"schema": 1, "purpose": "update", "keys": [{"kid": a.kid, "alg": "Ed25519", "public_key_b64": pub, "status": "active"}]}, indent=2))
            print(f"private key written to {out} (keep it OUTSIDE the repo, back it up offline)", file=sys.stderr)
            if os.name == "nt":
                print("WINDOWS: the file permission is NOT restricted by this tool. Keep the key in a folder only your user can open "
                      "(for example C:\\Users\\<you>\\MedverseKeys) and check it with: icacls <folder>", file=sys.stderr)
            return 0
        if a.cmd == "build":
            if a.fake_windows:
                import base64
                key = signing.Ed25519PrivateKey.generate() if hasattr(signing, "Ed25519PrivateKey") else None
                pub = base64.b64encode(signing.public_raw(key)).decode()
            else:
                key, pub = signing.load_private_key(), None
            w = dict(service_dist=a.service_dist, launcher_dist=a.launcher_dist, pg_dist=a.pg_dist, winsw=a.winsw, nuitka_done=a.nuitka_done, skip_frontend=a.skip_frontend,
     updater_dist=a.updater_dist, update_base_url=a.update_base_url, license_server_url=a.license_server_url, trusted_thumbprints=a.trusted_thumbprints, update_channel=a.update_channel)
            rep = B.build(out=Path(a.out), version=a.version, channel=a.channel, min_supported=a.min_supported, notes=a.notes, key=key, kid=a.kid,
                          public_b64=pub, fake_windows=a.fake_windows, windows=w)
            for s in rep.steps:
                print(f"{s.status:<8} [{s.where}] {s.name} {s.detail}")
            if a.fake_windows:
                print("\n" + "#" * 60 + "\n#  FAKE - DO NOT UPLOAD  (the Windows steps were NOT RUN) #\n" + "#" * 60)
            return 0
        keys = _keys(getattr(a, "public_keys", None))
        if a.cmd == "verify":
            payload = guard.check_release_for_upload(Path(a.folder), keys, require_authenticode=not a.allow_fake) if not a.allow_fake else None
            if a.allow_fake:
                m = next(Path(a.folder).glob("releases/v*/manifest.json"))
                payload = V.verify_manifest_document(m.read_bytes(), keys, allow_fake=True)
            print(json.dumps(payload, indent=2)); return 0
        if a.cmd == "upload":
            ops = publish.plan_upload(Path(a.folder), keys)
        else:
            ops = publish.plan_promote(Path(a.folder), keys, signing.load_private_key(), a.kid, to_channel=a.to, allow_rollback=a.allow_rollback)
        publish.print_plan(ops, execute=a.execute)
        if a.execute:
            if not a.bucket:
                print("STOP: --execute needs --bucket", file=sys.stderr); return 1
            try:
                import boto3
            except ImportError:
                print("STOP: boto3 is not installed (pip install boto3)", file=sys.stderr); return 1
            publish.execute_plan(ops, boto3.client("s3"), boto3.client("cloudfront"), a.bucket, a.distribution_id)
            print("done")
        return 0
    except (guard.PublishRefused, signing.SigningError, V.UpdateError, ValueError, FileExistsError, RuntimeError) as exc:
        print(f"REFUSED: {getattr(exc, 'reason', exc)}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
