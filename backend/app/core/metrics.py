"""Operational metrics for monitoring and alerting (docs/OPERATIONS.md lists the alert rules).

Exposed as Prometheus text at ``GET /api/internal/metrics`` (bearer ``MC_METRICS_TOKEN``; disabled when
unset) and as JSON by ``python -m app.cli ops-check``. Contains counts and ages only — no personal data.
"""
from __future__ import annotations

import json
import shutil
import time
from datetime import datetime, timedelta, timezone

import sqlalchemy as sa

from app.core.config import get_settings
from app.core.db import SessionLocal


def _age_s(dt: datetime | None) -> float | None:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return round((datetime.now(timezone.utc) - dt).total_seconds(), 1)


def _read_marker(name: str) -> dict | None:
    p = get_settings().backup_dir / name
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return None


def collect() -> dict:
    from app.models import MediaAsset, ProcessingJob
    from app.models.enums import JobStatus, UploadStatus

    s = get_settings()
    m: dict = {"up": 1, "collected_at": time.time()}
    try:
        with SessionLocal() as db:
            db.execute(sa.text("SELECT 1"))
            m["database_up"] = 1
            if db.bind.dialect.name == "postgresql":
                m["database_size_bytes"] = db.execute(sa.text("SELECT pg_database_size(current_database())")).scalar()
                m["database_connections"] = db.execute(sa.text(
                    "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database()")).scalar()
            for st, n in db.execute(sa.select(ProcessingJob.status, sa.func.count()).group_by(ProcessingJob.status)):
                m[f"jobs_{st.value}"] = n
            oldest = db.execute(sa.select(sa.func.min(ProcessingJob.enqueued_at)).where(
                ProcessingJob.status == JobStatus.queued)).scalar()
            m["oldest_queued_job_age_s"] = _age_s(oldest) or 0
            m["jobs_failed_24h"] = db.execute(sa.select(sa.func.count()).select_from(ProcessingJob).where(
                ProcessingJob.status == JobStatus.failed,
                ProcessingJob.finished_at >= datetime.now(timezone.utc) - timedelta(hours=24))).scalar()
            m["media_pending_purge"] = db.execute(sa.select(sa.func.count()).select_from(MediaAsset).where(
                MediaAsset.deleted_at.is_not(None), MediaAsset.purged_at.is_(None))).scalar()
            m["media_stored"] = db.execute(sa.select(sa.func.count()).select_from(MediaAsset).where(
                MediaAsset.upload_status == UploadStatus.stored, MediaAsset.deleted_at.is_(None))).scalar()
            try:
                from app.models import PrivacyRequest
                from app.models.privacy import OPEN_STATUSES

                m["privacy_requests_open"] = db.execute(sa.select(sa.func.count()).select_from(PrivacyRequest).where(
                    PrivacyRequest.status.in_(OPEN_STATUSES))).scalar()
                m["privacy_requests_overdue"] = db.execute(sa.select(sa.func.count()).select_from(PrivacyRequest).where(
                    PrivacyRequest.status.in_(OPEN_STATUSES),
                    PrivacyRequest.due_at < datetime.now(timezone.utc))).scalar()
            except Exception:
                pass
    except Exception:
        m["database_up"] = 0
    if not s.jobs_inline:
        try:
            from redis import Redis
            from rq import Queue
            from rq.registry import FailedJobRegistry

            r = Redis.from_url(s.redis_url, socket_connect_timeout=1, socket_timeout=2)
            r.ping()
            m["redis_up"] = 1
            q = Queue("recordings", connection=r)
            m["queue_depth"] = q.count
            m["queue_failed_registry"] = FailedJobRegistry(queue=q).count
            info = r.info("memory")
            m["redis_used_memory_bytes"] = info.get("used_memory")
        except Exception:
            m["redis_up"] = 0
    if s.storage_backend == "local":
        try:
            du = shutil.disk_usage(s.storage_root)
            m["storage_free_bytes"], m["storage_total_bytes"] = du.free, du.total
        except OSError:
            m["storage_free_bytes"] = -1
    if s.media_sandbox == "spool":
        try:
            m["sandbox_spool_pending"] = sum(1 for _ in (s.media_spool_dir / "queue").iterdir())
            hb = s.media_spool_dir / "heartbeat"
            m["sandbox_heartbeat_age_s"] = round(time.time() - hb.stat().st_mtime, 1)
        except OSError:
            m["sandbox_heartbeat_age_s"] = -1
    last = _read_marker("last-backup.json")
    m["backup_last_success_age_s"] = round(time.time() - last["finished_epoch"], 1) if last else -1
    rt = _read_marker("last-restore-test.json")
    m["restore_test_last_success_age_s"] = round(time.time() - rt["finished_epoch"], 1) if rt and rt.get("ok") else -1
    m["restore_test_last_ok"] = 1 if rt and rt.get("ok") else 0
    return m


def prometheus(m: dict) -> str:
    lines = []
    for k, v in sorted(m.items()):
        if isinstance(v, bool):
            v = int(v)
        if isinstance(v, (int, float)) and v is not None:
            lines.append(f"maaducare_{k} {v}")
    return "\n".join(lines) + "\n"
