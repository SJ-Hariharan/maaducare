# MaaduCare — instructions for Claude Code

Modular monolith: `backend/` (FastAPI + SQLAlchemy + Alembic + RQ worker), `frontend/` (React/TS/Vite PWA),
`ml/` (offline experiments only). Contract: `backend/app/schemas/common.py` ⇄ `frontend/src/api/types.ts` — change both.

## Commands
- Backend tests: `cd backend && .venv/bin/python -m pytest` (SQLite, inline jobs). Postgres: set `MC_TEST_DATABASE_URL`.
- Migrations: `cd backend && .venv/bin/alembic revision --autogenerate -m "…"` then `alembic upgrade head`. Never edit the DB by hand.
- API: `.venv/bin/uvicorn app.main:app --port 8000`; worker: `python -m app.worker.run`; demo data: `python -m app.cli seed-demo`.
- Frontend: `npm run dev`, `npm test` (vitest), `npm run e2e` (needs API+worker+dev server), `npx tsc -b`.
- Config comes from `backend/.env` (`MC_*`). `MC_ENV` defaults to production and refuses to start on any unsafe
  setting (`python -m app.cli check-config` lists them). Secrets may be files: `MC_<NAME>_FILE`.
- Ops CLI: `ops-check`, `storage-reconcile`, `audit-anchor`, `backup-create|backup-verify|backup-prune|restore-test`,
  `reapply-erasures`, `revoke-sessions`, `generate-backup-key`.
- Python deps are hash-pinned: after changing `pyproject.toml`, regenerate `requirements*.lock` with `uv pip compile`
  constrained to the tested venv versions (docs/RELEASE_CHECKLIST.md).

## Local dev on this machine
- Postgres runs on 127.0.0.1:5433 (`backend/var/pgdata`), Redis on 6380; both must be started outside the sandbox
  (`pg_ctl -D backend/var/pgdata -o "-p 5433 -k /tmp" start`, `redis-server --port 6380 --daemonize yes`).
- Git writes need the sandbox disabled. uv needs `UV_CACHE_DIR=$TMPDIR/uvcache`.

## Rules
- Never fabricate results, accuracy or clinical claims. Modules without a validated model must report `not_run`.
- Every analysis result carries `limitations`; triage is referral guidance, not diagnosis.
- Evidence flags are for human review only: never change case status, merge animals or accuse anyone automatically.
- Authorisation: use `get_farm_or_404` / `get_animal_or_404` / `accessible_farm_ids_query`; inaccessible ⇒ 404.
- Write `audit.record(...)` for every state change by staff and every evidence-relevant action.
- New user-facing strings: add to `frontend/src/i18n/en.ts` AND `ta.ts` (the parity test enforces it).
- Never parse uploaded media (ffprobe/ffmpeg/OpenCV decode) in the API or worker process: use `app/sandbox/`.
- Never log query strings, bodies or headers; use the structured logger (signed URLs carry signatures in queries).
- The worker forks per job: no threads in the RQ parent, and get engines/sessions via `app.core.db` (per-process).
- Privacy: erasure is operator-executed; never auto-delete, never invent organisation names, contacts or legal text.
- Keep docs/ describing what is actually built; update progress.md and docs/PRODUCTION_READINESS.md at milestones.
