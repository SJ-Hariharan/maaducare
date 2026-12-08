# Model card: maaducare-muzzle-embed 1.0.0

| Item | Value |
|---|---|
| Task | Muzzle-print embedding for **candidate retrieval for human review**. It never asserts identity or ownership and never decides an insurance case |
| Artifact | `muzzle_embedder_v1.onnx`, sha256 `7856c8c5d439fc25f3ca10033d00376c2ab6e6709fb24b639593244a5abead48`, 512-d L2-normalised output; ONNX vs torch max abs diff 7e-7 |
| Input check | `view_gate_v1.onnx` (see `ml/gate/MODEL_CARD.md`), brightness ≥ 35, Laplacian sharpness ≥ 12, short side ≥ 480 px |
| Architecture | torchvision ResNet-50 (ImageNet weights, BSD-3-Clause) + Linear 2048→512 + BatchNorm, ArcFace fine-tuning, 15 epochs, phone-style augmentation (`train_embed.py`) |
| Data | Beef cattle muzzle database, Zenodo 6324361, CC BY 4.0. 141 train / 47 calib / 80 test identities, disjoint |
| Preprocessing (inference) | Centre square crop at 0.9 of the short side, resized to 224×224 RGB uint8; normalisation inside the graph (`backend/app/inference/muzzle_embed.py`) |
| Matching | In the worker, cosine similarity against enrolled templates in the requester's **accessible** gallery only. Candidates are only animals ≥ review 0.5303; otherwise status `no_match`. An identical image (sha256) is reported as a duplicate and not as a match. Similarity is **not a probability** |
| Thresholds | Open-set, chosen on calib identities only (`open_set_thresholds.py`). See EVALUATION.md for test results by gallery size |
| Evaluation | `EVALUATION.md`, `eval_muzzle_v1.json`, `open_set_v1.json`, `blur_threshold_v1.json` |
| Rollback | Registry `enabled: false` → `not_run` (photos are kept, nothing is matched). Previous version: none (v1 is the first) |
| Environment | python 3.12.15, torch 2.15.0, torchvision 0.29.2, onnxruntime 1.32.0, trained on Apple MPS; Kaggle notebook `ml/notebooks/muzzle_v1.ipynb` not yet run on Kaggle |

## Known failure modes and limits
- With 40 enrolled animals, a **new animal is shown with a review candidate in about 12 % of queries**. About
  **30 % of genuine re-photographs fall below review** and are reported as "no match".
- Trained and tested on one research herd of beef cattle photographed with two cameras. Indian breeds, buffalo,
  dirty or wet muzzles, and phone photos taken by farmers are **unvalidated**.
- The blur and resolution checks rest on 98 phone-resolution calibration photos. About a third of mildly blurred
  photos (sigma 0.5 % of the short side) still pass.
- There is no muzzle detector: the farmer must fill the on-screen guide with the nose. The gate checks the centre
  crop is a muzzle close-up but does not localise it.
- Do **not** use similarity scores in insurance decisions. The benchmark is a public research dataset, not field
  evidence of identity.
