"""Data-principal requests (access, correction, erasure, grievance, consent questions) and legal holds.

The legal deadlines, the identity checks applied by staff, and which holds are lawful are decisions for the
operating organisation and its counsel (docs/PRIVACY_OPERATIONS.md). This module only makes the work
trackable and auditable.
"""
from __future__ import annotations

import enum
import uuid
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, IdMixin, TimestampMixin
from app.models.enums import enum_col


class PrivacyRequestKind(str, enum.Enum):
    access = "access"  # a copy / summary of my data
    correction = "correction"
    erasure = "erasure"
    grievance = "grievance"  # complaint about how data was handled
    consent = "consent"  # question about consent / withdrawal
    other = "other"


class PrivacyRequestStatus(str, enum.Enum):
    received = "received"
    in_progress = "in_progress"
    waiting_for_requester = "waiting_for_requester"  # e.g. identity check, clarification
    on_hold = "on_hold"  # legal hold prevents completing (e.g. open insurance claim)
    completed = "completed"
    rejected = "rejected"  # reason must be recorded and shown to the requester


OPEN_STATUSES = (PrivacyRequestStatus.received, PrivacyRequestStatus.in_progress,
                 PrivacyRequestStatus.waiting_for_requester, PrivacyRequestStatus.on_hold)


class PrivacyRequest(IdMixin, TimestampMixin, Base):
    __tablename__ = "privacy_requests"
    # The requester row is anonymised, never deleted, so this FK stays valid after erasure.
    user_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    kind: Mapped[PrivacyRequestKind] = mapped_column(enum_col(PrivacyRequestKind, "privacy_request_kind"))
    status: Mapped[PrivacyRequestStatus] = mapped_column(
        enum_col(PrivacyRequestStatus, "privacy_request_status"), default=PrivacyRequestStatus.received, index=True)
    details: Mapped[str | None] = mapped_column(sa.Text)  # requester's own words (cleared on erasure)
    response_note: Mapped[str | None] = mapped_column(sa.Text)  # shown to the requester
    due_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True))
    handled_by_id: Mapped[uuid.UUID | None] = mapped_column(sa.ForeignKey("users.id"))
    completed_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    erasure_report: Mapped[dict | None] = mapped_column(sa.JSON)  # counts only, no personal data


class LegalHoldScope(str, enum.Enum):
    user = "user"
    farm = "farm"
    animal = "animal"
    insurance_case = "insurance_case"


class LegalHold(IdMixin, Base):
    """Prevents erasure of the scoped records until released. Reason text must not contain personal data."""

    __tablename__ = "legal_holds"
    scope: Mapped[LegalHoldScope] = mapped_column(enum_col(LegalHoldScope, "legal_hold_scope"))
    scope_id: Mapped[uuid.UUID] = mapped_column(sa.Uuid, index=True)
    reason: Mapped[str] = mapped_column(sa.String(300))
    reference: Mapped[str | None] = mapped_column(sa.String(120))  # e.g. counsel / claim reference
    created_by_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.func.now())
    released_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    released_by_id: Mapped[uuid.UUID | None] = mapped_column(sa.ForeignKey("users.id"))
