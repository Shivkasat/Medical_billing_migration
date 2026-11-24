"""python -m cloud_gateway serve | migrate | prune | check"""
from __future__ import annotations

import sys
from datetime import datetime, timezone

from .config import ConfigError, load_settings


def main(argv: list[str]) -> int:
    cmd = argv[0] if argv else "serve"
    try:
        settings = load_settings()
    except ConfigError as exc:
        print(f"CONFIG ERROR: {exc}")
        return 2
    if cmd == "check":
        from .keys import load_key_file
        ks = load_key_file(settings.public_keys_file, run_env=settings.env)
        print("OK", settings.safe_dict(), "keys:", sorted(ks.keys), "key environment:", ks.environment)
        return 0
    if cmd == "migrate":
        from alembic import command
        from alembic.config import Config
        from pathlib import Path
        cfg = Config(str(Path(__file__).resolve().parent.parent / "alembic.ini"))
        cfg.set_main_option("sqlalchemy.url", settings.database_url.replace("%", "%%"))
        command.upgrade(cfg, "head")
        print("migrated to head")
        return 0
    if cmd == "prune":
        from .db import make_engine
        from .usage import prune
        print("pruned rows:", prune(make_engine(settings.database_url), datetime.now(timezone.utc)))
        return 0
    if cmd == "serve":
        import os
        import uvicorn
        from .main import create_app
        uvicorn.run(create_app(settings), host=os.environ.get("GATEWAY_HOST", "127.0.0.1"), port=int(os.environ.get("GATEWAY_PORT", "8490")),
                    access_log=False, log_config=None)
        return 0
    print("usage: python -m cloud_gateway [serve|migrate|prune|check]")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
