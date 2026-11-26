"""Consent lookups. Consent rows are append-only; the newest row per (user, purpose) is authoritative."""
from __future__ import annotations

import uuid

import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.models import Consent
from app.models.enums import ConsentPurpose


def has_consent(db: Session, user_id: uuid.UUID, purpose: ConsentPurpose) -> bool:
    row = db.execute(
        sa.select(Consent.granted).where(Consent.user_id == user_id, Consent.purpose == purpose)
        .order_by(Consent.created_at.desc(), Consent.id.desc()).limit(1)
    ).first()
    return bool(row and row[0])
