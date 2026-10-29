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

from app.core import reminders, website_build
from app.database import SessionLocal

logger = logging.getLogger("billing.worker")
INTERVAL_SECONDS = 30


def main(argv: list[str]) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, lambda *_: stop.set())          # finish the current message, then leave cleanly
        except (ValueError, OSError):
            pass
    once = "--once" in argv
    logger.info("worker started (%s)", "single pass" if once else f"every {INTERVAL_SECONDS}s")
    while not stop.is_set():
        try:
            result = reminders.tick(SessionLocal, sleep=lambda s: stop.wait(s))
            if any(result.values()):
                logger.info("tick: %s", result)
        except Exception:
            logger.exception("worker pass failed; will retry")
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
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
