# Team responsibilities and module ownership

The contract between members is the API (`docs/API.md`, `backend/app/schemas/common.py` ⇄ `frontend/src/api/types.ts`).
Changing a contract needs a short PR reviewed by the consumer's owner. Files are split so members rarely edit the same file.

| Member | Area | Owns (primary files) | Interfaces with |
|---|---|---|---|
| 1 — AI / Computer Vision | Datasets, muzzle-identity experiment, animal-presence detector, media-quality thresholds, gait research | `ml/`, `backend/app/ml/`, `backend/app/services/media.py` (quality/pHash), `docs/AI_EVALUATION.md` | Member 2 via `AnalysisResult` (module, status, details, limitations) |
| 2 — Backend / Data | Auth, RBAC, DB + migrations, upload pipeline, worker, evidence checks, insurance review, audit | `backend/app/{core,models,schemas,api,worker}/`, `services/evidence_checks.py`, `services/triage.py`, `alembic/`, `docs/{API,DATA_MODEL,SECURITY_AND_PRIVACY}.md` | Everyone (API owner) |
| 3 — Environmental intelligence | Weather providers, THI, thresholds and sources, advisory text, heat sweep scheduling, validation with local data | `backend/app/services/{thi,weather}.py`, `api/environment.py`, `cli.py heat-sweep`, i18n `heat.*` keys | Member 2 (models `weather_observations`, `environmental_alerts`), Member 4 (Environment page) |
| 4 — Frontend / Product | PWA, recording UX, farmer and institutional UIs, Tamil localisation, accessibility, e2e tests | `frontend/` | Member 2 (API), Member 3 (advisory copy) |

## Working agreements
- Branch per feature; `main` must pass `pytest`, `npm test`, `npx tsc -b`.
- New strings: add to `en.ts` and `ta.ts` together (parity test fails otherwise).
- Schema changes only via Alembic migrations (Member 2 reviews).
- Never merge code that presents an unvalidated model output as a finding; classify results `experimental`.

## Next work per member (suggested)
1. Collect a consented local muzzle/coat photo set (Indian breeds, smartphone) and re-run the evaluation; decide whether
   integration is justified. Investigate pose-keypoint gait features only with a labelled local dataset and vet scoring.
2. S3 storage backend, Redis-backed rate limits, sandboxed ffprobe, retention/erasure automation, grievance workflow.
3. Validate THI thresholds with local vets/NDRI literature; add shed-sensor import as an optional data source; hourly sweep.
4. Field usability tests with farmers (Tamil wording, icon comprehension), low-end Android performance, screen-reader audit.
