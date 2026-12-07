# Engineering completion task board (started 2026-12-07)

Lead: Claude (architecture, integration, release). Implementation partner: Codex (via the Codex companion
`task --write`, one git worktree per package under `../maaducare-wt/`, sharing the existing venv/node_modules).
Integration branch: `engineering-completion` (from `completion-pass-review-fixes` @ fcc37b8).

Baseline verified 2026-12-07 before any change: backend 107 passed (SQLite); vitest 14 passed; `tsc -b` clean;
50 GB free disk.

## Packages and file ownership (no two packages edit the same files)
| Pkg | Owner | Scope | Owned files (summary) | Depends on |
|---|---|---|---|---|
| A | Codex | Farmer capture, pre-upload checks, HEIC conversion, upload manager (auto-resume, cross-tab single flight, paused/blocked states), session expiry, storage eviction, a11y | `frontend/src/api/upload.ts`, `lib/drafts.ts`, `lib/submitDraft.ts`, new `lib/*`, `CameraRecorder`, `Record`, `Home`, `RecordingResult`, `StatusTracker` | — |
| B | Codex | Upload idempotency/concurrency, duplicate content, storage-outage handling, transient vs permanent job failures, farmer retry endpoint, corrupt/adversarial media, result propagation, reason codes | `api/recordings.py`, `api/media.py`, `worker/*`, `sandbox/*`, `services/media|storage_ops|evidence_checks|triage|events`, `core/storage.py`, media/system models | — |
| D | Codex | Vet / co-op / insurer / operator workflows, authorisation matrix tests, neutral flag wording, staff session expiry, staff-roles e2e spec | `api/institution|insurance|animals|farms|privacy|notifications`, `core/deps.py`, staff pages, farmer Insurance/More/Privacy pages | — |
| C | Claude | Disposable production-topology rehearsal (API, worker, sandbox, S3 (SeaweedFS; MinIO images unavailable), Caddy TLS, Postgres, Redis), monitoring, encrypted backup → restore → erasure re-application, CI on GitHub, dependency findings | `deploy/*`, `docker-compose.yml`, Dockerfiles, `.github/`, `backend/app/ops/*`, `backend/app/cli.py` | — |
| I | Claude | Review + integrate A/B/D, contract sync, migration heads, i18n parity, PostgreSQL run, full e2e (all roles) on the integrated stack, docs | merges | A, B, D, C |

Shared contract files (`schemas/common.py`, `frontend/src/api/types.ts`, `i18n/en.ts|ta.ts`): additive edits only,
in a marked block per package; the lead resolves merges.

## Acceptance criteria
- A: vitest cases for resume-after-reload, online-triggered resume, paused-not-failed after retries, 401 resume after
  login, 403/404 blocked, per-file 422, duplicate/zero/oversize rejected before network, HEIC convert/explain,
  cross-tab single flight, lost blob; Playwright farmer journey still green on the integrated stack.
- B: tests for double complete/submit/slot, concurrent chunk, duplicate bytes, storage failure on each step,
  transient vs permanent, sweeper recovery, farmer retry, adversarial media set; full suite green on SQLite **and** PostgreSQL.
- D: authorisation matrix tests (roles × resources × grant states) incl. revocation on the next request and signed
  links; flags never change case status; staff-roles e2e executed green on the integrated stack.
- C: on a throwaway Compose project: TLS edge answers, API ready, upload → worker → isolated sandbox → S3 object (SeaweedFS),
  metrics scraped, encrypted backup created and verified, restored into an isolated stack, erasure ledger re-applied;
  CI workflow executed on GitHub; actionable dependency findings fixed or justified.
- Release gate: all of the above plus migrations upgraded on a copy of an existing populated database.

## External gates (cannot be closed by engineering)
Physical phones and weak field networks; real consented cattle media; veterinary sign-off of triage/heat advice;
Tamil native-speaker review; DPDP counsel decisions (fiduciary, notice, retention, minors); production accounts,
domain, bucket, KMS, log store, alert routing, budget. Owners and acceptance criteria: `docs/PRODUCTION_READINESS.md` §11
and `docs/PILOT_VALIDATION.md`.

## Status log
- 2026-12-07: board created; Codex A, B, D started concurrently; Claude started C.
- A (Codex, 2 rounds): round 1 partial. Review found 3 defects: double upload (Record + auto-resume on the same
  draft), a stale draft-id overwrite, and `already_running` treated as a failure. All fixed in round 2 → `6cc5e95`. **Done.**
- B (Codex, 2 rounds): `88d9d0b`, 123 passed on PostgreSQL 14 at the time. **Done.**
- D (Codex, 2 rounds): `ed20915`. Found 2 access-control bugs (policies, insurer health recordings). Its e2e spec was
  never executed by Codex (no seeded stack); the lead fixed 3 selector/body bugs and ran it green. Lead follow-up:
  open-flag count gated by insurance scope. **Done.**
- E (deps, lead): `3c55ae2`. **Done.**
- C (lead): rehearsal passed (run 5 on round-1 code; run 6 on the fully integrated code, 44 checks); CI green on
  GitHub (draft PR #1). **Done.**
- I (lead): `integration/round1` merged into `engineering-completion` (`13f2a60`). Integrated e2e found 3 defects,
  fixed in `54a672d` (result-page hooks crash from B's retry state, register redirect under react-router 7, 500 on a
  duplicate-phone race). Gates: 141/141 SQLite and PG17, vitest 34, e2e 9/9, migration with retained data. **Done.**
- Release gate: engineering gates met; external gates open (PRODUCTION_READINESS.md classification).
