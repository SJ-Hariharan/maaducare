"""Worker entrypoint: ``python -m app.worker.run``.

Runs an RQ worker on the ``recordings`` queue plus a recovery sweeper thread that re-enqueues jobs
which never reached Redis or whose worker died mid-run.
"""
from __future__ import annotations

import logging
import sys
import threading
import time

from redis import Redis
from rq import Queue, SimpleWorker, Worker

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.worker.queue import QUEUE_NAME, sweep_stale

log = logging.getLogger("maaducare.worker")


def _sweeper(interval: int = 60):
    while True:
        try:
            db = SessionLocal()
            try:
                ids = sweep_stale(db)
                if ids:
                    log.info("sweeper re-enqueued %d job(s)", len(ids))
            finally:
                db.close()
        except Exception:
            log.exception("sweeper iteration failed")
        time.sleep(interval)


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    conn = Redis.from_url(get_settings().redis_url)
    threading.Thread(target=_sweeper, daemon=True).start()
    # fork()-based Worker isolates each job (Linux/Docker). macOS dev uses SimpleWorker (fork + ObjC is unsafe).
    cls = SimpleWorker if sys.platform == "darwin" else Worker
    cls([Queue(QUEUE_NAME, connection=conn)], connection=conn).work(with_scheduler=True)


if __name__ == "__main__":
    main()
