"""
Background worker for email invoices' retries, scheduled campaigns, bulk sends and automatic payment reminders.

    cd backend && python -m app.worker            # runs until Ctrl+C / SIGTERM (Procfile: `worker:`)
    cd backend && python -m app.worker --once     # one pass, then exit (cron / manual test)

Why a separate process: bulk mail must never run inside a web request, and the web app runs several uvicorn workers. The queue is
the database (core/reminders.py), so several worker processes are safe (rows are claimed with FOR UPDATE SKIP LOCKED) and a
restart loses nothing (rows left "processing" are recovered after 10 minutes; provider idempotency keys stop a double send).
"""
import logging
import signal
import sys
import threading

from app import runtime
from app.config import settings
from app.core import reminders
from app.database import SessionLocal
from app.core.gmail_invoices import process_gmail_invoices

logger = logging.getLogger("billing.worker")
INTERVAL_SECONDS = 30


def run_loop(stop: threading.Event, *, once: bool = False) -> None:
    """The worker's passes until `stop` is set (or one pass with once=True). Never installs signal handlers, so the desktop
    service (S2c) can run it in a thread next to uvicorn: that is the desktop subset (reminders only, no website build)."""
    desktop = runtime.is_desktop(settings.deploy_mode)
    if not desktop:
        from app.core import website_build   # cloud only: desktop modes neither import nor run the website build worker
    logger.info("worker started (%s)%s", "single pass" if once else f"every {INTERVAL_SECONDS}s", f" [{settings.deploy_mode}]" if desktop else "")
    while not stop.is_set():
        try:
            process_gmail_invoices(SessionLocal)
            result = reminders.tick(SessionLocal, sleep=lambda s: stop.wait(s))
            if any(result.values()):
                logger.info("tick: %s", result)
        except Exception:
            logger.exception("worker pass failed; will retry")
        if not desktop:
            try:   # Custom Website Manager: process queued website ZIPs (separate try: a reminder failure must not stall it, and vice versa)
                built = website_build.tick(SessionLocal)
                if any(built.values()):
                    logger.info("website builds: %s", built)
            except Exception:
                logger.exception("website build pass failed; will retry")
        if once:
            break
        stop.wait(INTERVAL_SECONDS)
    logger.info("worker stopped")


def main(argv: list[str]) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, lambda *_: stop.set())          # finish the current message, then leave cleanly
        except (ValueError, OSError):
            pass
    run_loop(stop, once="--once" in argv)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
