"""Private media delivery via short-lived HMAC-signed URLs (no public bucket, no presigned bucket URLs).

Bytes are streamed through the API after the signature AND the caller's current farm access are checked,
so a revoked grant or deactivated account stops access immediately. Single byte ranges are supported
(Safari requires them for video playback).
"""
from __future__ import annotations

import re
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response, StreamingResponse
from sqlalchemy.orm import Session

from app.core import audit
from app.core.db import get_db
from app.core.deps import can_access_farm
from app.core.security import verify_media_signature
from app.core.storage import get_storage
from app.models import Farm, MediaAsset, User
from app.models.enums import Role

router = APIRouter(tags=["media"])

VARIANTS = {
    "original": None,
    "preview": ("derived/{id}/preview.mp4", "video/mp4"),
    "thumb": ("derived/{id}/thumb.jpg", "image/jpeg"),
}
_RANGE = re.compile(r"^bytes=(\d*)-(\d*)$")


def _parse_range(header: str | None, size: int) -> tuple[int, int] | None:
    if not header:
        return None
    m = _RANGE.match(header.strip())
    if not m or (m.group(1) == "" and m.group(2) == ""):
        raise HTTPException(416, "invalid_range")
    if m.group(1) == "":  # suffix range: last N bytes
        n = int(m.group(2))
        if n == 0:
            raise HTTPException(416, "invalid_range")
        return max(size - n, 0), size - 1
    start = int(m.group(1))
    end = int(m.group(2)) if m.group(2) else size - 1
    if start >= size or end < start:
        raise HTTPException(416, "invalid_range")
    return start, min(end, size - 1)


@router.get("/media/{asset_id}/content")
def media_content(asset_id: uuid.UUID, u: uuid.UUID, exp: int, v: str, sig: str, request: Request,
                  db: Session = Depends(get_db)):
    if v not in VARIANTS or not verify_media_signature(str(asset_id), str(u), exp, v, sig):
        raise HTTPException(403, "invalid_or_expired_link")
    asset = db.get(MediaAsset, asset_id)
    user = db.get(User, u)
    if asset is None or asset.deleted_at is not None or user is None or not user.is_active:
        raise HTTPException(404, "media_not_found")
    # Re-check authorisation: a revoked grant invalidates links immediately.
    if not can_access_farm(db, user, db.get(Farm, asset.farm_id), "media"):
        raise HTTPException(404, "media_not_found")
    storage = get_storage()
    if VARIANTS[v] is None:
        key, mime = asset.storage_key, asset.detected_mime or "application/octet-stream"
    else:
        key, mime = VARIANTS[v][0].format(id=asset.id), VARIANTS[v][1]
    size = storage.object_size(key)
    if size is None:
        raise HTTPException(404, "media_variant_not_available")
    rng_header = request.headers.get("range")
    # One audit event per read: video players issue many range requests, so only the first (from byte 0) counts.
    if user.role == Role.platform_admin and (not rng_header or rng_header.strip().startswith("bytes=0-")):
        audit.record_separately(action="admin.media_read", entity_type="media_asset", entity_id=asset.id,
                                actor_id=user.id, actor_role=user.role.value, farm_id=asset.farm_id,
                                details={"variant": v})
    headers = {"Cache-Control": "private, max-age=300", "X-Content-Type-Options": "nosniff",
               "Content-Disposition": "inline", "Accept-Ranges": "bytes"}
    if size == 0:
        return Response(b"", media_type=mime, headers=headers)
    rng = _parse_range(rng_header, size)
    if rng is None:
        headers["Content-Length"] = str(size)
        return StreamingResponse(storage.iter_range(key, 0, size - 1), media_type=mime, headers=headers)
    start, end = rng
    headers.update({"Content-Range": f"bytes {start}-{end}/{size}", "Content-Length": str(end - start + 1)})
    return StreamingResponse(storage.iter_range(key, start, end), status_code=206, media_type=mime, headers=headers)
