// Mirrors backend/app/schemas/common.py — keep in sync (docs/API.md is the contract).
export type Role = 'farmer' | 'vet' | 'insurer' | 'coop_admin' | 'platform_admin'
export type Species = 'cattle' | 'buffalo'
export type RecordingPurpose = 'mobility' | 'identity' | 'health' | 'insurance' | 'body_condition'
export type IdentityMode = 'enrol' | 'query'
export interface RecordingCreate { animal_id: string; purpose: RecordingPurpose; identity_mode: IdentityMode | null; consent_storage: boolean; consent_research?: boolean; observation_id?: string | null; insurance_case_id?: string | null; client_ref?: string | null }
export type IdentityDecision = 'undecided' | 'confirmed' | 'rejected'
export interface CorrectionOut { id: string; run_id: string; reviewer_id: string; reviewer_name: string; value: number | string; note: string; created_at: string }
export interface CorrectionIn { value: number | string; note: string }
export interface IdentityDecisionIn { decision: 'confirmed' | 'rejected' | 'undecided'; candidate_animal_id?: string; note: string }
export interface IdentityCandidate { animal_id: string; animal_label: string; farm_id: string; similarity: number; band: 'above_review_threshold' | 'below_threshold' | 'no_enrolment'; reference_media: { asset_id: string; thumb_url: string }[] }
export interface IdentityQueryOut {
  id: string; run_id: string; status: 'enrolled' | 'candidates' | 'no_match' | 'no_enrolment' | 'duplicate_of_enrolled_image' | 'rejected_quality'
  gallery_scope: { farm_ids_count: number; animals_count: number; templates_count: number }
  thresholds: { accept: number; review: number }; candidates: IdentityCandidate[]
  query_media: { asset_id: string; thumb_url: string }; decision: IdentityDecision; decision_by: string | null; decision_note: string | null; decided_at: string | null
}
export interface ModelRunOut {
  id: string; recording_id: string; animal_id: string; media_asset_ids: string[]; task: 'lameness' | 'muzzle_embed' | 'bcs'
  status: 'ok' | 'abstained' | 'not_run' | 'error'; model: { name: string; version: string; sha256: string } | null
  quality: { decision: 'accepted' | 'rejected'; checks: Array<{ name: string; passed: boolean; value?: unknown } | { image: number; checks: { name: string; passed: boolean; value?: unknown }[]; reason: string | null }>; reason: string | null } // BCS checks: one entry per image
  output: Record<string, any>; uncertainty: Record<string, any>; failure_reason: string | null
  limitations: string[]; next_step: string; created_at: string; corrections: CorrectionOut[]; identity: IdentityQueryOut | null
}
export interface MuzzleTemplatesOut { count: number; items: { id: string; media_asset_id: string; thumb_url: string; quality_score: number; model_version: string; created_at: string }[] }
export type RecordingStatus =
  | 'PENDING' | 'UPLOADING' | 'QUEUED' | 'PROCESSING' | 'COMPLETED' | 'FAILED' | 'RETRYABLE' | 'INCONCLUSIVE'
export type TriageLevel = 'monitor' | 'contact_vet' | 'urgent'
export type RiskLevel = 'low' | 'elevated' | 'high' | 'severe'
export type EvidenceRole =
  | 'registration_photo' | 'ear_tag_photo' | 'muzzle_photo' | 'coat_photo' | 'incident_photo' | 'video' | 'other'

export interface Org { id: string; name: string; kind: string }
export interface User {
  id: string; phone: string; full_name: string; role: Role; preferred_language: 'ta' | 'en'
  organisation: Org | null; is_demo: boolean
}
export interface Farm {
  id: string; name: string; village: string | null; district: string | null; state: string | null
  latitude: number | null; longitude: number | null; owner_id: string; is_demo: boolean; animal_count: number
}
export interface Identifier {
  id: string; kind: 'pashu_aadhaar' | 'ear_tag' | 'insurance_tag' | 'other'; value: string
  source: string; verification_status: 'unverified' | 'verified' | 'disputed'; created_at: string; verified_at: string | null
}
export interface Animal {
  id: string; farm_id: string; local_id: string; name: string | null; species: Species; breed: string | null
  sex: 'female' | 'male'; approx_birth_year: number | null; registration_date: string
  status: 'active' | 'sold' | 'deceased' | 'transferred'; notes: string | null; is_demo: boolean
  identifiers: Identifier[]; profile_photo_url: string | null; latest_triage_level: TriageLevel | null
  open_flag_count: number
  viewer_can_add_health: boolean
}
export interface Triage {
  id: string; level: TriageLevel; engine_version: string
  fired_rules: { id: string; level: TriageLevel; reason_key: string; inputs: Record<string, unknown> }[]
  inputs_used: Record<string, unknown>; recommendations: string[]; limitations: string[]; created_at: string
}
export interface ObservationFields {
  appetite?: string | null; milk_yield_change?: string | null; behaviour?: string | null; udder_swelling?: string | null
  milk_appearance?: string | null; gait?: string | null; wounds?: string | null; discharge?: string | null
  skin_coat?: string | null; breathing?: string | null; temperature_c?: number | null; notes?: string | null
}
export interface Observation extends ObservationFields {
  id: string; animal_id: string; observed_at: string; recorded_by_id: string; created_at: string; triage: Triage | null
}
export interface Media {
  id: string; kind: 'video' | 'image'; evidence_role: EvidenceRole | null; declared_mime: string
  detected_mime: string | null; original_filename: string | null; declared_size: number; bytes_received: number
  upload_status: 'pending' | 'uploading' | 'stored' | 'rejected'; rejection_reason: string | null
  sha256: string | null; phash: string | null; duration_s: number | null; width: number | null; height: number | null
  capture_source: string | null; client_captured_at: string | null; stored_at: string | null; created_at: string
  url: string | null; preview_url: string | null; thumb_url: string | null; animal_id: string | null
}
export interface MediaSlotInput {
  kind: 'video' | 'image'; mime_type: string; size_bytes: number; client_file_ref?: string
  filename?: string; captured_at?: string; capture_source?: 'camera' | 'gallery'
  evidence_role?: EvidenceRole; latitude?: number; longitude?: number
}
export interface AnalysisResult {
  id: string; media_asset_id: string | null; module: string; module_version: string
  classification: 'operational' | 'experimental'; status: 'ok' | 'warning' | 'inconclusive' | 'not_run' | 'error'
  summary: string; details: Record<string, any>; limitations: string[]; created_at: string
}
export interface Job {
  id: string; status: string; attempts: number; max_attempts: number; last_error: string | null
  enqueued_at: string | null; started_at: string | null; finished_at: string | null
}
export interface Recording {
  id: string; animal_id: string; farm_id: string; purpose: RecordingPurpose; status: RecordingStatus
  status_detail: string | null; consent_storage: boolean; consent_research: boolean
  observation_id: string | null; insurance_case_id: string | null; client_ref: string | null
  submitted_at: string | null; completed_at: string | null; created_at: string
  media: Media[]; results: AnalysisResult[]; jobs: Job[]; animal_name: string | null; observation: Observation | null
  retry_allowed: boolean
}
export interface TimelineEvent {
  id: string; event_type: string; ref_type: string; ref_id: string; summary: Record<string, any>; occurred_at: string
}
export interface Flag {
  id: string; flag_type: string; severity: 'info' | 'warning' | 'high'; status: string; farm_id: string
  animal_id: string | null; case_id: string | null; media_asset_id: string | null; explanation: string
  details: Record<string, any>; resolution_note: string | null; resolved_at: string | null; created_at: string
}
export interface ReviewAction {
  id: string; kind: string; decision: string | null; requested_roles: string[] | null; note: string | null
  actor_id: string; actor_name: string | null; actor_role: string | null; created_at: string
}
export interface Policy {
  id: string; insurer_name: string; policy_number: string; sum_insured_inr: number | null
  start_date: string | null; end_date: string | null; tag_number: string | null
}
export interface Case {
  id: string; reference: string; animal_id: string; farm_id: string
  case_type: 'enrolment' | 'death_claim' | 'injury_claim' | 'other'
  status: 'open' | 'evidence_requested' | 'under_review' | 'verified' | 'not_verified' | 'closed'
  incident_date: string | null; description: string | null; decision: string | null; decided_at: string | null
  created_at: string; updated_at: string; animal_label: string | null; farm_name: string | null; open_flags: number
}
export interface CaseDetail extends Case {
  animal: Animal; policy: Policy | null
  evidence: { id: string; role: string; note: string | null; added_at: string; media: Media }[]
  flags: Flag[]; actions: ReviewAction[]
  checklist: { required_roles: string[]; missing_roles: string[]; consistency_notes: string[] }
  registration_media: Media[]; timeline: TimelineEvent[]
  model_runs: ModelRunOut[]; identity_queries: IdentityQueryOut[]
}
export interface Alert {
  id: string; species_group: string; current_thi: number; current_level: RiskLevel; peak_thi: number
  peak_level: RiskLevel; peak_time: string | null; threshold_set: string; reasons: any[]; actions: string[]; created_at: string
}
export interface Environment {
  farm_id: string
  weather: {
    id: string; provider: string; is_demo: boolean; latitude: number; longitude: number; observed_at: string
    fetched_at: string; temperature_c: number; relative_humidity: number; attribution: string
  } | null
  alerts: Alert[]; forecast_thi: { time: string; temperature_c: number; relative_humidity: number; thi: number }[]
  data_age_minutes: number | null
  thresholds: Record<string, { id: string; elevated: number; high: number; severe: number; source: string; note: string }>
  disclaimer_keys: string[]; error: string | null
}
export interface Notification {
  id: string; kind: string; title: string; params: Record<string, any>; link: string | null; read_at: string | null; created_at: string
}
export interface Grant {
  id: string; organisation: Org; can_view_profile: boolean; can_view_health: boolean; can_view_media: boolean
  can_review_insurance: boolean; can_add_health_records: boolean; granted_at: string; revoked_at: string | null
}
export const ACTIVE_STATES: RecordingStatus[] = ['PENDING', 'UPLOADING', 'QUEUED', 'PROCESSING', 'RETRYABLE']
export interface VetRecordInput {
  visit_date: string; vet_name?: string | null; findings?: string | null; treatment?: string | null; follow_up_date?: string | null
}

// ---------- privacy operations (backend PrivacyRequest* / LegalHold* schemas) ----------
export type PrivacyKind = 'access' | 'correction' | 'erasure' | 'grievance' | 'consent' | 'other'
export type PrivacyStatus =
  | 'received' | 'in_progress' | 'waiting_for_requester' | 'on_hold' | 'completed' | 'rejected'
export interface PrivacyRequestIn { kind: PrivacyKind; details?: string | null }
export interface PrivacyRequest {
  id: string; kind: PrivacyKind; status: PrivacyStatus; details: string | null; response_note: string | null
  created_at: string; updated_at: string; due_at: string; completed_at: string | null
}
export interface PrivacyRequestAdmin extends PrivacyRequest {
  user_id: string; requester_role: string | null; overdue: boolean
  erasure_report: Record<string, unknown> | null; active_holds: number
}
export interface PrivacyRequestPatch { status: PrivacyStatus; response_note?: string | null }
export type LegalHoldScope = 'user' | 'farm' | 'animal' | 'insurance_case'
export interface LegalHoldIn { scope: LegalHoldScope; scope_id: string; reason: string; reference?: string | null }
export interface LegalHold {
  id: string; scope: LegalHoldScope; scope_id: string; reason: string; reference: string | null
  created_at: string; released_at: string | null
}
export interface PrivacyNotice {
  notice_version: string; reviewed: boolean; data_fiduciary: string | null
  contact: { name: string | null; phone: string | null; email: string | null }
  purposes: { id: string; required: boolean }[]
}
