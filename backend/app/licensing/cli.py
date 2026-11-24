"""Command line for the licence (S3b) - the way to try activation on a PC before the wizard pages exist (S3c).

    python -m app.licensing fingerprint            the 64 hex characters this PC sends (nothing else is sent about the hardware)
    python -m app.licensing status                 state of the licence on this PC (no secret is printed)
    python -m app.licensing activate --key MVLK-... [--shop-name N --owner-name N --mobile M --username U]
                                                   first install: creates the shop (the password is asked, not typed in the command);
                                                   later: re-activates the existing shop
    python -m app.licensing refresh                ask the server now
    python -m app.licensing deactivate --yes       free this PC's slot and remove the licence file

Runs in a desktop mode (DEPLOY_MODE defaults to `single`), reads <config>\\medverse.env like the service, and needs the database to be running
(`python -m app.desktop up`). Server address: MEDVERSE_LICENSE_SERVER_URL in medverse.env or --server-url.
Exit codes: 0 ok, 1 licence / server problem, 2 bad usage.
"""
from __future__ import annotations

import argparse
import getpass
import logging
import os
import sys
from typing import Callable

from app import runtime


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m app.licensing", description="Medverse desktop licence")
    p.add_argument("--server-url", help="licence server address (default: MEDVERSE_LICENSE_SERVER_URL)")
    sub = p.add_subparsers(dest="command", required=True)
    for n in ("fingerprint", "status", "refresh"):
        sub.add_parser(n)
    a = sub.add_parser("activate")
    a.add_argument("--key", required=True)
    for n in ("shop-name", "owner-name", "mobile", "username", "email"):
        a.add_argument(f"--{n}")
    d = sub.add_parser("deactivate")
    d.add_argument("--yes", action="store_true")
    return p


def _say(msg: str) -> None:
    print(msg, flush=True)


def _show(st) -> None:
    _say(f"state={st.state} writable={st.writable} action={st.action or '-'}")
    _say(f"  {st.message}" + (f" ({st.detail})" if st.detail else ""))
    if st.tenant_id:
        _say(f"  shop(tenant)={st.tenant_id} plan={st.plan} term={st.term} limits={st.limits}")
        _say(f"  valid until={st.expires_at} last answer={st.issued_at} grace days={st.offline_grace_days} grace ends={st.grace_deadline}")
        _say(f"  last refresh ok={st.last_refresh_ok_at} last error={st.last_error or '-'} device={str(st.device_id)[:8]}... keys={st.key_environment}")


def run(args, *, manager_factory: Callable | None = None, session_factory: Callable | None = None,
        read_password: Callable[[str], str] = getpass.getpass) -> int:
    from app.licensing import localshop
    from app.licensing.manager import LicenceError

    if manager_factory is None or session_factory is None:
        from app.config import settings
        from app.database import SessionLocal
        from app.licensing.factory import build_manager
        session_factory = session_factory or SessionLocal
        manager_factory = manager_factory or (lambda: build_manager(settings=settings, session_factory=SessionLocal))
    m = manager_factory()

    if args.command == "fingerprint":
        from app.licensing.fingerprint import FingerprintError, device_fingerprint
        try:
            _say(device_fingerprint())
        except FingerprintError as exc:
            _say(f"ERROR {exc}")
            return 1
        return 0
    if args.command == "status":
        _show(m.status())
        _say(f"server address set: {m.configured()}")
        return 0
    if args.command == "refresh":
        r = m.refresh()
        _say(f"refresh: {r.outcome} {r.code or ''}".rstrip())
        _show(m.status())
        return 0 if r.outcome == "ok" else 1
    try:
        if args.command == "deactivate":
            if not args.yes:
                _say("ERROR this frees the licence slot of this PC and makes the shop read-only. Add --yes to confirm.")
                return 2
            m.deactivate()
            _say("OK deactivated; the licence file was removed.")
            _show(m.status())
            return 0
        # activate
        with session_factory() as db:
            client = localshop.local_client(db)
        shop = None
        if client is None:
            for n in ("shop_name", "owner_name", "mobile", "username"):
                if not getattr(args, n):
                    _say(f"ERROR first install needs --{n.replace('_', '-')}")
                    return 2
            shop = localshop.ShopInput(args.shop_name, args.owner_name, args.mobile, args.username,
                                       read_password("Owner password (min 8 characters): "), email=args.email)
            shop.validate()
        pending = m.prepare_activation(args.key, local_tenant=client.client_code if client else None)
        if client is None:
            try:
                with session_factory() as db:
                    localshop.provision_first_install(db, pending.payload, shop)
            except Exception:
                m.abandon_activation(pending)
                _say("ERROR the shop could not be created; nothing was activated.")
                return 1
        m.commit_activation(pending)
        _say(f"OK {pending.status_word}d" if pending.status_word.endswith("e") else f"OK {pending.status_word}")
        _show(m.status())
        return 0
    except localshop.ShopInputError as exc:
        _say(f"ERROR {exc}")
        return 2
    except LicenceError as exc:
        _say(f"ERROR [{exc.code}] {exc.message}")
        return 1


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s", stream=sys.stderr)
    args = _parser().parse_args(argv)
    if args.server_url:
        os.environ["MEDVERSE_LICENSE_SERVER_URL"] = args.server_url
    if not (os.environ.get("DEPLOY_MODE") or "").strip():
        os.environ["DEPLOY_MODE"] = runtime.SINGLE
    if runtime.parse_mode(os.environ["DEPLOY_MODE"]) == runtime.CLOUD:
        print("ERROR app.licensing is for desktop installs; DEPLOY_MODE=cloud is not allowed.", file=sys.stderr)
        return 2
    return run(args)


if __name__ == "__main__":
    sys.exit(main())
