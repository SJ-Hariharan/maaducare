# Package B — final implementation report

## 1. Summary by workflow

- Upload slots accept optional `client_file_ref`. Repeating the same reference on the same recording returns the existing asset; the `(recording_id, client_file_ref)` unique constraint protects concurrent requests. Reusing a reference with different kind, MIME or size returns `409 client_file_ref_reused_for_different_media`.
- Upload completion maps storage failures in part-size/existence checks, prefix reads, finalize, recovery hashing, and rejected-part cleanup to `503 storage_unavailable_retry`. The asset remains unstored and can be completed after storage recovers.
- Same-offset chunk replays with identical bytes return the current received offset; wrong offsets return `409 offset_mismatch:<current_offset>`.
- Exact duplicate bytes inside one recording are rejected with `duplicate_in_recording` and the second storage object is removed. Cross-recording duplicates remain allowed and are flagged for human review.
- Owning farmers can retry a transiently exhausted recording at `POST /recordings/{id}/retry`. The route is audited and rate-limited to five calls per hour. Permanent failures and non-owner/staff requests are refused. `RecordingOut.retry_allowed` is true only for an eligible exhausted transient failure.
- Crashed processing jobs at their attempt limit now end as `FAILED` with `processing_error_after_retries`; they are not re-enqueued. Jobs below the limit are re-enqueued.
- Worker storage read failures remain transient and retry the job without rejecting the stored asset. Failed recordings produce no triage result or result timeline event, and result timeline events and evidence flags are not duplicated on reprocessing.
- The generated media matrix verifies zero-byte rejection, missing-moov MP4, a WebM without container duration, PNG bytes declared as JPEG, random bytes declared as MP4, 3GP, QuickTime, and videos below/above duration limits through the API and inline sandbox worker.

## 2. Files changed/added

- `backend/app/api/recordings.py` — slot idempotency, storage error mapping, same-recording duplicate rejection, retry route and eligibility.
- `backend/app/models/media.py` — nullable slot idempotency reference and unique constraint.
- `backend/app/schemas/common.py` — additive `MediaSlotIn.client_file_ref` and `RecordingOut.retry_allowed` fields.
- `backend/app/worker/queue.py` — terminal failure handling for crashed jobs at the attempt cap.
- `backend/app/worker/tasks.py` — suppress failed result timeline events and make result timeline writes idempotent.
- `backend/alembic/versions/20261207_a1b2c3d4e5f6_media_slot_idempotency.py` — nullable column and unique constraint migration.
- `backend/tests/test_processing_integrity.py` — focused retry, recovery, storage, slot, chunk, media matrix, and result propagation regressions.
- `frontend/src/api/types.ts` — mirrors the request/response additions.
- `frontend/src/api/upload.ts` — allows upload callers to pass `client_file_ref`.
- `docs/API.md` — documents the additive slot field, retry route, and stable error codes.
- `CODEX_REPORT.md` — this final report.

## 3. Migrations

- Revision `a1b2c3d4e5f6` (`20261207_a1b2c3d4e5f6_media_slot_idempotency.py`): adds nullable `media_assets.client_file_ref` (`VARCHAR(64)`) and unique constraint `uq_media_recording_client_file_ref` on `(recording_id, client_file_ref)`. Existing rows need no backfill and remain unchanged. Downgrade drops the constraint and nullable column. Upgrade, downgrade one revision, and upgrade again succeeded on a disposable SQLite database.

## 4. API and contract changes

- `POST /recordings/{id}/media`: optional `client_file_ref` (maximum 64 chars). Matching repeated requests return the existing `MediaOut`; conflicting metadata returns `409 client_file_ref_reused_for_different_media`.
- `POST /recordings/{id}/retry`: owner farmer only, transient failures exhausted only; responses include current `RecordingOut`. Stable errors: `recording_not_retryable`, `retry_rate_limited`.
- `RecordingOut.retry_allowed`: additive eligibility flag.
- Upload storage failures return `503 storage_unavailable_retry`; in-recording duplicate content returns 422 `duplicate_in_recording`.
- Backend schemas and frontend API types are updated together. `SlotMeta` in the frontend upload helper also exposes `client_file_ref`.

## 5. Tests and exact verification results

New test cases in `backend/tests/test_processing_integrity.py`:

- `test_same_bytes_in_one_recording_are_rejected_without_object`
- `test_chunk_storage_outage_is_retryable_503`
- `test_media_slot_client_file_ref_is_idempotent`
- `test_farmer_retry_processes_exhausted_recording_and_audits`
- `test_retry_refuses_permanent_failure_and_hides_recording_from_other_roles`
- `test_retry_rate_limit_is_sixth_call`
- `test_sweeper_caps_crashed_job_attempts`
- `test_complete_storage_failures_recover_without_duplicate_objects` (four operation parameters: `part_size`, `exists`, `read_part_head`, `finalize`)
- `test_processing_storage_read_failure_retries_without_rejecting_asset`
- `test_same_offset_chunk_replay_is_idempotent_and_wrong_offset_reports_resume_point`
- `test_adversarial_upload_and_processing_matrix`
- `test_failed_observation_recording_has_no_triage_or_result_event`
- `test_rerun_does_not_duplicate_timeline_or_evidence_flags`

Commands and results:

- `cd backend && .venv/bin/python -m pytest -o addopts= -q -W ignore tests/test_processing_integrity.py` — `16 passed in 6.55s`.
- `cd backend && .venv/bin/python -m pytest -q -W ignore -k "not redis_limiter_is_shared and not login_limit_enforced_through_redis"` — completed at `[100%]`; exit code 0. With pytest's configured extra quiet option removed for the count, the same selected suite reports `121 passed, 2 deselected in 46.05s`.
- `cd backend && .venv/bin/python -m pytest -q -o addopts= -W ignore -k "not redis_limiter_is_shared and not login_limit_enforced_through_redis"` — `121 passed, 2 deselected in 46.05s`.
- `cd frontend && npx vitest run --no-cache` — `Test Files 5 passed (5); Tests 14 passed (14)`.
- `cd frontend && npx tsc -b` — exit code 0, no output.
- `cd backend && MC_ENV=test MC_DATABASE_URL=sqlite:////tmp/maaducare-migration-check2.db .venv/bin/alembic upgrade head` — exit code 0.
- `cd backend && MC_ENV=test MC_DATABASE_URL=sqlite:////tmp/maaducare-migration-check2.db .venv/bin/alembic downgrade -1` — exit code 0.
- Repeated the same `alembic upgrade head` command after downgrade — exit code 0.

## 6. Known gaps, verification limits and risks

- The two Redis integration tests were intentionally excluded because the sandbox cannot bind localhost sockets. They need to run in the lead's Redis-enabled environment.
- PostgreSQL row-lock and simultaneous request behavior was not exercised; migration execution was verified on SQLite. A production PostgreSQL check remains useful.
- The generated adversarial test skips with an explicit reason if `ffmpeg` is unavailable. In this run, `ffmpeg` was available and the full matrix passed.
- `alembic upgrade head --sql` was also attempted but the repository's earlier SQLite batch migration requires a live connection for reflection; live disposable SQLite upgrade/downgrade/upgrade succeeded instead.
- No Tamil user-facing strings were added.

## 7. Requests to the lead

- Run the two Redis integration tests and PostgreSQL concurrency checks in the lead environment before release.
- Test the migration against the production PostgreSQL version as part of the integration/release run.
