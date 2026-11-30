# MaaduCare data model

Source of truth: SQLAlchemy models in `backend/app/models/*.py` and the Alembic migrations in
`backend/alembic/versions/` (`91bb7d606fdf` initial schema, then `de5b1eddb89c` review fixes). The review-fix
migration added `analysis_results.processing_job_id`, the `client_ref` unique constraint, the
`RESTRICT` change on `evidence_items.case_id` and `review_actions.case_id`, and removed the foreign keys on
`audit_events`.

The latest migration is `242f068826f6` (file `20261127_242f068826f6_privacy_requests_legal_holds_media_.py`,
revises `8576b0b7bfca`). It is additive: it creates the `privacy_requests` and `legal_holds` tables and adds
`media_assets.purged_at` and `media_assets.derived`. No existing rows are rewritten. Downgrading drops the two
tables, so export them first if they hold real requests.

## Conventions

- **Primary keys.** UUIDs (`uuid4`) on every table except `audit_events`, which uses an auto-incrementing `seq`.
- **Timestamps.** Most tables carry `created_at` and `updated_at` (UTC, timezone-aware) through the `TimestampMixin`.
  Append-only tables (`consents`, `farm_access_grants`, `review_actions`, `ownership_events`, `audit_events`) have
  only the time column they need.
- **Enums.** Stored as `VARCHAR(32)` with a `CHECK` constraint generated from the Python enum
  (`enum_col()` in `backend/app/models/enums.py`, `native_enum=False`). This is portable to PostgreSQL and SQLite,
  which the test suite uses. Adding a value needs a migration that changes the constraint. The enum classes are
  the single list of allowed values.
- **Free-text codes.** Some columns are plain `VARCHAR` with no enum, and their allowed values are checked only in
  the API schemas. Examples: `health_observations` symptom columns (`VARCHAR(20)`), `ownership_events.event`,
  `timeline_events.event_type`, `notifications.kind`, `analysis_results.module`.
- **Foreign keys.** Every FK is listed in its table section with its `ON DELETE` action. "NO ACTION" means no
  `ON DELETE` clause was given, so the database default applies and a delete of the referenced row fails while
  rows still point to it.
- **Naming.** Constraint names follow the convention in `backend/app/core/db.py` (`ix_`, `uq_`, `ck_`, `fk_`, `pk_`).
- **Hard deletion.** The API never hard-deletes farmer, animal, case, media or user records. Deletions are soft
  (`media_assets.deleted_at`) or are revocations (`revoked_at`). Operator-run erasure
  (`POST /api/v1/admin/privacy/requests/{id}/erase`) is the only path that removes personal rows, and only some of
  them (notifications, animal identifiers, weather cache). Everything else is anonymised in place. See
  [Erasure and tombstones](#erasure-and-tombstones).

## Entity relationship diagram

The diagram shows the main tables and their relationships. Column details are in the sections below.
`audit_events` has no relationships by design (see its section).

```mermaid
erDiagram
    organisations ||--o{ users : "organisation_id (SET NULL)"
    organisations ||--o{ farm_access_grants : "organisation_id (CASCADE)"
    users ||--o{ consents : "user_id (CASCADE)"
    users ||--o{ notifications : "user_id (CASCADE)"
    users ||--o{ farms : "owner_id (RESTRICT)"
    users ||--o{ farm_memberships : "user_id (CASCADE)"
    farms ||--o{ farm_memberships : "farm_id (CASCADE)"
    farms ||--o{ farm_access_grants : "farm_id (CASCADE)"
    farms ||--o{ animals : "farm_id (RESTRICT)"
    farms ||--o{ weather_observations : "farm_id (CASCADE)"
    weather_observations ||--o{ environmental_alerts : "weather_observation_id (CASCADE)"
    media_assets |o--o{ animals : "profile_media_id (SET NULL)"
    animals ||--o{ animal_identifiers : "animal_id (CASCADE)"
    animals ||--o{ ownership_events : "animal_id (CASCADE)"
    animals ||--o{ insurance_policies : "animal_id (CASCADE)"
    animals ||--o{ timeline_events : "animal_id (CASCADE)"
    animals ||--o{ health_observations : "animal_id (CASCADE)"
    animals ||--o{ veterinary_records : "animal_id (CASCADE)"
    animals ||--o{ body_condition_scores : "animal_id (CASCADE)"
    health_observations ||--o| triage_assessments : "observation_id (CASCADE, unique)"
    health_observations |o--o{ recording_sessions : "observation_id (SET NULL)"
    animals ||--o{ recording_sessions : "animal_id (RESTRICT)"
    farms ||--o{ recording_sessions : "farm_id (RESTRICT)"
    users ||--o{ recording_sessions : "created_by_id (NO ACTION)"
    recording_sessions ||--o{ media_assets : "recording_id (RESTRICT)"
    recording_sessions ||--o{ processing_jobs : "recording_id (CASCADE)"
    recording_sessions ||--o{ analysis_results : "recording_id (CASCADE)"
    processing_jobs |o--o{ analysis_results : "processing_job_id (SET NULL)"
    media_assets |o--o{ analysis_results : "media_asset_id (CASCADE)"
    insurance_cases |o--o{ recording_sessions : "insurance_case_id (SET NULL)"
    animals ||--o{ insurance_cases : "animal_id (RESTRICT)"
    farms ||--o{ insurance_cases : "farm_id (RESTRICT)"
    insurance_policies |o--o{ insurance_cases : "policy_id (SET NULL)"
    insurance_cases ||--o{ evidence_items : "case_id (RESTRICT)"
    media_assets ||--o{ evidence_items : "media_asset_id (RESTRICT)"
    insurance_cases ||--o{ review_actions : "case_id (RESTRICT)"
    insurance_cases |o--o{ evidence_flags : "case_id (CASCADE)"
    media_assets |o--o{ evidence_flags : "media_asset_id (CASCADE)"
    farms ||--o{ evidence_flags : "farm_id (CASCADE)"
    animals |o--o{ evidence_flags : "animal_id (CASCADE)"
    users ||--o{ media_assets : "uploaded_by_id (NO ACTION)"
    users ||--o{ evidence_items : "added_by_id (NO ACTION)"
    users ||--o{ review_actions : "actor_id (NO ACTION)"
    users ||--o{ privacy_requests : "user_id (RESTRICT)"
    users |o--o{ privacy_requests : "handled_by_id (NO ACTION)"
    users ||--o{ legal_holds : "created_by_id (NO ACTION)"
```

## Identity, organisations and access

### organisations

- **Purpose.** Institutions (co-operatives, insurers, veterinary services, NGOs) that staff users belong to and
  that receive farm access grants.
- **Key columns.** `id`, `name` (200), `kind` (enum `org_kind`: `cooperative`, `insurer`, `veterinary`, `ngo`),
  timestamps.
- **Foreign keys.** None.
- **Indexes and constraints.** Primary key only.
- **Retention.** Reference data. Not deleted by the API. Removing one would null `users.organisation_id` and cascade
  its grants.

### users

- **Purpose.** Every account: farmers, vets, insurer reviewers, co-op admins and platform admins.
- **Key columns.** `id`, `phone` (20, unique, indexed, the login identifier), `full_name` (120), `password_hash`
  (Argon2id, 255), `role` (enum `user_role`: `farmer`, `vet`, `insurer`, `coop_admin`, `platform_admin`; default
  `farmer`), `organisation_id`, `preferred_language` (8, default `ta`), `is_active`, `token_version` (int, default 0; bumped on
  password change / sign-out-everywhere to revoke tokens), `is_demo`, timestamps.
- **Foreign keys.** `organisation_id` references `organisations.id`, **ON DELETE SET NULL**.
- **Indexes and constraints.** Unique on `phone`. Index on `organisation_id`.
- **Retention.** Deactivation (`is_active = false`) is how accounts are disabled. Account erasure is run by staff and
  anonymises the row rather than deleting it: `full_name` becomes `[erased]`, `phone` becomes `erased-<random hex>`,
  the password hash becomes an unusable random value, `is_active` is set to false and `token_version` is incremented.
  Rows that other records reference (animal identifiers, case reviews, audit `actor_id`s, privacy requests) keep the
  user row, so `users` is not cascaded from those tables. Skipped entirely when the user is under a legal hold.

### consents

- **Purpose.** Consent history per user and purpose. The latest row for each `(user, purpose)` is the current state.
- **Key columns.** `id`, `user_id`, `purpose` (enum `consent_purpose`: `data_storage`, `research_use`, `location`,
  `institutional_sharing`), `granted` (boolean), `notice_version` (20, currently `2026-11-v1`), `created_at`
  (set by the application with microsecond precision, server default as fallback, so two changes within one second
  still order correctly). No `updated_at`.
- **Foreign keys.** `user_id` references `users.id`, **ON DELETE CASCADE**.
- **Indexes and constraints.** Index on `user_id`. No uniqueness across purposes, so history accumulates.
- **Retention.** **Append-only history.** The API only inserts rows. A withdrawal is a new row with `granted = false`.
  Storage consent cannot be withdrawn through this endpoint. It goes through the erasure request. Erasure keeps these
  rows as the record of what was agreed (`consent_rows_retained` in the erasure report); the retention period is for
  the operator and counsel to confirm. The `CASCADE` on user deletion is not reached in normal operation, because
  users are anonymised, not deleted.

### farms

- **Purpose.** A holding where animals are kept. Each farm has one owner and any number of member farmers.
- **Key columns.** `id`, `owner_id`, `name` (120), `village`, `district`, `state`, `latitude` and `longitude`
  (rounded to 2 decimals, about 1 km, so they are not exact homestead locations), `is_demo`, timestamps.
- **Foreign keys.** `owner_id` references `users.id`, **ON DELETE RESTRICT**. A user who owns a farm cannot be
  hard-deleted.
- **Indexes and constraints.** Index on `owner_id`.
- **Retention.** Farms with animals, recordings or cases are never removed by the API. Renaming and relocating are
  updates.

### farm_memberships

- **Purpose.** Additional farmer-side users (family members) who may manage a farm. They get farmer-level access
  without a grant.
- **Key columns.** `id`, `farm_id`, `user_id`, `role` (20, default `member`), `created_at`.
- **Foreign keys.** `farm_id` references `farms.id`, **ON DELETE CASCADE**. `user_id` references `users.id`,
  **ON DELETE CASCADE**.
- **Indexes and constraints.** Unique `(farm_id, user_id)`. Indexes on `farm_id` and `user_id`.
- **Retention.** Membership is removed when the farm or the user is removed. The API has no endpoint to add members
  yet, so rows come from administrative action.

### farm_access_grants

- **Purpose.** The farmer's consent to share specific information about one farm with one institution. This is the
  main data-sharing control.
- **Key columns.** `id`, `farm_id`, `organisation_id`, `can_view_profile` (default true), `can_view_health`,
  `can_add_health_records` (write-level health access; only effective together with `can_view_health`),
  `can_view_media`, `can_review_insurance` (each default false), `granted_by_id`, `granted_at` (server default),
  `revoked_at` (nullable).
- **Foreign keys.** `farm_id` references `farms.id`, **ON DELETE CASCADE**. `organisation_id` references
  `organisations.id`, **ON DELETE CASCADE**. `granted_by_id` references `users.id`, **NO ACTION**.
- **Indexes and constraints.** Indexes on `farm_id` and `organisation_id`. No database uniqueness on active grants.
  The API revokes the previous active grant for the same organisation before inserting a new one.
- **Retention.** **Never deleted.** Revocation sets `revoked_at`, so access history stays auditable. Access checks
  ignore revoked rows (`revoked_at IS NULL`). Media links are re-checked against this table on each request, so a
  revocation takes effect immediately.

## Animals, identity and history

### animals

- **Purpose.** An individual cattle or buffalo, registered to one farm.
- **Key columns.** `id`, `farm_id`, `local_id` (40, the farmer-visible short ID), `name` (80), `species`
  (enum `species`: `cattle`, `buffalo`), `breed` (80), `sex` (enum `sex`, default `female`), `approx_birth_year`,
  `registration_date`, `status` (enum `animal_status`: `active`, `sold`, `deceased`, `transferred`), `profile_media_id`,
  `notes`, `is_demo`, timestamps.
- **Foreign keys.** `farm_id` references `farms.id`, **ON DELETE RESTRICT**. `profile_media_id` references
  `media_assets.id`, **ON DELETE SET NULL** (created with `use_alter`, because `media_assets` references animals too).
- **Indexes and constraints.** Unique `(farm_id, local_id)` (`uq_animals_farm_local_id`). Index on `farm_id`.
- **Retention.** Status changes (sold, deceased, transferred) are recorded as ownership events. The row is kept.
  Recordings and cases keep a `RESTRICT` reference, so an animal with history cannot be deleted.

### animal_identifiers

- **Purpose.** Ear tags and Pashu Aadhaar numbers as **recorded** by the farmer or vet. They are never checked
  against a government system.
- **Key columns.** `id`, `animal_id`, `kind` (enum `identifier_kind`: `pashu_aadhaar`, `ear_tag`, `insurance_tag`,
  `other`), `value` (40, upper-case, spaces removed), `source` (enum `identifier_source`: `farmer_entered`,
  `vet_recorded`, `document`), `verification_status` (enum `verification_status`: `unverified`, `verified`,
  `disputed`; default `unverified`), `verified_by_id`, `verified_at`, `created_by_id`, `created_at`.
- **Foreign keys.** `animal_id` references `animals.id`, **ON DELETE CASCADE**. `verified_by_id` and
  `created_by_id` reference `users.id`, **NO ACTION**.
- **Indexes and constraints.** Index on `animal_id`. Composite index `(kind, value)` used to detect the same identifier
  on different animals (creates `identifier_conflict` flags). **Not unique**, on purpose: conflicts must be visible
  rather than rejected.
- **Retention.** Rows are kept with their creator and verifier. Verification is a human attestation.

### ownership_events

- **Purpose.** Registration and status history of an animal, including moves between farms.
- **Key columns.** `id`, `animal_id`, `event` (VARCHAR 30: `registered`, `sold`, `deceased`, `transferred`,
  `status_change`), `from_farm_id`, `to_farm_id`, `event_date`, `note`, `recorded_by_id`, `created_at`.
- **Foreign keys.** `animal_id` references `animals.id`, **ON DELETE CASCADE**. `from_farm_id` and `to_farm_id`
  reference `farms.id`, **NO ACTION**. `recorded_by_id` references `users.id`, **NO ACTION**.
- **Indexes and constraints.** Index on `animal_id`.
- **Retention.** **Append-only** by application convention. Written by registration and status change endpoints.

### insurance_policies

- **Purpose.** An insurance policy covering one animal, used when a case is opened.
- **Key columns.** `id`, `animal_id`, `insurer_name` (120), `policy_number` (60), `sum_insured_inr`, `start_date`,
  `end_date`, `tag_number` (40), timestamps.
- **Foreign keys.** `animal_id` references `animals.id`, **ON DELETE CASCADE**.
- **Indexes and constraints.** Index on `animal_id` and on `policy_number`. Policy numbers are **not** unique across
  animals, because the same number can be entered for several tagged animals.
- **Retention.** Cases that reference a policy keep it through `insurance_cases.policy_id` (SET NULL). Removing a
  policy does not delete the case.

### timeline_events

- **Purpose.** A denormalised, per-animal history feed shown in the app and in case reports. Each row points at its
  source record.
- **Key columns.** `id`, `animal_id`, `event_type` (40), `ref_type` (40), `ref_id` (UUID), `summary` (JSON),
  `occurred_at` (defaults to now, or the observation time for observations), `actor_id`.
- **Foreign keys.** `animal_id` references `animals.id`, **ON DELETE CASCADE**. `actor_id` references `users.id`,
  **NO ACTION**. `ref_id` is polymorphic and has **no** foreign key.
- **Indexes and constraints.** Composite index `(animal_id, occurred_at)`.
- **Retention.** Derived data. It can be rebuilt from its sources, but the API does not rebuild it. Health-related
  event types are filtered at read time for callers without `health`.

## Health

### health_observations

- **Purpose.** Farmer- or vet-reported signs. Every field is optional, because "not recorded" is different from
  "normal".
- **Key columns.** `id`, `animal_id`, `recorded_by_id`, `observed_at`, ten symptom columns stored as `VARCHAR(20)`
  (`appetite`, `milk_yield_change`, `behaviour`, `udder_swelling`, `milk_appearance`, `gait`, `wounds`, `discharge`,
  `skin_coat`, `breathing`), `temperature_c` (float), `notes`, `created_at`.
- **Foreign keys.** `animal_id` references `animals.id`, **ON DELETE CASCADE**. `recorded_by_id` references `users.id`,
  **NO ACTION**.
- **Indexes and constraints.** Index on `animal_id`. Symptom values are checked in the API schemas only (no CHECK
  constraint).
- **Retention.** Clinical input. Kept with the animal. Cascades only if the animal is removed.

### triage_assessments

- **Purpose.** The output of the rule engine for one observation. This is referral guidance, not a diagnosis.
- **Key columns.** `id`, `observation_id` (unique), `animal_id`, `level` (enum `triage_level`: `monitor`,
  `contact_vet`, `urgent`), `engine_version` (20, currently `triage-rules-1.0`), `fired_rules` (JSON: id, level,
  reason key, inputs), `inputs_used` (JSON), `recommendations` (JSON), `limitations` (JSON), `created_at`.
- **Foreign keys.** `observation_id` references `health_observations.id`, **ON DELETE CASCADE**. `animal_id`
  references `animals.id`, **ON DELETE CASCADE**.
- **Indexes and constraints.** Unique `observation_id` (one assessment per observation). Index on `animal_id`.
- **Retention.** Stores the rule version and the inputs, so an old decision can be explained later. Kept with the
  observation.

### veterinary_records

- **Purpose.** Visit records written by a vet (findings and treatment). The platform never generates these.
- **Key columns.** `id`, `animal_id`, `recorded_by_id`, `visit_date`, `vet_name` (120), `findings` (text),
  `treatment` (text), `follow_up_date`, `created_at`.
- **Foreign keys.** `animal_id` references `animals.id`, **ON DELETE CASCADE**. `recorded_by_id` references
  `users.id`, **NO ACTION**.
- **Indexes and constraints.** Index on `animal_id`.
- **Retention.** Clinical record. Append-only by convention. The API has no update or delete endpoint.

### body_condition_scores

- **Purpose.** Manual body condition score (1-5, in 0.25 steps) by a farmer or vet.
- **Key columns.** `id`, `animal_id`, `score` (float), `assessed_by_id`, `assessor_role` (VARCHAR 20, a snapshot of the
  assessor's role), `assessed_on`, `note`, `created_at`.
- **Foreign keys.** `animal_id` references `animals.id`, **ON DELETE CASCADE**. `assessed_by_id` references
  `users.id`, **NO ACTION**.
- **Indexes and constraints.** `CHECK (score >= 1 AND score <= 5)` (`ck_body_condition_scores_score_range`). The
  0.25-step rule is enforced only by the API. Index on `animal_id`.
- **Retention.** Append-only by convention.

## Recordings, media and processing

### recording_sessions

- **Purpose.** One capture session for one purpose on one animal. It groups one or more media files and owns the
  processing lifecycle.
- **Key columns.** `id`, `animal_id`, `farm_id`, `created_by_id`, `purpose` (enum `recording_purpose`: `mobility`,
  `identity`, `health`, `insurance`), `status` (enum `recording_status`: `PENDING`, `UPLOADING`, `QUEUED`,
  `PROCESSING`, `COMPLETED`, `FAILED`, `RETRYABLE`, `INCONCLUSIVE`; uppercase by design), `status_detail`,
  `consent_storage` and `consent_research` (snapshots of the consent given for this recording), `observation_id`,
  `insurance_case_id`, `client_ref` (64, client idempotency key), `submitted_at`, `completed_at`, timestamps.
- **Foreign keys.** `animal_id` and `farm_id` reference `animals.id` and `farms.id`, **ON DELETE RESTRICT**.
  `created_by_id` references `users.id`, **NO ACTION**. `observation_id` references `health_observations.id`,
  **ON DELETE SET NULL**. `insurance_case_id` references `insurance_cases.id`, **ON DELETE SET NULL**.
- **Indexes and constraints.** Unique `(created_by_id, client_ref)` (`uq_recording_client_ref`). Several rows with a
  NULL `client_ref` are allowed, because SQL unique constraints treat NULLs as distinct. Indexes on `animal_id`,
  `farm_id`, `insurance_case_id` and `status`.
- **Retention.** The consent snapshot records what the farmer agreed to at capture time. Recordings linked to
  insurance cases are evidence and are not removed by the API.

### media_assets

- **Purpose.** One uploaded file: a video or an image. It holds upload state, verified metadata, fingerprints and
  the storage key.
- **Key columns.** `id`, `farm_id`, `animal_id`, `recording_id`, `uploaded_by_id`, `kind` (enum `media_kind`:
  `video`, `image`), `evidence_role` (VARCHAR 32), `declared_mime` (80), `detected_mime` (80, from the magic bytes),
  `original_filename` (200, display only, never used as a path), `storage_key` (255, unique, under `objects/`),
  `declared_size` and `bytes_received` (bigint), `upload_status` (enum `upload_status`: `pending`, `uploading`,
  `stored`, `rejected`), `rejection_reason`, `sha256` (64), `phash` (16, 64-bit perceptual hash in hex),
  `duration_s`, `width`, `height`, `media_info` (JSON ffprobe summary), `client_captured_at`, `capture_source`
  (`camera` or `gallery`), `latitude` and `longitude` (only when the farmer shares location for this capture),
  `stored_at`, `deleted_at`, `purged_at`, `derived`, timestamps.
- **`purged_at`** (timestamptz, nullable). Set once the original and every derived object are gone from storage. A
  row with `deleted_at` set and `purged_at` NULL has a purge pending. The worker sweeper retries those every minute
  (`app/services/storage_ops.py`). Rows soft-deleted before this column existed keep `purged_at` NULL, so the
  sweeper re-checks them once.
- **`derived`** (JSON, nullable). The derived variants written by processing, such as `["thumb", "preview"]`. Stored
  under `derived/{asset_id}/`. NULL for rows processed before 2026-11-27.
- **Foreign keys.** `farm_id` references `farms.id` and `recording_id` references `recording_sessions.id`, both
  **ON DELETE RESTRICT**. `animal_id` references `animals.id`, **ON DELETE RESTRICT**. `uploaded_by_id` references
  `users.id`, **NO ACTION**.
- **Indexes and constraints.** Unique `storage_key`. Indexes on `farm_id`, `animal_id`, `recording_id`, `phash` and
  `sha256` (the last two drive duplicate detection).
- **Retention.** **Evidence cannot be deleted.** If a row appears in `evidence_items`, the API refuses the delete
  (409 `retained_as_insurance_evidence`), and the `RESTRICT` on `evidence_items.media_asset_id` blocks deletion at the
  database level. Otherwise, a farmer delete sets `deleted_at` (soft delete) and then removes the bytes and the
  `derived/` files. A recording that is queued, processing or retryable cannot be deleted. The `RESTRICT`
  references mean a media row cannot be hard-deleted while its recording exists.

### processing_jobs

- **Purpose.** One attempt-tracked run of the analysis pipeline for a recording. Each submit and each admin requeue
  creates a new row.
- **Key columns.** `id`, `recording_id`, `kind` (40, default `process_recording`), `status` (enum `job_status`:
  `queued`, `running`, `succeeded`, `failed`, `retryable`), `attempts`, `max_attempts` (default 3), `queue_job_id`
  (64, the Redis job ID), `last_error` (text, truncated to 4000 characters), `enqueued_at`, `started_at`,
  `finished_at`, timestamps.
- **Foreign keys.** `recording_id` references `recording_sessions.id`, **ON DELETE CASCADE**.
- **Indexes and constraints.** Indexes on `recording_id` and `status`. PostgreSQL is the source of truth for job state.
  Redis is only the delivery mechanism.
- **Retention.** Job history is kept, including superseded runs, so the number of attempts and errors is always
  visible.

### analysis_results

- **Purpose.** One structured output of one analysis module for a recording. Optionally scoped to one media file.
- **Key columns.** `id`, `recording_id`, `media_asset_id` (nullable), `processing_job_id` (nullable), `module` (40, for
  example `media_quality`, `recording_suitability`, `evidence_integrity`, `animal_presence`, `gait_screening`,
  `triage`), `module_version` (20), `classification` (20, default `operational`; `experimental` for `animal_presence`
  and `gait_screening`), `status` (enum `result_status`: `ok`, `warning`, `inconclusive`, `not_run`, `error`),
  `summary` (text key), `details` (JSON), `limitations` (JSON list), `created_at`. No `updated_at`.
- **Foreign keys.** `recording_id` references `recording_sessions.id`, **ON DELETE CASCADE**. `media_asset_id`
  references `media_assets.id`, **ON DELETE CASCADE**. `processing_job_id` references `processing_jobs.id`,
  **ON DELETE SET NULL** (added in the review-fix migration, so results of re-runs are kept per job).
- **Indexes and constraints.** Indexes on `recording_id` and `processing_job_id`.
- **Retention.** Append-only. A retry of the same job first deletes that job's partial results. Results from earlier
  jobs stay as history. The API shows only the newest job's results.

## Insurance cases and review

### insurance_cases

- **Purpose.** A claim or enrolment case for one animal, opened by the farmer and decided by a reviewer.
- **Key columns.** `id`, `animal_id`, `farm_id`, `policy_id` (nullable), `case_type` (enum `case_type`: `enrolment`,
  `death_claim`, `injury_claim`, `other`), `status` (enum `case_status`: `open`, `evidence_requested`, `under_review`,
  `verified`, `not_verified`, `closed`; default `open`), `reference` (30, unique, `MC-YYMM-XXXXXX`), `incident_date`,
  `description`, `opened_by_id`, `assigned_reviewer_id`, `decision` (enum `case_decision`), `decided_at`, timestamps.
- **Foreign keys.** `animal_id` and `farm_id` reference `animals.id` and `farms.id`, **ON DELETE RESTRICT**.
  `policy_id` references `insurance_policies.id`, **ON DELETE SET NULL**. `opened_by_id` and `assigned_reviewer_id`
  reference `users.id`, **NO ACTION**.
- **Indexes and constraints.** Unique `reference`. Indexes on `animal_id`, `farm_id` and `status`.
- **Retention.** Cases are never deleted through the API. Closed and decided cases are kept for audit. Reopening
  clears the decision, but the earlier decision remains in `review_actions`.

### evidence_items

- **Purpose.** The link between a case and a media file that serves as evidence. Each item has a role, such as
  `muzzle_photo`.
- **Key columns.** `id`, `case_id`, `media_asset_id`, `role` (enum `evidence_role`: `registration_photo`,
  `ear_tag_photo`, `muzzle_photo`, `coat_photo`, `incident_photo`, `video`, `other`), `added_by_id`, `added_at`,
  `note`.
- **Foreign keys.** `case_id` references `insurance_cases.id`, **ON DELETE RESTRICT** (changed from CASCADE in the
  review-fix migration). `media_asset_id` references `media_assets.id`, **ON DELETE RESTRICT**. `added_by_id`
  references `users.id`, **NO ACTION**.
- **Indexes and constraints.** Unique `(case_id, media_asset_id)`. Indexes on `case_id` and `media_asset_id`.
- **Retention.** This table is what places a file under retention. Deleting an item is not offered by the API.
  Removing a case or media file would otherwise destroy evidence, so both are `RESTRICT`.

### evidence_flags

- **Purpose.** An anomaly that needs human review. A flag is never proof of fraud, and it never rejects a case on
  its own.
- **Key columns.** `id`, `flag_type` (enum `flag_type`: `exact_duplicate`, `near_duplicate`, `cross_animal_reuse`,
  `cross_case_reuse`, `identifier_conflict`, `timestamp_anomaly`, `missing_evidence`, `location_inconsistency`),
  `severity` (enum `flag_severity`: `info`, `warning`, `high`), `status` (enum `flag_status`: `open`, `acknowledged`,
  `dismissed`, `confirmed`; default `open`), `farm_id`, `animal_id` (nullable), `case_id` (nullable),
  `media_asset_id` (nullable), `related_key` (80, the other asset ID, identifier value or similar, used for
  de-duplication), `explanation` (text), `details` (JSON; reference fields are removed from the view when the caller
  cannot see the other record), `resolved_by_id`, `resolution_note`, `resolved_at`, `created_at`.
- **Foreign keys.** `farm_id` references `farms.id`, **ON DELETE CASCADE**. `animal_id` references `animals.id`,
  **ON DELETE CASCADE**. `case_id` references `insurance_cases.id`, **ON DELETE CASCADE**. `media_asset_id` references
  `media_assets.id`, **ON DELETE CASCADE**. `resolved_by_id` references `users.id`, **NO ACTION**.
- **Indexes and constraints.** Composite index `(flag_type, media_asset_id, related_key)` used by the de-duplication
  logic (it is not a unique constraint). Indexes on `farm_id`, `animal_id`, `case_id` and `status`.
- **Retention.** Flags are resolved, not deleted. The cascades exist for data-integrity reasons, but since the API never
  hard-deletes media, cases or animals, flags are kept for their full life.

### review_actions

- **Purpose.** Append-only reviewer activity on a case: comments, evidence requests, decisions and status changes.
- **Key columns.** `id`, `case_id`, `actor_id`, `kind` (enum `review_action_kind`: `comment`, `request_evidence`,
  `decision`, `status_change`), `decision` (enum `review_decision`: `verified`, `not_verified`,
  `needs_more_information`), `requested_roles` (JSON list of evidence roles requested from the farmer), `note`,
  `created_at`. No `updated_at`.
- **Foreign keys.** `case_id` references `insurance_cases.id`, **ON DELETE RESTRICT** (changed from CASCADE in the
  review-fix migration). `actor_id` references `users.id`, **NO ACTION**.
- **Indexes and constraints.** Index on `case_id`.
- **Retention.** **Append-only** by convention. This is the reviewer's record of why a decision was made. Reopening a
  case adds a row, so earlier decisions remain visible.

## Environment and notifications

### weather_observations

- **Purpose.** A cached weather reading for one farm from the provider (`open-meteo` or `demo`), with a short forecast.
- **Key columns.** `id`, `farm_id`, `provider` (30), `is_demo`, `latitude`, `longitude`, `observed_at` (the provider's
  "current" time), `fetched_at`, `temperature_c`, `relative_humidity`, `forecast` (JSON list of hourly values),
  `attribution` (200).
- **Foreign keys.** `farm_id` references `farms.id`, **ON DELETE CASCADE**.
- **Indexes and constraints.** Index on `farm_id`.
- **Retention.** Cache data. Kept so that alerts can be explained and so that the last good reading can be shown when
  the provider is down. Demo rows are labelled with `is_demo`.

### environmental_alerts

- **Purpose.** Heat-stress advisory generated from a weather observation. Advisories are regional, not measurements
  taken in the shed.
- **Key columns.** `id`, `farm_id`, `weather_observation_id`, `species_group` (30: `crossbred_cattle`,
  `indigenous_cattle`, `buffalo`), `current_thi` and `peak_thi` (float), `current_level` (enum `risk_level`:
  `low`, `elevated`, `high`, `severe`), `peak_level` (enum `peak_risk_level`, same values), `peak_time`,
  `threshold_set` (60), `reasons` (JSON), `actions` (JSON), `created_at` (indexed).
- **Foreign keys.** `farm_id` references `farms.id`, **ON DELETE CASCADE**. `weather_observation_id` references
  `weather_observations.id`, **ON DELETE CASCADE**.
- **Indexes and constraints.** Indexes on `farm_id` and `created_at`.
- **Retention.** Advisory history, read by the environment history endpoint and the institution dashboard.

### notifications

- **Purpose.** In-app messages for one user, such as a recording result, a case decision or an erasure request.
- **Key columns.** `id`, `user_id`, `kind` (40), `title` (200, an i18n key rather than text), `params` (JSON),
  `link` (255), `read_at`, `created_at`.
- **Foreign keys.** `user_id` references `users.id`, **ON DELETE CASCADE**.
- **Indexes and constraints.** Composite index `(user_id, created_at)`.
- **Retention.** Personal to the user. Erasure deletes all of a user's notifications. Only the 100 newest are returned by the API.

## Privacy operations

### privacy_requests

- **Purpose.** A data principal's request (access, correction, erasure, grievance, consent question, other) and its
  handling status. It is the trackable record; staff decide the outcome.
- **Key columns.** `id`, `user_id`, `kind` (enum `privacy_request_kind`: `access`, `correction`, `erasure`,
  `grievance`, `consent`, `other`), `status` (enum `privacy_request_status`: `received`, `in_progress`,
  `waiting_for_requester`, `on_hold`, `completed`, `rejected`; default `received`), `details` (text, the requester's own
  words, max 2000 characters at the API, cleared by erasure), `response_note` (text, shown to the requester; required
  when rejecting), `due_at` (timestamptz, not null), `handled_by_id`, `completed_at`, `erasure_report` (JSON, counts
  only, no personal data), `created_at`, `updated_at`.
- **Foreign keys.** `user_id` references `users.id`, **ON DELETE RESTRICT**. `handled_by_id` references `users.id`,
  **NO ACTION**.
- **Indexes and constraints.** Indexes on `user_id` and `status`. Enum columns are `VARCHAR(32)` with a CHECK
  constraint.
- **Retention.** The row is kept as the record of the request and of how it was handled. Erasure clears `details`
  and does not delete the row. `RESTRICT` is safe because users are never hard-deleted.
- **Limits.** A user may have at most 10 open requests (`received`, `in_progress`, `waiting_for_requester`,
  `on_hold`). Enforced in the API (429 `too_many_open_requests`).

### legal_holds

- **Purpose.** Prevents erasure of the records in its scope until it is released. The legal basis is an operator and
  counsel decision (`docs/PRIVACY_OPERATIONS.md`). The table only records it.
- **Key columns.** `id`, `scope` (enum `legal_hold_scope`: `user`, `farm`, `animal`, `insurance_case`), `scope_id`
  (UUID, the ID of the scoped record), `reason` (VARCHAR 300, must not contain personal data), `reference` (VARCHAR 120,
  for example a counsel or claim reference), `created_by_id`, `created_at` (server default now), `released_at`,
  `released_by_id`.
- **Foreign keys.** `created_by_id` and `released_by_id` reference `users.id`, **NO ACTION**. `scope_id` is polymorphic
  and has **no** foreign key, so a hold can name a record that is later removed. Erasure checks that the target exists
  when the hold is placed (404 `hold_target_not_found` otherwise).
- **Indexes and constraints.** Index on `scope_id`. The table has no `updated_at`.
- **Retention.** Holds are released, never deleted. A released hold stays as history and has no effect.

### Erasure and tombstones

Erasure is executed by staff with `POST /api/v1/admin/privacy/requests/{id}/erase`. It is implemented in
`backend/app/services/privacy.py` (`erase_user`). It does not hard-delete the structural rows, so foreign keys, the
audit chain and other people's records stay valid. Each step is skipped and counted when it is under a legal hold or
when the record is insurance evidence.

| Record | What erasure does |
|---|---|
| Media (`media_assets`) | `deleted_at` is set, `phash`, `sha256`, `latitude`, `longitude`, `original_filename` and `media_info` are cleared, and `derived` is emptied. The original and derived objects are removed from storage after the database commit. `purged_at` is set when nothing remains. Rows referenced by `evidence_items` are kept (`media_retained_evidence`). |
| Animals | `name`, `notes` and `profile_media_id` are cleared. Identifiers (`animal_identifiers`) are deleted. Observation `notes`, vet record `vet_name`, `findings` and `treatment`, and body-condition `note` are cleared. The row is kept. |
| Farms | `name` becomes `[erased]`; `village`, `district`, `state`, `latitude` and `longitude` are cleared. Active grants are revoked. Weather observations and their alerts are deleted. Recording `client_ref` values for the farm are cleared. |
| Notifications | All rows for the user are deleted. |
| Privacy requests | The requester's `details` are cleared. Rows are kept. |
| Account (`users`) | Anonymised as described under `users`. Skipped under a user-scope hold. |
| Consents | Kept. |

Every executed erasure writes an audit row (`privacy.erasure_executed`, counts only) and an entry in the erasure
ledger. The ledger is `ledger/erasures/<request_id>.json` in object storage, and holds only UUIDs, the completion
flag and a timestamp. After a backup is restored, `python -m app.cli reapply-erasures` replays the ledger, so a
restore cannot bring erased data back. Audit rows themselves are never edited.

## Audit log

### audit_events

- **Purpose.** A tamper-evident log of security- and privacy-relevant actions: logins are not included, but
  registrations, consent changes, grants, media access, case views and exports, job requeues, and similar actions are.
  Privacy operations (`privacy.*`), platform-admin reads (`admin.read`, `admin.media_read`) and erasure executions
  (`privacy.erasure_executed`, with counts only) are included too.
- **Key columns.** `seq` (primary key, auto-increment; `BIGINT`, or `INTEGER` on SQLite), `occurred_at` (indexed),
  `actor_id` (UUID, no foreign key), `actor_role` (20), `action` (60, indexed, for example `case.view`,
  `grant.create`, `media.stored`), `entity_type` (40), `entity_id` (40, indexed, a string so any ID type fits), `farm_id`
  (UUID, indexed, no foreign key), `details` (JSON), `prev_hash` (64), `hash` (64, unique).
- **Foreign keys.** **None, on purpose.** The IDs are part of the hashed content. `ON DELETE SET NULL` would rewrite
  history silently and break chain verification. The review-fix migration removed the two foreign keys that the
  initial schema had created.
- **Indexes and constraints.** Unique `hash`. Indexes on `occurred_at`, `action`, `entity_id` and `farm_id`.
- **Hash chain.** Each row stores `hash = sha256(prev_hash || canonical_json(event))`, where the canonical JSON has
  sorted keys and includes `occurred_at`, `actor_id`, `actor_role`, `action`, `entity_type`, `entity_id`, `farm_id` and
  `details`. The first row's `prev_hash` is 64 zeros. Appends are serialised with an advisory lock on PostgreSQL.
  `GET /api/v1/admin/audit/verify` recomputes the chain and reports the first broken `seq` and the reason.
- **Retention.** **Append-only and hash-linked.** The application only inserts rows. Editing or deleting a row breaks
  verification from that point on. The chain does not stop a database superuser from rewriting the whole chain. The
  guidance in `docs/SECURITY_AND_PRIVACY.md` covers exporting the latest hash externally. No database trigger enforces
  the append-only rule. It is enforced by the application code.

## Not in the model

- No table stores a government identifier check result. Pashu Aadhaar values are format-checked only.
- No table stores raw sensor data, keystrokes or device identifiers.
- Exact coordinates are not stored for farms or for media. Values are rounded (2 decimals for farms, 3 for media),
  and media coordinates are saved only when the farmer shares them for that capture.
