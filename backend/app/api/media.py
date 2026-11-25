"""Private media delivery via short-lived HMAC-signed URLs (no public bucket, no directory listing)."""
from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.deps import can_access_farm
from app.core.security import verify_media_signature
from app.core.storage import get_storage
from app.models import Farm, MediaAsset, User

router = APIRouter(tags=["media"])

VARIANTS = {
    "original": None,
    "preview": ("derived/{id}/preview.mp4", "video/mp4"),
    "thumb": ("derived/{id}/thumb.jpg", "image/jpeg"),
}


@router.get("/media/{asset_id}/content")
def media_content(asset_id: uuid.UUID, u: uuid.UUID, exp: int, v: str, sig: str, db: Session = Depends(get_db)):
    if v not in VARIANTS or not verify_media_signature(str(asset_id), str(u), exp, v, sig):
        raise HTTPException(403, "invalid_or_expired_link")
    asset = db.get(MediaAsset, asset_id)
    user = db.get(User, u)
    if asset is None or asset.deleted_at is not None or user is None or not user.is_active:
        raise HTTPException(404, "media_not_found")
    # Re-check authorisation: a revoked grant invalidates links immediately.
    if not can_access_farm(db, user, db.get(Farm, asset.farm_id), "media") and asset.uploaded_by_id != user.id:
        raise HTTPException(404, "media_not_found")
    storage = get_storage()
    if VARIANTS[v] is None:
        key, mime = asset.storage_key, asset.detected_mime or asset.declared_mime
    else:
        key, mime = VARIANTS[v][0].format(id=asset.id), VARIANTS[v][1]
    if not storage.exists(key):
        raise HTTPException(404, "media_variant_not_available")
    return FileResponse(storage.local_path(key), media_type=mime,
                        headers={"Cache-Control": "private, max-age=300", "X-Content-Type-Options": "nosniff",
                                 "Content-Disposition": "inline"})
