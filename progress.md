# Progress log

## 2026-11-25 — Session 1: foundation to working end-to-end product

### Environment found
macOS (arm64), Python 3.12, Node 22, PostgreSQL 14 + Redis 8 (Homebrew, not running), ffmpeg 9, uv, Docker CLI
(daemon not running). Local dev services were started on 127.0.0.1:5433 (Postgres, `backend/var/pgdata`) and :6380 (Redis).

### Research (3 Haiku subagents, findings synthesised into docs)
- Datasets/licences → chose muzzle verification on Zenodo 6324361 (CC BY 4.0, 268 animals) as the primary CV experiment;
  Bristol coat datasets are non-commercial (NCGL); no usable public lameness dataset with clear licence; BCS datasets academic-only.
- Weather/THI → Open-Meteo (free tier non-commercial), NRC-1971 THI, cited thresholds per species group.
- Privacy/identity/insurance → DPDP Act + Rules 2025 phased obligations; Pashu Aadhaar 12-digit UID with no public API;
  NLM insurance photo/tag requirements and documented fraud patterns.

### Built
- Backend: 27-table schema + 2 Alembic migrations; auth (Argon2id/JWT), farmer-granted scoped institutional access,
  farms/animals/identifiers/policies/status/timeline, observations + transparent triage (23 rules), vet records, BCS,
  resumable chunked upload with validation and SHA-256, RQ worker pipeline (frames, quality, suitability, pHash, previews,
  evidence checks, optional detector, notifications), recovery sweeper, insurance cases/evidence/flags/review/report,
  hash-linked audit log with verification, heat-stress advisory (Open-Meteo + labelled demo), CLI (seed-demo, heat-sweep).
- Frontend: React/TS/Vite/Tailwind PWA, Tamil-first + English; full farmer app (recording flow with camera, native camera
  and gallery, IndexedDB drafts, real status tracking) and institutional app (dashboard, case review with photo comparison,
  flags, decisions, farms, animal view with tag verification + vet records, audit with chain verification, jobs).
- Docker Compose (api, worker, web/nginx, postgres, redis) — config validated; not yet run (no Docker daemon).
- Docs: README, CLAUDE.md, all docs/*.md; project subagents in `.claude/agents/`.

### Reviews (2 Haiku subagents) → fixed
Fail-closed secret config; cross-farm IDs stripped from flag details; streamed chunk-size cap; per-user upload quota +
stale-part purge; row locks on upload/submit/job; atomic submit+enqueue; ProbeError → permanent failure; bounded inline
retries; per-job results (re-runs keep history); case transition rules; evidence attach checks; audit FKs removed;
co-op audit scope; demo weather restricted to farmers.

### Tests executed (actual results)
Backend 49/49 (SQLite) and 49/49 (PostgreSQL 14); frontend vitest 8/8; Playwright e2e 2/2 (Pixel 7 emulation, live API +
worker + Postgres + Redis). Manual browser runs: Tamil registration → farm → animal → mobility recording → processed
result; insurer case review with flag acknowledgement + evidence request; live Open-Meteo advisory (Madurai, THI 77.1).
Bugs found by these runs and fixed: see docs/TEST_PLAN.md.

### Unresolved / next
- ML: muzzle verification evaluated offline (docs/AI_EVALUATION.md): ResNet-50 frozen ROC-AUC 0.977 / EER 7.7 % vs SIFT 0.928 / 15.2 % on 80 held-out animals; probable label noise found in the source data; not integrated into the app. MobileNetV3 not run.
- Not tested: real cattle video, real phones (Android low-end, iOS Safari camera), 2G/3G on device, Docker Compose run.
- Veterinary review of triage rules; native-speaker review of Tamil; legal DPDP review.
- Production items in docs/DEPLOYMENT.md (S3 storage, TLS, Redis-backed rate limit, sandboxed ffprobe, backups).
- Git commits use a placeholder author ("MaaduCare Team <team@maaducare.invalid>") — amend to real team identities.

## 2026-11-25 — Session 2: verification re-run and first Docker Compose attempt

All results below were observed in this session; the Session 1 results above are historical. No application code was changed.

### Checks run (actual results)
- Backend pytest on SQLite (temporary file DB; no `MC_*` variables in the shell): **49 passed**.
- Backend pytest on PostgreSQL 14 with `MC_TEST_DATABASE_URL` → `maaducare_test` (a separate database from the dev
  database `maaducare` in the local cluster on :5433; the fixtures drop and recreate its `public` schema): **49 passed**.
- Frontend: vitest **8 passed**; `tsc -b` no errors; `npm run build` succeeded (PWA service worker generated).
- Playwright (Pixel 7 emulation, Playwright 1.65.1): **2 passed**. Run against a newly created disposable database
  `maaducare_e2e` (migrated with `alembic upgrade head`), Redis db 1 and a temporary storage root, so the dev database was not
  touched. The Chromium headless shell had to be re-installed (`npx playwright install chromium-headless-shell`).

### Docker Compose (not completed)
- Docker Desktop 4.88.1 (engine 29.7.2) was started; `docker compose config -q` passed (secret supplied from a temporary
  env file outside the repo).
- `docker compose build` **failed** at the backend Dockerfile's `apt-get install ffmpeg`: "Unable to connect to
  deb.debian.org:http" for every package, then BuildKit "read-only file system".
- During the build the host disk filled to 100 % (Docker.raw ≈ 26 GB allocated, and Docker Desktop's auto-updater was
  staging an update at the same moment). After space was freed (≈ 5.9 GB free), the Docker daemon stopped responding to
  `docker info`; it needs a manual restart of Docker Desktop.
- Not yet determined whether the apt failure is a network/proxy restriction or a side effect of the disk filling.
- Therefore: no container was started, and no web/API health check or workflow ran under Compose.

### Next
- Restart Docker Desktop, make sure there is ample free disk (≥ 10 GB recommended), and retry
  `docker compose build`; if apt still cannot connect, check Docker Desktop's proxy/network settings.
- Then: `docker compose up -d`, check `http://localhost:8080/` and `/api/health` through nginx, register a farmer and run
  one recording through the worker.
- Unchanged outstanding work: real phones and cattle recordings, veterinary review of triage rules, Tamil native-speaker
  review, DPDP/legal review. The system is not production-ready.

### Docker Compose retry (2026-11-26) — completed
- After Docker Desktop was restarted (7.5 GB free), `docker compose build` succeeded, including the backend's
  `apt-get install ffmpeg`. Yesterday's apt failure was therefore most likely a side effect of the full disk, not a network block.
- `docker compose up -d`: db (healthy), redis, api, worker and web all running. Alembic migrated on api start.
- **Corrupt build cache found:** the web image had been assembled from layers cached during yesterday's disk-full build.
  `nginx.conf`, `index.html`, `sw.js`, the JS/CSS bundles and the icons were all **0 bytes**, so nginx had no server block and
  reset every connection on :8080. The backend image was checked (no unexpected empty files, ffprobe 7.1.5, app imports,
  `pip check` clean) and was fine. Fixed by `docker compose build --no-cache web`; no repository change was needed.
- Checks through nginx on :8080: `/api/health` → 200 `{"status":"ok"}`; `/` and the deep link `/animals` → 200; `sw.js` served
  with `Cache-Control: no-cache`.
- Playwright `E2E_BASE_URL=http://localhost:8080` → **2 passed**: register → farm → animals → WebM upload → processed by the
  containerized RQ worker (`process_recording` succeeded, attempt 1) → result and history; URL tampering → not found.
  Media files were written to the `media` volume.
- Observed issue (not fixed): the worker can start before the API finishes migrating, so the sweeper logs one
  `UndefinedTable` error on first boot. It retries every 60 s and recovered here. Possible fix: give `api` a healthcheck
  and make `worker` depend on `service_healthy`.
- Disk: about 3.6 GB free after the builds. Docker images and build cache together use about 27 GB, much of it reclaimable.

## 2026-11-26 — Session 3: completion pass (review fixes, account management, ops docs)

Two read-only reviews (backend security/consent, frontend UX/a11y/i18n) were run and every finding was checked against
the code before acting. One frontend finding was wrong: interrupted drafts *can* already be resumed from Home.

### Fixed / added (all with tests)
- **Compose startup race:** `api` now has a health check (passes only after `alembic upgrade head` and uvicorn are up);
  `worker` and `web` wait for `service_healthy`; all services `restart: unless-stopped`. Verified on a cold start of a
  throwaway Compose project: 0 sweeper errors, `/api/ready` ok.
- **Security/consent (backend):** separate write-level health grant (`can_add_health_records`, migration
  `8576b0b7bfca`) — previously any view-only health grant let vets write; evidence can no longer be added to a decided
  case via a later-submitted recording; research-consent withdrawal clears earlier recordings' research flag;
  location stored only with location consent and cleared on withdrawal; only the farm owner edits the farm or sharing;
  revoking twice keeps the original time; in-progress staff uploads stop when the grant is revoked; reused
  `client_ref` with a different animal → 409; images fully decoded on upload; BCS audited; erasure notifications no
  longer copy the phone number; login limiter adds a per-phone limit and no longer grows on lookups; password change
  and "sign out everywhere" revoke tokens (`users.token_version`); consent ordering bug (1 s timestamps) fixed.
- **Farmer UI:** sharing per farm (selector; no endless spinner without a farm), write-scope checkbox, confirm before
  revoking, consent toggles show errors/pending state and explain what withdrawal does, password change, sign out
  everywhere, farm edit, animal detail edit, confirmation before marking sold/died, specific failed/retrying result
  messages, drafts tied to the account (shared phones), logout warns about unsent recordings and clears cached data,
  `<html lang>` correct on first load, upload status announced to screen readers, offline banner follows real API
  reachability (the in-app browser reports `navigator.onLine=false` while online).
- **Staff UI:** all remaining hard-coded English moved to i18n (en + ta), errors shown for flag actions, reopen,
  requeue, audit verify and list queries, labelled form controls, `aria-pressed` toggles ≥ 44 px, media tiles no longer
  nest a video inside a button, vet write actions only shown when the grant allows (`viewer_can_add_health`).
- **Docs:** new `docs/OPERATOR_HANDOFF.md` and `docs/PILOT_VALIDATION.md`; API, data model, security, limitations,
  deployment, test plan and README updated.

### Checks (actual results)
Backend 65 passed (SQLite) and 65 passed (PostgreSQL `maaducare_test`); vitest 12 passed; `tsc -b` clean; build OK;
Playwright 3 passed on the local stack against the disposable `maaducare_e2e` database; migration up/down/up on
`maaducare_e2e` with data present.

### Not done / blocked
- Changed staff screens were not walked through manually in a browser.
- Open engineering items (lower severity): Redis-backed rate limiting for multi-instance deployments, password reset
  without an administrator (needs SMS/OTP decision), farm-member management UI, automated retention/erasure,
  sandboxing ffprobe, per-read audit of platform-admin access.

### Release level
Classroom/demo: supported. Controlled supervised pilot: only after docs/PILOT_VALIDATION.md sections A–F (real devices,
weak networks, consented real recordings, vet review, Tamil review, privacy/legal decisions). Production: not supported.

### Compose re-run with the session-3 code (2026-11-26, after disk was freed — 43 GB free)
- `docker compose build` succeeded (low-disk guard active); no empty files in the web or api images; the image
  contains migration `8576b0b7bfca`.
- `docker compose up -d` on the existing stack: `api` ran the migration on the existing database (3 earlier users kept),
  became healthy, then `worker` and `web` started. Worker sweeper errors: **0** (race fixed). `/api/ready` ok, `/` 200.
- Playwright `E2E_BASE_URL=http://localhost:8080` → **3 passed** (recording journey, URL tampering, account management).
  The new recording's job succeeded in the containerized worker; no 5xx responses in the API log.
- The stack is left running on :8080 (`docker compose down` stops it and keeps volumes).

## 2026-11-27 — Session 4: production-hardening pass

Started from `completion-pass-review-fixes` @ `033b79d` (clean). Baseline re-run: backend 65 passed, vitest 12 passed.
Docker, PostgreSQL and Redis were not running at the start. Primary sources (DPDP Act + G.S.R. 843(E)/846(E)/892(E),
S.O. 5458(E), CERT-In Directions 2022 + FAQs, Open-Meteo terms/pricing/licence, OWASP ASVS 5.0.0, PostgreSQL /
Redis / Docker / Caddy / S3 docs) were read by a research subagent; citations are in docs/PRIVACY_OPERATIONS.md,
docs/PRODUCTION_READINESS.md and docs/OPERATIONS.md.

### Built
- Fail-closed production configuration (no default DB password; checks for secrets, TLS mode, Redis password, CORS,
  proxies, storage, sandbox, weather licence, docs, logs, fiduciary/contact/notice approval), `_FILE` secrets, key
  rotation, `check-config`.
- Redis-shared rate limiting (login, registration, password change) with hashed keys and a per-process fallback;
  trusted-proxy client IP.
- Media sandbox: API and worker no longer parse media; analyzer child with empty env, rlimits, timeout, `file`-only
  ffmpeg protocol and forced demuxer; spool transport to a separate no-network container.
- S3-compatible private storage adapter (SSE, chunk staging, range streaming), `purged_at`/`derived` columns,
  purge retry, `storage-reconcile`.
- Privacy operations: requests + replies + due dates, self-service export, legal holds, operator-executed erasure
  with tombstones and an erasure ledger, `reapply-erasures`; privacy notice endpoint; farmer and staff UI
  (97 new strings in English and Tamil).
- Structured, redacting JSON logs without query strings; security headers; request ids; metrics endpoint +
  `ops-check`; every platform-admin read audited; `audit-anchor`; `revoke-sessions`.
- Encrypted backups (AES-256-GCM), verify, prune, isolated `restore-test`.
- Licensed weather adapter (Open-Meteo customer API), free tier/demo refused in production, key never logged.
- Hardened images (non-root, digests, hash-pinned deps, OS upgrades), `deploy/compose.prod.yml`, Caddyfile,
  S3 policies, cron example, CI workflow (tests, migrations, scans, SBOM).
- Migration `242f068826f6` (additive). Docs: PRODUCTION_READINESS, THREAT_MODEL, PRIVACY_OPERATIONS,
  INCIDENT_RESPONSE, BACKUP_RESTORE, OPERATIONS, RELEASE_CHECKLIST, DEPLOYMENT (rewritten), SECURITY_AND_PRIVACY
  (rewritten); API, DATA_MODEL and ARCHITECTURE updated by a Haiku subagent and spot-checked.

### Bug found by the Compose e2e run and fixed
Worker fork safety: the sweeper thread and forked RQ work-horses shared pooled PostgreSQL connections → corrupted
protocol, then a deadlocked work-horse. Fixed with a per-process engine and a spawned sweeper process.

### Checks (actual results; full table in docs/TEST_PLAN.md)
Backend 107 passed (SQLite) and 107 passed (PostgreSQL 14.20, dedicated `maaducare_test`); vitest 14 passed; `tsc`
clean; build OK; upgrade-with-data test passed; backup verify + isolated restore 6/6 checks; containers built,
fail-closed start confirmed, sandbox container isolation confirmed; trivy web 0 / api 352 HIGH-CRITICAL (no fix,
ffmpeg libs); pip-audit clean; npm prod advisories need major upgrades; gitleaks clean after one documented false
positive; prod compose + Caddyfile validate; Playwright 8 passed on a throwaway Compose project (:8090).

### Environment notes
- Disposable databases created and dropped this session: `maaducare_upgrade_test`, `maaducare_restore_test`.
- Throwaway Compose project `maaducare-verify` was used for e2e and removed with its own volumes. The earlier
  `maaducare` dev stack auto-started with Docker Desktop and was left untouched on :8080 (it runs the old images).
- Local PostgreSQL 14 reached end of life on 12 Nov 2026; CI/production files use 16.

### Release level
**Demo-ready.** Not pilot-ready (PILOT_VALIDATION A–F open) and not production-ready (operator, legal, provider,
clinical and language decisions open; production topology not rehearsed on real infrastructure). Nothing committed.

## 2026-12-07 — Engineering-completion pass (lead: Claude; implementation partner: Codex)
Branch `engineering-completion` (from `main` @ fcc37b8). Plan, ownership, acceptance criteria and status log:
docs/ENGINEERING_TASK_BOARD.md.

- **Codex:**
  - A: farmer upload recovery, preflight checks, HEIC.
  - B: processing integrity, idempotent media slots, farmer retry.
  - D: authorisation matrix and staff workflows.
  - Each package ran in its own worktree, was reviewed by the lead and sent back for fixes before merge.
- **Lead:**
  - Ops CLI: staff and organisation provisioning, password reset, `restore-apply`, ledger export.
  - Backup: S3 media in backups; pg_dump version guard. Database: PostgreSQL 17.
  - Production compose fixes, Prometheus with alerts, and an executable production-topology rehearsal.
  - Dependency majors.
  - Session-expiry return path.
  - Integration, plus fixes for defects found by the integrated e2e run.
  - CI on GitHub, docs.
- **Results:**
  - Backend 141 passed on SQLite and on PostgreSQL 17.
  - vitest 34 passed; tsc clean; build OK.
  - Playwright 9/9 for all roles.
  - Migration round trip with retained data.
  - Rehearsal passed (44 checks).
  - CI green.
  - Details: docs/TEST_PLAN.md.
- **Classification:** engineering-complete; not pilot-ready; not production-ready (docs/PRODUCTION_READINESS.md).
  Physical-phone testing is not done; the procedure is in docs/FIELD_TEST_PROCEDURE.md.

## 2026-12-08 — Model release v1 (lead: Claude; implementation partner: Codex)
Branch `models-v1` (from `engineering-completion` @ bf32fef). Board: docs/MODEL_TASK_BOARD.md.

- **Models, all registered with hash-verified artifacts, quality gates and abstention:**
  - Lameness v1: LOSO MAE 0.294 vs 0.317 baseline.
  - Muzzle embedder v1: open-set thresholds from calibration identities only.
  - View gate v1.
  - BCS v1: test visit MAE 0.159 vs 0.196 ridge.
  - Cards and evaluations are under `ml/`.
- **Integration:**
  - Results persist in new tables.
  - Vet corrections are added; the model output itself is kept.
  - Identity candidates are offered only at or above the review threshold.
  - Identity decisions are made by a human, and only on offered candidates.
  - The insurer sees only case-linked runs; the report has auditable model rows.
- **Results:**
  - Backend 174/174 on SQLite and on PostgreSQL.
  - vitest 38; build OK.
  - Playwright 13/13 with real media.
  - Migration with retained data passed.
- **Not done:**
  - Kaggle runs (owner sign-in).
  - Physical-phone test.
  - Vet validation of any model output.
- Nothing pushed.
