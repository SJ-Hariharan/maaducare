"""Recording sessions, media assets, processing jobs and analysis results (owner: Member 2 / Member 1)."""
from __future__ import annotations

import uuid
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import Base, IdMixin, TimestampMixin, utcnow
from app.models.enums import (
    JobStatus,
    MediaKind,
    RecordingPurpose,
    RecordingStatus,
    ResultStatus,
    UploadStatus,
    enum_col,
)


class RecordingSession(IdMixin, TimestampMixin, Base):
    __tablename__ = "recording_sessions"
    __table_args__ = (sa.UniqueConstraint("created_by_id", "client_ref", name="uq_recording_client_ref"),)
    animal_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("animals.id", ondelete="RESTRICT"), index=True)
    farm_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("farms.id", ondelete="RESTRICT"), index=True)
    created_by_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("users.id"))
    purpose: Mapped[RecordingPurpose] = mapped_column(enum_col(RecordingPurpose, "recording_purpose"))
    identity_mode: Mapped[str | None] = mapped_column(sa.String(10))
    status: Mapped[RecordingStatus] = mapped_column(
        enum_col(RecordingStatus, "recording_status"), default=RecordingStatus.PENDING, index=True
    )
    status_detail: Mapped[str | None] = mapped_column(sa.Text)
    consent_storage: Mapped[bool] = mapped_column(default=False)
    consent_research: Mapped[bool] = mapped_column(default=False)
    observation_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.ForeignKey("health_observations.id", ondelete="SET NULL")
    )
    insurance_case_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.ForeignKey("insurance_cases.id", ondelete="SET NULL"), index=True
    )
    client_ref: Mapped[str | None] = mapped_column(sa.String(64))  # idempotency key from the client draft
    submitted_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))

    media: Mapped[list["MediaAsset"]] = relationship(back_populates="recording", order_by="MediaAsset.created_at")
    results: Mapped[list["AnalysisResult"]] = relationship(
        back_populates="recording", order_by="AnalysisResult.created_at"
    )
    jobs: Mapped[list["ProcessingJob"]] = relationship(order_by="ProcessingJob.created_at")


class MediaAsset(IdMixin, TimestampMixin, Base):
    __tablename__ = "media_assets"
    __table_args__ = (sa.Index("ix_media_assets_sha256", "sha256"),
                      sa.UniqueConstraint("recording_id", "client_file_ref", name="uq_media_recording_client_file_ref"))
    farm_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("farms.id", ondelete="RESTRICT"), index=True)
    animal_id: Mapped[uuid.UUID | None] = mapped_column(sa.ForeignKey("animals.id", ondelete="RESTRICT"), index=True)
    recording_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.ForeignKey("recording_sessions.id", ondelete="RESTRICT"), index=True
    )
    client_file_ref: Mapped[str | None] = mapped_column(sa.String(64))
    uploaded_by_id: Mapped[uuid.UUID] = mapped_column(sa.ForeignKey("users.id"))
    kind: Mapped[MediaKind] = mapped_column(enum_col(MediaKind, "media_kind"))
    evidence_role: Mapped[str | None] = mapped_column(sa.String(32))  # muzzle_photo, ear_tag_photo, ...
    declared_mime: Mapped[str] = mapped_column(sa.String(80))
    detected_mime: Mapped[str | None] = mapped_column(sa.String(80))
    original_filename: Mapped[str | None] = mapped_column(sa.String(200))  # display only, never used as a path
    storage_key: Mapped[str] = mapped_column(sa.String(255), unique=True)
    declared_size: Mapped[int] = mapped_column(sa.BigInteger)
    bytes_received: Mapped[int] = mapped_column(sa.BigInteger, default=0)
    upload_status: Mapped[UploadStatus] = mapped_column(enum_col(UploadStatus, "upload_status"), default=UploadStatus.pending)
    rejection_reason: Mapped[str | None] = mapped_column(sa.Text)
    sha256: Mapped[str | None] = mapped_column(sa.String(64))
    phash: Mapped[str | None] = mapped_column(sa.String(16), index=True)  # 64-bit pHash hex (image / video keyframe)
    duration_s: Mapped[float | None]
    width: Mapped[int | None]
    height: Mapped[int | None]
    media_info: Mapped[dict | None] = mapped_column(sa.JSON)  # ffprobe summary
    client_captured_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    capture_source: Mapped[str | None] = mapped_column(sa.String(20))  # camera | gallery
    latitude: Mapped[float | None]  # only when the user explicitly shares location for this capture
    longitude: Mapped[float | None]
    stored_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    deleted_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    # Set once the original and every derived object are gone from storage. deleted_at without purged_at
    # means a purge is pending (retried by the worker sweeper) — see app/services/storage_ops.py.
    purged_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    # Derived variants written by processing (["thumb", "preview"]); NULL for rows processed before 2026-11-27.
    derived: Mapped[list | None] = mapped_column(sa.JSON)

    recording: Mapped[RecordingSession | None] = relationship(back_populates="media")


class ProcessingJob(IdMixin, TimestampMixin, Base):
    __tablename__ = "processing_jobs"
    recording_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("recording_sessions.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[str] = mapped_column(sa.String(40), default="process_recording")
    status: Mapped[JobStatus] = mapped_column(enum_col(JobStatus, "job_status"), default=JobStatus.queued, index=True)
    attempts: Mapped[int] = mapped_column(default=0)
    max_attempts: Mapped[int] = mapped_column(default=3)
    queue_job_id: Mapped[str | None] = mapped_column(sa.String(64))
    last_error: Mapped[str | None] = mapped_column(sa.Text)
    enqueued_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True), default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(sa.DateTime(timezone=True))


class AnalysisResult(IdMixin, Base):
    """One structured output of one analysis module for a recording (optionally a single asset)."""

    __tablename__ = "analysis_results"
    recording_id: Mapped[uuid.UUID] = mapped_column(
        sa.ForeignKey("recording_sessions.id", ondelete="CASCADE"), index=True
    )
    media_asset_id: Mapped[uuid.UUID | None] = mapped_column(sa.ForeignKey("media_assets.id", ondelete="CASCADE"))
    processing_job_id: Mapped[uuid.UUID | None] = mapped_column(
        sa.ForeignKey("processing_jobs.id", ondelete="SET NULL"), index=True)  # results of re-runs are kept per job
    module: Mapped[str] = mapped_column(sa.String(40))  # media_quality | animal_presence | evidence_integrity | triage | gait
    module_version: Mapped[str] = mapped_column(sa.String(20))
    classification: Mapped[str] = mapped_column(sa.String(20), default="operational")  # operational | experimental
    status: Mapped[ResultStatus] = mapped_column(enum_col(ResultStatus, "result_status"))
    summary: Mapped[str] = mapped_column(sa.Text)
    details: Mapped[dict] = mapped_column(sa.JSON, default=dict)
    limitations: Mapped[list] = mapped_column(sa.JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(sa.DateTime(timezone=True), default=utcnow)

    recording: Mapped[RecordingSession] = relationship(back_populates="results")
