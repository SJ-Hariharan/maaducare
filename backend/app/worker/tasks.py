"""Recording processing pipeline executed by the background worker.

States: QUEUED → PROCESSING → COMPLETED | INCONCLUSIVE, or RETRYABLE (will retry) → FAILED (gave up).
Every module writes a structured AnalysisResult with its own status, explanation and limitations.
Nothing here fabricates a health finding: modules that lack a validated model report ``not_run``.
"""
from __future__ import annotations

import logging
import traceback
import uuid
import math
from datetime import datetime, timezone

import sqlalchemy as sa

from app.core import audit
from app.core.db import SessionLocal
from app.core.storage import get_storage
from app.models import AnalysisResult, Animal, MediaAsset, ProcessingJob, RecordingSession, TimelineEvent, TriageAssessment
from app.models.enums import (
    JobStatus,
    MediaKind,
    RecordingPurpose,
    RecordingStatus,
    ResultStatus,
    UploadStatus,
)
from app.models import ModelRun, ModelVersion, MuzzleTemplate, IdentityQuery, Farm, FarmMembership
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


def _reject_asset(db, asset, reason: str) -> None:
    """Unparseable or out-of-limits file: mark it rejected. Bytes are kept only if they are insurance evidence."""
    from app.models import EvidenceItem

    asset.upload_status = UploadStatus.rejected
    asset.rejection_reason = reason[:200]
    held = db.execute(sa.select(EvidenceItem.id).where(EvidenceItem.media_asset_id == asset.id)).first()
    if not held:
        asset.deleted_at = datetime.now(timezone.utc)  # bytes purged by storage_ops.purge_deleted


def _process_asset(db, rec, asset) -> dict:
    """All parsing of the untrusted file happens in the media sandbox (app/sandbox); this process only moves
    bytes and records the sandbox's JSON result."""
    from app.core.config import get_settings
    from app.core.storage import materialize
    from app.sandbox.limits import SandboxError
    from app.sandbox.runner import MAX_PREVIEW_BYTES, MAX_THUMB_BYTES, analyze_file

    storage = get_storage()
    if not storage.exists(asset.storage_key):
        raise FileNotFoundError(f"stored media missing for asset {asset.id}")
    with materialize(storage, asset.storage_key) as path:
        try:
            task = {RecordingPurpose.mobility: ["lameness"], RecordingPurpose.identity: ["muzzle_embed"],
                    RecordingPurpose.body_condition: ["bcs"]}.get(rec.purpose)
            res = analyze_file(path, asset.kind.value, asset.detected_mime, ml=get_settings().ml_enabled,
                               tasks=task)
        except SandboxError as e:
            raise RuntimeError(f"media sandbox: {e}") from e
    try:
        if not res.ok:
            if res.data.get("transient"):
                raise RuntimeError(f"media sandbox: {res.reason}")
            _reject_asset(db, asset, res.reason or "unprocessable_media")
            raise PermanentError(res.reason or "unprocessable_media")
        info = res.data.get("info") or {}
        details = res.data.get("details") or {}
        if not isinstance(details.get("usable_frames"), int) or not isinstance(details.get("frames_analysed"), int):
            raise RuntimeError("media sandbox: malformed details")
        if asset.kind == MediaKind.video:
            asset.media_info = {k: info.get(k) for k in ("format", "duration_s", "width", "height", "codec", "fps",
                                                       "rotation", "has_audio", "creation_time", "bit_rate")}
            asset.duration_s = info.get("duration_s")
        asset.width, asset.height = info.get("width"), info.get("height")
        ph = res.data.get("phash")
        asset.phash = ph if isinstance(ph, str) and len(ph) == 16 and all(c in "0123456789abcdef" for c in ph) else None
        derived = []
        thumb = res.output("thumb", MAX_THUMB_BYTES)
        if thumb:
            storage.put_file(f"derived/{asset.id}/thumb.jpg", thumb, "image/jpeg")
            derived.append("thumb")
        preview = res.output("preview", MAX_PREVIEW_BYTES) if asset.kind == MediaKind.video else None
        if preview:
            storage.put_file(f"derived/{asset.id}/preview.mp4", preview, "video/mp4")
            derived.append("preview")
        asset.derived = derived
        presence = res.data.get("presence") or {}
    finally:
        res.cleanup()

    usable_ratio = details["usable_frames"] / max(details["frames_analysed"], 1)
    status = ResultStatus.ok if usable_ratio >= 0.6 else (
        ResultStatus.warning if details["usable_frames"] else ResultStatus.inconclusive)
    summary_key = {ResultStatus.ok: "quality.good", ResultStatus.warning: "quality.partly_usable",
                   ResultStatus.inconclusive: "quality.unusable"}[status]
    _result(db, rec, "media_quality", m.QUALITY_VERSION, status, summary_key, details,
            ["limit.quality_heuristics_not_validated", "limit.quality_not_health"], asset=asset)
    return {"asset": asset, "details": details, "presence": presence,
            "models": res.data.get("models") or []}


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
    """Optional experimental animal-presence detector (run inside the sandbox); absence or failure never
    blocks processing."""
    outs = [p["presence"] for p in processed if p.get("presence")]
    ok = [o for o in outs if o.get("status") == "ok"]
    if ok:
        frames_with = sum(int((o.get("result") or {}).get("frames_with_animal") or 0) for o in ok)
        merged = {"frames_with_animal": frames_with, "per_asset": [o.get("result") for o in ok]}
        _result(db, rec, "animal_presence", str(ok[0].get("version", "n/a"))[:20],
                ResultStatus.ok if frames_with else ResultStatus.warning,
                "ml.animal_seen" if frames_with else "ml.animal_not_seen", merged,
                ["limit.experimental_module", "limit.detector_coco_not_indian_breeds"], classification="experimental")
        return
    err = next((o for o in outs if o.get("status") == "error"), None)
    if err:
        _result(db, rec, "animal_presence", "n/a", ResultStatus.error, "ml.failed",
                {"error": str(err.get("error"))[:300]}, ["limit.experimental_module"], classification="experimental")
        return
    reason = next((o.get("reason") for o in outs if o.get("reason")), "ml_disabled_by_config")
    _result(db, rec, "animal_presence", "n/a", ResultStatus.not_run, "ml.not_available",
            {"reason": str(reason)[:200]}, ["limit.experimental_module"], classification="experimental")


def _model_results(db, rec, processed, job_id):
    """Persist sandbox results. Model decisions remain advisory and retries upsert by job/asset/task."""
    if not job_id:
        return
    task_for = {RecordingPurpose.mobility: "lameness", RecordingPurpose.identity: "muzzle_embed",
                RecordingPurpose.body_condition: "bcs"}.get(rec.purpose)
    if not task_for:
        return
    for p in processed:
        asset = p["asset"]
        raw_models = p.get("models", [])
        if isinstance(raw_models, dict):
            models = {key: (dict(value, task=value.get("task", key)) if isinstance(value, dict) else {})
                      for key, value in raw_models.items()}
        else:
            models = {m.get("task"): m for m in raw_models if isinstance(m, dict)}
        result = models.get(task_for) or {"task": task_for, "status": "not_run", "error": "missing_task_result"}
        md = result.get("model") or {}
        ver = None
        if md.get("name") and md.get("version") and md.get("sha256"):
            ver = db.execute(sa.select(ModelVersion).where(ModelVersion.name == md["name"],
                ModelVersion.version == md["version"], ModelVersion.sha256 == md["sha256"])).scalar_one_or_none()
            if not ver:
                ver = ModelVersion(name=md["name"], version=md["version"], sha256=md["sha256"], status="active")
                db.add(ver); db.flush()
        row = db.execute(sa.select(ModelRun).where(ModelRun.job_id == job_id,
            ModelRun.media_asset_id == asset.id, ModelRun.task == task_for)).scalar_one_or_none()
        status = result.get("status", "error")
        if status not in ("ok", "abstained", "not_run", "error"):
            status = "error"
        quality = result.get("quality") or {}
        if task_for == "lameness" and asset.kind == MediaKind.video:
            d = p.get("details") or {}
            quality = dict(quality)
            quality["video_suitability_signal"] = {"usable_ratio": d.get("usable_ratio"),
                "usable_frames": d.get("usable_frames"), "duration_s": d.get("duration_s"),
                "movement_present": d.get("motion_p75") is not None and d.get("motion_p75") >= m.MOTION_MIN}
        output = result.get("output")
        uncertainty = result.get("uncertainty")
        reason = str(result.get("error") or ("model_unavailable" if status == "not_run" else "processing_error"))[:200] if status == "error" else None
        if row is None:
            row = ModelRun(recording_id=rec.id, media_asset_id=asset.id, job_id=job_id, task=task_for,
                           status=status, model_version_id=ver.id if ver else None, quality=quality,
                           output=output, uncertainty=uncertainty, failure_reason=reason,
                           timing_ms=result.get("timing_ms"))
            db.add(row); db.flush()
        else:
            row.status, row.model_version_id, row.quality, row.output = status, ver.id if ver else None, quality, output
            row.uncertainty, row.failure_reason, row.timing_ms = uncertainty, reason, result.get("timing_ms")
        if not db.execute(sa.select(TimelineEvent.id).where(TimelineEvent.event_type == "model_run",
                TimelineEvent.ref_type == "model_run", TimelineEvent.ref_id == row.id)).first():
            events.timeline(db, rec.animal_id, event_type="model_run", ref_type="model_run", ref_id=row.id,
                            summary={"task": task_for, "status": status})
        actor = db.get(__import__("app.models", fromlist=["User"]).User, rec.created_by_id)
        audit.record(db, action="model_run.completed", entity_type="model_run", entity_id=row.id, actor=actor,
                     farm_id=rec.farm_id, details={"task": task_for, "status": status, "job_id": str(job_id)})
        limits = ["limit.model_decision_support_only", {"lameness":"limit.lameness_small_training_set",
                   "bcs":"limit.bcs_domain_gap_parlour_camera", "muzzle_embed":"limit.muzzle_similarity_not_probability"}[task_for]]
        status_map = {"ok": ResultStatus.ok, "abstained": ResultStatus.inconclusive,
                      "not_run": ResultStatus.not_run, "error": ResultStatus.error}
        summary = (f"model.{task_for}.ok" if status == "ok" else
                   "model.abstained" if status == "abstained" else "model.not_run" if status == "not_run" else "model.error")
        existing_ar = db.execute(sa.select(AnalysisResult).where(AnalysisResult.recording_id == rec.id,
                    AnalysisResult.processing_job_id == job_id, AnalysisResult.module == task_for,
                    AnalysisResult.media_asset_id == asset.id)).scalar_one_or_none()
        public_output = {k: v for k, v in output.items() if k != "embedding"} if isinstance(output, dict) else output
        details = {"model_run_id": str(row.id), "quality": quality, "output": public_output,
                   "uncertainty": uncertainty, "failure_reason": reason}
        if existing_ar:
            existing_ar.details, existing_ar.status, existing_ar.summary = details, status_map[status], summary
            existing_ar.module_version = ver.version if ver else "n/a"
            existing_ar.limitations = limits
        else:
            _result(db, rec, task_for, ver.version if ver else "n/a", status_map[status], summary, details,
                    limits, asset=asset, classification="experimental")
        if task_for == "muzzle_embed" and output and isinstance(output.get("embedding"), list):
            _identity_match(db, rec, asset, row, ver, result, output)


def _identity_match(db, rec, asset, run, ver, result, output):
    from app.ml_registry import entry
    import numpy as np
    mode = getattr(rec, "identity_mode", None) or "enrol"
    quality = result.get("quality") or {}
    accepted = quality.get("decision") != "rejected"
    digest = asset.sha256
    from app.core.deps import accessible_farm_ids_query
    creator = db.get(__import__('app.models', fromlist=['User']).User, rec.created_by_id)
    # Duplicate detection is scoped to farms the requester may see: an enrolment on another farm must neither be
    # revealed nor block this farmer's own enrolment.
    dup = db.execute(sa.select(MuzzleTemplate).join(MediaAsset, MuzzleTemplate.media_asset_id == MediaAsset.id)
                     .join(Animal, MuzzleTemplate.animal_id == Animal.id)
                     .where(MediaAsset.sha256 == digest, Animal.farm_id.in_(accessible_farm_ids_query(creator, "health")))
                     .limit(1)).scalar_one_or_none() if digest else None
    if mode == "enrol":
        if accepted and not dup:
            exists = db.execute(sa.select(MuzzleTemplate.id).where(MuzzleTemplate.media_asset_id == asset.id)).first()
            if not exists:
                db.add(MuzzleTemplate(animal_id=rec.animal_id, media_asset_id=asset.id,
                    model_version_id=ver.id if ver else None, embedding=output["embedding"], quality=result.get("uncertainty") or {}))
        status = "rejected_quality" if not accepted else "duplicate_of_enrolled_image" if dup else "enrolled"
        if not db.execute(sa.select(IdentityQuery.id).where(IdentityQuery.run_id == run.id)).first():
            db.add(IdentityQuery(run_id=run.id, status=status, candidates=[], gallery_scope={}, thresholds={}, decision="undecided"))
        return
    from app.models import Farm
    gallery = db.execute(sa.select(MuzzleTemplate).join(Animal, MuzzleTemplate.animal_id == Animal.id)
        .where(Animal.farm_id.in_(accessible_farm_ids_query(creator, "health")))).scalars().all()
    # Duplicate status is scoped to the requester's gallery, so it cannot reveal enrollment on an inaccessible farm.
    dup = next((t for t in gallery if digest and db.get(MediaAsset, t.media_asset_id).sha256 == digest), None)
    threshold = (entry("muzzle_embed") or {}).get("thresholds", {})
    thresholds = {"accept": threshold.get("accept"), "review": threshold.get("review")}
    status = "duplicate_of_enrolled_image" if dup else "no_enrolment" if not gallery else "candidates"
    scored = {}
    q = np.asarray(output["embedding"], dtype=float)
    for t in gallery:
        v = np.asarray(t.embedding, dtype=float); denom = np.linalg.norm(q) * np.linalg.norm(v)
        if not denom: continue
        sim = float(np.dot(q, v) / denom)
        prior = scored.get(t.animal_id)
        if prior is None or sim > prior["similarity"]:
            animal = db.get(Animal, t.animal_id); farm = db.get(Farm, animal.farm_id)
            band = "above_review_threshold" if sim >= (thresholds.get("review") or 1) else "below_threshold"
            scored[t.animal_id] = {"animal_id": str(t.animal_id), "animal_label": animal.name or animal.local_id,
                "farm_id": str(farm.id), "similarity": sim, "band": band,
                "reference_media": [{"asset_id": str(t.media_asset_id)}]}
    ranked = sorted(scored.values(), key=lambda c: c["similarity"], reverse=True)
    # Only animals at or above the review threshold (set on development identities) are shown as candidates: a
    # below-threshold "nearest" animal is not evidence of identity and must not be offered for confirmation.
    review = thresholds.get("review")
    candidates = [c for c in ranked if review is not None and c["similarity"] >= review][:5]
    for c in candidates:
        c["band"] = "above_review_threshold"
    if status == "candidates" and not candidates:
        status = "no_match"
    qrow = db.execute(sa.select(IdentityQuery).where(IdentityQuery.run_id == run.id)).scalar_one_or_none()
    if not qrow:
        qrow = IdentityQuery(run_id=run.id, status=status, candidates=candidates,
            gallery_scope={"farm_ids_count": len(set(db.get(Animal, t.animal_id).farm_id for t in gallery)),
                           "animals_count": len(scored), "templates_count": len(gallery),
                           "best_similarity": round(ranked[0]["similarity"], 4) if ranked else None}, thresholds=thresholds, decision="undecided")
        db.add(qrow)


def _record_terminal_model_errors(db, rec, job, reason):
    task = {RecordingPurpose.mobility: "lameness", RecordingPurpose.identity: "muzzle_embed",
            RecordingPurpose.body_condition: "bcs"}.get(rec.purpose)
    if not task:
        return
    for asset in rec.media:
        if asset.deleted_at is not None or asset.upload_status != UploadStatus.stored:
            continue
        row = db.execute(sa.select(ModelRun).where(ModelRun.job_id == job.id,
            ModelRun.media_asset_id == asset.id, ModelRun.task == task)).scalar_one_or_none()
        if row is None:
            row = ModelRun(recording_id=rec.id, media_asset_id=asset.id, job_id=job.id, task=task,
                status="error", quality={}, output=None, uncertainty=None, failure_reason=str(reason)[:200])
            db.add(row); db.flush()
        else:
            row.status, row.failure_reason = "error", str(reason)[:200]
        _result(db, rec, task, "n/a", ResultStatus.error, "model.error",
            {"model_run_id": str(row.id), "failure_reason": str(reason)[:200]},
            ["limit.model_decision_support_only", "limit.model_execution_failed"], asset=asset,
            classification="experimental")
        actor = db.get(__import__("app.models", fromlist=["User"]).User, rec.created_by_id)
        audit.record(db, action="model_run.completed", entity_type="model_run", entity_id=row.id,
            actor=actor, farm_id=rec.farm_id, details={"task": task, "status": "error", "job_id": str(job.id)})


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
    _model_results(db, rec, processed, job_id)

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
        if final != RecordingStatus.FAILED:
            exists = db.execute(sa.select(sa.exists().where(
                TimelineEvent.event_type == "recording_result",
                TimelineEvent.ref_type == "recording",
                TimelineEvent.ref_id == rec.id,
            ))).scalar()
            if not exists:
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
            rejected = [(a.id, a.upload_status, a.rejection_reason, a.deleted_at) for a in rec.media
                        if a.upload_status == UploadStatus.rejected]
            db.rollback()
            for aid, st, reason, deleted in rejected:  # keep the asset rejection across the rollback
                a = db.get(MediaAsset, aid)
                a.upload_status, a.rejection_reason, a.deleted_at = st, reason, deleted
            job.status = JobStatus.failed
            job.last_error = f"permanent: {e}"
            job.finished_at = datetime.now(timezone.utc)
            _finish(db, rec, job, RecordingStatus.FAILED, detail=str(e))
            db.commit()
            from app.services.storage_ops import purge_deleted

            purge_deleted(db)  # rejected, non-evidence files: remove bytes now (sweeper retries on failure)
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
            _record_terminal_model_errors(db, rec, job, f"{e.__class__.__name__}: {e}")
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
