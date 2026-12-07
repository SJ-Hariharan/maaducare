"""Serialisation helpers that need request context (signed media URLs, derived counts)."""
from __future__ import annotations

import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.core.security import sign_media_url
from app.core.storage import get_storage
from app.models import Animal, EvidenceFlag, Farm, MediaAsset, TriageAssessment, User
from app.models.enums import FlagStatus, MediaKind, Role, UploadStatus
from app.schemas.common import AnimalOut, MediaOut


def media_out(asset: MediaAsset, user: User) -> MediaOut:
    out = MediaOut.model_validate(asset)
    if asset.upload_status == UploadStatus.stored and asset.deleted_at is None:
        out.url = sign_media_url(asset.id, user.id, "original")
        if asset.derived is not None:  # recorded by the worker: no storage round trip per asset
            has_thumb, has_preview = "thumb" in asset.derived, "preview" in asset.derived
        else:  # rows processed before the column existed
            st = get_storage()
            has_thumb = st.exists(f"derived/{asset.id}/thumb.jpg")
            has_preview = asset.kind == MediaKind.video and st.exists(f"derived/{asset.id}/preview.mp4")
        if has_thumb:
            out.thumb_url = sign_media_url(asset.id, user.id, "thumb")
        if asset.kind == MediaKind.video and has_preview:
            out.preview_url = sign_media_url(asset.id, user.id, "preview")
    return out


def animal_out(db: Session, animal: Animal, user: User, include_health: bool = True) -> AnimalOut:
    out = AnimalOut.model_validate(animal)
    if animal.profile_media_id:
        asset = db.get(MediaAsset, animal.profile_media_id)
        if asset and asset.deleted_at is None:
            m = media_out(asset, user)
            out.profile_photo_url = m.thumb_url or m.url
    if include_health:
        out.latest_triage_level = db.execute(
            sa.select(TriageAssessment.level).where(TriageAssessment.animal_id == animal.id)
            .order_by(TriageAssessment.created_at.desc()).limit(1)
        ).scalar()
    from app.core.deps import can_access_farm  # local import: deps imports models only

    farm = db.get(Farm, animal.farm_id)
    # Evidence flags are insurance-review data: the owner and insurance-scoped reviewers see the count; a vet or
    # co-op with only profile/health access does not learn that the animal has open flags.
    if bool(farm) and (user.role == Role.farmer or can_access_farm(db, user, farm, "insurance")):
        out.open_flag_count = db.execute(
            sa.select(sa.func.count(EvidenceFlag.id)).where(EvidenceFlag.animal_id == animal.id,
                                                            EvidenceFlag.status == FlagStatus.open)
        ).scalar() or 0
    out.viewer_can_add_health = bool(farm) and can_access_farm(
        db, user, farm, "write" if user.role == Role.farmer else "health_write")
    return out
