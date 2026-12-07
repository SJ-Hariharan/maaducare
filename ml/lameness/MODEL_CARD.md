# Model card: maaducare-lameness-gait 1.0.0

**Purpose:** screening aid that turns a phone video of one cow walking past side-on into a gait score on the UBC
expert scale (1 = sound … 5 = severely lame). The output is referral guidance for a farmer and a vet. It is not a
diagnosis.

## Components (all SHA-256 verified before use; see `backend/app/model_registry.json`)
| File | What | Provenance / licence |
|---|---|---|
| `cow_segmenter_lraspp_v1.onnx` | torchvision LR-ASPP MobileNetV3-Large semantic segmenter (Pascal VOC labels; label 10 = cow), normalisation inside the graph; input uint8 RGB 1×360×640×3 | torchvision weights `lraspp_mobilenet_v3_large-d234d4ea.pth` (BSD-3-Clause); exported by `export_segmenter.py` |
| `lameness_gait_v1.json` | Linear head: `gait_score = intercept + coef × back_arch`, the 80% interval offsets, category thresholds | Trained on UBC lameness hierarchy (CC BY 4.0, doi:10.5683/SP3/QF1VTK) by `train_eval.py` |

## Preprocessing (backend/app/inference/gait.py, shared by training and inference)
1. Decode up to 30 s, keeping about 12 frames per second. Letterbox each frame into 640×360.
2. Segment each frame. Keep cow components of at least 1,500 px; a second component at least 25% the size of the
   largest counts as a second animal.
3. Use frames where one cow lies fully inside the picture. Direction of travel comes from the centroid slope, and
   the silhouette is mirrored so the head is always on the right.
4. `back_arch` is the quadratic coefficient of the dorsal topline over the middle 50% of the body (bounding-box
   normalised), taking the median across frames. Nine other temporal features are computed and logged but not
   used by v1 (see EVALUATION.md).

## Quality gate and abstention (thresholds fixed before evaluation)
The model abstains with a reason instead of producing a number in these cases:
- `corrupt_media`: no frames decoded.
- `too_short`: under 2 s.
- `too_dark`: median luma under 35.
- `no_animal`: fewer than 3 frames contain a cow.
- `multiple_animals`: 30% or more of the cow frames contain a second cow.
- `not_walking`: fewer than 10 full-body frames, or the cow travels less than 0.4 body lengths.
- `not_side_view`: median width/height under 1.25.

## Output
- `gait_score`: clipped to 1–5.
- `category`:
  - `no_concern` below 2.5.
  - `possible_concern` from 2.5 up to 3.0.
  - `likely_lame` at 3.0 or above.
- `interval_80`: the score plus the 10th and 90th percentile leave-one-session-out residuals (−0.43, +0.42).
- `outside_training_range`: true when the raw score lies outside 2.00–3.87.
- `features`: the measured values behind the score.

## Performance
Held out, leave-one-session-out, 30 cows; see EVALUATION.md:
- MAE 0.29.
- AUC 0.81 for expert GS ≥ 2.5.
- Sensitivity 5/7 (95% CI 0.36–0.92).
- Specificity 18/23 (0.58–0.90).
- Permutation p = 0.04.

It under-scores severe lameness.

## Limitations (shown to users as `limit.lameness_small_training_set` and `limit.model_decision_support_only`)
- **Data:** 30 Holstein cows, one research barn, one fixed camera.
- **Untested conditions:** phones, zebu or buffalo cattle, outdoor tracks, and other farms.
- **Label:** visual expert consensus, not clinical outcome.
- **Validation:** not field-validated.
- **Severity:** a "likely lame" category is almost never reached, because training data contain only 3 cows ≥ 3.0.

## Rollback
Set `"enabled": false` on the `lameness` entry, or point `file`/`sha256` back at a previous head. Tasks with no
verified artifact report `not_run`.

## Reproduce
```
python ml/lameness/export_segmenter.py <models>/cow_segmenter_lraspp_v1.onnx
python ml/lameness/build_manifest.py <ubc_dir> ml/lameness/manifest_ubc_v1.csv
python ml/lameness/build_features.py ml/lameness/manifest_ubc_v1.csv <ubc_dir>/videos <models>/cow_segmenter_lraspp_v1.onnx <features.json>
python ml/lameness/train_eval.py ml/lameness/manifest_ubc_v1.csv <features.json> <models>/lameness_v1 20261207
```
Environment: Python 3.12.15, torch 2.15.0, torchvision 0.29.2, onnxruntime 1.32.0, numpy 2.5.5,
scikit-learn 1.9.1, opencv 4.x. The notebook `ml/notebooks/lameness_v1.ipynb` runs the same steps on Kaggle.
