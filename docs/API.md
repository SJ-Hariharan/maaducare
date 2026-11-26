# MaaduCare API reference

This document is derived from the FastAPI routers in `backend/app/api/*.py`, the schemas in
`backend/app/schemas/common.py`, the access rules in `backend/app/core/deps.py`, and the worker in
`backend/app/worker/tasks.py`. If this file and the code disagree, the code wins.

## Conventions

- **Base path.** Every router is mounted under `/api/v1`. Two operational endpoints sit outside it:
  `GET /api/health` (liveness, always `{"status": "ok"}`) and `GET /api/ready` (database and queue checks;
  returns `ok` or `degraded`).
- **Authentication.** Send `Authorization: Bearer <jwt>`. The token is an HS256 JWT issued by
  `POST /auth/login` or `POST /auth/register`, valid for 12 hours by default (`MC_ACCESS_TOKEN_MINUTES`). Tokens carry a `ver` claim; a password change or
  "sign out everywhere" invalidates all earlier tokens.
  Missing token returns 401 `not_authenticated`; bad, expired or inactive-user tokens return 401 `invalid_token`.
- **Format.** JSON in and out. UUIDs are strings. Timestamps are ISO 8601 with timezone. Enum values are the
  lowercase strings listed in `backend/app/models/enums.py` (recording statuses are uppercase).
- **Errors.** Application errors use `{"detail": "<code>"}`, where `<code>` is a snake_case machine code.
  Some codes carry a suffix after a colon, for example `offset_mismatch:<n>` or `incomplete_upload:<have>/<declared>`.
  Pydantic schema failures use FastAPI's standard list form under `detail`.
- **Role refusal vs. record hiding.** 403 means the caller's role may never perform the action (for example
  `only_farmer_opens_case`). Records the caller cannot see return **404**, not 403, so IDs cannot be probed
  (`farm_not_found`, `animal_not_found`, `recording_not_found`, `case_not_found`, `media_not_found`, ...).
- **Signed media URLs.** `MediaOut.url`, `thumb_url` and `preview_url` are short-lived HMAC-signed links of the form
  `/api/v1/media/{id}/content?u=&exp=&v=&sig=`. They work in `<img>` and `<video>` tags, which cannot send a
  Bearer header. They expire after `MC_MEDIA_URL_SECONDS` (600 s). Every fetch re-checks the signer's access, so a
  revoked grant stops working immediately. An expired or forged link returns 403 `invalid_or_expired_link`.

## Access model

Access is decided per farm and per scope by `can_access_farm()` in `deps.py`.

| Caller | Scopes available | Grant needed? |
|---|---|---|
| Farmer (owner or family member in `farm_memberships`) | All scopes on their own farms | No |
| Vet (`vet`) | profile, health, health_write, media, environment | Yes, an active `farm_access_grants` row for the caller's organisation with the matching flag |
| Insurer (`insurer`) | profile, media, insurance | Yes, same as above |
| Co-op admin (`coop_admin`) | profile, health, environment | Yes, same as above |
| Platform admin (`platform_admin`) | profile, health, media, insurance, environment | No (read support). Has no write scopes |

Scope to grant-flag mapping: `profile` and `environment` need `can_view_profile`; `health` needs `can_view_health`;
`health_write` needs **both** `can_view_health` and `can_add_health_records` (a view-only health grant never allows
writes); `media` needs `can_view_media`; `insurance` needs `can_review_insurance`. Grants are replaced (old row gets
`revoked_at`) rather than deleted. Farm members can record and manage animals like the owner, but **only the owner**
may edit the farm or create/revoke sharing grants (403 `only_farm_owner`).

`AnimalOut.viewer_can_add_health` tells the client whether the *requesting* user may add health records for that
animal, so the staff UI shows write actions only when the grant allows them.

In the tables below, "farmer" means owner or member of the farm. "Grant" means the institutional role plus an
active farm grant with the flag noted.

## Auth (`/auth`)

| Method | Path | Who may call | Request body | Response | Notes |
|---|---|---|---|---|---|
| POST | `/auth/register` | Anyone | `RegisterIn`: `phone` (10 to 13 digits, optional leading +), `full_name` (2-120), `password` (8-128), `preferred_language` (`ta` default, or `en`), `consent_data_storage` (must be true), `consent_research_use`, `consent_location` | 201 `TokenOut` (`access_token`, `token_type`, `user` as `UserOut`) | 422 `consent_data_storage_required`; 409 `phone_already_registered`. Creates a farmer and three consent rows. |
| POST | `/auth/login` | Anyone | `LoginIn`: `phone`, `password` | 200 `TokenOut` | 401 `invalid_credentials`; 429 `too_many_attempts` (8 failures per phone+client IP, or 20 per phone from any address, in 300 s; held in process memory). |
| GET | `/auth/me` | Any signed-in user | none | `UserOut` (includes `role`, `organisation`, `is_demo`) | |
| PATCH | `/auth/me` | Any signed-in user | `UserPatch`: `full_name?`, `preferred_language?` | `UserOut` | Role cannot be changed here. |
| GET | `/auth/me/consents` | Any signed-in user | none | list of `ConsentOut` | Latest row per purpose. |
| POST | `/auth/me/consents` | Any signed-in user | `ConsentIn`: `purpose`, `granted` | 201 `ConsentOut` | 422 `withdraw_storage_consent_via_erasure_request` (storage consent is withdrawn through erasure). Withdrawing `research_use` sets `consent_research = false` on all of the user's recordings; withdrawing `location` clears stored capture coordinates on the user's media. Capture location is only stored while location consent is granted. Audited as `consent.change` with counts. |
| POST | `/auth/me/password` | Any signed-in user | `PasswordChangeIn`: `current_password`, `new_password` (8-128) | 200 `TokenOut` (new token) | 400 `wrong_current_password`. Increments `token_version`, so all other sessions stop working. Audited. |
| POST | `/auth/me/sign-out-everywhere` | Any signed-in user | none | 204 | Increments `token_version`; every issued token, including the caller's, returns 401 `invalid_token`. For lost or shared phones. Audited. |
| POST | `/auth/me/erasure-request` | Any signed-in user | none | 202 `{"status": "received"}` | Audited, and notifies every platform admin by account id (no phone/name copied into notifications). Erasure itself is completed manually by the grievance officer. |

## Farms and organisations (`/farms`, `/organisations`)

| Method | Path | Who may call | Request body | Response | Notes |
|---|---|---|---|---|---|
| GET | `/farms` | Anyone with `profile` access to the farm | none | list of `FarmOut` (with `animal_count`) | Farmers see owned and member farms. Institutions see farms with `can_view_profile`. |
| POST | `/farms` | Farmer | `FarmIn`: `name` (1-120), `village?`, `district?`, `state?`, `latitude?`, `longitude?` | 201 `FarmOut` | 403 `only_farmers_create_farms`. Coordinates are rounded to 2 decimals (about 1 km). |
| GET | `/farms/{farm_id}` | `profile` | none | `FarmOut` | 404 `farm_not_found`. |
| PATCH | `/farms/{farm_id}` | Farm owner | `FarmPatch`: all `FarmIn` fields, optional | `FarmOut` | 403 `only_farm_owner` for members. Audited as `farm.update`. |
| GET | `/organisations` | Any signed-in user | none | list of `OrgOut` (`id`, `name`, `kind`) | Used when a farmer chooses an institution to grant access to. |
| GET | `/farms/{farm_id}/grants` | Farmer (`write`) | none | list of `GrantOut` | Includes revoked grants (history). |
| POST | `/farms/{farm_id}/grants` | Farm owner | `GrantIn`: `organisation_id`, `can_view_profile` (default true), `can_view_health`, `can_add_health_records`, `can_view_media`, `can_review_insurance` | 201 `GrantOut` | 403 `only_farm_owner`; 404 `organisation_not_found`. Any existing active grant for that organisation on the farm is revoked first. Audited as `grant.create`. |
| DELETE | `/farms/{farm_id}/grants/{grant_id}` | Farm owner | none | 204 | 403 `only_farm_owner`; 404 `grant_not_found`. Sets `revoked_at`; the row is kept. Revoking an already revoked grant is a no-op (original time kept, no second audit row). Audited as `grant.revoke`. In-progress uploads by that organisation's staff stop at the next chunk. |

## Animals, identifiers, health and timeline

| Method | Path | Who may call | Request body | Response | Notes |
|---|---|---|---|---|---|
| GET | `/farms/{farm_id}/animals` | `profile` | none | list of `AnimalOut` | Triage level and health data only when the caller also has `health`. Sorted by status, then `local_id`. |
| POST | `/farms/{farm_id}/animals` | Farmer (`write`) | `AnimalIn`: `local_id` (1-40), `name?`, `species` (`cattle`, `buffalo`), `breed?`, `sex` (default `female`), `approx_birth_year?` (1990-2100), `registration_date?`, `notes?`, `identifiers[]` | 201 `AnimalOut` | 409 `local_id_already_used_on_this_farm`; 422 `pashu_aadhaar_must_be_12_digits`. Also writes a `registered` ownership event and a timeline entry. |
| GET | `/animals` | Any signed-in user | none | list of `AnimalOut` | All animals across the caller's profile-accessible farms. Triage level is included for farmers only. |
| GET | `/animals/{animal_id}` | `profile` | none | `AnimalOut` | 404 `animal_not_found`. |
| PATCH | `/animals/{animal_id}` | Farmer (`write`) | `AnimalPatch`: `name`, `breed`, `sex` (cannot be cleared), `approx_birth_year`, `notes`, `profile_media_id` | `AnimalOut` | 422 `profile_media_must_belong_to_animal`. |
| POST | `/animals/{animal_id}/status` | Farmer (`write`) | `StatusChangeIn`: `status` (`active`, `sold`, `deceased`, `transferred`), `event_date`, `note?` | `AnimalOut` | Appends an ownership event and a timeline entry. |
| POST | `/animals/{animal_id}/identifiers` | Farmer (`write`) or vet (`health_write`) | `IdentifierIn`: `kind` (`pashu_aadhaar`, `ear_tag`, `insurance_tag`, `other`), `value` (1-40; stored upper-case, spaces removed) | 201 `IdentifierOut` | 422 `pashu_aadhaar_must_be_12_digits`. Starts `unverified`. Can raise an `identifier_conflict` flag. The check is format only; no government system is called. |
| POST | `/animals/{animal_id}/identifiers/{ident_id}/verify` | Vet (`health_write`) | Query `verified` (bool, default true) | `IdentifierOut` | 403 `only_vet_or_field_officer` for other roles. `false` sets `disputed`. This records a human check, not a government verification. |
| GET | `/animals/{animal_id}/policies` | `profile` | none | list of `PolicyOut` | |
| POST | `/animals/{animal_id}/policies` | Farmer (`write`) | `PolicyIn`: `insurer_name`, `policy_number`, `sum_insured_inr?`, `start_date?`, `end_date?`, `tag_number?` | 201 `PolicyOut` | |
| POST | `/animals/{animal_id}/observations` | Farmer (`write`) or vet (`health_write`) | `ObservationIn`: `observed_at?` and symptom enums (`appetite`, `milk_yield_change`, `behaviour`, `udder_swelling`, `milk_appearance`, `gait`, `wounds`, `discharge`, `skin_coat`, `breathing`), `temperature_c?` (30-45), `notes?` | 201 `ObservationOut` (includes `triage`) | Runs the rule engine (`triage-rules-1.0`) and stores a `TriageAssessment`. Triage is referral guidance, not a diagnosis. |
| GET | `/animals/{animal_id}/observations` | `health` | none | list of `ObservationOut`, newest first | |
| GET | `/observations/{obs_id}` | `health` on the animal's farm | none | `ObservationOut` | 404 `observation_not_found` or `animal_not_found`. |
| POST | `/animals/{animal_id}/vet-records` | Farmer (`write`) or vet (`health_write`) | `VetRecordIn`: `visit_date`, `vet_name?`, `findings?`, `treatment?`, `follow_up_date?` | 201 `VetRecordOut` | Findings are written by the vet. The platform does not generate them. |
| GET | `/animals/{animal_id}/vet-records` | `health` | none | list of `VetRecordOut` | |
| POST | `/animals/{animal_id}/bcs` | Farmer (`write`) or vet (`health_write`) | `BcsIn`: `score` (1-5 in 0.25 steps), `assessed_on`, `note?` | 201 `BcsOut` | The 0.25-step rule is enforced in the API. The database checks only 1-5. |
| GET | `/animals/{animal_id}/bcs` | `health` | none | list of `BcsOut` | |
| GET | `/animals/{animal_id}/timeline` | `profile` | none | list of `TimelineOut` (max 200, newest first) | Health event types (`observation`, `vet_visit`, `bcs`, `recording_result`, `recording_submitted`) are removed without `health`. |
| GET | `/animals/{animal_id}/export` | `health` | none | HTML page (print to PDF) | Printable consultation history. Includes a "not diagnoses" note. Audited as `animal.export`. |

## Recordings (`/recordings`)

| Method | Path | Who may call | Request body | Response | Notes |
|---|---|---|---|---|---|
| POST | `/recordings` | Farmer (`write` on the animal) or vet (`health_write`) | `RecordingIn`: `animal_id`, `purpose` (`mobility`, `identity`, `health`, `insurance`), `consent_storage` (must be true), `consent_research`, `observation_id?`, `insurance_case_id?`, `client_ref?` (max 64) | 201 `RecordingOut` (status `PENDING`) | 403 `role_cannot_record` for other roles; 422 `consent_storage_required`, `animal_not_active` (unless purpose is `insurance`), `observation_must_belong_to_animal`, `case_must_belong_to_animal`. **Idempotent** on `(created_by, client_ref)`: a retry returns the existing recording. |
| GET | `/recordings` | `media` | Query `animal_id?`, `status?`, `limit` (1-200, default 50) | list of `RecordingOut` | |
| GET | `/recordings/{rec_id}` | `media` | none | `RecordingOut` | 404 `recording_not_found`. Triage results and the linked observation are hidden without `health`. |
| POST | `/recordings/{rec_id}/media` | Creator only | `MediaSlotIn`: `kind` (`video`, `image`), `mime_type`, `size_bytes` (>0), `filename?`, `captured_at?`, `capture_source` (`camera`, `gallery`), `evidence_role?`, `latitude?`, `longitude?` (rounded to 3 decimals) | 201 `MediaOut` (`upload_status` `pending`) | 404 `recording_not_found` for non-creators; 409 `recording_already_submitted`; 422 `too_many_files` (over 8 files), `unsupported_video_type`, `unsupported_image_type`; 413 `video_too_large` (over 80 MiB), `image_too_large` (over 15 MiB); 429 `too_many_unfinished_uploads` (over 20 open slots per user). Images must be JPEG, PNG or WebP. |
| POST | `/recordings/{rec_id}/submit` | Creator only | none | 200 `RecordingOut` (status `QUEUED`) | 422 `no_completed_media`; 409 `uploads_still_in_progress`. **Idempotent**: if the recording has already left `PENDING`/`UPLOADING`, the current state is returned. |

## Media (`/media`)

The chunk, resume and complete endpoints belong to the recording upload flow and are described in detail in
[Recording upload protocol](#recording-upload-protocol).

| Method | Path | Who may call | Request body | Response | Notes |
|---|---|---|---|---|---|
| PUT | `/media/{asset_id}/chunk?offset=N` | Uploader only (404 `media_not_found` otherwise) | Raw bytes, at most 4 MiB | 200 `MediaOut` | 409 `offset_mismatch:<current>`, `upload_stored`, `upload_rejected`; 413 `chunk_size_invalid` (empty or over 4 MiB), `exceeds_declared_size`. The first chunk moves the recording to `UPLOADING`. |
| GET | `/media/{asset_id}/upload` | Uploader only | none | 200 `MediaOut` (`bytes_received`) | Resume point. The value is read from disk, not from the database. |
| POST | `/media/{asset_id}/complete` | Uploader only | none | 200 `MediaOut` (`upload_status` `stored`) | 409 `incomplete_upload:<have>/<declared>`, `upload_rejected`. Rejections are 422 (codes below). Idempotent once stored. |
| DELETE | `/media/{asset_id}` | Farmer (`write`) | none | 204 | Soft delete (`deleted_at`), then bytes are removed. 409 `retained_as_insurance_evidence` if the file is in any case. 409 `recording_is_being_processed` while queued, processing or retryable. Audited as `media.delete`. |
| GET | `/media/{asset_id}/content?u=&exp=&v=&sig=` | Holder of a valid signed link (no Bearer header) | none | File, inline, `Cache-Control: private, max-age=300` | `v` is `original`, `preview` (MP4) or `thumb` (JPEG). 403 `invalid_or_expired_link`; 404 `media_not_found` (deleted, signer inactive, or signer lost `media` access); 404 `media_variant_not_available`. |

## Insurance cases and evidence (`/insurance`, `/evidence-flags`)

Case reads use scope `write` for farmers and `insurance` for institutions. Case reads by non-farmers are audited
(`case.view`).

| Method | Path | Who may call | Request body | Response | Notes |
|---|---|---|---|---|---|
| POST | `/insurance/cases` | Farmer only (`write` on the animal) | `CaseIn`: `animal_id`, `case_type` (`enrolment`, `death_claim`, `injury_claim`, `other`), `incident_date?`, `description?`, `policy_id?` | 201 `CaseOut` (reference `MC-YYMM-XXXXXX`) | 403 `only_farmer_opens_case`; 422 `policy_must_belong_to_animal`. |
| GET | `/insurance/cases` | Farmer (`write`) or insurer / platform admin (`insurance`) | Query `status?`, `animal_id?` | list of `CaseOut` | |
| GET | `/insurance/cases/{case_id}` | Same as above | none | `CaseDetailOut`: animal, policy, evidence, flags, actions, checklist, registration media, timeline | 404 `case_not_found`. |
| POST | `/insurance/cases/{case_id}/evidence` | Farmer only | `EvidenceAttachIn`: `media_asset_id`, `role` (`registration_photo`, `ear_tag_photo`, `muzzle_photo`, `coat_photo`, `incident_photo`, `video`, `other`), `note?` | 201 `EvidenceItemOut` | 403 `only_farmer_adds_evidence`; 422 `media_not_available` (must be stored, not deleted, same animal); 409 `case_already_decided`, `already_attached`. |
| POST | `/insurance/cases/{case_id}/actions` | Insurer or platform admin | `ReviewActionIn`: `kind` (`comment`, `request_evidence`, `decision`, `status_change`), `note?`, `decision?`, `requested_roles?`, `status?` | 201 `ReviewActionOut` | 403 `only_reviewer`; 409 `case_already_decided_reopen_first`; 422 `describe_requested_evidence`, `decision_requires_reason`, `use_decision_for_outcomes`, `status_change_requires_reason`. A decision sets the case status; `needs_more_information` maps to `evidence_requested`. The farmer is notified for `request_evidence` and `decision`. |
| GET | `/evidence-flags` | Farmer (`write`) or insurer / platform admin (`insurance`) | Query `status` (default `open`), `limit` (1-500) | list of `FlagOut` | Identifiers of records the caller cannot see are removed and replaced with `other_record: outside_your_access`. |
| PATCH | `/evidence-flags/{flag_id}` | Insurer or platform admin | `FlagPatch`: `status` (`open`, `acknowledged`, `dismissed`, `confirmed`), `note` (3-2000) | 200 `FlagOut` | 403 `only_reviewer`; 404 `flag_not_found`. |
| GET | `/insurance/cases/{case_id}/report` | Same as case detail | none | HTML evidence report (SHA-256 list, checklist, flags, review history) | Audited as `case.export`. States that flags are not findings of fraud. |

## Environment (`/farms/{farm_id}/environment`)

Heat-stress advisories use the `environment` scope. Institutions also need `can_view_profile` on the farm.

| Method | Path | Who may call | Request body | Response | Notes |
|---|---|---|---|---|---|
| GET | `/farms/{farm_id}/environment` | Farmer, vet, co-op admin, platform admin (with grant where needed) | none | `EnvironmentOut`: `weather`, `alerts`, `forecast_thi` (up to 24 h), `data_age_minutes`, `thresholds`, `disclaimer_keys`, `error` | 404 `farm_not_found`. Insurers have no environment scope. |
| POST | `/farms/{farm_id}/environment/refresh` | Same as above | Query `provider` (`open-meteo` or `demo`, optional) | `EnvironmentOut` | 403 `demo_weather_only_for_farm_owner` when a non-farmer asks for `demo`. Provider failures return **200** with an `error` field and the last stored advisory. Provider timeout is 10 s. |
| GET | `/farms/{farm_id}/environment/history` | Same as above | Query `limit` (1-200, default 30) | list of `AlertOut` | |

## Notifications (`/notifications`)

All endpoints act on the caller's own notifications only.

| Method | Path | Who may call | Request body | Response | Notes |
|---|---|---|---|---|---|
| GET | `/notifications` | Any signed-in user | none | list of `NotificationOut` (latest 100) | `title` is an i18n key. |
| GET | `/notifications/unread-count` | Any signed-in user | none | `{"unread": n}` | |
| POST | `/notifications/{nid}/read` | Owner | none | 204 | 404 `notification_not_found`. |
| POST | `/notifications/read-all` | Any signed-in user | none | 204 | |

## Institution dashboard and platform admin (`/institution`, `/admin`)

| Method | Path | Who may call | Request body | Response | Notes |
|---|---|---|---|---|---|
| GET | `/institution/overview` | Vet, insurer, co-op admin, platform admin | none | Dict: `role`, `organisation`, `farms`, `animals`, `sections`, and role-specific lists | `health_attention` and `heat_alerts` (last 7 days) for vet, co-op admin and platform admin. `cases_by_status`, `open_flags`, `pending_cases` for insurer and platform admin. `recent_recordings` for vet and platform admin. Other roles get 403 `forbidden_role`. |
| GET | `/institution/farms` | Same as above | none | list of `{id, name, village, district, is_demo, animals}` | |
| GET | `/admin/jobs` | Platform admin | Query `status?` | list of `JobOut` (max 100) | Defaults to failed, retryable, queued and running jobs. |
| POST | `/admin/jobs/{job_id}/requeue` | Platform admin | none | 200 `JobOut` | 404 `job_not_found`. The old job is marked failed and a new job row is queued. History is kept. Audited as `job.requeue`. |
| GET | `/admin/audit` | Platform admin (all); co-op admin (own farms, without `case.*`, `flag.*`, `media.*` actions) | Query `farm_id?`, `limit` (1-500) | list of audit rows | 403 `forbidden_role` for other roles. Each row includes `hash`. |
| GET | `/admin/audit/verify` | Platform admin | none | `{"valid": true, "checked": n, "head": "<hash>"}` or `{"valid": false, "broken_at_seq", "reason"}` | Recomputes the hash chain. See [DATA_MODEL.md](DATA_MODEL.md#audit_events). |

---

## Recording upload protocol

Clients upload each recording as one or more media files. Each file goes through the sequence below. Retries are
safe at every step. The bytes are sent in raw form, never as multipart.

1. **Create the recording.** `POST /recordings` with `client_ref` set to a client-generated key. A retry after a
   lost response returns the same recording, so the client never creates duplicates.
2. **Reserve a media slot.** `POST /recordings/{id}/media` with the declared `kind`, `mime_type` and `size_bytes`.
   The response has the asset `id`. Nothing is stored yet.
3. **Send chunks.** `PUT /media/{id}/chunk?offset=N` with the raw bytes of one chunk, at most 4 MiB. `N` must equal
   the number of bytes already stored. If it does not, the response is 409 `offset_mismatch:<current>`, and the
   client should jump to the reported offset. The first chunk moves the recording from `PENDING` to `UPLOADING`.
4. **Resume after a dropped connection.** `GET /media/{id}/upload` returns `bytes_received`, read from disk. Continue
   step 3 from that offset.
5. **Complete the file.** `POST /media/{id}/complete` runs these checks, in order:
   - Exact size: stored bytes must equal `size_bytes`, otherwise 409 `incomplete_upload:<have>/<declared>`.
   - Magic-byte sniff: the first bytes must match a supported type. Otherwise 422 `unrecognised_file_type`.
     HEIC is refused with 422 `heic_not_supported_use_jpeg`.
   - Kind match: video or image must match the declared `kind`. Otherwise 422 `content_is_not_a_supported_video` or
     `content_is_not_a_supported_image`.
   - Video only, ffprobe: unreadable files return 422 `video_unreadable:<reason>`. Duration must be 3-60 s
     (`video_too_short`, `video_too_long`). Resolution may not exceed 4096 x 4096 pixels (`video_resolution_too_high`).
     Checks on duration apply when ffprobe reports a duration.
   - SHA-256 is computed, the file is moved to `objects/`, and the asset becomes `stored`.

   A rejected asset is marked `rejected`. Further chunk or complete calls return 409 `upload_rejected`, so the client
   must reserve a new slot. Completion is idempotent once the asset is stored.
6. **Submit.** `POST /recordings/{id}/submit` needs at least one stored file (422 `no_completed_media`) and no slot
   still `pending` or `uploading` (409 `uploads_still_in_progress`). The server creates a processing job, sets
   `QUEUED`, and adds evidence items when the recording is linked to an insurance case. Submit is idempotent.

### Recording state machine

```mermaid
stateDiagram-v2
    [*] --> PENDING: POST /recordings
    PENDING --> UPLOADING: first chunk stored
    UPLOADING --> QUEUED: POST /submit
    QUEUED --> PROCESSING: worker starts job
    PROCESSING --> COMPLETED: suitability ok and usable frames
    PROCESSING --> INCONCLUSIVE: retake needed or no usable frames
    PROCESSING --> RETRYABLE: transient error, attempts left
    RETRYABLE --> PROCESSING: RQ retry (15 s, then 60 s)
    RETRYABLE --> FAILED: attempts exhausted
    PROCESSING --> FAILED: permanent input error
    FAILED --> QUEUED: admin requeue (new job)
```

- `COMPLETED` and `INCONCLUSIVE` set `completed_at`. Both mean the pipeline finished. INCONCLUSIVE means the
  footage needs a retake or is not usable for the purpose.
- A permanent error (for example `no_stored_media`, `no_frames_decoded`, `image_not_decodable`) goes straight to
  `FAILED`, with the reason in `status_detail`. These are not retried.
- Other exceptions retry up to `max_attempts` = 3 (one run plus two RQ retries). The job timeout is 600 s. A
  sweeper re-queues jobs that were never pushed to Redis and jobs whose worker died.
- The `FAILED` status and `status_detail` `processing_error_after_retries` mean retries were exhausted.

### Analysis modules

Each run writes one `analysis_results` row per module (per asset where the module is per asset). Each row has a
`status` (`ok`, `warning`, `inconclusive`, `not_run`, `error`), a `classification` (`operational` or
`experimental`), a `summary` key, `details`, and `limitations`. Results from a re-run are tied to their job, so
older runs remain as history. `RecordingOut.results` shows only the newest job.

| Module | Scope | What it contains | Classification |
|---|---|---|---|
| `media_quality` | One per stored file | Per-frame brightness, contrast and sharpness (Laplacian variance). Usable-frame ratio, motion scores (median and p75, for video), perceptual hash, thumbnail and preview. Status is `ok` at 60% or more usable frames, `warning` if some are usable, `inconclusive` if none are. | operational |
| `recording_suitability` | Per recording | Checks for the purpose. Mobility: at least one video, at least 5 s, at least 60% usable frames, p75 motion at least 2.0. Identity: at least one usable frame. Every purpose: at least one usable frame. Status is `ok` or `inconclusive` (retake). This measures capture quality only. | operational |
| `evidence_integrity` | Per recording | Exact duplicates (SHA-256) and near duplicates (pHash distance at most 8). Matches across animals or cases, timestamp anomalies, and location inconsistency. Writes `evidence_flags`. Status is `warning` when there are findings. A duplicate is not fraud. | operational |
| `animal_presence` | Per recording | Output of an optional detector over up to 12 frames (`frames_with_animal`). Reports `not_run` when the detector is disabled or unavailable. Never blocks processing. | experimental |
| `gait_screening` | Mobility recordings only | Always `not_run`. No validated lameness model for Indian cattle or buffalo exists in this build. The video is kept for veterinary review. | experimental |
| `triage` | When the recording links an observation | Copies the observation's triage assessment: level, fired rules, recommendations and limitations. Hidden from callers without `health`. | operational |

## Error code index (selected)

| Code | HTTP | Where |
|---|---|---|
| `not_authenticated`, `invalid_token`, `invalid_credentials` | 401 | Auth |
| `forbidden_role`, `only_farmer_*`, `only_reviewer`, `only_vet_or_field_officer`, `role_cannot_record` | 403 | Role checks |
| `farm_not_found`, `animal_not_found`, `recording_not_found`, `media_not_found`, `case_not_found` | 404 | Record hiding |
| `local_id_already_used_on_this_farm`, `phone_already_registered`, `recording_already_submitted`, `offset_mismatch:<n>`, `upload_rejected`, `case_already_decided` | 409 | State conflicts |
| `consent_data_storage_required`, `consent_storage_required`, `animal_not_active`, `pashu_aadhaar_must_be_12_digits` | 422 | Validation |
| `chunk_size_invalid`, `video_too_large`, `image_too_large`, `exceeds_declared_size` | 413 | Upload size |
| `too_many_attempts`, `too_many_unfinished_uploads` | 429 | Rate and quota limits |
| `invalid_or_expired_link` | 403 | Signed media links |
