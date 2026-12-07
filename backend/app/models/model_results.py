"""Persistence for experimental model outputs and human review."""
import uuid
import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column
from app.core.db import Base, IdMixin, utcnow

class ModelVersion(IdMixin, Base):
    __tablename__ = "model_versions"
    __table_args__ = (sa.UniqueConstraint("name", "version", "sha256", name="uq_model_version_identity"),)
    name: Mapped[str] = mapped_column(sa.String(100))
    version: Mapped[str] = mapped_column(sa.String(40))
    sha256: Mapped[str] = mapped_column(sa.String(64))
    licence: Mapped[str | None] = mapped_column(sa.String(120))
    card_path: Mapped[str | None] = mapped_column(sa.String(255))
    metrics: Mapped[dict | None] = mapped_column(sa.JSON)
    status: Mapped[str] = mapped_column(sa.String(10), default="active")
    registered_at: Mapped[object] = mapped_column(sa.DateTime(timezone=True), default=utcnow)

class ModelRun(IdMixin, Base):
    __tablename__ = "model_runs"
    __table_args__ = (sa.UniqueConstraint("job_id", "media_asset_id", "task", name="uq_model_run_job_asset_task"),)
    recording_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("recording_sessions.id", ondelete="CASCADE"), index=True)
    media_asset_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("media_assets.id", ondelete="CASCADE"), index=True)
    model_version_id: Mapped[uuid.UUID | None] = mapped_column(sa.ForeignKey("model_versions.id", ondelete="SET NULL"))
    task: Mapped[str] = mapped_column(sa.String(32), index=True)
    status: Mapped[str] = mapped_column(sa.String(16))
    quality: Mapped[dict] = mapped_column(sa.JSON, default=dict)
    output: Mapped[dict | None] = mapped_column(sa.JSON)
    uncertainty: Mapped[dict | None] = mapped_column(sa.JSON)
    failure_reason: Mapped[str | None] = mapped_column(sa.String(200))
    timing_ms: Mapped[int | None]
    job_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("processing_jobs.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[object] = mapped_column(sa.DateTime(timezone=True), default=utcnow)

class ModelCorrection(IdMixin, Base):
    __tablename__ = "model_corrections"
    run_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("model_runs.id", ondelete="CASCADE"), index=True)
    reviewer_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("users.id"))
    value: Mapped[object] = mapped_column(sa.JSON)
    note: Mapped[str] = mapped_column(sa.Text)
    created_at: Mapped[object] = mapped_column(sa.DateTime(timezone=True), default=utcnow)

class MuzzleTemplate(IdMixin, Base):
    __tablename__ = "muzzle_templates"
    __table_args__ = (sa.UniqueConstraint("media_asset_id", name="uq_muzzle_template_asset"),)
    animal_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("animals.id", ondelete="CASCADE"), index=True)
    media_asset_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("media_assets.id", ondelete="CASCADE"))
    model_version_id: Mapped[uuid.UUID | None] = mapped_column(sa.ForeignKey("model_versions.id", ondelete="SET NULL"))
    embedding: Mapped[list] = mapped_column(sa.JSON)
    quality: Mapped[dict] = mapped_column(sa.JSON, default=dict)
    created_at: Mapped[object] = mapped_column(sa.DateTime(timezone=True), default=utcnow)

class IdentityQuery(IdMixin, Base):
    __tablename__ = "identity_queries"
    run_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("model_runs.id", ondelete="CASCADE"), unique=True)
    status: Mapped[str] = mapped_column(sa.String(40))
    candidates: Mapped[list] = mapped_column(sa.JSON, default=list)
    gallery_scope: Mapped[dict] = mapped_column(sa.JSON, default=dict)
    thresholds: Mapped[dict] = mapped_column(sa.JSON, default=dict)
    decision: Mapped[str] = mapped_column(sa.String(16), default="undecided")
    decision_by: Mapped[uuid.UUID | None] = mapped_column(sa.ForeignKey("users.id"))
    decision_note: Mapped[str | None] = mapped_column(sa.Text)
    decided_at: Mapped[object | None] = mapped_column(sa.DateTime(timezone=True))
