# ml/: training, evaluation and model retrieval

Trained artifacts are **not in Git**. The website loads them from `MC_MODEL_DIR` (default `backend/var/models`; in
production a read-only `/models` mount in the no-network media sandbox). Every file is checked against the SHA-256 in
`backend/app/model_registry.json` before use. A missing or mismatched file makes that model report `not_run`; it
never produces a placeholder value.

| model | folder | files in `MC_MODEL_DIR` | card / evaluation |
|---|---|---|---|
| lameness 1.0.0 | `ml/lameness/` | `lameness_gait_v1.json`, `cow_segmenter_lraspp_v1.onnx` | `MODEL_CARD.md`, `EVALUATION.md` |
| muzzle 1.0.0 | `ml/muzzle/` | `muzzle_embedder_v1.onnx`, `view_gate_v1.onnx` | `MODEL_CARD.md`, `EVALUATION.md` |
| bcs 1.0.0 | `ml/bcs/` | `bcs_resnet50_v1.onnx`, `bcs_head_v1.json`, `view_gate_v1.onnx` | `MODEL_CARD.md`, `EVALUATION.md` |
| view gate 1.0.0 | `ml/gate/` | `view_gate_v1.onnx` (shared input check) | `MODEL_CARD.md` |

Datasets, licences, provenance and rejected datasets: `DATASETS.md`. Attribution text: `docs/submission/ATTRIBUTION.md`.

## Getting the artifacts

There is no hosted artifact store yet: publishing one needs the owner's approval. There are two routes:

1. **Copy** from the machine that trained them (`maaducare-data/models/` next to the repository) into `MC_MODEL_DIR`.
   Then verify:
   ```bash
   cd backend && .venv/bin/python -m app.cli models-verify          # every enabled model must print "ok"
   ```
2. **Rebuild** with the scripts below (locally) or with the Kaggle notebooks in `notebooks/`. The notebooks are
   generated from these scripts by `notebooks/build_notebooks.py`. Each notebook downloads from the primary record,
   checks the published checksum, trains, evaluates and prints artifact hashes. Retraining on another device may give
   slightly different weights and therefore different hashes. In that case, update the registry hash **and** rerun
   the evaluation, so the card describes the artifact you deploy. Never edit a hash just to make a file load.

## Local rebuild (commands as run on 2026-12-07/08; Python 3.12 venv with torch 2.15.0, torchvision 0.29.2, onnxruntime 1.32.0, scikit-learn)

```bash
D=../maaducare-data                  # data and outputs outside the repository
# Lameness (UBC lameness hierarchy, Borealis doi:10.5683/SP3/QF1VTK: 30 videos, MD5-checked)
python ml/lameness/export_segmenter.py $D/models/cow_segmenter_lraspp_v1.onnx
python ml/lameness/build_manifest.py $D/ubc_lameness ml/lameness/manifest_ubc_v1.csv
python ml/lameness/build_features.py ml/lameness/manifest_ubc_v1.csv $D/ubc_lameness/videos $D/models/cow_segmenter_lraspp_v1.onnx $D/ubc_lameness/features_v1.json
python ml/lameness/train_eval.py ml/lameness/manifest_ubc_v1.csv $D/ubc_lameness/features_v1.json $D/models/lameness_v1 20261207
# Muzzle (Zenodo 6324361, zip MD5 f2b19d9bab2fc668460a796259944204)
python ml/muzzle/train_embed.py $D/muzzle/BeefCattle_Muzzle_database.zip ml/muzzle_eval/results/split.json $D/models/muzzle_v1 15 42
python ml/muzzle/eval_export.py $D/muzzle/BeefCattle_Muzzle_database.zip ml/muzzle_eval/results/split.json $D/models/muzzle_v1 42
# BCS (Zenodo 20290988; frames read by HTTP range requests, the archives are never downloaded)
python ml/bcs/sample_frames.py $D/bcs_ruchay/Dataset.xlsx ml/tools $D/bcs_ruchay/sample_v1 2 4
python ml/bcs/train_bcs.py $D/bcs_ruchay/sample_v1/frames.csv $D/bcs_ruchay/sample_v1/img $D/models/bcs_v1 12 42
# View gate (needs the three data sets above)
python ml/gate/train_view_gate.py $D/muzzle/BeefCattle_Muzzle_database.zip $D/models/muzzle_v1/identity_split.json \
  ml/muzzle_eval/results/split.json $D/bcs_ruchay/sample_v1/frames.csv $D/bcs_ruchay/sample_v1/img $D/models/bcs_v1/animal_split.json \
  ml/lameness/manifest_ubc_v1.csv $D/ubc_lameness/videos $D/models/cow_segmenter_lraspp_v1.onnx $D/models/gate_v1 42
# Muzzle deployed thresholds (calib identities only; need muzzle + gate ONNX in backend/var/models)
python ml/muzzle/blur_threshold.py $D/muzzle/BeefCattle_Muzzle_database.zip ml/muzzle_eval/results/split.json $D/models/muzzle_v1/identity_split.json ml/muzzle/blur_threshold_v1.json
python ml/muzzle/open_set_thresholds.py $D/muzzle/BeefCattle_Muzzle_database.zip ml/muzzle_eval/results/split.json \
  $D/models/muzzle_v1/identity_split.json backend/var/models '{"min_luma": 35, "min_sharpness": 1.25, "min_gate_prob": 0.5}' ml/muzzle/open_set_v1.json 42
# Demo / journey media (docs/submission/SAMPLE_MEDIA.md)
ml/tools/make_e2e_media.sh $D/ubc_lameness/videos $D/muzzle/BeefCattle_Muzzle_database.zip $D/bcs_ruchay/sample_v1 $D/models/bcs_v1/animal_split.json $D/e2e_media
```

**Kaggle.** The notebooks have **not been run on Kaggle**: no Kaggle credentials were available. All results in the
cards come from the local runs above (Apple silicon; BCS on CPU). To run them on Kaggle, the owner must:
1. Create an API token (kaggle.com → Settings → API → Create New Token, saved to `~/.kaggle/kaggle.json`, `chmod 600`).
2. Phone-verify the account (needed for GPU and Internet).
3. Import the notebooks with Accelerator GPU and Internet on.

## Rollback

Set a model's `enabled` to `false` in `backend/app/model_registry.json`, or point its `file`/`sha256` back at the
previous version's files, and redeploy. Recordings keep their stored model runs. Each stored run names the exact
model version and hash that produced it.

`muzzle_eval/` and `RESULTS.md` are the earlier offline muzzle study (2026-11), kept for history.
