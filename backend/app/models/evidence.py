"""Insurance cases, evidence items, anomaly flags, review actions (owner: Member 2)."""
from __future__ import annotations

import uuid
from datetime import date, datetime

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base, IdMixin, TimestampMixin, utcnow
from app.models.enums import (
    CaseStatus,
    CaseType,
    Decision,
    EvidenceRole,
    FlagSeverity,
    FlagStatus,
    FlagType,
    ReviewActionKind,
    enum_col,
)


class InsuranceCase(IdMixin, TimestampMixin, Base):
    __tablename__ = "insurance_cases"
    animal_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("animals.id", ondelete="RESTRICT"), index=True)
    farm_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("farms.id", ondelete="RESTRICT"), index=True)
    policy_id: Mapped[uuid.UUID | None] = mapped_column(sa.ForeignKey("insurance_policies.id", ondelete="SET NULL"))
    case_type: Mapped[CaseType] = mapped_column(enum_col(CaseType, "case_type"))
    status: Mapped[CaseStatus] = mapped_column(enum_col(CaseStatus, "case_status"), default=CaseStatus.open, index=True)
    reference: Mapped[str] = mapped_column(sa.String(30), unique=True)
    incident_date: Mapped[date | None]
    description: Mapped[str | None] = mapped_column(sa.Text)
    opened_by_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("users.id"))
    assigned_reviewer_id: Mapped[uuid.UUID | None] = mapped_column(sa.ForeignKey("users.id"))
    decision: Mapped[Decision | None] = mapped_column(enum_col(Decision, "case_decision"))
    decided_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))

    evidence: Mapped[list["EvidenceItem"]] = relationship(back_populates="case", order_by="EvidenceItem.added_at")


class EvidenceItem(IdMixin, Base):
    __tablename__ = "evidence_items"
    __table_args__ = (sa.UniqueConstraint("case_id", "media_asset_id"),)
    case_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("insurance_cases.id", ondelete="RESTRICT"), index=True)
    media_asset_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("media_assets.id", ondelete="RESTRICT"), index=True)
    role: Mapped[EvidenceRole] = mapped_column(enum_col(EvidenceRole, "evidence_role"))
    added_by_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("users.id"))
    added_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), default=utcnow)
    note: Mapped[str | None] = mapped_column(sa.Text)

    case: Mapped[InsuranceCase] = relationship(back_populates="evidence")


class EvidenceFlag(IdMixin, Base):
    """An anomaly needing human review. A flag is never proof of fraud and never auto-rejects a case."""

    __tablename__ = "evidence_flags"
    __table_args__ = (sa.Index("ix_evidence_flags_dedupe", "flag_type", "media_asset_id", "related_key"),)
    flag_type: Mapped[FlagType] = mapped_column(enum_col(FlagType, "flag_type"))
    severity: Mapped[FlagSeverity] = mapped_column(enum_col(FlagSeverity, "flag_severity"))
    status: Mapped[FlagStatus] = mapped_column(enum_col(FlagStatus, "flag_status"), default=FlagStatus.open, index=True)
    farm_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("farms.id", ondelete="CASCADE"), index=True)
    animal_id: Mapped[uuid.UUID | None] = mapped_column(sa.ForeignKey("animals.id", ondelete="CASCADE"), index=True)
    case_id: Mapped[uuid.UUID | None] = mapped_column(sa.ForeignKey("insurance_cases.id", ondelete="CASCADE"), index=True)
    media_asset_id: Mapped[uuid.UUID | None] = mapped_column(sa.ForeignKey("media_assets.id", ondelete="CASCADE"))
    related_key: Mapped[str | None] = mapped_column(sa.String(80))  # e.g. other asset id / identifier value (dedupe)
    explanation: Mapped[str] = mapped_column(sa.Text)
    details: Mapped[dict] = mapped_column(sa.JSON, default=dict)
    resolved_by_id: Mapped[uuid.UUID | None] = mapped_column(sa.ForeignKey("users.id"))
    resolution_note: Mapped[str | None] = mapped_column(sa.Text)
    resolved_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), default=utcnow)


class ReviewAction(IdMixin, Base):
    """Append-only reviewer activity on a case (comments, evidence requests, decisions)."""

    __tablename__ = "review_actions"
    case_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("insurance_cases.id", ondelete="RESTRICT"), index=True)
    actor_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("users.id"))
    kind: Mapped[ReviewActionKind] = mapped_column(enum_col(ReviewActionKind, "review_action_kind"))
    decision: Mapped[Decision | None] = mapped_column(enum_col(Decision, "review_decision"))
    requested_roles: Mapped[list | None] = mapped_column(sa.JSON)  # evidence roles requested from the farmer
    note: Mapped[str | None] = mapped_column(sa.Text)
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), default=utcnow)
