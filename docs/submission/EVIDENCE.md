# Evidence: what was run and what it returned (2026-12-08, branch `models-v1`)

All results below were produced on the developer's Mac (Apple Silicon, CPU only) against disposable databases.
Nothing here is a field, veterinary or insurer validation.

## 1. Backend tests
```bash
cd backend && .venv/bin/python -m pytest                       # SQLite
MC_TEST_DATABASE_URL=postgresql+psycopg://maaducare@127.0.0.1:5433/maaducare_test .venv/bin/python -m pytest  # PostgreSQL 17
```
- SQLite: 174 tests, 174 passed.
- PostgreSQL: 174 tests, 174 passed.
- In both full runs `test_request_log_has_no_query_string` errored only because the run used `-p no:logging`, which
  removes pytest's `caplog` fixture. Rerun without that flag, it passes on both databases.
- `alembic check`: no drift.

Model-specific suites:
- `test_model_api.py`, `test_model_identity.py`, `test_model_authz.py` (Codex package T plus two lead-added tests).
- They cover:
  - wrong animal; changed account; revoked grant; corrupt media.
  - no enrolment; duplicate evidence; job retry.
  - candidate-not-offered decisions.
  - insurer scope (sees only case-linked runs, never embeddings).
  - cross-farm galleries (enrolment duplicate checks and queries never see another farm).

## 2. Frontend
```bash
cd frontend && npm test && npx tsc -b && npm run build
```
vitest 38/38 passed; `tsc -b` clean; production build OK (PWA, 8 precache entries).

## 3. Migration with retained data
- Database `maaducare_upgrade_m` was seeded with the previous release's code (`bf32fef`, PR #1 head).
  - `seed-demo`.
  - 4 real recordings through the API and worker: a walking video, two cows, a muzzle photo, a truncated file.
- `alembic upgrade head` → `downgrade -1` → `upgrade head` gave identical row counts. Only the new model tables were added.
- The new API served the old recordings, their results and thumbnails.

## 4. Full-stack browser journeys with real media
Stack:
- uvicorn API.
- RQ worker running sandboxed ONNX inference.
- Vite dev server.
- PostgreSQL `maaducare_e2e` (disposable) and Redis db 1.

Launch configurations: `maaducare-e2e-api`, `-worker`, `-web`. Media are rebuilt with `ml/tools/make_e2e_media.sh`
(SAMPLE_MEDIA.md).
```bash
cd frontend && MC_DEMO_PASSWORD=<seed-demo password> MC_E2E_MEDIA_DIR=../../maaducare-data/e2e_media E2E_VIDEO=1 npx playwright test
```
Result: **13/13 passed** (Pixel 7 emulation, 2.5 min). This is browser emulation, not a phone field test. Without
`MC_E2E_MEDIA_DIR` the four model journeys are skipped; they are not reported as passed.

| Journey | What it checked |
|---|---|
| 1 Lameness | Walking video gives model version, quality checks, `x.xx / 5` on the UBC scale, 80% interval and next step. The result appears in the farmer history. The authorised vet corrects it, the farmer sees the correction and cannot correct. Two cows, rotated camera and cow-leaving-frame videos abstain with a reason. |
| 2 Muzzle | Enrol 3 photos. The same photo again is a duplicate and is not re-enrolled. Dark, blurred and non-muzzle (walking-video frame) photos are refused with a reason; still 3 templates. A changed-camera (DJI) query is shown as a candidate with similarity and threshold, and a human accepts it. A new animal (scored above review, so a false candidate is offered) is rejected by the human, and the enrolled animal is unchanged. Another farmer gets `no_enrolment`. |
| 3 BCS | A body photo gives the 1–5 Ruchay scale, an interval and the quality requirements. The vet corrects the score. A wrong view abstains. |
| 4 Insurer | The insurer sees only the case-linked model output, never the private body photo, and the case status does not change. The insurer requests evidence, the farmer responds, the insurer records a reasoned decision and exports the report with auditable model rows. |

Audit after the run: 2 `identity_query.decision` events and 1 `model_run.correction` event, written by the journeys.

Recordings: `maaducare-submission/demo/journey-{1..4}.webm`. They show CC BY 4.0 dataset media (ATTRIBUTION.md).

## 5. Bugs found by this work (fixed, with tests)
- An enrolment duplicate check searched other farms, which leaked whether a photo was enrolled elsewhere (journey 2).
- Candidates below the review threshold were offered for review. A decision could name a candidate that had not been offered.
- The result page stopped polling at terminal status, so model results never appeared.
- `Card` dropped `data-testid`.
- A blurred muzzle photo passed quality at sharpness 1.25. It was recalibrated to 12.0 on ≥600 px photos, and a 480 px minimum side was added.
- Migration timestamps were nullable, unlike the models.
- The case report printed raw dicts and nested BCS checks.
- The package scan found a hard-coded demo password in `app/cli.py` and `docs/DEMO_GUIDE.md`. `seed-demo` now uses `MC_DEMO_PASSWORD` or a random password printed once, and the e2e specs read it from the environment. Rechecked: backend 174/174 (SQLite), Playwright 13/13, seed-demo on a throwaway PostgreSQL database.

## 6. Model evaluation (details in each model card)
| Model | Holdout | Result |
|---|---|---|
| Lameness v1 (`ml/lameness/`) | leave-one-session-out, UBC | MAE 0.294 vs baseline 0.317; AUC 0.81; sens 5/7, spec 18/23 |
| Muzzle v1 (`ml/muzzle/`) | test identities | EER 0.056, AUC 0.973; open-set at 40 animals: 12.4% new-animal false candidates, 70% true candidates cross-burst |
| View gate v1 (`ml/gate/`) | test split | 615/617 correct; may be learning the source dataset (each class from a different dataset) |
| BCS v1 (`ml/bcs/`) | test animals (visit level) | MAE 0.159 vs ridge 0.196 vs mean 0.326; 82.5% interval coverage; no test visits below 3.0 |

## 7. Not run
- Kaggle notebooks: built, not executed on Kaggle. Training ran locally on CPU. Owner steps are in `ml/README.md`.
- No physical phone, live animals, vet validation, insurer validation or Tamil review.
