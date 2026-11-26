"""Users, organisations, farms and access grants (owner: Member 2 — Backend)."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base, IdMixin, TimestampMixin
from app.models.enums import ConsentPurpose, OrgKind, Role, enum_col


class Organisation(IdMixin, TimestampMixin, Base):
    __tablename__ = "organisations"
    name: Mapped[str] = mapped_column(sa.String(200))
    kind: Mapped[OrgKind] = mapped_column(enum_col(OrgKind, "org_kind"))


class User(IdMixin, TimestampMixin, Base):
    __tablename__ = "users"
    phone: Mapped[str] = mapped_column(sa.String(20), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(sa.String(120))
    password_hash: Mapped[str] = mapped_column(sa.String(255))
    role: Mapped[Role] = mapped_column(enum_col(Role, "user_role"), default=Role.farmer)
    organisation_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.ForeignKey("organisations.id", ondelete="SET NULL"), index=True
    )
    preferred_language: Mapped[str] = mapped_column(sa.String(8), default="ta")
    is_active: Mapped[bool] = mapped_column(default=True)
    # Incremented on password change / "sign out everywhere"; tokens carrying an older version are rejected.
    token_version: Mapped[int] = mapped_column(default=0, server_default="0")
    is_demo: Mapped[bool] = mapped_column(default=False)

    organisation: Mapped[Organisation | None] = relationship()


class Consent(IdMixin, Base):
    """Append-only consent history. The latest row per (user, purpose) is authoritative."""

    __tablename__ = "consents"
    user_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("users.id", ondelete="CASCADE"), index=True)
    purpose: Mapped[ConsentPurpose] = mapped_column(enum_col(ConsentPurpose, "consent_purpose"))
    granted: Mapped[bool]
    notice_version: Mapped[str] = mapped_column(sa.String(20))
    # Application-side microsecond timestamp: the server default has 1 s resolution on SQLite, and two consent
    # changes within one second must still order correctly ("latest row wins").
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.func.now(),
                                                 default=lambda: datetime.now(timezone.utc))


class Farm(IdMixin, TimestampMixin, Base):
    __tablename__ = "farms"
    owner_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    name: Mapped[str] = mapped_column(sa.String(120))
    village: Mapped[str | None] = mapped_column(sa.String(120))
    district: Mapped[str | None] = mapped_column(sa.String(120))
    state: Mapped[str | None] = mapped_column(sa.String(80))
    # Stored rounded to 2 decimals (~1 km) — enough for weather, not a precise homestead location.
    latitude: Mapped[float | None]
    longitude: Mapped[float | None]
    is_demo: Mapped[bool] = mapped_column(default=False)

    animals: Mapped[list["Animal"]] = relationship(back_populates="farm")  # noqa: F821


class FarmMembership(IdMixin, Base):
    """Additional farmer-side users (e.g. family members) who may manage a farm."""

    __tablename__ = "farm_memberships"
    __table_args__ = (sa.UniqueConstraint("farm_id", "user_id"),)
    farm_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("farms.id", ondelete="CASCADE"), index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("users.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(sa.String(20), default="member")
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.func.now())


class FarmAccessGrant(IdMixin, Base):
    """Farmer-granted, scoped access for an institution (co-op, vet service, insurer) to one farm.

    Different scopes mean a vet, co-operative and insurer do not automatically get identical data.
    Grants are revoked (revoked_at), never deleted, so access history stays auditable.
    """

    __tablename__ = "farm_access_grants"
    farm_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("farms.id", ondelete="CASCADE"), index=True)
    organisation_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("organisations.id", ondelete="CASCADE"), index=True
    )
    can_view_profile: Mapped[bool] = mapped_column(default=True)
    can_view_health: Mapped[bool] = mapped_column(default=False)
    can_view_media: Mapped[bool] = mapped_column(default=False)
    can_review_insurance: Mapped[bool] = mapped_column(default=False)
    # Write-level health access (vet records, observations, BCS, recordings, identifier verification).
    # Only effective together with can_view_health; a view-only grant never allows writes.
    can_add_health_records: Mapped[bool] = mapped_column(default=False, server_default=sa.false())
    granted_by_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("users.id"))
    granted_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), server_default=sa.func.now())
    revoked_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))

    organisation: Mapped[Organisation] = relationship()
