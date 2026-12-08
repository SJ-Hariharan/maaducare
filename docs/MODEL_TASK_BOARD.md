# Model capability task board (started 2026-12-07, branch `models-v1`)

Lead: Claude (data, licences, training/evaluation, sandbox inference, architecture, integration, release).
Implementation partner: Codex (one git worktree per package under `../maaducare-wt/`). Interface:
[docs/ML_CONTRACT.md](ML_CONTRACT.md).

## Facts found before planning (2026-12-07)
- Free disk 38 GB. Docker 4 GB RAM. Apple MPS available to PyTorch (local GPU). **No Kaggle CLI or credentials** on
  this Mac → Kaggle GPU runs need the owner to create an API token (see "External steps").
- Existing ML: offline muzzle evaluation only (`ml/muzzle_eval`, frozen ResNet-50 test ROC-AUC 0.977, EER 7.7%).
  The zip it used had been deleted; re-downloaded (Zenodo 6324361, CC BY 4.0, MD5 checked).
- Data sources (details in `ml/DATASETS.md`):
  - Lameness: UBC "lameness hierarchy" (Borealis doi:10.5683/SP3/QF1VTK, **CC BY 4.0**). 30 side-view videos of 30
    cows, 5-expert mean gait score (1–5), with only 3 cows ≥ 3. CattleLameness (GitHub) has no licence and is re-cut
    YouTube footage → not used pending the owner's decision. Sydney pairwise set: terms page refuses automated
    access → not used.
  - BCS: Winkler & Boucheron (CC0) is depth/grayscale/edge from an overhead camera, not phone RGB. Ruchay et al.
    (Zenodo 20290988, **CC BY 4.0**): 25,700 RGB-D frames, 1,025 dairy cows, vet BCS 2.75–5.00, elevated rear-top
    view in a rotary parlour. RGB is used, read by HTTP range requests (no 80 GB download).
  - Muzzle: Xiong et al. (Zenodo 6324361, **CC BY 4.0**), 268 beef animals, 4,923 pre-cropped muzzle images.

## Packages and file ownership
| Pkg | Owner | Scope | Owned files | Depends on |
|---|---|---|---|---|
| L | Claude | Dataset register + manifests, grouped splits, training/evaluation notebooks (Kaggle-ready, run locally on MPS until Kaggle access exists), ONNX export, sandbox inference modules, registry entries, model cards, deploy changes (onnxruntime, model mount) | `ml/**`, `backend/app/inference/**`, `backend/app/model_registry.json`, `backend/app/ml_registry.py`, `backend/app/sandbox/**`, `deploy/**`, Dockerfiles, `backend/pyproject.toml` + locks | — |
| M | Codex | Persistence + jobs + API: migrations (model_versions, model_runs, model_corrections, muzzle_templates, identity_queries), `body_condition` purpose + identity enrol/query mode, worker integration of sandbox `models` output, muzzle matching in the worker, corrections, identity decisions, insurer case view of model outputs/candidates, erasure/export coverage, audit | `backend/app/models/**`, `backend/alembic/**`, `backend/app/worker/**`, `backend/app/api/**`, `backend/app/services/**`, `backend/app/schemas/common.py`, new `backend/tests/test_model_*.py` | contract |
| U | Codex | Farmer capture for muzzle enrol/query + body photos (with on-screen guides), result screens for the three models (version, quality decision, output, uncertainty, next step), vet correction UI, identity candidate review UI, insurer case view of model outputs; en + ta | `frontend/src/**` (not `api/types.ts` beyond the contract block), `frontend/e2e/**` new specs | contract, M's API shapes |
| T | Codex (after M+U merge) | Independent authorisation/privacy/negative tests for every new endpoint and media link (wrong animal, changed account, revoked grant, insurer boundaries, erasure removes templates) | new test files only | M, U |
| I | Claude | Review, merge, real-media full-stack journeys 1–4, rehearsal, submission package | merges, `docs/**`, `submission/**` | all |

## Acceptance criteria
- L: each model has a versioned manifest (sha256 of every input file), animal/session-grouped split, baseline
  comparison, held-out metrics produced by code, ONNX artifact + sha256 in the registry, model card, quality gate and
  abstention, rollback (registry `enabled: false` / previous version). No result without a verified artifact.
- M: all of §5 of the contract; idempotent per (job, asset, task); retry-safe; erasure deletes templates and runs'
  derived data; every new endpoint uses `get_*_or_404` / grant scopes; corrections and identity decisions audited;
  model output never changes case status. Tests on SQLite and PostgreSQL.
- U: every state of every result (ok, abstained with reason, not_run, error) renders with a next step; en/ta parity;
  vitest; Playwright specs for the four journeys.
- Journeys (lead): (1) farmer video → lameness result → vet review/correction; (2) muzzle enrol → later query →
  candidate review; (3) body photo → BCS → vet correction; (4) insurance case → evidence request → response → human
  decision → exported report. Real decodable cattle media from the permitted datasets, through the real worker.

## External steps (owner)
- Kaggle: sign in at kaggle.com → Settings → API → "Create New Token" (downloads `kaggle.json`) → save it as
  `~/.kaggle/kaggle.json` (`chmod 600`). For GPU and internet in notebooks the account must be phone-verified.
- Decide whether CattleLameness (no licence, YouTube-derived) may be used for research evaluation only.
- Check the Sydney pairwise-locomotion dataset terms in a browser (the site blocks automated access).

## Status log
- 2026-12-07: research done; contract + plumbing committed (`2cc82ad`); board created; M and U started.
- 2026-12-08: L, M, U, T, I done. Each was verified by the lead, independently of the author's report:
  - Reran tests on both databases.
  - Ran the real-media journeys through the worker.
  - Checked the registry hashes with `models-verify`.
- Defects found in Codex packages during review: the cross-farm enrolment duplicate check; below-threshold candidates; unoffered-candidate decisions; result polling.
- Package T's tests could not be committed from its sandbox, so the lead committed them.
- Kaggle: not run (owner step above).
