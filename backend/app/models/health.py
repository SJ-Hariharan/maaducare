"""Health observations, triage, veterinary records, body-condition scores (owner: Member 2)."""
from __future__ import annotations

import uuid
from datetime import date, datetime

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, IdMixin, utcnow
from app.models.enums import TriageLevel, enum_col


class HealthObservation(IdMixin, Base):
    """Farmer- or vet-reported observations. Every field is optional; 'unknown' differs from 'normal'."""

    __tablename__ = "health_observations"
    animal_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("animals.id", ondelete="CASCADE"), index=True)
    recorded_by_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("users.id"))
    observed_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), default=utcnow)
    appetite: Mapped[str | None] = mapped_column(sa.String(20))  # normal | reduced | not_eating
    milk_yield_change: Mapped[str | None] = mapped_column(sa.String(20))  # none | slight_drop | sharp_drop | not_milking
    behaviour: Mapped[str | None] = mapped_column(sa.String(20))  # normal | dull | restless | down_unable_to_rise
    udder_swelling: Mapped[str | None] = mapped_column(sa.String(20))  # none | one_quarter | multiple | hard_hot_painful
    milk_appearance: Mapped[str | None] = mapped_column(sa.String(20))  # normal | clots_flakes | watery | blood | pus
    gait: Mapped[str | None] = mapped_column(sa.String(20))  # normal | uneven | limping | severe_limp | cannot_walk
    wounds: Mapped[str | None] = mapped_column(sa.String(20))  # none | minor | deep_or_bleeding
    discharge: Mapped[str | None] = mapped_column(sa.String(20))  # none | nasal | eye | vaginal | foul_smelling
    skin_coat: Mapped[str | None] = mapped_column(sa.String(20))  # normal | lumps_nodules | hair_loss | ticks
    breathing: Mapped[str | None] = mapped_column(sa.String(20))  # normal | fast | laboured
    temperature_c: Mapped[float | None]
    notes: Mapped[str | None] = mapped_column(sa.Text)
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), default=utcnow)


class TriageAssessment(IdMixin, Base):
    __tablename__ = "triage_assessments"
    observation_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("health_observations.id", ondelete="CASCADE"), unique=True
    )
    animal_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("animals.id", ondelete="CASCADE"), index=True)
    level: Mapped[TriageLevel] = mapped_column(enum_col(TriageLevel, "triage_level"))
    engine_version: Mapped[str] = mapped_column(sa.String(20))
    fired_rules: Mapped[list] = mapped_column(sa.JSON, default=list)  # [{id, level, reason_key, inputs}]
    inputs_used: Mapped[dict] = mapped_column(sa.JSON, default=dict)
    recommendations: Mapped[list] = mapped_column(sa.JSON, default=list)
    limitations: Mapped[list] = mapped_column(sa.JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), default=utcnow)


class VeterinaryRecord(IdMixin, Base):
    __tablename__ = "veterinary_records"
    animal_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("animals.id", ondelete="CASCADE"), index=True)
    recorded_by_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("users.id"))
    visit_date: Mapped[date]
    vet_name: Mapped[str | None] = mapped_column(sa.String(120))
    findings: Mapped[str | None] = mapped_column(sa.Text)  # written by the vet; the platform never generates these
    treatment: Mapped[str | None] = mapped_column(sa.Text)
    follow_up_date: Mapped[date | None]
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), default=utcnow)


class BodyConditionScore(IdMixin, Base):
    __tablename__ = "body_condition_scores"
    __table_args__ = (sa.CheckConstraint("score >= 1 AND score <= 5", name="score_range"),)
    animal_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("animals.id", ondelete="CASCADE"), index=True)
    score: Mapped[float]  # 1–5 scale, 0.25 steps, manual assessment
    assessed_by_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("users.id"))
    assessor_role: Mapped[str] = mapped_column(sa.String(20))
    assessed_on: Mapped[date]
    note: Mapped[str | None] = mapped_column(sa.Text)
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), default=utcnow)
