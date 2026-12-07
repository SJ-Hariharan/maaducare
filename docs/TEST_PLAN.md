# Test plan and results

## Suites
| Suite | Command | What it covers |
|---|---|---|
| Backend unit + API (pytest) | `cd backend && .venv/bin/python -m pytest` | Triage rules, THI, pHash, magic bytes, full API flows with real ffmpeg-encoded media, inline job execution with the same retry semantics as RQ |
| Backend on PostgreSQL | `MC_TEST_DATABASE_URL=postgresql+psycopg://maaducare@127.0.0.1:5433/maaducare_test .venv/bin/python -m pytest` | Same suite against PostgreSQL 14 (row locks, advisory lock for the audit chain) |
| Frontend unit (vitest) | `cd frontend && npm test` | Tamil/English key + placeholder parity, resumable uploader (chunking, resume from server offset, retry/backoff), status tracker |
| Production hardening (pytest) | `tests/test_production_hardening.py`, `tests/test_fork_safety.py` | Config fail-closed, file secrets, key rotation, log redaction, trusted proxies, Redis limiter (real `redis-server` on a random port, skipped if absent), headers, metrics, admin-read audit, media sandbox (no secrets, timeout, playlist refusal, spool transport), S3 adapter (moto), purge retry, privacy requests/export/erasure/holds/ledger, backup crypto, weather licensing, operator session revocation, fork safety |
| End-to-end staff + privacy (Playwright) | `e2e/staff-and-privacy.spec.ts` against a disposable stack with `seed-demo` | Privacy request via UI → operator reply; erasure with typed confirmation; insurer case review with duplicate flag acknowledgement and decision; audit-chain verification; failed-job re-queue; negative authorisation (role, organisation, revoked grant, staff writes) |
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
**2 passed** with `E2E_BASE_URL=http://localhost:8080` (the recording was processed by the containerized RQ worker on PostgreSQL 16; the project moved to PostgreSQL 17 on 2026-12-07).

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

Session 4 (2026-11-27, production-hardening pass). All commands run on the development Mac; synthetic data only.
| Check | Command / target | Result |
|---|---|---|
| Baseline before changes | `pytest` (SQLite temp DB); `npx vitest run` | 65 passed; 12 passed |
| Backend, SQLite | `cd backend && .venv/bin/python -m pytest` (temporary SQLite + temporary storage) | **107 passed** |
| Backend, PostgreSQL | same with `MC_TEST_DATABASE_URL=…127.0.0.1:5433/maaducare_test` — confirmed a separate, dedicated test database (dev database is `maaducare`); local server PostgreSQL 14.20 | **107 passed** |
| Frontend | `npx vitest run`; `npx tsc -b`; `npm run build` | **14 passed**; clean; built |
| Migration upgrade with data | previous release's code (`git archive HEAD`) created real data via its API in the disposable DB `maaducare_upgrade_test`; new code `alembic upgrade head` → API login, recordings, legacy media (thumb 200, range 206), audit chain 15/15, reconcile consistent; `downgrade -1` → `8576b0b7bfca`; `upgrade head`; `alembic check` | all passed |
| Backup / restore | `backup-create`, `backup-verify`, `restore-test` into empty `maaducare_restore_test` + empty dir; restore over live DB; wrong key | backup verified; restore 6/6 checks ok; refusal ok; wrong key rejected |
| Images | `docker build` api + web; run as `10001:10001` / `nginx` | built; non-root |
| Fail-closed container start | `docker run -e MC_ENV=production maaducare-api:hardening` | refused with the list of missing settings |
| Media-sandbox container | `--network none --read-only --cap-drop ALL --security-opt no-new-privileges --memory 1g --pids-limit 128`, spool jobs | valid video processed (12 frames, preview, thumb, all rlimits applied); random bytes rejected; no network; read-only root; CapEff 0 |
| Image scan | `trivy image --severity HIGH,CRITICAL` | web: 0; api: 352 (all without upstream fix; ffmpeg libraries) |
| Dependency scan | `pip-audit -r requirements-dev.lock --require-hashes`; `npm audit --omit=dev` | no known Python vulnerabilities; npm: react-router (2 moderate), zod (1 high), fixes need major upgrades |
| Secret scan | `gitleaks git`, `gitleaks dir`; `trivy fs --scanners misconfig,secret` | 1 false positive in prose (ignored by fingerprint); `backend/.env` git-ignored, never committed; Dockerfiles 0 HIGH/CRITICAL |
| Prod config | `docker compose -f deploy/compose.prod.yml config` (placeholder values); `caddy validate` | valid; all services read-only, caps dropped, no-new-privileges; only edge publishes ports; sandbox `network_mode: none` |
| Compose e2e | throwaway project `maaducare-verify` (own volumes, web on 127.0.0.1:8090), `seed-demo`, `E2E_BASE_URL=http://127.0.0.1:8090 npx playwright test` | **8 passed** (after fixing the worker fork-safety bug below) |
| Browser walkthrough | built-in browser on :8090: Tamil farmer settings (privacy notice draft warning, "not published" contacts, purposes, request form), request submission, staff privacy screen | rendered and worked; vet/co-op screens not walked manually this session |
| CI workflow | `.github/workflows/ci.yml` | YAML parsed; **not executed** on GitHub |

## Bugs found by testing (fixed, with regression tests)
- Worker fork safety (2026-11-27, found by the Compose e2e run): RQ forks a work-horse per job while the recovery sweeper thread used the same connection pool → `prepared statement "_pg3_0" already exists` / "server closed the connection", then a deadlocked work-horse. Fix: per-process DB engine and the sweeper moved to a separately spawned process (`tests/test_fork_safety.py`).
- `probe()` shadowed its new `fmt` parameter with the ffprobe "format" dict (found by the WebM regression test).
- Test isolation: `tests/conftest.py` is imported twice, each with its own temp dir; storage cleanup now uses the configured root.
- Form inputs ignored by react-hook-form (missing `forwardRef`) — found in browser.
- Chrome MediaRecorder WebM has no duration header; packet-time fallback mis-parsed ffprobe CSV — found in browser; fixture added.
- Movement check failed on duplicated-frame video (median → p75) — found in browser; regression test added.
- Reuse flag only visible on the later record — found in reviewer UI; mirror flag + test.
- Animal history showed stale cache after a recording — found by Playwright.
- Consent "latest row" was ambiguous when two changes happened within one second (1 s server timestamp on SQLite) — found by a new consent-withdrawal test; consent timestamps are now set by the application with microseconds.

## Not yet tested
Real field recordings on low-end Android phones, iOS Safari camera capture, 2G/3G network conditions on a device,
accessibility audit with screen readers, load testing, the production topology on a real bucket/domain, a
production-sized restore, a penetration test, the CI workflow on GitHub.

## Engineering-completion pass (2026-12-07, branch `engineering-completion`)
| Gate | Command / setup | Result |
|---|---|---|
| Backend, SQLite | `cd backend && .venv/bin/python -m pytest` | **141 passed** |
| Backend, PostgreSQL 17 | throwaway `postgres:17-alpine` container (tmpfs), `MC_TEST_DATABASE_URL=…/maaducare_test` | **141 passed** |
| Frontend | `npx vitest run`, `npx tsc -b`, `npm run build` | **34 passed**; clean; built |
| Playwright, all roles | API + worker + `npm run dev` on the disposable `maaducare_e2e` DB (PG14 :5433, `seed-demo`), Redis db 1, scratch storage, `MC_REGISTER_LIMIT_PER_IP_HOUR=500` (every spec registers farmers from 127.0.0.1); `npx playwright test` (2 workers) | **9 passed** |
| Migrations with retained data | PG17 DB seeded by the pre-round code (`git archive 87b9e8a`), 4 recordings processed; new code `alembic upgrade head`, `downgrade -1`, `upgrade head`; row counts of all 29 tables compared; `alembic check` | identical counts each step; no drift |
| Production-topology rehearsal | `deploy/rehearsal/run.sh` (throwaway Compose project, SeaweedFS S3 + SSE, Caddy TLS, Prometheus) | **passed**, 44 checks, steps 0–13 |
| CI | draft PR #1, run 47804505871 | backend, frontend, images, repo-scan: **success** |
| Physical phones / weak networks | docs/FIELD_TEST_PROCEDURE.md | **not run** (no devices); emulation is not counted |

New suites this pass: `test_processing_integrity.py` (16, incl. ffmpeg adversarial matrix), `test_role_workflows.py`
(9: 165-row read matrix, route manifest, revocation, neutral flags, pagination, flag-count scope),
`test_ops_restore.py` (8), upload-manager / precheck / single-flight / session-expiry / result-page vitest cases,
`e2e/staff-roles.spec.ts`.

Defects found by the integrated runs and fixed (each with a regression test that fails on the old code):
- Result page hooks-order crash (blank page after processing).
- Registration redirected to `/` under react-router 7 instead of farm setup.
- Concurrent duplicate registration returned 500 instead of 409.
- Open evidence-flag counts were visible to roles without insurance scope.
- The pg_dump 17 / PostgreSQL 16 restore incompatibility.
- Several production-compose defects (missing privacy env passthrough, redis `setpriv` under `cap_drop`, metrics mounts, duplicated security headers).

## Model release v1 (2026-12-08, branch `models-v1`)
Exact commands, journeys and bugs found: docs/submission/EVIDENCE.md.

| Gate | Result |
|---|---|
| Backend, SQLite | 174/174 passed |
| Backend, PostgreSQL 17 (disposable `maaducare_test`) | 174/174 passed |
| `alembic check` | clean |
| Migration with retained data (previous-release DB, real recordings) | upgrade → downgrade → upgrade identical; old recordings served |
| vitest / `tsc -b` / `npm run build` | 38/38 / clean / OK |
| Playwright, real media through API + RQ worker + sandboxed ONNX | 13/13, including 4 model journeys (Pixel 7 emulation, not a phone) |

Not tested: Kaggle execution of the notebooks; physical phones; live animals; vet/insurer/Tamil review.
