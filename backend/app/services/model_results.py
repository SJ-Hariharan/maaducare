"""Read model run outputs and choose localized next-step keys."""
import sqlalchemy as sa
import uuid
from app.models import IdentityQuery, ModelCorrection, ModelRun, ModelVersion, User, RecordingSession
from app.schemas.common import ModelRunOut, ModelInfoOut, CorrectionOut, IdentityQueryOut


def next_step(run):
    if run.status == "error": return "next.model.error"
    if run.task == "muzzle_embed" and run.status == "not_run": return "next.identity.not_run"
    if run.task == "muzzle_embed" and (getattr(run, "_identity_query", None) and run._identity_query.status == "rejected_quality"):
        return "next.identity.rejected_quality"
    if run.task == "muzzle_embed" and run.status == "abstained": return "next.identity.rejected_quality"
    if run.status in ("abstained", "not_run"): return f"next.{run.task}.{'abstained' if run.status == 'abstained' else 'not_run'}"
    o = run.output or {}
    if run.task == "lameness": key = o.get("category", "abstained")
    elif run.task == "bcs":
        score = o.get("bcs")
        key = "low" if score is not None and score < 2.75 else "high" if score is not None and score > 4 else "ok"
    else:
        iq = run._identity_query
        key = "enrolled" if iq and iq.status == "enrolled" else "no_enrolment" if iq and iq.status == "no_enrolment" else "no_match" if iq and iq.status == "no_match" else "duplicate" if iq and iq.status == "duplicate_of_enrolled_image" else "candidates"
    return f"next.{run.task if run.task != 'muzzle_embed' else 'identity'}.{key}"


def identity_out(db, query, user=None):
    from app.models import MediaAsset
    from app.api.serial import media_out
    run = db.get(ModelRun, query.run_id)
    asset = db.get(MediaAsset, run.media_asset_id) if run else None
    allowed = None
    if user:
        from app.core.deps import accessible_farm_ids_query
        from app.models.enums import Role
        scope = "insurance" if user.role == Role.insurer else "health"
        allowed = set(db.execute(accessible_farm_ids_query(user, scope)).scalars())
    candidates = []
    for candidate in query.candidates or []:
        c = dict(candidate)
        try:
            if allowed is not None and uuid.UUID(str(c.get("farm_id"))) not in allowed:
                continue
        except (ValueError, TypeError):
            continue
        refs = []
        for ref in c.get("reference_media", []):
            aid = ref.get("asset_id")
            try:
                aid = uuid.UUID(str(aid)) if aid else None
            except (ValueError, TypeError):
                aid = None
            media = db.get(MediaAsset, aid) if aid else None
            if media and user:
                refs.append({"asset_id": str(media.id), "thumb_url": media_out(media, user).thumb_url})
            elif media:
                refs.append({"asset_id": str(media.id), "thumb_url": None})
        c["reference_media"] = refs
        candidates.append(c)
    query_media = ({"asset_id": str(asset.id), "thumb_url": media_out(asset, user).thumb_url} if asset and user
                   else {"asset_id": str(asset.id), "thumb_url": None} if asset else {})
    return IdentityQueryOut(id=query.id, run_id=query.run_id, status=query.status, candidates=candidates,
        gallery_scope=query.gallery_scope, thresholds=query.thresholds, decision=query.decision,
        decision_by=query.decision_by, decision_note=query.decision_note, decided_at=query.decided_at,
        query_media=query_media)


def _public_output(run):
    """Never send muzzle embeddings to clients: they are matched server-side and stay in the database only."""
    if not isinstance(run.output, dict):
        return run.output
    return {k: v for k, v in run.output.items() if k != "embedding"}


def serialize(db, run, user=None):
    ver = db.get(ModelVersion, run.model_version_id) if run.model_version_id else None
    corrections = []
    for c in db.execute(sa.select(ModelCorrection).where(ModelCorrection.run_id == run.id).order_by(ModelCorrection.created_at)).scalars():
        u = db.get(User, c.reviewer_id)
        corrections.append(CorrectionOut(id=c.id, run_id=c.run_id, reviewer_id=c.reviewer_id,
            reviewer_name=u.full_name if u else None, value=c.value, note=c.note, created_at=c.created_at))
    iq = db.execute(sa.select(IdentityQuery).where(IdentityQuery.run_id == run.id)).scalar_one_or_none()
    run._identity_query = iq
    rec = db.get(RecordingSession, run.recording_id)
    limits = ["limit.model_decision_support_only", {"lameness":"limit.lameness_small_training_set", "bcs":"limit.bcs_domain_gap_parlour_camera", "muzzle_embed":"limit.muzzle_similarity_not_probability"}.get(run.task,"limit.model_decision_support_only")]
    if run.failure_reason:
        limits.append("limit.model_execution_failed")
    return ModelRunOut(id=run.id, recording_id=run.recording_id, animal_id=rec.animal_id,
        media_asset_ids=[run.media_asset_id], task=run.task, status=run.status,
        model=ModelInfoOut(name=ver.name, version=ver.version, sha256=ver.sha256) if ver else None,
        quality=run.quality or {}, output=_public_output(run), uncertainty=run.uncertainty,
        failure_reason=run.failure_reason,
        limitations=limits,
        next_step=next_step(run), created_at=run.created_at, corrections=corrections,
        identity=identity_out(db, iq, user) if iq else None)
