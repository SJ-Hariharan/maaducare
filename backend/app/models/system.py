"""Weather, environmental alerts, notifications, audit chain (owners: Member 3 / Member 2)."""
from __future__ import annotations

import uuid
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, IdMixin, utcnow
from app.models.enums import RiskLevel, enum_col


class WeatherObservation(IdMixin, Base):
    __tablename__ = "weather_observations"
    farm_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("farms.id", ondelete="CASCADE"), index=True)
    provider: Mapped[str] = mapped_column(sa.String(30))  # open-meteo | demo
    is_demo: Mapped[bool] = mapped_column(default=False)
    latitude: Mapped[float]
    longitude: Mapped[float]
    observed_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True))  # provider's "current" timestamp
    fetched_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), default=utcnow)
    temperature_c: Mapped[float]
    relative_humidity: Mapped[float]
    forecast: Mapped[list] = mapped_column(sa.JSON, default=list)  # [{time, temperature_c, relative_humidity}]
    attribution: Mapped[str] = mapped_column(sa.String(200))


class EnvironmentalAlert(IdMixin, Base):
    __tablename__ = "environmental_alerts"
    farm_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("farms.id", ondelete="CASCADE"), index=True)
    weather_observation_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("weather_observations.id", ondelete="CASCADE")
    )
    species_group: Mapped[str] = mapped_column(sa.String(30))  # crossbred_cattle | indigenous_cattle | buffalo
    current_thi: Mapped[float]
    current_level: Mapped[RiskLevel] = mapped_column(enum_col(RiskLevel, "risk_level"))
    peak_thi: Mapped[float]
    peak_level: Mapped[RiskLevel] = mapped_column(enum_col(RiskLevel, "peak_risk_level"))
    peak_time: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    threshold_set: Mapped[str] = mapped_column(sa.String(60))
    reasons: Mapped[list] = mapped_column(sa.JSON, default=list)
    actions: Mapped[list] = mapped_column(sa.JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), default=utcnow, index=True)


class Notification(IdMixin, Base):
    __tablename__ = "notifications"
    __table_args__ = (sa.Index("ix_notifications_user_created", "user_id", "created_at"),)
    user_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("users.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(sa.String(40))
    title: Mapped[str] = mapped_column(sa.String(200))  # i18n key
    params: Mapped[dict] = mapped_column(sa.JSON, default=dict)
    link: Mapped[str | None] = mapped_column(sa.String(255))
    read_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), default=utcnow)


class AuditEvent(Base):
    """Append-only, hash-linked audit log. Detects edits/deletions of rows; does not prevent a DB superuser
    from rewriting the whole chain (see docs/SECURITY_AND_PRIVACY.md)."""

    __tablename__ = "audit_events"
    seq: Mapped[int] = mapped_column(sa.BigInteger().with_variant(sa.Integer, "sqlite"), primary_key=True, autoincrement=True)
    occurred_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), default=utcnow, index=True)
    # No foreign keys on purpose: they are part of the hashed content, and an ON DELETE SET NULL would
    # silently rewrite history and break chain verification.
    actor_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid)
    actor_role: Mapped[str | None] = mapped_column(sa.String(20))
    action: Mapped[str] = mapped_column(sa.String(60), index=True)
    entity_type: Mapped[str] = mapped_column(sa.String(40))
    entity_id: Mapped[str | None] = mapped_column(sa.String(40), index=True)
    farm_id: Mapped[uuid.UUID | None] = mapped_column(sa.Uuid, index=True)
    details: Mapped[dict] = mapped_column(sa.JSON, default=dict)
    prev_hash: Mapped[str] = mapped_column(sa.String(64))
    hash: Mapped[str] = mapped_column(sa.String(64), unique=True)
