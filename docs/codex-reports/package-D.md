# Package D — Final report

## 1. What now works

- The authorization matrix builds one farmer world with two farmers, a processed recording, observation, vet record,
  insurance cases, evidence and flags, two organizations per staff role, view and write vets, a revoked vet and an
  operator. The matrix asserts **165 actor/resource read combinations** across 11 actors and 15 object resources, and
  checks scoped audit, privacy-request, notification and flag-list reads.
- A router introspection meta-test checks every ID-bearing method/path in the eight owned API routers against a
  41-route manifest. A second test calls each manifest route with the unrelated farmer and checks its expected 404 or
  deliberate 403 role refusal.
- Grant revocation now has same-request regressions for farm, animal, health, policy, recording, case and flag routes,
  plus a signed media URL minted before revocation. The next request is denied; signed media returns 404.
- Veterinarians can read shared health records on view grants and add vet records only with write scope. Co-op and
  insurer dashboards and record visibility are checked independently.
- **Fixed authorization bug:** `GET /animals/{animal_id}/policies` used the general profile scope, exposing policy
  data to vets/co-op admins. It now requires insurance scope.
- **Fixed authorization bug:** insurers with general media access could read health-purpose recordings from the
  recording detail/list APIs. Those reads now require an insurance-purpose recording attached to an
  insurance-accessible case. Case evidence remains available through case review.
- Evidence flag creation, acknowledgement and dismissal tests verify case status does not change and animals remain
  distinct. A decision without a reason is rejected; a reasoned human action records the outcome. The evidence-check
  service and staff flag wording were reviewed; their text is observational and contains no accusation.
- Staff detail pages show a clear no-longer-shared state for 403/404. Growing case, flag, job, audit and privacy lists
  now accept offset pagination and have previous/next UI controls. Empty states were added for staff animals, evidence,
  history, recordings and audit events.

Workflow walkthrough and current gaps: [docs/STAFF_WORKFLOWS.md](/Users/hariharan/Desktop/claude/maaducare-wt/d-staff-workflows/docs/STAFF_WORKFLOWS.md).

## 2. Files changed/added

- `backend/app/api/animals.py` — policy reads now require the insurance grant.
- `backend/app/api/recordings.py` — insurer recording reads are limited to insurance-purpose recordings with an
  accessible case.
- `backend/app/api/institution.py` — adds `limit`/`offset` to job and audit lists.
- `backend/app/api/insurance.py` — adds `limit`/`offset` to case and flag lists.
- `backend/app/api/privacy.py` — adds `limit`/`offset` to operator privacy requests.
- `backend/tests/test_role_workflows.py` — adds role fixture, 165-row read matrix, complete ID-route manifest and
  execution test, revocation/media test, neutral-flag workflow test and pagination checks.
- `frontend/src/pages/staff/Staff.tsx` — adds pagination, 403/404 access states and missing empty/error states.
- `frontend/src/pages/staff/StaffPrivacy.tsx` — adds pagination to operator privacy requests.
- `frontend/src/pages/staff/StaffPager.tsx` — reusable staff list pager.
- `frontend/src/pages/staff/StaffResourceError.tsx` — staff-only no-longer-shared state.
- `frontend/src/__tests__/staff-resource-error.test.tsx` — tests that state.
- `frontend/e2e/staff-roles.spec.ts` — adds vet, co-op, insurer case review and revocation Playwright flow.
- `frontend/src/i18n/en.ts` — adds Package D list, empty and access strings.
- `frontend/src/i18n/ta.ts` — Tamil equivalents; needs native-speaker review.
- `docs/STAFF_WORKFLOWS.md` — documents role steps, endpoints, screens and gaps.
- `CODEX_REPORT.md` — this report.

## 3. Migrations

None. No database fields changed.

## 4. API/contract changes

Added optional query parameters, with bounded `limit` and nonnegative `offset`, to:

- `GET /insurance/cases`
- `GET /evidence-flags`
- `GET /admin/jobs`
- `GET /admin/audit`
- `GET /admin/privacy/requests`

No response fields changed. `backend/app/schemas/common.py` and `frontend/src/api/types.ts` remain unchanged and in
sync. The policy and recording changes tighten existing authorization; no new endpoints were added.

## 5. Tests and exact commands

New backend tests:

- `test_authorisation_read_matrix`
- `test_revocation_blocks_next_resource_requests_and_previously_signed_media`
- `test_evidence_flags_never_change_claim_or_merge_animals`
- `test_staff_growing_lists_support_offset_pagination`
- `test_every_id_route_has_an_authorisation_case`
- `test_route_id_matrix_covers_every_endpoint_method`
- Existing Package D tests retained: `test_vet_view_only_then_write_grant_completes_record_workflow`,
  `test_coop_and_insurer_dashboards_only_expose_granted_workflows`.

Other tests:

- Vitest: `explains when a record is no longer shared`.
- Playwright: `vet write scope, co-op overview, insurer overview, and immediate revocation` (includes case evidence,
  flag acknowledgement, evidence request and reasoned decision).

Commands run and results:

- `cd backend && .venv/bin/python -m pytest -q -W ignore tests/test_role_workflows.py -o addopts=''` — `8 passed in 11.51s`.
- `cd backend && .venv/bin/python -m pytest -q -W ignore -k "not redis_limiter_is_shared and not login_limit_enforced_through_redis" -o addopts=''`
  — `113 passed, 2 deselected in 49.57s`.
- `cd frontend && npx vitest run --no-cache` — `Test Files 6 passed (6)`; `Tests 15 passed (15)`.
- `cd frontend && npx tsc -b` — passed with no diagnostics.
- `cd frontend && npx tsc --noEmit --target ES2022 --module ESNext --moduleResolution bundler --skipLibCheck e2e/staff-roles.spec.ts`
  — passed with no diagnostics. The app tsconfig includes only `src`, so the e2e spec was type-checked separately.
- Playwright e2e was not executed; it requires the seeded API, worker and frontend server.

The two excluded Redis fixtures cannot bind a local socket in this sandbox (`PermissionError: Operation not permitted`);
the requested filtered suite passed.

## 6. Known gaps and risks

- Staff 401 handling still signs out and sends the user to the login page; restoring the original staff route is outside
  Package D's auth/client file ownership.
- `backend/app/api/serial.py` still includes `open_flag_count` in `AnimalOut` for viewers without insurance scope. This
  shared serializer is outside Package D's owned files; the lead should gate that field.
- Grant expiry is not modeled or supported.
- Playwright, real devices, PostgreSQL and Redis integration were not verified in this environment.
- Tamil additions need native-speaker review.

## 7. Requests to the lead

- In `backend/app/api/serial.py`, only serialize `open_flag_count` for callers with insurance access; co-op/vet viewers
  currently learn that an insurance evidence flag exists from the animal summary.
- In shared `frontend/src/api/client.ts` and `frontend/src/pages/Auth.tsx`, preserve the staff route across a 401 and
  restore it after staff sign-in. Those files are outside Package D's authorized edit list.
- No accusatory evidence-flag text was found in `services/evidence_checks.py` or the staff UI; no wording change is
  requested from the lead.
