"""Media-sandbox service: ``python -I -m app.sandbox.server --spool /spool``.

Runs in its own container with no network and no credentials. Claims jobs from ``queue/`` by atomic
rename, runs the limited analyzer child, and publishes ``done/<id>``. Writes ``heartbeat`` every loop so
monitoring can alert when the sandbox is down. Must not import app configuration.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import shutil
import time
from pathlib import Path

from app.sandbox.limits import SandboxError, run_analyzer

log = logging.getLogger("maaducare.sandbox")


def _publish(spool: Path, job: str, workdir: Path) -> None:
    os.replace(workdir, spool / "done" / job)


def process_one(spool: Path, job: str, timeout_s: int) -> None:
    work = spool / "work" / job
    try:
        os.replace(spool / "queue" / job, work)  # claim (another replica may have won the race)
    except OSError:
        return
    try:
        run_analyzer(work, timeout_s)
    except SandboxError as e:
        (work / "out").mkdir(exist_ok=True)
        (work / "out" / "result.json").write_text(json.dumps({"ok": False, "reason": str(e), "transient": True}))
    finally:
        (work / "input").unlink(missing_ok=True)  # never keep farmer media longer than needed
        shutil.rmtree(work / "tmp", ignore_errors=True)
    _publish(spool, job, work)


def recover(spool: Path) -> None:
    """Jobs interrupted by a sandbox restart are published as transient failures (the worker retries)."""
    for w in (spool / "work").iterdir():
        (w / "out").mkdir(exist_ok=True)
        (w / "out" / "result.json").write_text(json.dumps({"ok": False, "reason": "sandbox_restarted",
                                                           "transient": True}))
        (w / "input").unlink(missing_ok=True)
        _publish(spool, w.name, w)


def serve(spool: Path, timeout_s: int, once: bool = False, max_done_age_s: int = 900) -> None:
    for d in ("incoming", "queue", "work", "done"):
        (spool / d).mkdir(parents=True, exist_ok=True)
    recover(spool)
    while True:
        (spool / "heartbeat").write_text(str(int(time.time())))
        jobs = sorted(p.name for p in (spool / "queue").iterdir())
        for job in jobs:
            process_one(spool, job, timeout_s)
        now = time.time()
        for d in (spool / "done").iterdir():  # results the worker never collected (worker died)
            if now - d.stat().st_mtime > max_done_age_s:
                shutil.rmtree(d, ignore_errors=True)
        if once:
            return
        if not jobs:
            time.sleep(0.5)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--spool", default="/spool")
    ap.add_argument("--timeout", type=int, default=240)
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    log.info("media sandbox serving spool %s", args.spool)
    serve(Path(args.spool), args.timeout)


if __name__ == "__main__":
    main()
