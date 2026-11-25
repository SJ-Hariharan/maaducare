"""Recording processing pipeline executed by the background worker.

States: QUEUED → PROCESSING → COMPLETED | INCONCLUSIVE, or RETRYABLE (will retry) → FAILED (gave up).
Every module writes a structured AnalysisResult with its own status, explanation and limitations.
Nothing here fabricates a health finding: modules that lack a validated model report ``not_run``.
"""
from __future__ import annotations

import logging
import traceback
import uuid
from datetime import datetime, timezone

import sqlalchemy as sa

from app.core import audit
from app.core.db import SessionLocal
from app.core.storage import get_storage
from app.models import AnalysisResult, Animal, MediaAsset, ProcessingJob, RecordingSession, TriageAssessment
from app.models.enums import (
    JobStatus,
    MediaKind,
    RecordingPurpose,
    RecordingStatus,
    ResultStatus,
    UploadStatus,
)
from app.services import evidence_checks, events
from app.services import media as m

log = logging.getLogger(__name__)
SUITABILITY_VERSION = "suitability-1.1"


class PermanentError(Exception):
    """Input can never be processed (corrupt/unsupported media) — do not retry."""


_CURRENT_JOB: dict = {}


def _result(db, rec, module, version, status, summary, details=None, limitations=None, asset=None,
            classification="operational"):
    r = AnalysisResult(recording_id=rec.id, media_asset_id=asset.id if asset else None, module=module,
                       processing_job_id=_CURRENT_JOB.get(rec.id),
                       module_version=version, status=status, summary=summary, details=details or {},
                       limitations=limitations or [], classification=classification)
    db.add(r)
    return r


def _process_asset(db, rec, asset) -> dict:
    storage = get_storage()
    path = storage.local_path(asset.storage_key)
    if not path.exists():
        raise FileNotFoundError(f"stored media missing for asset {asset.id}")
    if asset.kind == MediaKind.video:
        try:
            info = asset.media_info or m.probe(path)
        except m.ProbeError as e:
            raise PermanentError(str(e)) from e
        frames = m.extract_frames(path, info.get("duration_s"))
        if not frames:
            raise PermanentError("no_frames_decoded")
        preview_key = f"derived/{asset.id}/preview.mp4"
        if not storage.exists(preview_key):
            storage.local_path(preview_key).parent.mkdir(parents=True, exist_ok=True)
            m.make_preview_mp4(path, storage.local_path(preview_key))
    else:
        img = m.load_image(path)
        if img is None:
            raise PermanentError("image_not_decodable")
        frames = [img]
        info = asset.media_info or {"width": img.shape[1], "height": img.shape[0]}

    qualities = [m.frame_quality(f) for f in frames]
    usable_idx = [i for i, q in enumerate(qualities) if q.usable]
    key_idx = usable_idx[len(usable_idx) // 2] if usable_idx else len(frames) // 2
    asset.phash = m.phash(frames[key_idx])
    thumb_key = f"derived/{asset.id}/thumb.jpg"
    storage.local_path(thumb_key).parent.mkdir(parents=True, exist_ok=True)
    m.make_thumbnail(frames[key_idx], storage.local_path(thumb_key))
    motion = m.motion_scores(frames) if asset.kind == MediaKind.video else []

    issue_counts: dict[str, int] = {}
    for q in qualities:
        for i in q.issues:
            issue_counts[i] = issue_counts.get(i, 0) + 1
    usable_ratio = len(usable_idx) / len(frames)
    status = ResultStatus.ok if usable_ratio >= 0.6 else (ResultStatus.warning if usable_idx else ResultStatus.inconclusive)
    summary_key = {ResultStatus.ok: "quality.good", ResultStatus.warning: "quality.partly_usable",
                   ResultStatus.inconclusive: "quality.unusable"}[status]
    details = {
        "kind": asset.kind.value,
        "frames_analysed": len(frames),
        "usable_frames": len(usable_idx),
        "usable_ratio": round(usable_ratio, 2),
        "issue_counts": issue_counts,
        "frames": [{"brightness": q.brightness, "contrast": q.contrast, "sharpness": q.sharpness, "issues": q.issues}
                   for q in qualities],
        "motion_scores": motion,
        "median_motion": sorted(motion)[len(motion) // 2] if motion else None,
        # p75 rather than median: variable-frame-rate phones and throttled recorders duplicate frames,
        # which makes half the consecutive differences zero even when the animal is walking.
        "motion_p75": sorted(motion)[(3 * len(motion)) // 4] if motion else None,
        "duration_s": info.get("duration_s"),
        "width": info.get("width"),
        "height": info.get("height"),
        "phash": asset.phash,
        "thresholds": {"dark_mean": m.DARK_MEAN, "bright_mean": m.BRIGHT_MEAN, "blur_laplacian_var": m.BLUR_LAPLACIAN_VAR,
                       "low_contrast_std": m.LOW_CONTRAST_STD},
    }
    _result(db, rec, "media_quality", m.QUALITY_VERSION, status, summary_key, details,
            ["limit.quality_heuristics_not_validated", "limit.quality_not_health"], asset=asset)
    return {"asset": asset, "frames": frames, "qualities": qualities, "details": details}


def _suitability(rec, processed: list[dict]) -> tuple[ResultStatus, list[dict]]:
    checks: list[dict] = []
    videos = [p for p in processed if p["asset"].kind == MediaKind.video]
    usable_total = sum(p["details"]["usable_frames"] for p in processed)
    checks.append({"id": "has_usable_frames", "passed": usable_total > 0, "value": usable_total, "requirement": ">= 1"})
    if rec.purpose == RecordingPurpose.mobility:
        checks.append({"id": "is_video", "passed": bool(videos), "value": len(videos), "requirement": ">= 1 video"})
        if videos:
            d = videos[0]["details"]
            dur = d.get("duration_s") or 0
            checks.append({"id": "duration_ok", "passed": dur >= 5, "value": dur, "requirement": ">= 5 s"})
            checks.append({"id": "mostly_usable", "passed": d["usable_ratio"] >= 0.6, "value": d["usable_ratio"],
                           "requirement": ">= 0.6"})
            p75 = d.get("motion_p75")
            checks.append({"id": "movement_present", "passed": p75 is not None and p75 >= m.MOTION_MIN, "value": p75,
                           "requirement": f"p75 >= {m.MOTION_MIN}"})
    elif rec.purpose == RecordingPurpose.identity:
        sharp = [p for p in processed if p["details"]["usable_frames"] > 0]
        checks.append({"id": "sharp_identity_media", "passed": len(sharp) >= 1, "value": len(sharp), "requirement": ">= 1"})
    status = ResultStatus.ok if all(c["passed"] for c in checks) else ResultStatus.inconclusive
    return status, checks


def _ml_presence(db, rec, processed):
    """Optional experimental animal-presence detector; absence or failure never blocks processing."""
    try:
        from app.ml import detector
    except Exception as e:  # pragma: no cover - import guard
        detector = None
        err = str(e)
    if detector is None or not detector.available():
        reason = detector.unavailable_reason() if detector else err
        _result(db, rec, "animal_presence", "n/a", ResultStatus.not_run, "ml.not_available",
                {"reason": reason}, ["limit.experimental_module"], classification="experimental")
        return
    try:
        frames = [f for p in processed for f in p["frames"]][:12]
        out = detector.detect_cattle(frames)
        status = ResultStatus.ok if out["frames_with_animal"] > 0 else ResultStatus.warning
        _result(db, rec, "animal_presence", detector.VERSION, status,
                "ml.animal_seen" if out["frames_with_animal"] else "ml.animal_not_seen", out,
                ["limit.experimental_module", "limit.detector_coco_not_indian_breeds"], classification="experimental")
    except Exception as e:
        log.exception("animal presence detector failed")
        _result(db, rec, "animal_presence", getattr(detector, "VERSION", "n/a"), ResultStatus.error, "ml.failed",
                {"error": str(e)[:300]}, ["limit.experimental_module"], classification="experimental")


def run_pipeline(db, rec: RecordingSession, job_id=None) -> RecordingStatus:
    # A retry of the SAME job replaces that job's partial output; earlier jobs' results stay as history.
    _CURRENT_JOB[rec.id] = job_id
    db.execute(sa.delete(AnalysisResult).where(AnalysisResult.recording_id == rec.id,
                                               AnalysisResult.processing_job_id == job_id))
    assets = [a for a in rec.media if a.upload_status == UploadStatus.stored and a.deleted_at is None]
    if not assets:
        raise PermanentError("no_stored_media")

    processed = [_process_asset(db, rec, a) for a in assets]
    db.flush()

    status, checks = _suitability(rec, processed)
    _result(db, rec, "recording_suitability", SUITABILITY_VERSION, status,
            "suitability.ok" if status == ResultStatus.ok else "suitability.retake",
            {"purpose": rec.purpose.value, "checks": checks}, ["limit.suitability_is_capture_quality_only"])

    findings: list[dict] = []
    for a in assets:
        findings += evidence_checks.check_asset(db, a)
    _result(db, rec, "evidence_integrity", evidence_checks.CHECKS_VERSION,
            ResultStatus.warning if findings else ResultStatus.ok,
            "integrity.matches_found" if findings else "integrity.no_matches",
            {"sha256": {str(a.id): a.sha256 for a in assets}, "findings": findings},
            ["limit.duplicate_is_not_fraud"])

    _ml_presence(db, rec, processed)

    if rec.purpose == RecordingPurpose.mobility:
        _result(db, rec, "gait_screening", "n/a", ResultStatus.not_run, "gait.not_available",
                {"reason": "No validated lameness model for Indian cattle/buffalo is available in this build. "
                           "The walking video is stored for veterinary review."},
                ["limit.no_validated_gait_model"], classification="experimental")

    if rec.observation_id:
        ta = db.execute(sa.select(TriageAssessment).where(TriageAssessment.observation_id == rec.observation_id)).scalar()
        if ta:
            _result(db, rec, "triage", ta.engine_version,
                    ResultStatus.ok, f"triage.{ta.level.value}",
                    {"level": ta.level.value, "assessment_id": str(ta.id), "fired_rules": ta.fired_rules,
                     "recommendations": ta.recommendations}, ta.limitations)

    any_usable = any(p["details"]["usable_frames"] for p in processed)
    return RecordingStatus.COMPLETED if (status == ResultStatus.ok and any_usable) else RecordingStatus.INCONCLUSIVE


def _finish(db, rec, job, final: RecordingStatus, detail: str | None = None):
    now = datetime.now(timezone.utc)
    rec.status = final
    rec.status_detail = detail
    rec.completed_at = now if final in (RecordingStatus.COMPLETED, RecordingStatus.INCONCLUSIVE, RecordingStatus.FAILED) else None
    animal = db.get(Animal, rec.animal_id)
    from app.models import Farm

    farm = db.get(Farm, rec.farm_id)
    if final in (RecordingStatus.COMPLETED, RecordingStatus.INCONCLUSIVE, RecordingStatus.FAILED):
        title = {RecordingStatus.COMPLETED: "notif.recording_completed",
                 RecordingStatus.INCONCLUSIVE: "notif.recording_inconclusive",
                 RecordingStatus.FAILED: "notif.recording_failed"}[final]
        events.notify(db, rec.created_by_id, kind="recording_result", title=title,
                      params={"animal": animal.name or animal.local_id, "purpose": rec.purpose.value},
                      link=f"/recordings/{rec.id}")
        events.timeline(db, rec.animal_id, event_type="recording_result", ref_type="recording", ref_id=rec.id,
                        summary={"status": final.value, "purpose": rec.purpose.value})
        audit.record(db, action=f"recording.{final.value.lower()}", entity_type="recording", entity_id=rec.id,
                     farm_id=farm.id, details={"job_id": str(job.id), "attempts": job.attempts, "detail": detail})


def process_recording(recording_id: str, job_id: str) -> str:
    db = SessionLocal()
    try:
        rec = db.get(RecordingSession, uuid.UUID(recording_id))
        job = db.get(ProcessingJob, uuid.UUID(job_id), with_for_update=True)  # row lock on PostgreSQL
        if rec is None or job is None:
            return "missing"
        if job.status in (JobStatus.succeeded, JobStatus.failed):
            return job.status.value  # duplicate delivery
        if job.status == JobStatus.running and job.started_at is not None:
            started = job.started_at if job.started_at.tzinfo else job.started_at.replace(tzinfo=timezone.utc)
            if (datetime.now(timezone.utc) - started).total_seconds() < 600:
                return "already_running"  # concurrent delivery while the first worker is alive
        job.status = JobStatus.running
        job.attempts += 1
        job.started_at = datetime.now(timezone.utc)
        rec.status = RecordingStatus.PROCESSING
        rec.status_detail = None
        db.commit()
        try:
            final = run_pipeline(db, rec, job.id)
            job.status = JobStatus.succeeded
            job.finished_at = datetime.now(timezone.utc)
            _finish(db, rec, job, final)
            db.commit()
            return final.value
        except PermanentError as e:
            db.rollback()
            job.status = JobStatus.failed
            job.last_error = f"permanent: {e}"
            job.finished_at = datetime.now(timezone.utc)
            _finish(db, rec, job, RecordingStatus.FAILED, detail=str(e))
            db.commit()
            return "failed"
        except Exception as e:
            db.rollback()
            job.last_error = f"{e.__class__.__name__}: {e}\n{traceback.format_exc(limit=5)}"[:4000]
            if job.attempts < job.max_attempts:
                job.status = JobStatus.retryable
                rec.status = RecordingStatus.RETRYABLE
                rec.status_detail = "temporary_processing_error"
                db.commit()
                raise  # RQ schedules the retry
            job.status = JobStatus.failed
            job.finished_at = datetime.now(timezone.utc)
            _finish(db, rec, job, RecordingStatus.FAILED, detail="processing_error_after_retries")
            db.commit()
            raise
    finally:
        db.close()


def run_inline(recording_id: str, job_id: str) -> str:
    """Synchronous execution with the same retry semantics (tests / no-Redis environments)."""
    for _ in range(10):  # bounded: max_attempts is 3
        try:
            return process_recording(recording_id, job_id)
        except Exception:
            db = SessionLocal()
            try:
                job = db.get(ProcessingJob, uuid.UUID(job_id))
                if job.status == JobStatus.failed:
                    return "failed"
            finally:
                db.close()
    return "failed"
