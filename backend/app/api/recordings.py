"""Recording sessions and resumable chunked media upload.

Flow (docs/API.md):
  POST /recordings                      -> PENDING (idempotent on client_ref)
  POST /recordings/{id}/media           -> media slot (declared type/size validated)
  PUT  /media/{id}/chunk?offset=N       -> raw bytes; recording becomes UPLOADING
  GET  /media/{id}/upload               -> bytes_received (resume point after a dropped connection)
  POST /media/{id}/complete             -> magic-byte check, size, ffprobe duration, SHA-256, stored
  POST /recordings/{id}/submit          -> job row + queue -> QUEUED (worker takes it from there)
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

import sqlalchemy as sa
from sqlalchemy.exc import IntegrityError
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from app.api.serial import media_out
from app.core import audit
from app.core.config import get_settings
from app.core.db import get_db
from app.core.deps import accessible_farm_ids_query, can_access_farm, get_animal_or_404, get_current_user
from app.core import ratelimit
from app.core.storage import get_storage
from app.models import (
    Animal,
    EvidenceItem,
    Farm,
    HealthObservation,
    InsuranceCase,
    MediaAsset,
    ProcessingJob,
    RecordingSession,
    User,
)
from app.models.enums import (
    AnimalStatus,
    CaseStatus,
    ConsentPurpose,
    EvidenceRole,
    MediaKind,
    RecordingStatus,
    RecordingPurpose,
    Role,
    UploadStatus,
)
from app.schemas.common import (
    JobOut,
    MediaOut,
    MediaSlotIn,
    ObservationOut,
    RecordingIn,
    RecordingOut,
    ResultOut,
)
from app.services import evidence_checks, events
from app.services.consent import has_consent
from app.services import media as mediasvc
from app.worker.queue import enqueue_recording

router = APIRouter(tags=["recordings"])
EDITABLE = (RecordingStatus.PENDING, RecordingStatus.UPLOADING)
MAX_OPEN_SLOTS_PER_USER = 20  # stale partial uploads are purged by the worker sweeper after 48 h


def _get_recording(db: Session, user: User, rec_id: uuid.UUID, scope: str = "media") -> RecordingSession:
    rec = db.get(RecordingSession, rec_id)
    if rec is None or not can_access_farm(db, user, db.get(Farm, rec.farm_id), scope):  # type: ignore[arg-type]
        raise HTTPException(404, "recording_not_found")
    # Insurers review evidence attached to insurance cases. A general media grant must not expose
    # health-purpose recordings or recordings from cases outside the insurance grant.
    if user.role == Role.insurer and (
        rec.purpose.value != "insurance" or rec.insurance_case_id is None
        or not can_access_farm(db, user, db.get(Farm, rec.farm_id), "insurance")  # type: ignore[arg-type]
    ):
        raise HTTPException(404, "recording_not_found")
    return rec


def _get_asset_for_upload(db: Session, user: User, asset_id: uuid.UUID) -> MediaAsset:
    asset = db.get(MediaAsset, asset_id)
    if asset is None or asset.uploaded_by_id != user.id:
        raise HTTPException(404, "media_not_found")
    # Re-check farm access on every chunk/complete: a revoked grant must stop an in-progress staff upload.
    farm = db.get(Farm, asset.farm_id)
    if farm is None or not can_access_farm(db, user, farm, "write" if user.role == Role.farmer else "health_write"):
        raise HTTPException(404, "media_not_found")
    return asset


DECIDED_CASE = (CaseStatus.verified, CaseStatus.not_verified, CaseStatus.closed)


def recording_out(db: Session, rec: RecordingSession, user: User) -> RecordingOut:
    out = RecordingOut.model_validate(rec)
    out.media = [media_out(m, user) for m in rec.media if m.deleted_at is None]
    latest_job = rec.jobs[-1].id if rec.jobs else None  # show the newest run; older runs stay stored
    out.results = [ResultOut.model_validate(r) for r in rec.results
                   if r.processing_job_id in (latest_job, None)]
    out.jobs = [JobOut.model_validate(j) for j in rec.jobs]
    latest = rec.jobs[-1] if rec.jobs else None
    out.retry_allowed = bool(user.role == Role.farmer and rec.created_by_id == user.id
                             and rec.status == RecordingStatus.FAILED
                             and rec.status_detail == "processing_error_after_retries"
                             and latest and latest.status == "failed")
    animal = db.get(Animal, rec.animal_id)
    out.animal_name = animal.name or animal.local_id
    if rec.observation_id and can_access_farm(db, user, db.get(Farm, rec.farm_id), "health"):
        from app.api.animals import _obs_out

        o = db.get(HealthObservation, rec.observation_id)
        out.observation = _obs_out(db, o) if o else None
    else:
        out.results = [r for r in out.results if r.module != "triage"]
    return out


@router.post("/recordings", response_model=RecordingOut, status_code=201)
def create_recording(body: RecordingIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if user.role not in (Role.farmer, Role.vet):
        raise HTTPException(403, "role_cannot_record")
    animal = get_animal_or_404(db, user, body.animal_id, "write" if user.role == Role.farmer else "health_write")
    if not body.consent_storage:
        raise HTTPException(422, "consent_storage_required")
    if animal.status != AnimalStatus.active and body.purpose.value != "insurance":
        raise HTTPException(422, "animal_not_active")
    if body.client_ref:
        existing = db.execute(sa.select(RecordingSession).where(
            RecordingSession.client_ref == body.client_ref, RecordingSession.created_by_id == user.id)).scalar()
        if existing:
            if (existing.animal_id != animal.id or existing.purpose != body.purpose
                    or existing.insurance_case_id != body.insurance_case_id):
                raise HTTPException(409, "client_ref_reused_for_different_recording")
            return recording_out(db, existing, user)  # retry of a create whose response was lost
    if body.observation_id:
        o = db.get(HealthObservation, body.observation_id)
        if o is None or o.animal_id != animal.id:
            raise HTTPException(422, "observation_must_belong_to_animal")
    if body.insurance_case_id:
        c = db.get(InsuranceCase, body.insurance_case_id)
        if c is None or c.animal_id != animal.id:
            raise HTTPException(422, "case_must_belong_to_animal")
        if c.status in DECIDED_CASE:
            raise HTTPException(409, "case_already_decided")
    fields = body.model_dump(exclude={"animal_id"})
    rec = RecordingSession(animal_id=animal.id, farm_id=animal.farm_id, created_by_id=user.id, **fields)
    db.add(rec)
    db.flush()
    audit.record(db, action="recording.create", entity_type="recording", entity_id=rec.id, actor=user,
                 farm_id=animal.farm_id, details={"purpose": body.purpose.value, "consent_research": fields["consent_research"]})
    db.commit()
    db.refresh(rec)
    return recording_out(db, rec, user)


@router.get("/recordings", response_model=list[RecordingOut])
def list_recordings(animal_id: uuid.UUID | None = None, status: RecordingStatus | None = None,
                    limit: int = Query(50, ge=1, le=200), user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    q = sa.select(RecordingSession).where(RecordingSession.farm_id.in_(accessible_farm_ids_query(user, "media")))
    if user.role == Role.insurer:
        q = q.where(RecordingSession.purpose == RecordingPurpose.insurance, RecordingSession.insurance_case_id.is_not(None),
                    RecordingSession.farm_id.in_(accessible_farm_ids_query(user, "insurance")))
    if animal_id:
        q = q.where(RecordingSession.animal_id == animal_id)
    if status:
        q = q.where(RecordingSession.status == status)
    recs = db.execute(q.order_by(RecordingSession.created_at.desc()).limit(limit)).scalars().all()
    return [recording_out(db, r, user) for r in recs]


@router.get("/recordings/{rec_id}", response_model=RecordingOut)
def get_recording(rec_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return recording_out(db, _get_recording(db, user, rec_id), user)


@router.post("/recordings/{rec_id}/media", response_model=MediaOut, status_code=201)
def create_media_slot(rec_id: uuid.UUID, body: MediaSlotIn, user: User = Depends(get_current_user),
                      db: Session = Depends(get_db)):
    s = get_settings()
    rec = _get_recording(db, user, rec_id)
    if rec.created_by_id != user.id:
        raise HTTPException(404, "recording_not_found")
    if rec.status not in EDITABLE:
        raise HTTPException(409, "recording_already_submitted")
    if body.client_file_ref is not None:
        existing = db.execute(sa.select(MediaAsset).where(
            MediaAsset.recording_id == rec.id, MediaAsset.client_file_ref == body.client_file_ref)).scalar_one_or_none()
        if existing:
            if (existing.kind != body.kind or existing.declared_mime != body.mime_type.split(";")[0].strip().lower()
                    or existing.declared_size != body.size_bytes):
                raise HTTPException(409, "client_file_ref_reused_for_different_media")
            return media_out(existing, user)
    if len([m for m in rec.media if m.deleted_at is None]) >= 8:
        raise HTTPException(422, "too_many_files")
    open_slots = db.execute(sa.select(sa.func.count(MediaAsset.id)).where(
        MediaAsset.uploaded_by_id == user.id,
        MediaAsset.upload_status.in_([UploadStatus.pending, UploadStatus.uploading]))).scalar() or 0
    if open_slots >= MAX_OPEN_SLOTS_PER_USER:
        raise HTTPException(429, "too_many_unfinished_uploads")
    mime = body.mime_type.split(";")[0].strip().lower()
    if body.kind == MediaKind.video:
        if not mime.startswith("video/"):
            raise HTTPException(422, "unsupported_video_type")
        if body.size_bytes > s.max_video_bytes:
            raise HTTPException(413, "video_too_large")
    else:
        if mime not in mediasvc.ALLOWED_IMAGE:
            raise HTTPException(422, "unsupported_image_type")
        if body.size_bytes > s.max_image_bytes:
            raise HTTPException(413, "image_too_large")
    asset_id = uuid.uuid4()
    keep_location = body.latitude is not None and has_consent(db, user.id, ConsentPurpose.location)
    asset = MediaAsset(
        id=asset_id, farm_id=rec.farm_id, animal_id=rec.animal_id, recording_id=rec.id,
        client_file_ref=body.client_file_ref, uploaded_by_id=user.id,
        kind=body.kind, declared_mime=mime, original_filename=(body.filename or "")[:200] or None,
        storage_key=f"objects/{datetime.now(timezone.utc):%Y/%m}/{asset_id}", declared_size=body.size_bytes,
        client_captured_at=body.captured_at, capture_source=body.capture_source,
        evidence_role=body.evidence_role.value if body.evidence_role else None,
        # Capture location is stored only with the uploader's current location consent.
        latitude=round(body.latitude, 3) if keep_location else None,
        longitude=round(body.longitude, 3) if keep_location and body.longitude is not None else None,
    )
    db.add(asset)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        if body.client_file_ref is None:
            raise
        existing = db.execute(sa.select(MediaAsset).where(
            MediaAsset.recording_id == rec.id, MediaAsset.client_file_ref == body.client_file_ref)).scalar_one_or_none()
        if existing is None:
            raise
        if (existing.kind != body.kind or existing.declared_mime != mime or existing.declared_size != body.size_bytes):
            raise HTTPException(409, "client_file_ref_reused_for_different_media")
        return media_out(existing, user)
    db.refresh(asset)
    return media_out(asset, user)


@router.put("/media/{asset_id}/chunk", response_model=MediaOut)
async def upload_chunk(asset_id: uuid.UUID, request: Request, offset: int = Query(ge=0),
                       user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    s = get_settings()
    _get_asset_for_upload(db, user, asset_id)
    buf = bytearray()
    async for part in request.stream():  # never buffer more than one chunk's worth
        buf.extend(part)
        if len(buf) > s.upload_chunk_max_bytes:
            raise HTTPException(413, "chunk_size_invalid")
    data = bytes(buf)
    if len(data) == 0:
        raise HTTPException(413, "chunk_size_invalid")
    asset = db.get(MediaAsset, asset_id, with_for_update=True)  # serialise with /complete
    if asset.upload_status in (UploadStatus.stored, UploadStatus.rejected):
        raise HTTPException(409, f"upload_{asset.upload_status.value}")
    if offset + len(data) > asset.declared_size:
        raise HTTPException(413, "exceeds_declared_size")
    storage = get_storage()
    try:
        received = storage.append_part(str(asset.id), offset, data)
    except ValueError:
        raise HTTPException(409, f"offset_mismatch:{storage.part_size(str(asset.id))}")
    except Exception:
        db.rollback()
        raise HTTPException(503, "storage_unavailable_retry")
    asset.bytes_received = received
    asset.upload_status = UploadStatus.uploading
    rec = db.get(RecordingSession, asset.recording_id)
    if rec.status == RecordingStatus.PENDING:
        rec.status = RecordingStatus.UPLOADING
    db.commit()
    return media_out(asset, user)


@router.get("/media/{asset_id}/upload", response_model=MediaOut)
def upload_status(asset_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    asset = _get_asset_for_upload(db, user, asset_id)
    if asset.upload_status in (UploadStatus.pending, UploadStatus.uploading):
        asset.bytes_received = get_storage().part_size(str(asset.id))  # disk is the truth after a crash
        db.commit()
    return media_out(asset, user)


def _reject(db: Session, asset: MediaAsset, reason: str, status_code: int = 422):
    asset.upload_status = UploadStatus.rejected
    asset.rejection_reason = reason
    try:
        get_storage().discard_part(str(asset.id))
    except Exception:
        db.rollback()
        raise HTTPException(503, "storage_unavailable_retry")
    db.commit()
    raise HTTPException(status_code, reason)


def _object_sha256(storage, key: str) -> tuple[str, int]:
    import hashlib

    size = storage.object_size(key) or 0
    h = hashlib.sha256()
    if size:
        for block in storage.iter_range(key, 0, size - 1):
            h.update(block)
    return h.hexdigest(), size


@router.post("/media/{asset_id}/complete", response_model=MediaOut)
def complete_upload(asset_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Accepts the assembled file after a magic-byte check. The API never parses media: duration,
    resolution and decodability are validated by the media sandbox during processing, and a file that
    fails there is marked rejected and its recording FAILED with the reason."""
    _get_asset_for_upload(db, user, asset_id)
    asset = db.get(MediaAsset, asset_id, with_for_update=True)
    if asset.upload_status == UploadStatus.stored:
        return media_out(asset, user)  # idempotent
    if asset.upload_status == UploadStatus.rejected:
        raise HTTPException(409, "upload_rejected")
    storage = get_storage()
    try:
        part_size = storage.part_size(str(asset.id))
        object_exists = storage.exists(asset.storage_key)
    except Exception:
        raise HTTPException(503, "storage_unavailable_retry")
    if part_size == 0 and object_exists:
        # A previous /complete wrote the object but its DB commit failed: finish that attempt.
        try:
            asset.sha256, asset.bytes_received = _object_sha256(storage, asset.storage_key)
        except Exception:
            db.rollback()
            raise HTTPException(503, "storage_unavailable_retry")
        asset.upload_status, asset.stored_at = UploadStatus.stored, datetime.now(timezone.utc)
        db.commit()
        return media_out(asset, user)
    size = part_size
    if size != asset.declared_size:
        raise HTTPException(409, f"incomplete_upload:{size}/{asset.declared_size}")
    try:
        detected = mediasvc.sniff(storage.read_part_head(str(asset.id), 64))  # byte-prefix comparison only
    except Exception:
        db.rollback()
        raise HTTPException(503, "storage_unavailable_retry")
    if detected is None:
        _reject(db, asset, "unrecognised_file_type")
    if detected == "image/heic":
        _reject(db, asset, "heic_not_supported_use_jpeg")
    if asset.kind == MediaKind.video and detected not in mediasvc.ALLOWED_VIDEO:
        _reject(db, asset, "content_is_not_a_supported_video")
    if asset.kind == MediaKind.image and detected not in mediasvc.ALLOWED_IMAGE:
        _reject(db, asset, "content_is_not_a_supported_image")
    asset.detected_mime = detected
    try:
        asset.sha256, stored_size = storage.finalize(str(asset.id), asset.storage_key, detected)
    except Exception:
        db.rollback()
        raise HTTPException(503, "storage_unavailable_retry")
    duplicate = db.execute(sa.select(MediaAsset.id).where(
        MediaAsset.recording_id == asset.recording_id, MediaAsset.id != asset.id,
        MediaAsset.sha256 == asset.sha256, MediaAsset.deleted_at.is_(None),
        MediaAsset.upload_status == UploadStatus.stored)).first()
    if duplicate:
        # Do not retain duplicate evidence within the same recording.
        try:
            storage.delete(asset.storage_key)
        except Exception:
            asset.upload_status = UploadStatus.rejected
            asset.rejection_reason = "duplicate_in_recording"
            asset.deleted_at = datetime.now(timezone.utc)
            db.commit()
            raise HTTPException(503, "storage_unavailable_retry")
        asset.upload_status = UploadStatus.rejected
        asset.rejection_reason = "duplicate_in_recording"
        asset.bytes_received = stored_size
        db.commit()
        raise HTTPException(422, "duplicate_in_recording")
    asset.bytes_received = stored_size
    asset.upload_status = UploadStatus.stored
    asset.stored_at = datetime.now(timezone.utc)
    audit.record(db, action="media.stored", entity_type="media_asset", entity_id=asset.id, actor=user,
                 farm_id=asset.farm_id, details={"sha256": asset.sha256, "bytes": stored_size, "mime": detected})
    db.commit()
    return media_out(asset, user)


@router.post("/recordings/{rec_id}/retry", response_model=RecordingOut)
def retry_recording(rec_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rec = _get_recording(db, user, rec_id)
    if user.role != Role.farmer or rec.created_by_id != user.id:
        raise HTTPException(404, "recording_not_found")
    if rec.status != RecordingStatus.FAILED or rec.status_detail != "processing_error_after_retries":
        raise HTTPException(409, "recording_not_retryable")
    key = f"recording_retry:{user.id}"
    if ratelimit.is_limited(key, 5, 3600):
        raise HTTPException(429, "retry_rate_limited")
    ratelimit.hit(key, 3600)
    latest = db.execute(sa.select(ProcessingJob).where(ProcessingJob.recording_id == rec.id)
                        .order_by(ProcessingJob.created_at.desc())).scalars().first()
    if latest is None or latest.status != "failed":
        raise HTTPException(409, "recording_not_retryable")
    audit.record(db, action="recording.retry", entity_type="recording", entity_id=rec.id, actor=user,
                 farm_id=rec.farm_id, details={"previous_job_id": str(latest.id)})
    enqueue_recording(db, rec)
    db.refresh(rec)
    return recording_out(db, rec, user)


@router.post("/recordings/{rec_id}/submit", response_model=RecordingOut)
def submit_recording(rec_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rec = _get_recording(db, user, rec_id)
    if rec.created_by_id != user.id:
        raise HTTPException(404, "recording_not_found")
    rec = db.get(RecordingSession, rec_id, with_for_update=True)  # two taps on "Send" -> one job
    if rec.status not in EDITABLE:
        return recording_out(db, rec, user)  # idempotent: already submitted
    stored = [m for m in rec.media if m.upload_status == UploadStatus.stored and m.deleted_at is None]
    if not stored:
        raise HTTPException(422, "no_completed_media")
    if any(m.upload_status in (UploadStatus.pending, UploadStatus.uploading) for m in rec.media if m.deleted_at is None):
        raise HTTPException(409, "uploads_still_in_progress")
    rec.submitted_at = datetime.now(timezone.utc)
    if rec.insurance_case_id:
        case = db.get(InsuranceCase, rec.insurance_case_id)
        if case.status in DECIDED_CASE:
            raise HTTPException(409, "case_already_decided")
        for m in stored:
            role = EvidenceRole(m.evidence_role) if m.evidence_role else (
                EvidenceRole.video if m.kind == MediaKind.video else EvidenceRole.other)
            item = EvidenceItem(case_id=case.id, media_asset_id=m.id, role=role, added_by_id=user.id)
            db.add(item)
            db.flush()
            evidence_checks.check_case_reuse(db, item)
        if case.status == CaseStatus.evidence_requested:
            case.status = CaseStatus.under_review
    events.timeline(db, rec.animal_id, event_type="recording_submitted", ref_type="recording", ref_id=rec.id,
                    summary={"purpose": rec.purpose.value, "files": len(stored)}, actor_id=user.id)
    audit.record(db, action="recording.submit", entity_type="recording", entity_id=rec.id, actor=user,
                 farm_id=rec.farm_id, details={"media": [str(m.id) for m in stored]})
    enqueue_recording(db, rec)  # creates the job and sets QUEUED in the same commit
    db.refresh(rec)
    return recording_out(db, rec, user)


@router.delete("/media/{asset_id}", status_code=204)
def delete_media(asset_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Farmer deletes their own media. Files used as insurance evidence are under a retention hold."""
    asset = db.get(MediaAsset, asset_id)
    if asset is None or not can_access_farm(db, user, db.get(Farm, asset.farm_id), "write"):
        raise HTTPException(404, "media_not_found")
    if db.execute(sa.select(EvidenceItem.id).where(EvidenceItem.media_asset_id == asset.id)).first():
        raise HTTPException(409, "retained_as_insurance_evidence")
    rec = db.get(RecordingSession, asset.recording_id) if asset.recording_id else None
    if rec and rec.status in (RecordingStatus.QUEUED, RecordingStatus.PROCESSING, RecordingStatus.RETRYABLE):
        raise HTTPException(409, "recording_is_being_processed")
    asset.deleted_at = datetime.now(timezone.utc)
    audit.record(db, action="media.delete", entity_type="media_asset", entity_id=asset.id, actor=user,
                 farm_id=asset.farm_id, details={"sha256": asset.sha256})
    db.commit()
    # Bytes are removed only after the deletion is durably recorded; if this fails, the worker's sweeper
    # retries (media_assets.purged_at stays NULL until every object is gone).
    from app.services.storage_ops import purge_asset

    purge_asset(db, asset)
