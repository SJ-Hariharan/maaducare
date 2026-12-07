# Lameness gait-score model v1: evaluation (measured 2026-12-07)

Produced by `train_eval.py` (seed 20261207) from `manifest_ubc_v1.csv` and features extracted by the deployed code
(`backend/app/inference/gait.py` + the deployed ONNX segmenter). Machine-readable results: `eval_lameness_v1.json`.

## Data
- UBC "lameness hierarchy" dataset, Borealis doi:10.5683/SP3/QF1VTK, CC BY 4.0 (Univ. of British Columbia Dairy
  Education and Research Centre, Mar–Jun 2021). 30 side-view walking videos, one per cow (30 cows), 19 recording
  sessions (date + camera clip). 1920×1080, 29 fps, about 6.5 s each.
- Label: mean gait score from 5 trained experts (1 = sound … 5 = severely lame), taken as published
  (`gs_response_combined_avg.csv`). Nothing relabelled. Distribution: 2.00–3.87, median 2.20; **7 cows ≥ 2.5, 3 ≥ 3.0**.
- Manifest sha256 `4feeebb5f171…`, features sha256 in `eval_lameness_v1.json`.

## Protocol
- **Split:** leave-one-session-out (19 folds). Each cow has exactly one video, so no animal or session appears in
  both training and test.
- **Candidates, fixed before evaluation:**
  - B0: training-fold mean.
  - B1: univariate linear regression on `back_arch` (median topline curvature over the walking sequence).
  - Ridge: ridge regression on all 10 temporal silhouette features, alpha chosen by inner leave-one-out.
- **Selection bias check:** nested leave-one-session-out. Inside each training fold the candidate with the lowest
  inner MAE is chosen, then scored on the outer fold.
- **Binary view:** reference positive = expert GS ≥ 2.5; the app flags "possible concern" when predicted ≥ 2.5.
- **Permutation test:** 200 label permutations of the full leave-one-session-out procedure.

## Results (held-out, n = 30 cows)
| Model | MAE | Spearman | AUC (GS ≥ 2.5) | Sensitivity (95% Wilson) | Specificity (95% Wilson) | Permutation p (MAE) |
|---|---|---|---|---|---|---|
| B0 mean | 0.317 | n/a (constant per fold) | n/a | 0/7 | 23/23 | – |
| B1 back arch | **0.294** | 0.47 | **0.81** | 5/7 = 0.71 (0.36–0.92) | 18/23 = 0.78 (0.58–0.90) | 0.04 |
| Ridge, 10 features | 0.315 | 0.32 | 0.68 | 3/7 = 0.43 (0.16–0.75) | 20/23 = 0.87 (0.68–0.96) | 0.36 |
| Nested selection | 0.294 | 0.47 | 0.81 | 5/7 | 18/23 | – |

Confusion matrix for the deployed model (B1) at 2.5: TP 5, FN 2, TN 18, FP 5.

Nested selection picked B1 in all 19 outer folds, so the deployed model's figures are not inflated by choosing among
the candidates. The multi-feature ridge did **not** beat the mean predictor: the temporal features (head bob,
topline oscillation, stride regularity, speed) carry no measurable signal at this sample size.

## Failure cases (largest held-out errors, deployed model)
| Cow | Expert GS | Predicted |
|---|---|---|
| 5087 | 3.87 | 2.53 |
| 6088 | 3.53 | 2.55 |
| 6094 | 2.13 | 2.67 |
| 7116 | 2.53 | 3.06 |
| 6086 | 2.93 | 2.49 |
| 7114 | 2.00 | 2.44 |

The model compresses the scale: it **under-scores clearly lame cows** (3.87 → 2.53) and sometimes over-scores sound
ones. It does flag the two most lame cows as "possible concern" but never as "likely lame".

## What these numbers do not show
- **Small sample.** With 7 positives, the sensitivity CI spans 0.36–0.92.
- **One farm, one camera setup.** The data are Holstein cows in a research barn, filmed with a fixed camera from the
  side. There is no evidence for zebu/buffalo, other breeds, phones, outdoor footage or other farms.
- **Expert-consensus label, not clinical outcome.** The label is the experts' visual gait score, not a hoof
  examination or treatment record.
- **No field validation.** Not validated by a veterinarian in deployment.
