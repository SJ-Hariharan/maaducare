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
