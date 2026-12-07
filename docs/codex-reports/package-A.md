# Package A report — farmer capture, upload recovery and accessibility

## 1. Summary by workflow

- **Capture and preflight:** allowed media MIME/extensions, empty files, size limits, duplicate files and HEIC/HEIF are checked before any API slot call. Supported extensions normalize empty/incorrect generic browser MIME values to backend MIME types. Decodable HEIC converts to JPEG, capped to a 2560 px long edge; unsupported decoding gives iPhone “Most Compatible” guidance. `captured_at` uses the source file’s `lastModified`.
- **Upload/resume:** Record, Home and app recovery now call the same `uploadManager.resumeNow` entry point. It owns per-draft single flight, Web Locks plus the localStorage lease fallback, auto-resume at startup/reconnect/visibility, retry scheduling, and progress/state subscriptions. Each file gets one persisted `clientFileRef`; it is sent as `client_file_ref` for server slot idempotency. Existing `recordingId`, media slot IDs and server byte offsets continue to drive resume.
- **Recovery and classification:** transient network/408/429/5xx failures pause with persisted capped exponential delays of 30 seconds, 1 minute, 2 minutes, then 5 minutes. Home shows the next retry and a Retry now action. 401 becomes sign-in-required and is retried when a signed-in session starts; 403/404 and other permanent 4xx become blocked with the server code. A lock held by another tab has no failure-state side effect. A 422 file rejection keeps the code on that file and allows the other files to finish; the rejected file can be removed and the rest resumed.
- **Processing retry:** when the server returns `retry_allowed`, RecordingResult offers “Try processing again” and handles 409/429 messages.
- **Storage/camera/accessibility:** draft state updates patch the current IndexedDB row transactionally, preserving concurrent media/recording IDs. Missing blobs are marked lost. Camera track/page interruptions retain captured data, and upload progress/errors are announced; Record errors receive focus and retry/removal controls meet the 44 px touch target minimum.

## 2. Files changed/added

- `frontend/src/App.tsx` — wires manager start/stop to the signed-in farmer session.
- `frontend/src/api/types.ts` — adds optional `Recording.retry_allowed` for the lead’s API addition.
- `frontend/src/api/upload.ts` — adds optional `SlotMeta.client_file_ref`.
- `frontend/src/components/CameraRecorder.tsx` — handles interrupted tracks, hidden page, overconstrained retry and camera-in-use error.
- `frontend/src/i18n/en.ts` — localized preflight, retry, rejection and processing retry messages.
- `frontend/src/i18n/ta.ts` — matching Tamil messages; **needs native-speaker review**.
- `frontend/src/lib/drafts.ts` — stores attempt count and per-file ref/state; patches state using a latest-row IndexedDB transaction.
- `frontend/src/lib/mediaPrecheck.ts` — checks file types/limits, converts HEIC and detects duplicate selections.
- `frontend/src/lib/submitDraft.ts` — persists stable file refs and continues remaining files after an individual 422 rejection.
- `frontend/src/lib/uploadManager.ts` — unified upload entry point, single flight, leases, auto-resume, progress subscriptions, classification and backoff.
- `frontend/src/pages/farmer/Home.tsx` — displays subscribed status, next retry time, Retry now and rejected-file removal.
- `frontend/src/pages/farmer/Record.tsx` — uses manager, preflights selections and displays localized file errors.
- `frontend/src/pages/farmer/RecordingResult.tsx` — adds retry-processing action and handles server retry errors.
- `frontend/src/__tests__/mediaPrecheck.test.ts` — preflight, duplicate and HEIC tests.
- `frontend/src/__tests__/recordingRetry.test.ts` — verifies retry endpoint request.
- `frontend/src/__tests__/submitDraft.test.ts` — verifies stable client file ref, 422 per-file continuation and lost blob handling.
- `frontend/src/__tests__/uploadManager.test.ts` — verifies state classification, latest-row preservation, single flight, lock behavior, backoff, retry bypass and reconnect/visibility.
- `frontend/src/__tests__/uploadSingleFlight.integration.test.ts` — verifies concurrent manager callers create one slot and upload once.
- `CODEX_REPORT.md` — final package handoff.

## 3. Migrations

- None. No backend schema changed.

## 4. API/contract changes

- `POST /recordings/{id}/media`: frontend now sends optional `client_file_ref`, generated and stored once per draft file. This worktree adds it to `SlotMeta`; the backend implementation is owned by the lead’s parallel package and must accept it for server-side slot idempotency.
- Recording responses: frontend type adds optional `retry_allowed`; RecordingResult calls `POST /recordings/{id}/retry` only when true. Backend response field and endpoint are also expected from the lead’s package.
- No changes to `backend/app/schemas/common.py` were made from this package. These two frontend additions are intentionally aligned to the requested incoming backend contract and are not independently verifiable until the lead merges that work.

## 5. Tests and commands

- New test names: `media preflight > rejects empty and oversized files before upload`; `media preflight > rejects unsupported extensions and detects duplicate selection`; `media preflight > infers backend MIME types from supported extensions when browsers return an empty type`; `media preflight > converts decodable HEIC to JPEG and guides when decoding fails`; `failed recording retry > posts to the retry endpoint for the recording`; `slot idempotency reference > sends the same client_file_ref after a lost slot-create response`; `slot idempotency reference > keeps later files when one media slot is rejected with 422`; `slot idempotency reference > marks a missing stored blob lost and stops before any request`; eight `upload manager` cases covering single flight/lock, stale row, auth resume, permanent errors, backoff/retry-now and online/visibility; and `Record and automatic recovery share upload single flight > creates one slot and uploads a file once for concurrent callers`.
- `cd frontend && npx vitest run --no-cache` — **10 test files passed, 31 tests passed**.
- `cd frontend && npx tsc -b` — **passed** (exit code 0).
- A fake IndexedDB package is not present in the existing frontend dependencies, so manager/draft orchestration tests use a deterministic in-memory draft store mock; no package was installed.
- Backend tests were not run; this package edits frontend code only.

## 6. Known gaps, verification limits and risks

- Real iPhone/Android browsers, Safari HEIC decoding, browser storage eviction, flaky physical networks, PostgreSQL and Redis were not available for verification.
- Server-side `client_file_ref`, `retry_allowed`, retry endpoint, `duplicate_in_recording`, and `storage_unavailable_retry` must be present after the lead merges the parallel backend package.
- Tamil text needs native-speaker review.

## 7. Requests to the lead

- Ensure the backend accepts optional `client_file_ref` and returns the same media slot for retries; expose `retry_allowed` and `POST /recordings/{id}/retry` with `recording_not_retryable` (409) and `retry_rate_limited` (429); and return the planned duplicate 422 / storage 503 codes. The frontend is wired to that contract but the backend was outside this package’s ownership.
