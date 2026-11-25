"""Animals, identifiers, ownership, insurance policies, timeline (owner: Member 2)."""
from __future__ import annotations

import uuid
from datetime import date, datetime

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base, IdMixin, TimestampMixin, utcnow
from app.models.enums import (
    AnimalStatus,
    IdentifierKind,
    IdentifierSource,
    Sex,
    Species,
    VerificationStatus,
    enum_col,
)


class Animal(IdMixin, TimestampMixin, Base):
    __tablename__ = "animals"
    __table_args__ = (sa.UniqueConstraint("farm_id", "local_id", name="uq_animals_farm_local_id"),)
    farm_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("farms.id", ondelete="RESTRICT"), index=True)
    local_id: Mapped[str] = mapped_column(sa.String(40))  # farmer-visible short ID, e.g. "A3"
    name: Mapped[str | None] = mapped_column(sa.String(80))
    species: Mapped[Species] = mapped_column(enum_col(Species, "species"))
    breed: Mapped[str | None] = mapped_column(sa.String(80))
    sex: Mapped[Sex] = mapped_column(enum_col(Sex, "sex"), default=Sex.female)
    approx_birth_year: Mapped[int | None]
    registration_date: Mapped[date] = mapped_column(sa.Date, default=lambda: utcnow().date())
    status: Mapped[AnimalStatus] = mapped_column(enum_col(AnimalStatus, "animal_status"), default=AnimalStatus.active)
    profile_media_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.ForeignKey("media_assets.id", ondelete="SET NULL", use_alter=True, name="fk_animals_profile_media")
    )
    notes: Mapped[str | None] = mapped_column(sa.Text)
    is_demo: Mapped[bool] = mapped_column(default=False)

    farm: Mapped["Farm"] = relationship(back_populates="animals")  # noqa: F821
    identifiers: Mapped[list["AnimalIdentifier"]] = relationship(
        back_populates="animal", cascade="all, delete-orphan", order_by="AnimalIdentifier.created_at"
    )


class AnimalIdentifier(IdMixin, Base):
    """Ear-tag / Pashu Aadhaar numbers as *recorded* — never auto-verified against a government system."""

    __tablename__ = "animal_identifiers"
    __table_args__ = (sa.Index("ix_animal_identifiers_kind_value", "kind", "value"),)
    animal_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("animals.id", ondelete="CASCADE"), index=True)
    kind: Mapped[IdentifierKind] = mapped_column(enum_col(IdentifierKind, "identifier_kind"))
    value: Mapped[str] = mapped_column(sa.String(40))
    source: Mapped[IdentifierSource] = mapped_column(enum_col(IdentifierSource, "identifier_source"))
    verification_status: Mapped[VerificationStatus] = mapped_column(
        enum_col(VerificationStatus, "verification_status"), default=VerificationStatus.unverified
    )
    verified_by_id: Mapped[uuid.UUID | None] = mapped_column(sa.ForeignKey("users.id"))
    verified_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    created_by_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), default=utcnow)

    animal: Mapped[Animal] = relationship(back_populates="identifiers")


class OwnershipEvent(IdMixin, Base):
    __tablename__ = "ownership_events"
    animal_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("animals.id", ondelete="CASCADE"), index=True)
    event: Mapped[str] = mapped_column(sa.String(30))  # registered | sold | deceased | transferred | status_change
    from_farm_id: Mapped[uuid.UUID | None] = mapped_column(sa.ForeignKey("farms.id"))
    to_farm_id: Mapped[uuid.UUID | None] = mapped_column(sa.ForeignKey("farms.id"))
    event_date: Mapped[date]
    note: Mapped[str | None] = mapped_column(sa.Text)
    recorded_by_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), default=utcnow)


class InsurancePolicy(IdMixin, TimestampMixin, Base):
    __tablename__ = "insurance_policies"
    animal_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("animals.id", ondelete="CASCADE"), index=True)
    insurer_name: Mapped[str] = mapped_column(sa.String(120))
    policy_number: Mapped[str] = mapped_column(sa.String(60), index=True)
    sum_insured_inr: Mapped[int | None]
    start_date: Mapped[date | None]
    end_date: Mapped[date | None]
    tag_number: Mapped[str | None] = mapped_column(sa.String(40))


class TimelineEvent(IdMixin, Base):
    """Denormalised per-animal history feed. Each row points at its source record."""

    __tablename__ = "timeline_events"
    __table_args__ = (sa.Index("ix_timeline_animal_time", "animal_id", "occurred_at"),)
    animal_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("animals.id", ondelete="CASCADE"))
    event_type: Mapped[str] = mapped_column(sa.String(40))
    ref_type: Mapped[str] = mapped_column(sa.String(40))
    ref_id: Mapped[uuid.UUID]
    summary: Mapped[dict] = mapped_column(sa.JSON, default=dict)
    occurred_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), default=utcnow)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(sa.ForeignKey("users.id"))
