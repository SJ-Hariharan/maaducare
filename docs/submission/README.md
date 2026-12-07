# MaaduCare model release v1: submission index

**Code:** repository `maaducare`, branch `models-v1`. It builds on `engineering-completion` (PR #1, head `bf32fef`). The commit hash is in the package's `COMMIT.txt`.

| Need | Where |
|---|---|
| Set up and run the website, API and worker | `SETUP_AND_RUN.md` |
| What was run and what it returned (tests, migration, journeys, bugs found) | `EVIDENCE.md` |
| Honest limitations | `LIMITATIONS.md`, `../KNOWN_LIMITATIONS.md` |
| Datasets, licences, attribution | `ATTRIBUTION.md`, `../../ml/DATASETS.md` |
| Demo/journey media: retrieve and rebuild (not shipped) | `SAMPLE_MEDIA.md`, `../../ml/tools/make_e2e_media.sh` |
| Model cards and evaluations | `ml/lameness/`, `ml/muzzle/`, `ml/gate/`, `ml/bcs/` (`MODEL_CARD.md`, `eval_*.json`; `EVALUATION.md` except the gate, whose card holds its evaluation) |
| Notebooks (Kaggle-ready, not yet run on Kaggle) | `ml/notebooks/*.ipynb`, built by `build_notebooks.py` |
| Model artifacts: hashes, retrieval, rebuild, rollback | `ml/README.md`, `backend/app/model_registry.json`, `python -m app.cli models-verify` |
| Integration contract | `docs/ML_CONTRACT.md` |

What the package does **not** contain:
- Demo credentials. `seed-demo` prints new ones locally.
- Databases, farmer data or dataset files.
- Restricted footage. CattleLameness and the other YouTube-derived sets were not used.
