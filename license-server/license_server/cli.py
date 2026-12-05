"""Operator commands:  python -m license_server.cli <command>

gen-keypair          make a NEW Ed25519 key pair. The private seed goes to a file OUTSIDE the repository (mode 0600) and is NEVER printed.
public-key-add       add a PUBLIC key to keys/license_public_keys.json (rotation: status next / active / retiring)
export-public-keys   write the file the desktop app embeds (the signer's public key is checked against it first)
create-admin         create the first admin user (password from a prompt or LICENSE_ADMIN_PASSWORD; never logged)
migrate              alembic upgrade head on LICENSE_DATABASE_URL
verify-token         verify a token offline against the public key file
prune                delete old request nonces, rate-limit rows and expired admin sessions
"""
from __future__ import annotations

import argparse
import base64
import getpass
import json
import os
import stat
import sys
from datetime import timedelta
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from sqlalchemy import delete

from .clock import Clock, iso
from .config import DEFAULT_PUBLIC_KEYS_FILE, PROJECT_ROOT, ConfigError, load_settings
from .keys import STATUSES, KeyRegistry, PublicKey

REPO_ROOT = PROJECT_ROOT.parent


def _inside_repo(path: Path) -> bool:
    p = path.resolve()
    return REPO_ROOT in p.parents or p == REPO_ROOT


def cmd_gen_keypair(args) -> int:
    out_dir = Path(args.out_dir).expanduser()
    if _inside_repo(out_dir):
        print("REFUSED: the private key must not be written inside the repository. Choose a folder outside it.", file=sys.stderr)
        return 2
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"{args.kid}.private"
    if target.exists():
        print(f"REFUSED: {target} already exists (never overwrite a key).", file=sys.stderr)
        return 2
    key = Ed25519PrivateKey.generate()
    seed = key.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption())
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, stat.S_IRUSR | stat.S_IWUSR)
    with os.fdopen(fd, "w") as fh:
        fh.write(base64.b64encode(seed).decode("ascii") + "\n")
    public = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    entry = PublicKey(args.kid, public, args.status).as_json()
    print(json.dumps(entry, indent=2))                          # PUBLIC data only
    print(f"private seed written to {target} (mode 0600). Move it into your secret store; do not commit or e-mail it.", file=sys.stderr)
    return 0


def _load_doc(path: Path) -> dict:
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {"schema": 1, "purpose": "licence", "environment": "prod", "keys": []}


def cmd_public_key_add(args) -> int:
    path = Path(args.file)
    doc = _load_doc(path)
    if args.public_key_spki_b64:        # AWS KMS get-public-key returns DER SubjectPublicKeyInfo
        pub = serialization.load_der_public_key(base64.b64decode(args.public_key_spki_b64, validate=True))
        raw = pub.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    elif args.public_key_b64:
        raw = base64.b64decode(args.public_key_b64, validate=True)
    else:
        print("give --public-key-b64 (raw 32 bytes) or --public-key-spki-b64 (KMS DER)", file=sys.stderr)
        return 2
    entry = PublicKey(args.kid, raw, args.status, args.not_before, args.not_after, args.note).as_json()
    keys = [k for k in doc["keys"] if k["kid"] != args.kid]
    if args.status == "active":
        for k in keys:
            if k["status"] == "active":
                k["status"] = "retiring"               # exactly one active key: the old one keeps verifying
    keys.append(entry)
    doc["keys"] = keys
    if args.environment:
        doc["environment"] = args.environment
    path.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    KeyRegistry.load(path)                              # validates
    print(f"{args.kid} added as {args.status} in {path}")
    return 0


def cmd_export_public_keys(args) -> int:
    settings = load_settings()
    from .keys import build_signer
    registry = KeyRegistry.load(settings.public_keys_file)
    registry.check_signer(build_signer(settings))
    out = Path(args.out)
    out.write_text(json.dumps(registry.export(generated_at=iso(Clock().now())), indent=2) + "\n", encoding="utf-8")
    print(f"public keys written to {out}")
    return 0


def cmd_create_admin(args) -> int:
    from .db import make_engine, make_sessionmaker, unit_of_work
    from .services import admin as svc
    settings = load_settings()
    password = os.environ.get("LICENSE_ADMIN_PASSWORD") or getpass.getpass("Password (12+ characters): ")
    sm = make_sessionmaker(make_engine(settings.database_url))
    with unit_of_work(sm) as db:
        user = svc.create_admin_user(db, Clock().now(), args.username, password, args.role, None)
        print(f"admin {user.username} ({user.role}) created")
    return 0


def cmd_migrate(_args) -> int:
    from . import migrate
    migrate.upgrade(load_settings().database_url)
    print("database is at head")
    return 0


def cmd_verify_token(args) -> int:
    from .verify import TokenError, verify_licence_token
    registry = KeyRegistry.load(Path(args.file))
    try:
        payload = verify_licence_token(args.token, registry.accepted())
    except TokenError as exc:
        print(f"INVALID: {exc.code}", file=sys.stderr)
        return 1
    print(json.dumps(payload, indent=2, sort_keys=True))
    return 0


def cmd_prune(args) -> int:
    from .db import make_engine
    from .models import AdminSession, RequestNonce
    from .ratelimit import prune
    settings = load_settings()
    engine = make_engine(settings.database_url)
    now = Clock().now()
    with engine.begin() as conn:
        n = conn.execute(delete(RequestNonce).where(RequestNonce.created_at < now - timedelta(days=args.nonce_days))).rowcount
        s = conn.execute(delete(AdminSession).where(AdminSession.expires_at < now - timedelta(days=7))).rowcount
    r = prune(engine, now)
    print(f"deleted: {n} nonces, {s} admin sessions, {r} rate-limit rows")
    return 0


def cmd_gen_mfa_key(_args) -> int:
    """S7: a Fernet key for LICENSE_MFA_KEY (it encrypts the admin two-step secrets). Printed once: put it in the server's secret store, never in the repository."""
    from cryptography.fernet import Fernet
    print(Fernet.generate_key().decode())
    return 0


def cmd_deliver_sync_pushes(_args) -> int:
    """Send queued revocations to the sync server (run it every minute from a scheduler)."""
    from .config import load_settings
    from .main import build_context
    from .services import sync_push
    ctx = build_context(load_settings())
    out = sync_push.deliver_pending(ctx)
    print(json.dumps(out))
    return 0 if out.get("waiting", 0) in (0, -1) or out.get("disabled") else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="license_server.cli", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("gen-keypair"); g.add_argument("--kid", required=True); g.add_argument("--out-dir", required=True)
    g.add_argument("--status", choices=STATUSES, default="next"); g.set_defaults(fn=cmd_gen_keypair)
    a = sub.add_parser("public-key-add"); a.add_argument("--kid", required=True); a.add_argument("--public-key-b64"); a.add_argument("--public-key-spki-b64")
    a.add_argument("--status", choices=STATUSES, required=True); a.add_argument("--file", default=str(DEFAULT_PUBLIC_KEYS_FILE))
    a.add_argument("--not-before"); a.add_argument("--not-after"); a.add_argument("--note"); a.add_argument("--environment", choices=["dev", "prod"])
    a.set_defaults(fn=cmd_public_key_add)
    e = sub.add_parser("export-public-keys"); e.add_argument("--out", required=True); e.set_defaults(fn=cmd_export_public_keys)
    c = sub.add_parser("create-admin"); c.add_argument("--username", required=True); c.add_argument("--role", choices=["owner", "support", "viewer"], default="owner")
    c.set_defaults(fn=cmd_create_admin)
    sub.add_parser("migrate").set_defaults(fn=cmd_migrate)
    sub.add_parser("gen-mfa-key").set_defaults(fn=cmd_gen_mfa_key)
    sub.add_parser("deliver-sync-pushes").set_defaults(fn=cmd_deliver_sync_pushes)
    v = sub.add_parser("verify-token"); v.add_argument("token"); v.add_argument("--file", default=str(DEFAULT_PUBLIC_KEYS_FILE)); v.set_defaults(fn=cmd_verify_token)
    p = sub.add_parser("prune"); p.add_argument("--nonce-days", type=int, default=3); p.set_defaults(fn=cmd_prune)
    args = ap.parse_args(argv)
    try:
        return args.fn(args)
    except ConfigError as exc:
        print(f"CONFIG ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
