# MaaduCare — மாடு கேர்

Smartphone-first livestock health records, animal-identity evidence and heat-stress advisory for
Indian smallholder dairy farmers (2–5 cattle/buffalo), with a separate review interface for
veterinary, co-operative and insurance staff.

Built by a four-member B.Tech AI & DS team (Pillar 2: Precision Livestock, Dairy Technology and Herd
Profitability). **Status: working prototype, not production-ready.** The evidence supports classroom/demo use;
a controlled, supervised pilot needs the external validation in [docs/PILOT_VALIDATION.md](docs/PILOT_VALIDATION.md)
first. See [docs/KNOWN_LIMITATIONS.md](docs/KNOWN_LIMITATIONS.md).

## What works today (all exercised by automated tests and/or in a browser)

| Area | Working |
|---|---|
| Farmer app (React PWA, Tamil-first + English) | Register with consent, view/withdraw optional consents (withdrawal applies to earlier records), create and edit farms, multiple animals with editable details, profiles, Pashu Aadhaar / ear-tag numbers (recorded as *unverified*), policies, status changes, body-condition scores, history timeline, health-history export |
| Recording | Guided purpose-specific instructions, in-app rear-camera recording (10 s auto-stop) with native-camera and gallery fallbacks, preview/retake, observations, resumable chunked upload with retry, IndexedDB drafts that survive reloads |
| Backend pipeline | Magic-byte type check, size + ffprobe duration validation, SHA-256, private storage, PostgreSQL job row → Redis/RQ worker → frame extraction, quality metrics, perceptual hash, purpose suitability, evidence checks, H.264 preview, notification, timeline. Retries, stale-job sweeper, admin re-queue |
| Health triage | Transparent rule engine (23 rules) → monitor / contact vet / urgent, showing inputs, rules fired, advice and limitations. Not a diagnosis |
| Evidence & insurance | SHA-256 exact duplicates, pHash near-duplicates, cross-animal and cross-case reuse, identifier conflicts, timestamp and location checks; reviewer dashboard with photo comparison, flag resolution, evidence requests, decisions, exportable report; hash-linked audit log |
| Heat stress | Live Open-Meteo weather (or labelled demo data), NRC-1971 THI, sourced per-group thresholds (crossbred / indigenous cattle / buffalo), 24 h forecast, advice, notifications |
| Access control | Farmer-granted, scoped, revocable access per farm (owner only), with separate view and write health scopes; role ceilings so vet, insurer and co-op see different data; 404 for anything not accessible; password change and "sign out everywhere" revoke old sessions; logout clears cached data on shared phones |

Experimental / unavailable (clearly labelled in the app): animal-presence detector (optional PyTorch
model, off by default), automated lameness screening (**not available** — no validated model),
muzzle-identity matching (offline evaluation only, see [docs/AI_EVALUATION.md](docs/AI_EVALUATION.md)).

## Quick start (local, no Docker)

Requirements: Python 3.12, Node 22, PostgreSQL ≥14, Redis ≥7, ffmpeg.

```bash
cd backend && uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -e '.[dev]'
```

```bash
cp .env.example backend/.env   # then set MC_SECRET_KEY, MC_ENV=development and DB/Redis URLs
```

```bash
cd backend && .venv/bin/alembic upgrade head && .venv/bin/python -m app.cli seed-demo
```

Run three processes (separate terminals):

```bash
cd backend && .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
```

```bash
cd backend && OBJC_DISABLE_INITIALIZE_FORK_SAFETY=YES .venv/bin/python -m app.worker.run
```

```bash
cd frontend && npm install && npm run dev
```

Open http://127.0.0.1:5173. Demo logins are listed in [docs/DEMO_GUIDE.md](docs/DEMO_GUIDE.md).

## Docker Compose

```bash
echo "MC_SECRET_KEY=$(python3 -c 'import secrets;print(secrets.token_urlsafe(48))')" > .env && docker compose up --build
```

Web app on http://localhost:8080. Start-up order is enforced by health checks (the worker waits until migrations
have run). Operator runbook, upgrades and troubleshooting: [docs/OPERATOR_HANDOFF.md](docs/OPERATOR_HANDOFF.md).
Verified end to end on 2026-11-26 with the current code: images rebuilt, migration applied to an existing database,
all services healthy, Playwright 3/3 against :8080 (see progress.md).

## Tests

```bash
cd backend && .venv/bin/python -m pytest
```

```bash
cd frontend && npm test && npx tsc -b && npm run e2e
```

`npm run e2e` needs the API, worker and `npm run dev` running; point it at a **disposable** database because it
creates accounts. Against a Compose stack: `E2E_BASE_URL=http://localhost:8080 npx playwright test`.

PostgreSQL variant: `MC_TEST_DATABASE_URL=postgresql+psycopg://…/maaducare_test .venv/bin/python -m pytest`.
**The fixtures drop and recreate the `public` schema of that database** — use a dedicated test database only.

## Documentation

[Specification](docs/SPECIFICATION.md) · [Architecture](docs/ARCHITECTURE.md) · [Data model](docs/DATA_MODEL.md) ·
[API](docs/API.md) · [AI evaluation](docs/AI_EVALUATION.md) · [Security & privacy](docs/SECURITY_AND_PRIVACY.md) ·
[Known limitations](docs/KNOWN_LIMITATIONS.md) · [Test plan](docs/TEST_PLAN.md) · [Deployment](docs/DEPLOYMENT.md) ·
[Demo guide](docs/DEMO_GUIDE.md) · [Operator handoff](docs/OPERATOR_HANDOFF.md) ·
[Pilot validation checklist](docs/PILOT_VALIDATION.md) · [Team responsibilities](docs/TEAM_RESPONSIBILITIES.md) · [Progress log](progress.md)

## Data and licences

Weather: Open-Meteo (data CC BY 4.0; the free API is for **non-commercial** use — a commercial
deployment needs a paid plan). Muzzle research data: Li, Erickson & Xiong (2022), Zenodo 6324361,
CC BY 4.0. No farmer media is sent to any external AI service.
