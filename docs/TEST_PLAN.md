# Test plan and results

## Suites
| Suite | Command | What it covers |
|---|---|---|
| Backend unit + API (pytest) | `cd backend && .venv/bin/python -m pytest` | Triage rules, THI, pHash, magic bytes, full API flows with real ffmpeg-encoded media, inline job execution with the same retry semantics as RQ |
| Backend on PostgreSQL | `MC_TEST_DATABASE_URL=postgresql+psycopg://maaducare@127.0.0.1:5433/maaducare_test .venv/bin/python -m pytest` | Same suite against PostgreSQL 14 (row locks, advisory lock for the audit chain) |
| Frontend unit (vitest) | `cd frontend && npm test` | Tamil/English key + placeholder parity, resumable uploader (chunking, resume from server offset, retry/backoff), status tracker |
| End-to-end (Playwright, Pixel 7 emulation) | API on :8000, worker, `npm run dev`, then `npm run e2e`; against Compose: `E2E_BASE_URL=http://localhost:8080 npm run e2e` | Real UI: register → farm → 3 animals → upload real Chrome-MediaRecorder WebM → background processing → result with triage → animal history; URL-tampering returns not-found |

Fixtures: synthetic ffmpeg test patterns and a Chrome MediaRecorder canvas recording (`backend/tests/fixtures/`). **No real animal
video has been used in automated tests.**

## Acceptance tests (status at 2026-11-25, all executed)
| # | Test | Evidence |
|---|---|---|
| 1 | Farmer registration, farm, three animals | `test_1_register_farm_three_animals`; Playwright journey; manual browser run (Tamil UI) |
| 2 | Record / select video, preview, submit | Playwright (gallery path with real WebM); manual browser run. Live camera: permission-denied path verified; actual camera capture **not testable** in the dev browser |
| 3 | Store, job, queue, process, persist | `test_2_to_5_…`; manual run through Redis/RQ worker on PostgreSQL |
| 4 | Status, real result, explanations, limitations, next steps | same + Playwright assertions on triage and "not available" gait module |
| 5 | Appears in the correct animal's history | `test_2_to_5_…` (other animal's timeline unchanged); Playwright |
| 6 | Exact duplicates and reused evidence flagged | `test_6_exact_duplicate_…`, `test_near_duplicate_…`, `test_identifier_conflict_flag`, `test_cross_case_reuse_…`; manual reviewer UI check |
| 7 | Reviewer inspects case, flags, requests material, records decision | `test_7_insurance_review_flow`, `test_decided_case_rules`; manual insurer UI run |
| 8 | Weather retrieval or labelled demo data, THI, advisory stored | `test_8_heat_advisory_demo_provider`, `test_8_open_meteo_parsing`; live Open-Meteo call verified manually (Madurai, 25.4 °C / 94 % → THI 77.1) |
| 9 | No cross-farmer access by changing IDs | `test_9_…` (10 GET + 4 write endpoints), signed-URL tampering, institutional scope tests; Playwright URL tampering |
| 10 | Recovery: processing failure, network interruption, weather outage | `test_10_resume_interrupted_upload`, `test_10_processing_failure_retries_then_fails…`, `test_10_queue_unavailable_job_kept_for_sweeper`, `test_10_weather_outage_keeps_previous_advisory`; uploader retry unit tests |

Session 1 counts (2026-11-25): backend **49 passed** on SQLite and **49 passed** on PostgreSQL 14; frontend **8 passed**; e2e **2 passed**.

Session 2 re-run (2026-11-25, verification session, no code changes): backend **49 passed** on SQLite; **49 passed** on PostgreSQL 14
(dedicated `maaducare_test` database); frontend vitest **8 passed**; `tsc -b` clean; `npm run build` succeeded; Playwright
**2 passed** against a disposable `maaducare_e2e` database, Redis db 1 and a temporary storage root (not the dev database).
Docker Compose (2026-11-26 retry): images built, all five services up; `/api/health` 200 through nginx on :8080; Playwright
**2 passed** with `E2E_BASE_URL=http://localhost:8080` (the recording was processed by the containerized RQ worker on PostgreSQL 16).

Session 3 (2026-11-26, review fixes): backend **65 passed** on SQLite and **65 passed** on PostgreSQL 14 (`maaducare_test`);
frontend vitest **12 passed**; `tsc -b` clean; `npm run build` succeeded; Playwright **3 passed** against the local
stack on the disposable `maaducare_e2e` database (new spec `e2e/farmer-account.spec.ts`). Migration `8576b0b7bfca`
applied to `maaducare_e2e` while it held data, downgraded and re-applied. Compose cold-start race fix verified on a
throwaway project (0 sweeper errors). Compose with the session-3 code (after disk was freed): images rebuilt, migration
`8576b0b7bfca` applied on start to the existing Compose database (data kept), all services healthy, 0 sweeper errors,
Playwright **3 passed** with `E2E_BASE_URL=http://localhost:8080` (recording processed by the containerized worker).
**Not run:** manual browser walkthrough of the changed staff screens.

New regression tests: `backend/tests/test_review_fixes.py` (16 tests: view-only vs write health grants, BCS audit,
decided-case evidence, research/location consent withdrawal, owner-only sharing, idempotent revoke, upload stop on
revoke, client_ref mismatch, undecodable image, password change / sign-out-everywhere token revocation, per-phone login
limit and limiter memory, no phone in erasure notifications, `viewer_can_add_health`);
`frontend/src/__tests__/review-fixes.test.tsx` (draft ownership on shared phones, `<html lang>` on first load, Tamil
present for new strings, offline banner follows real reachability).

## Bugs found by testing (fixed, with regression tests)
- Form inputs ignored by react-hook-form (missing `forwardRef`) — found in browser.
- Chrome MediaRecorder WebM has no duration header; packet-time fallback mis-parsed ffprobe CSV — found in browser; fixture added.
- Movement check failed on duplicated-frame video (median → p75) — found in browser; regression test added.
- Reuse flag only visible on the later record — found in reviewer UI; mirror flag + test.
- Animal history showed stale cache after a recording — found by Playwright.
- Consent "latest row" was ambiguous when two changes happened within one second (1 s server timestamp on SQLite) — found by a new consent-withdrawal test; consent timestamps are now set by the application with microseconds.

## Not yet tested
Real field recordings on low-end Android phones, iOS Safari camera capture, 2G/3G network conditions on a device,
accessibility audit with screen readers, load testing.
