"""Enumerations shared by models, schemas and the frontend contract (see docs/API.md)."""
from __future__ import annotations

import enum

import sqlalchemy as sa


def enum_col(e: type[enum.Enum], name: str) -> sa.Enum:
    """Portable enum column: VARCHAR + CHECK constraint (works on PostgreSQL and SQLite)."""
    return sa.Enum(
        e,
        name=name,
        native_enum=False,
        create_constraint=True,
        length=32,
        values_callable=lambda x: [m.value for m in x],
        validate_strings=True,
    )


class Role(str, enum.Enum):
    farmer = "farmer"
    vet = "vet"  # veterinarian or authorised field officer
    insurer = "insurer"  # insurance reviewer
    coop_admin = "coop_admin"
    platform_admin = "platform_admin"


class OrgKind(str, enum.Enum):
    cooperative = "cooperative"
    insurer = "insurer"
    veterinary = "veterinary"
    ngo = "ngo"


class Species(str, enum.Enum):
    cattle = "cattle"
    buffalo = "buffalo"


class Sex(str, enum.Enum):
    female = "female"
    male = "male"


class AnimalStatus(str, enum.Enum):
    active = "active"
    sold = "sold"
    deceased = "deceased"
    transferred = "transferred"


class IdentifierKind(str, enum.Enum):
    pashu_aadhaar = "pashu_aadhaar"  # 12-digit national ear-tag UID (NDLM / Bharat Pashudhan)
    ear_tag = "ear_tag"  # other ear tag (cooperative, insurer)
    insurance_tag = "insurance_tag"
    other = "other"


class IdentifierSource(str, enum.Enum):
    farmer_entered = "farmer_entered"
    vet_recorded = "vet_recorded"
    document = "document"


class VerificationStatus(str, enum.Enum):
    unverified = "unverified"
    verified = "verified"  # verified by an authorised person, NOT by a government system
    disputed = "disputed"


class RecordingPurpose(str, enum.Enum):
    mobility = "mobility"  # walking video, side view
    identity = "identity"  # muzzle / coat / ear-tag photos
    health = "health"  # body areas relevant to an observation
    body_condition = "body_condition"
    insurance = "insurance"  # evidence for an insurance case


class RecordingStatus(str, enum.Enum):
    PENDING = "PENDING"
    UPLOADING = "UPLOADING"
    QUEUED = "QUEUED"
    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    RETRYABLE = "RETRYABLE"
    INCONCLUSIVE = "INCONCLUSIVE"


class MediaKind(str, enum.Enum):
    video = "video"
    image = "image"


class UploadStatus(str, enum.Enum):
    pending = "pending"
    uploading = "uploading"
    stored = "stored"
    rejected = "rejected"


class JobStatus(str, enum.Enum):
    queued = "queued"
    running = "running"
    succeeded = "succeeded"
    failed = "failed"
    retryable = "retryable"


class ResultStatus(str, enum.Enum):
    ok = "ok"
    warning = "warning"
    inconclusive = "inconclusive"
    not_run = "not_run"
    error = "error"


class TriageLevel(str, enum.Enum):
    monitor = "monitor"
    contact_vet = "contact_vet"
    urgent = "urgent"


class RiskLevel(str, enum.Enum):
    low = "low"
    elevated = "elevated"
    high = "high"
    severe = "severe"


class CaseType(str, enum.Enum):
    enrolment = "enrolment"
    death_claim = "death_claim"
    injury_claim = "injury_claim"
    other = "other"


class CaseStatus(str, enum.Enum):
    open = "open"
    evidence_requested = "evidence_requested"
    under_review = "under_review"
    verified = "verified"
    not_verified = "not_verified"
    closed = "closed"


class EvidenceRole(str, enum.Enum):
    registration_photo = "registration_photo"
    ear_tag_photo = "ear_tag_photo"
    muzzle_photo = "muzzle_photo"
    coat_photo = "coat_photo"
    incident_photo = "incident_photo"
    video = "video"
    other = "other"


class FlagType(str, enum.Enum):
    exact_duplicate = "exact_duplicate"
    near_duplicate = "near_duplicate"
    cross_animal_reuse = "cross_animal_reuse"
    cross_case_reuse = "cross_case_reuse"
    identifier_conflict = "identifier_conflict"
    timestamp_anomaly = "timestamp_anomaly"
    missing_evidence = "missing_evidence"
    location_inconsistency = "location_inconsistency"


class FlagSeverity(str, enum.Enum):
    info = "info"
    warning = "warning"
    high = "high"


class FlagStatus(str, enum.Enum):
    open = "open"
    acknowledged = "acknowledged"
    dismissed = "dismissed"
    confirmed = "confirmed"


class ReviewActionKind(str, enum.Enum):
    comment = "comment"
    request_evidence = "request_evidence"
    decision = "decision"
    status_change = "status_change"


class Decision(str, enum.Enum):
    verified = "verified"
    not_verified = "not_verified"
    needs_more_information = "needs_more_information"


class ConsentPurpose(str, enum.Enum):
    data_storage = "data_storage"  # required to use the service
    research_use = "research_use"  # optional: media may be used for model research
    location = "location"  # optional: farm location for weather & evidence consistency
    institutional_sharing = "institutional_sharing"  # sharing with enrolled coop/vet/insurer
