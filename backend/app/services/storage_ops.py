"""Keeping database rows and stored objects consistent.

* ``purge_asset``: delete an asset's original and derived objects after its deletion has been committed;
  ``purged_at`` is set only when every object is gone, so a failed purge is retried (``purge_deleted``,
  run by the worker sweeper every minute).
* ``reconcile``: read-only comparison of the database with the bucket/directory — used after a restore
  and on a schedule (``python -m app.cli storage-reconcile``). It reports; it never deletes.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.core.storage import get_storage
from app.models import MediaAsset
from app.models.enums import UploadStatus

log = logging.getLogger(__name__)
DERIVED = ("thumb.jpg", "preview.mp4")


def purge_asset(db: Session, asset: MediaAsset) -> bool:
    storage = get_storage()
    try:
        storage.delete(asset.storage_key)
        storage.discard_part(str(asset.id))
        storage.delete_prefix(f"derived/{asset.id}/")
        gone = not storage.exists(asset.storage_key) and not any(
            storage.exists(f"derived/{asset.id}/{d}") for d in DERIVED)
    except Exception as e:
        log.warning("purge of asset %s failed (%s); will retry", asset.id, e.__class__.__name__)
        return False
    if gone:
        asset.purged_at = datetime.now(timezone.utc)
        db.commit()
    return gone


def purge_deleted(db: Session, limit: int = 200) -> int:
    rows = db.execute(sa.select(MediaAsset).where(MediaAsset.deleted_at.is_not(None), MediaAsset.purged_at.is_(None))
                      .limit(limit)).scalars().all()
    return sum(1 for a in rows if purge_asset(db, a))


def reconcile(db: Session, stale_incoming_hours: int = 72) -> dict:
    storage = get_storage()
    assets = db.execute(sa.select(MediaAsset.id, MediaAsset.storage_key, MediaAsset.upload_status,
                                  MediaAsset.deleted_at, MediaAsset.purged_at, MediaAsset.kind,
                                  MediaAsset.updated_at)).all()
    live_keys, live_ids, all_ids = {}, set(), set()
    for a in assets:
        all_ids.add(str(a.id))
        if a.upload_status == UploadStatus.stored and a.deleted_at is None:
            live_keys[a.storage_key] = str(a.id)
            live_ids.add(str(a.id))
    objects = set(storage.list_keys("objects/"))
    derived = set(storage.list_keys("derived/"))
    missing_originals = sorted(live_keys[k] for k in live_keys if k not in objects)
    orphan_objects = sorted(k for k in objects if k not in live_keys)
    orphan_derived = sorted(k for k in derived if k.split("/")[1] not in live_ids)
    missing_thumbs = sorted(i for i in live_ids if f"derived/{i}/thumb.jpg" not in derived)
    pending_purge = sorted(str(a.id) for a in assets if a.deleted_at is not None and a.purged_at is None)
    cutoff = datetime.now(timezone.utc) - timedelta(hours=stale_incoming_hours)
    stale_incoming = [k for k in storage.list_keys("incoming/")
                      if (k.split("/")[1].split(".")[0] not in all_ids)]
    return {
        "assets_live": len(live_ids),
        "objects": len(objects),
        "derived_objects": len(derived),
        "missing_originals": missing_originals,  # DB says stored, object absent → restore problem
        "orphan_objects": orphan_objects,  # object without a live row (deleted rows, or restored DB older than media)
        "orphan_derived": orphan_derived,
        "live_without_thumbnail": len(missing_thumbs),  # e.g. not processed yet, or processing failed
        "pending_purge": pending_purge,
        "incoming_without_row": stale_incoming,
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "stale_cutoff": cutoff.isoformat(),
        "consistent": not missing_originals,
    }
