"""Worker entrypoint: ``python -m app.worker.run``.

Runs an RQ worker on the ``recordings`` queue plus a recovery sweeper that re-enqueues jobs which never
reached Redis or whose worker died mid-run, and retries pending media purges.

The sweeper runs in its own *spawned* process, not a thread: RQ forks a work-horse per job, and forking a
process in which another thread holds locks (connection pool, logging) can deadlock the child or make it
share the parent's database sockets. The RQ parent therefore stays single-threaded and never opens a
database connection itself.
"""
from __future__ import annotations

import logging
import multiprocessing as mp
import sys
import time

from redis import Redis
from rq import Queue, SimpleWorker, Worker

from app.core.config import get_settings
from app.core.db import SessionLocal
from app.worker.queue import QUEUE_NAME, sweep_stale

log = logging.getLogger("maaducare.worker")


def _sweeper(interval: int = 60):
    from app.core import logging as mclog

    mclog.configure(get_settings().log_format, get_settings().log_level)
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
    from app.core import logging as mclog

    s = get_settings()  # fail closed before starting anything (production configuration checks)
    mclog.configure(s.log_format, s.log_level)
    conn = Redis.from_url(s.redis_url)
    mp.get_context("spawn").Process(target=_sweeper, name="maaducare-sweeper", daemon=True).start()
    # fork()-based Worker isolates each job (Linux/Docker). macOS dev uses SimpleWorker (fork + ObjC is unsafe).
    cls = SimpleWorker if sys.platform == "darwin" else Worker
    cls([Queue(QUEUE_NAME, connection=conn)], connection=conn).work(with_scheduler=True)


if __name__ == "__main__":
    main()
