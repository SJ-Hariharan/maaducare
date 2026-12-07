"""Job queueing. PostgreSQL is the source of truth for job state; Redis/RQ is only the delivery mechanism.

If Redis is down at submit time the job row stays ``queued`` and the recovery sweeper (worker/run.py)
re-enqueues it — a farmer's submission is never lost because the queue was briefly unavailable.
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timedelta, timezone

import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import ProcessingJob, RecordingSession
from app.models.enums import JobStatus, RecordingStatus

log = logging.getLogger(__name__)
QUEUE_NAME = "recordings"
JOB_TIMEOUT_S = 600
RETRY_INTERVALS = [15, 60]  # RQ retries -> max_attempts = 1 + len(RETRY_INTERVALS)


def _rq_queue():
    from redis import Redis
    from rq import Queue

    return Queue(QUEUE_NAME, connection=Redis.from_url(get_settings().redis_url, socket_connect_timeout=2))


def _push(job: ProcessingJob) -> str | None:
    from rq import Retry

    from app.worker.tasks import process_recording

    try:
        rq_job = _rq_queue().enqueue(
            process_recording, str(job.recording_id), str(job.id),
            retry=Retry(max=len(RETRY_INTERVALS), interval=RETRY_INTERVALS),
            job_timeout=JOB_TIMEOUT_S, job_id=f"rec-{job.id}-{job.attempts}", failure_ttl=7 * 86400,
        )
        return rq_job.id
    except Exception as e:  # redis.ConnectionError etc. — do not fail the farmer's submission
        log.warning("queue unavailable, job %s left for recovery sweeper: %s", job.id, e)
        return None


def enqueue_recording(db: Session, rec: RecordingSession) -> ProcessingJob:
    job = ProcessingJob(recording_id=rec.id, max_attempts=1 + len(RETRY_INTERVALS))
    db.add(job)
    rec.status = RecordingStatus.QUEUED
    rec.status_detail = None
    db.commit()  # job row + QUEUED (+ the caller's pending changes) become durable together
    if get_settings().jobs_inline:
        from app.worker.tasks import run_inline

        run_inline(str(rec.id), str(job.id))
        db.expire_all()
        return job
    qid = _push(job)
    if qid:
        job.queue_job_id = qid
    else:
        rec.status_detail = "waiting_for_worker"
    db.commit()
    return job


def requeue(db: Session, job: ProcessingJob) -> ProcessingJob:
    """Manual or automatic re-run of a failed/stale job: creates a fresh job row (history preserved)."""
    rec = db.get(RecordingSession, job.recording_id)
    if job.status in (JobStatus.queued, JobStatus.running, JobStatus.retryable):
        job.status = JobStatus.failed
        job.last_error = (job.last_error or "") + " | superseded by requeue"
        job.finished_at = datetime.now(timezone.utc)
    return enqueue_recording(db, rec)


def sweep_stale(db: Session, queued_grace_s: int = 120) -> list[uuid.UUID]:
    """Re-push jobs that never reached Redis, and recover jobs whose worker died mid-run."""
    now = datetime.now(timezone.utc)
    requeued: list[uuid.UUID] = []
    lost = db.execute(
        sa.select(ProcessingJob).where(
            ProcessingJob.status == JobStatus.queued,
            ProcessingJob.queue_job_id.is_(None),
            ProcessingJob.enqueued_at < now - timedelta(seconds=queued_grace_s),
        )
    ).scalars().all()
    for job in lost:
        qid = _push(job)
        if qid:
            job.queue_job_id = qid
            requeued.append(job.id)
    stuck = db.execute(
        sa.select(ProcessingJob).where(
            ProcessingJob.status == JobStatus.running,
            ProcessingJob.started_at < now - timedelta(seconds=JOB_TIMEOUT_S + 120),
        )
    ).scalars().all()
    for job in stuck:
        rec = db.get(RecordingSession, job.recording_id)
        job.status = JobStatus.failed
        job.last_error = "worker stopped responding (timeout); re-queued by sweeper"
        job.finished_at = now
        if job.attempts >= job.max_attempts:
            rec.status = RecordingStatus.FAILED
            rec.status_detail = "processing_error_after_retries"
            rec.completed_at = now
            db.commit()
        else:
            db.flush()
            new = enqueue_recording(db, rec)
            requeued.append(new.id)
    lost_retries = db.execute(
        sa.select(ProcessingJob).where(
            ProcessingJob.status == JobStatus.retryable,
            ProcessingJob.updated_at < now - timedelta(minutes=15),
        )
    ).scalars().all()
    for job in lost_retries:
        qid = _push(job)
        if qid:
            job.queue_job_id = qid
            job.status = JobStatus.queued
            requeued.append(job.id)
    db.commit()
    _purge_stale_parts(db, now)
    from app.services.storage_ops import purge_deleted

    purge_deleted(db)
    return requeued


def _purge_stale_parts(db: Session, now: datetime, max_age_h: int = 48) -> int:
    """Abandoned partial uploads: delete bytes, mark the slot rejected (the farmer can re-send)."""
    from app.core.storage import get_storage
    from app.models import MediaAsset
    from app.models.enums import UploadStatus

    stale = db.execute(sa.select(MediaAsset).where(
        MediaAsset.upload_status.in_([UploadStatus.pending, UploadStatus.uploading]),
        MediaAsset.updated_at < now - timedelta(hours=max_age_h))).scalars().all()
    for a in stale:
        get_storage().discard_part(str(a.id))
        a.upload_status, a.rejection_reason = UploadStatus.rejected, "upload_abandoned_48h"
    db.commit()
    return len(stale)
