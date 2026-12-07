# Release checklist

Copy into the release ticket; every line needs a name, date and evidence link. "Not applicable" needs a reason.

## A. Code and tests (CI must be green on the release commit)
- [ ] Backend tests on SQLite and PostgreSQL 17 (`.github/workflows/ci.yml` → `backend`)
- [ ] Migrations: upgrade, downgrade one step, upgrade, `alembic check` (CI); migration docstring states data impact
- [ ] Upgrade test from the previous release's schema **with representative data** (procedure: OPERATIONS.md §6)
- [ ] Frontend vitest, `tsc -b`, production build (CI `frontend`)
- [ ] Playwright suite against a disposable stack with `seed-demo` (README "Tests")
- [ ] `check-config` rejects development defaults (CI)
- [ ] Contract: `backend/app/schemas/common.py` ⇄ `frontend/src/api/types.ts` reviewed; new strings in `en.ts` **and** `ta.ts`

## B. Supply chain
- [ ] `pip-audit` clean on `requirements.lock` (or each finding triaged with an owner)
- [ ] `npm audit --omit=dev`: no critical; known high/moderate listed in PRODUCTION_READINESS.md with an upgrade owner
- [ ] Trivy image scan: no *fixable* critical; unfixed high/critical reviewed (ffmpeg libs are reachable only inside the media sandbox)
- [ ] SBOM archived with the release; images referenced **by digest** in `deploy/prod.env`
- [ ] Secret scan (gitleaks / trivy fs) clean

### Dependency and image updates
Monthly, or on a security advisory: bump base-image digests (`backend/Dockerfile`, `frontend/Dockerfile`,
compose files) by resolving the new digest of the same tag; regenerate `backend/requirements*.lock` with
`uv pip compile` constrained to tested versions; run the full suite; review the diff of the lockfiles.

## C. Operations
- [ ] Backup taken and verified immediately before deploying; last restore drill < 35 days old and passed
- [ ] Rollback plan written (previous image digests; whether a downgrade is needed)
- [ ] Alerts firing to a person; on-call named
- [ ] Release notes for farmers/staff in Tamil and English if behaviour changes

## D. People and decisions (cannot be ticked by engineers)
- [ ] Privacy notice approved by counsel; `MC_PRIVACY_NOTICE_REVIEWED=true`; fiduciary + grievance contact set
- [ ] Veterinary sign-off of triage rules and heat-stress advice for this release (PILOT_VALIDATION.md D)
- [ ] Native Tamil review of new/changed strings (PILOT_VALIDATION.md E)
- [ ] Security review / penetration test status recorded (none performed as of 2026-11-27)
