"""Pydantic request/response contracts. Mirrored in frontend/src/api/types.ts — keep in sync."""
from __future__ import annotations

import re
import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.enums import (
    AnimalStatus,
    CaseStatus,
    CaseType,
    ConsentPurpose,
    Decision,
    EvidenceRole,
    FlagStatus,
    IdentifierKind,
    IdentifierSource,
    MediaKind,
    RecordingPurpose,
    Role,
    Sex,
    Species,
)

PHONE_RE = re.compile(r"^\+?[0-9]{10,13}$")


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---------- auth ----------
class RegisterIn(BaseModel):
    phone: str
    full_name: str = Field(min_length=2, max_length=120)
    password: str = Field(min_length=8, max_length=128)
    preferred_language: Literal["ta", "en"] = "ta"
    consent_data_storage: bool
    consent_research_use: bool = False
    consent_location: bool = False

    @field_validator("phone")
    @classmethod
    def _phone(cls, v: str) -> str:
        v = v.replace(" ", "").replace("-", "")
        if not PHONE_RE.match(v):
            raise ValueError("invalid_phone")
        return v


class LoginIn(BaseModel):
    phone: str
    password: str


class OrgOut(ORM):
    id: uuid.UUID
    name: str
    kind: str


class UserOut(ORM):
    id: uuid.UUID
    phone: str
    full_name: str
    role: Role
    preferred_language: str
    organisation: OrgOut | None = None
    is_demo: bool


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


class UserPatch(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=120)
    preferred_language: Literal["ta", "en"] | None = None


class PasswordChangeIn(BaseModel):
    current_password: str
    new_password: str = Field(min_length=8, max_length=128)


class ConsentIn(BaseModel):
    purpose: ConsentPurpose
    granted: bool


class ConsentOut(ORM):
    purpose: ConsentPurpose
    granted: bool
    notice_version: str
    created_at: datetime


# ---------- farms ----------
class FarmIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    village: str | None = Field(default=None, max_length=120)
    district: str | None = Field(default=None, max_length=120)
    state: str | None = Field(default=None, max_length=80)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)


class FarmPatch(FarmIn):
    name: str | None = Field(default=None, min_length=1, max_length=120)


class FarmOut(ORM):
    id: uuid.UUID
    name: str
    village: str | None
    district: str | None
    state: str | None
    latitude: float | None
    longitude: float | None
    owner_id: uuid.UUID
    is_demo: bool
    animal_count: int = 0


class GrantIn(BaseModel):
    organisation_id: uuid.UUID
    can_view_profile: bool = True
    can_view_health: bool = False
    can_view_media: bool = False
    can_review_insurance: bool = False
    can_add_health_records: bool = False


class GrantOut(ORM):
    id: uuid.UUID
    organisation: OrgOut
    can_view_profile: bool
    can_view_health: bool
    can_view_media: bool
    can_review_insurance: bool
    can_add_health_records: bool
    granted_at: datetime
    revoked_at: datetime | None


# ---------- animals ----------
class IdentifierIn(BaseModel):
    kind: IdentifierKind
    value: str = Field(min_length=1, max_length=40)

    @field_validator("value")
    @classmethod
    def _strip(cls, v: str) -> str:
        return v.strip().replace(" ", "").upper()


class IdentifierOut(ORM):
    id: uuid.UUID
    kind: IdentifierKind
    value: str
    source: IdentifierSource
    verification_status: str
    created_at: datetime
    verified_at: datetime | None


class AnimalIn(BaseModel):
    local_id: str = Field(min_length=1, max_length=40)
    name: str | None = Field(default=None, max_length=80)
    species: Species
    breed: str | None = Field(default=None, max_length=80)
    sex: Sex = Sex.female
    approx_birth_year: int | None = Field(default=None, ge=1990, le=2100)
    registration_date: date | None = None
    notes: str | None = Field(default=None, max_length=2000)
    identifiers: list[IdentifierIn] = []


class AnimalPatch(BaseModel):
    name: str | None = Field(default=None, max_length=80)
    breed: str | None = Field(default=None, max_length=80)
    sex: Sex | None = None

    @field_validator("sex")
    @classmethod
    def _sex_not_null(cls, v):
        if v is None:
            raise ValueError("sex cannot be cleared")
        return v

    approx_birth_year: int | None = Field(default=None, ge=1990, le=2100)
    notes: str | None = Field(default=None, max_length=2000)
    profile_media_id: uuid.UUID | None = None


class StatusChangeIn(BaseModel):
    status: AnimalStatus
    event_date: date
    note: str | None = Field(default=None, max_length=1000)


class PolicyIn(BaseModel):
    insurer_name: str = Field(min_length=1, max_length=120)
    policy_number: str = Field(min_length=1, max_length=60)
    sum_insured_inr: int | None = Field(default=None, ge=0)
    start_date: date | None = None
    end_date: date | None = None
    tag_number: str | None = Field(default=None, max_length=40)


class PolicyOut(ORM, PolicyIn):
    id: uuid.UUID


class AnimalOut(ORM):
    id: uuid.UUID
    farm_id: uuid.UUID
    local_id: str
    name: str | None
    species: Species
    breed: str | None
    sex: Sex
    approx_birth_year: int | None
    registration_date: date
    status: AnimalStatus
    notes: str | None
    is_demo: bool
    identifiers: list[IdentifierOut] = []
    profile_photo_url: str | None = None
    latest_triage_level: str | None = None
    open_flag_count: int = 0
    # Whether the *requesting* user may add health records (observations, vet records, BCS, recordings).
    viewer_can_add_health: bool = False


class TimelineOut(ORM):
    id: uuid.UUID
    event_type: str
    ref_type: str
    ref_id: uuid.UUID
    summary: dict
    occurred_at: datetime


# ---------- health ----------
Appetite = Literal["normal", "reduced", "not_eating"]
MilkChange = Literal["none", "slight_drop", "sharp_drop", "not_milking"]
Behaviour = Literal["normal", "dull", "restless", "down_unable_to_rise"]
Udder = Literal["none", "one_quarter", "multiple", "hard_hot_painful"]
MilkLook = Literal["normal", "clots_flakes", "watery", "blood", "pus"]
Gait = Literal["normal", "uneven", "limping", "severe_limp", "cannot_walk"]
Wounds = Literal["none", "minor", "deep_or_bleeding"]
Discharge = Literal["none", "nasal", "eye", "vaginal", "foul_smelling"]
SkinCoat = Literal["normal", "lumps_nodules", "hair_loss", "ticks"]
Breathing = Literal["normal", "fast", "laboured"]


class ObservationIn(BaseModel):
    observed_at: datetime | None = None
    appetite: Appetite | None = None
    milk_yield_change: MilkChange | None = None
    behaviour: Behaviour | None = None
    udder_swelling: Udder | None = None
    milk_appearance: MilkLook | None = None
    gait: Gait | None = None
    wounds: Wounds | None = None
    discharge: Discharge | None = None
    skin_coat: SkinCoat | None = None
    breathing: Breathing | None = None
    temperature_c: float | None = Field(default=None, ge=30, le=45)
    notes: str | None = Field(default=None, max_length=2000)


class TriageOut(ORM):
    id: uuid.UUID
    level: str
    engine_version: str
    fired_rules: list
    inputs_used: dict
    recommendations: list
    limitations: list
    created_at: datetime


class ObservationOut(ORM, ObservationIn):
    id: uuid.UUID
    animal_id: uuid.UUID
    observed_at: datetime
    recorded_by_id: uuid.UUID
    created_at: datetime
    triage: TriageOut | None = None


class VetRecordIn(BaseModel):
    visit_date: date
    vet_name: str | None = Field(default=None, max_length=120)
    findings: str | None = Field(default=None, max_length=4000)
    treatment: str | None = Field(default=None, max_length=4000)
    follow_up_date: date | None = None


class VetRecordOut(ORM, VetRecordIn):
    id: uuid.UUID
    recorded_by_id: uuid.UUID
    created_at: datetime


class BcsIn(BaseModel):
    score: float = Field(ge=1, le=5)
    assessed_on: date
    note: str | None = Field(default=None, max_length=1000)

    @field_validator("score")
    @classmethod
    def _quarter(cls, v: float) -> float:
        if round(v * 4) != v * 4:
            raise ValueError("score must be in 0.25 steps")
        return v


class BcsOut(ORM, BcsIn):
    id: uuid.UUID
    assessor_role: str
    created_at: datetime


# ---------- recordings & media ----------
class RecordingIn(BaseModel):
    animal_id: uuid.UUID
    purpose: RecordingPurpose
    identity_mode: Literal["enrol", "query"] | None = None
    consent_storage: bool
    consent_research: bool = False
    observation_id: uuid.UUID | None = None
    insurance_case_id: uuid.UUID | None = None
    client_ref: str | None = Field(default=None, max_length=64)

    @model_validator(mode="after")
    def _identity_mode(self):
        if self.purpose == RecordingPurpose.identity:
            self.identity_mode = self.identity_mode or "enrol"
        elif self.identity_mode is not None:
            raise ValueError("identity_mode_only_for_identity")
        return self


class MediaSlotIn(BaseModel):
    kind: MediaKind
    mime_type: str = Field(max_length=80)
    size_bytes: int = Field(gt=0)
    client_file_ref: str | None = Field(default=None, max_length=64)
    filename: str | None = Field(default=None, max_length=200)
    captured_at: datetime | None = None
    capture_source: Literal["camera", "gallery"] = "camera"
    evidence_role: EvidenceRole | None = None
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)


class MediaOut(ORM):
    id: uuid.UUID
    kind: MediaKind
    evidence_role: str | None
    declared_mime: str
    detected_mime: str | None
    original_filename: str | None
    declared_size: int
    bytes_received: int
    upload_status: str
    rejection_reason: str | None
    sha256: str | None
    phash: str | None
    duration_s: float | None
    width: int | None
    height: int | None
    capture_source: str | None
    client_captured_at: datetime | None
    stored_at: datetime | None
    created_at: datetime
    animal_id: uuid.UUID | None = None
    url: str | None = None
    preview_url: str | None = None
    thumb_url: str | None = None


class ResultOut(ORM):
    id: uuid.UUID
    media_asset_id: uuid.UUID | None
    module: str
    module_version: str
    classification: str
    status: str
    summary: str
    details: dict
    limitations: list
    created_at: datetime


class JobOut(ORM):
    id: uuid.UUID
    status: str
    attempts: int
    max_attempts: int
    last_error: str | None
    enqueued_at: datetime | None
    started_at: datetime | None
    finished_at: datetime | None


class RecordingOut(ORM):
    id: uuid.UUID
    animal_id: uuid.UUID
    farm_id: uuid.UUID
    purpose: RecordingPurpose
    status: str
    status_detail: str | None
    consent_storage: bool
    consent_research: bool
    observation_id: uuid.UUID | None
    insurance_case_id: uuid.UUID | None
    client_ref: str | None
    submitted_at: datetime | None
    completed_at: datetime | None
    created_at: datetime
    media: list[MediaOut] = []
    results: list[ResultOut] = []
    jobs: list[JobOut] = []
    animal_name: str | None = None
    observation: ObservationOut | None = None
    retry_allowed: bool = False
    identity_mode: Literal["enrol", "query"] | None = None


class CorrectionIn(BaseModel):
    value: float | str
    note: str = Field(min_length=1, max_length=2000)

class CorrectionOut(ORM):
    id: uuid.UUID
    run_id: uuid.UUID
    reviewer_id: uuid.UUID
    reviewer_name: str | None = None
    value: float | str
    note: str
    created_at: datetime

class IdentityDecisionIn(BaseModel):
    decision: Literal["confirmed", "rejected", "undecided"]
    candidate_animal_id: uuid.UUID | None = None
    note: str | None = Field(default=None, max_length=2000)

class IdentityQueryOut(ORM):
    id: uuid.UUID
    run_id: uuid.UUID
    status: str
    candidates: list
    gallery_scope: dict
    thresholds: dict
    decision: str
    decision_by: uuid.UUID | None
    decision_note: str | None
    decided_at: datetime | None
    query_media: dict = {}

class ModelInfoOut(BaseModel):
    name: str
    version: str
    sha256: str

class ModelRunOut(BaseModel):
    id: uuid.UUID
    recording_id: uuid.UUID
    animal_id: uuid.UUID
    media_asset_ids: list[uuid.UUID]
    task: str
    status: str
    model: ModelInfoOut | None
    quality: dict
    output: dict | None
    uncertainty: dict | None
    failure_reason: str | None
    limitations: list[str]
    next_step: str
    created_at: datetime
    corrections: list[CorrectionOut] = []
    identity: IdentityQueryOut | None = None


# ---------- insurance ----------
class CaseIn(BaseModel):
    animal_id: uuid.UUID
    case_type: CaseType
    incident_date: date | None = None
    description: str | None = Field(default=None, max_length=4000)
    policy_id: uuid.UUID | None = None


class EvidenceAttachIn(BaseModel):
    media_asset_id: uuid.UUID
    role: EvidenceRole
    note: str | None = Field(default=None, max_length=1000)


class ReviewActionIn(BaseModel):
    kind: Literal["comment", "request_evidence", "decision", "status_change"]
    note: str | None = Field(default=None, max_length=4000)
    decision: Decision | None = None
    requested_roles: list[EvidenceRole] | None = None
    status: CaseStatus | None = None


class FlagPatch(BaseModel):
    status: FlagStatus
    note: str = Field(min_length=3, max_length=2000)


class FlagOut(ORM):
    id: uuid.UUID
    flag_type: str
    severity: str
    status: str
    farm_id: uuid.UUID
    animal_id: uuid.UUID | None
    case_id: uuid.UUID | None
    media_asset_id: uuid.UUID | None
    explanation: str
    details: dict
    resolution_note: str | None
    resolved_at: datetime | None
    created_at: datetime


class ReviewActionOut(ORM):
    id: uuid.UUID
    kind: str
    decision: str | None
    requested_roles: list | None
    note: str | None
    actor_id: uuid.UUID
    actor_name: str | None = None
    actor_role: str | None = None
    created_at: datetime


class EvidenceItemOut(ORM):
    id: uuid.UUID
    role: str
    note: str | None
    added_at: datetime
    media: MediaOut


class CaseOut(ORM):
    id: uuid.UUID
    reference: str
    animal_id: uuid.UUID
    farm_id: uuid.UUID
    case_type: CaseType
    status: CaseStatus
    incident_date: date | None
    description: str | None
    decision: str | None
    decided_at: datetime | None
    created_at: datetime
    updated_at: datetime
    animal_label: str | None = None
    farm_name: str | None = None
    open_flags: int = 0


class CaseDetailOut(CaseOut):
    animal: AnimalOut
    policy: PolicyOut | None = None
    evidence: list[EvidenceItemOut]
    flags: list[FlagOut]
    actions: list[ReviewActionOut]
    checklist: dict
    registration_media: list[MediaOut]
    timeline: list[TimelineOut]
    model_runs: list[ModelRunOut] = []
    identity_queries: list[IdentityQueryOut] = []


# ---------- environment ----------
class WeatherOut(ORM):
    id: uuid.UUID
    provider: str
    is_demo: bool
    latitude: float
    longitude: float
    observed_at: datetime
    fetched_at: datetime
    temperature_c: float
    relative_humidity: float
    attribution: str


class AlertOut(ORM):
    id: uuid.UUID
    species_group: str
    current_thi: float
    current_level: str
    peak_thi: float
    peak_level: str
    peak_time: datetime | None
    threshold_set: str
    reasons: list
    actions: list
    created_at: datetime


class EnvironmentOut(BaseModel):
    farm_id: uuid.UUID
    weather: WeatherOut | None
    alerts: list[AlertOut]
    forecast_thi: list[dict] = []
    data_age_minutes: float | None = None
    thresholds: dict = {}
    disclaimer_keys: list[str] = []
    error: str | None = None


class NotificationOut(ORM):
    id: uuid.UUID
    kind: str
    title: str
    params: dict
    link: str | None
    read_at: datetime | None
    created_at: datetime


# ---------- privacy operations (docs/PRIVACY_OPERATIONS.md) ----------
PrivacyKind = Literal["access", "correction", "erasure", "grievance", "consent", "other"]
PrivacyStatus = Literal["received", "in_progress", "waiting_for_requester", "on_hold", "completed", "rejected"]


class PrivacyRequestIn(BaseModel):
    kind: PrivacyKind
    details: str | None = Field(default=None, max_length=2000)


class PrivacyRequestOut(ORM):
    id: uuid.UUID
    kind: PrivacyKind
    status: PrivacyStatus
    details: str | None
    response_note: str | None
    created_at: datetime
    updated_at: datetime
    due_at: datetime
    completed_at: datetime | None


class PrivacyRequestAdminOut(PrivacyRequestOut):
    user_id: uuid.UUID
    requester_role: str | None = None
    overdue: bool = False
    erasure_report: dict | None = None
    active_holds: int = 0


class PrivacyRequestPatch(BaseModel):
    status: PrivacyStatus
    response_note: str | None = Field(default=None, max_length=2000)


class ErasureConfirmIn(BaseModel):
    confirm: Literal["ERASE"]


class LegalHoldIn(BaseModel):
    scope: Literal["user", "farm", "animal", "insurance_case"]
    scope_id: uuid.UUID
    reason: str = Field(min_length=5, max_length=300)
    reference: str | None = Field(default=None, max_length=120)


class LegalHoldOut(ORM):
    id: uuid.UUID
    scope: Literal["user", "farm", "animal", "insurance_case"]
    scope_id: uuid.UUID
    reason: str
    reference: str | None
    created_at: datetime
    released_at: datetime | None
