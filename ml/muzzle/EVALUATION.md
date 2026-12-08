# Muzzle embedder v1: evaluation (all numbers produced by code; files in this folder)

**Data.** Beef cattle muzzle database (Zenodo 6324361, CC BY 4.0, zip MD5 f2b19d9b…): 268 identities.
**Identity split** (`ml/muzzle_eval/results/split.json` + `identity_split.json`, seed 42):
- 141 train identities for fine-tuning.
- 47 calib identities for model selection and **all** thresholds.
- 80 test identities, used for reporting only.

No identity appears in two parts. Photos of one identity are bursts of near-duplicate frames, so the stricter
"cross-burst" subset excludes pairs from the same camera within 20 frames.

**Models compared** (`eval_export.py`, preprocessing: full image resized to 224):

| | frozen ImageNet ResNet-50 (baseline) | ResNet-50 + 512-d, ArcFace fine-tuned (selected) |
|---|---|---|
| calib EER (selection rule, fixed in advance) | 0.087 | **0.047** |
| test AUC, all pairs (18,186 genuine / 1,083,684 impostor) | 0.977 | 0.973 |
| test EER | 0.077 | 0.056 |
| test cross-burst AUC (4,603 genuine) | **0.938** | 0.900 |
| test cross-camera DSCF↔DJI AUC (306 genuine) | 0.962 | **0.997** |
| open-set rank-1 (40 enrolled × 3 photos) | 0.911 | 0.937 |

The fine-tuned model was selected by its calib EER. On the test identities it is **not uniformly better**: it is
worse on all-pairs AUC and cross-burst AUC, and better on EER, cross-camera matching and rank-1.

## Per-pair thresholds are wrong for a gallery

Thresholds set at a per-pair false-match rate on calib (1 % review, 0.1 % accept) gave this on test, with 40
enrolled animals: **60 % of new-animal queries had a candidate above review, and 16 % above accept**
(`eval_muzzle_v1.json`). Every query is compared with every enrolled animal, so per-pair rates compound.

## Deployed thresholds: open-set, calib only (`open_set_thresholds.py` → `open_set_v1.json`)

Calibration ran through the **deployed preprocessing**: `backend/app/inference/muzzle_embed.py` with a centre square
crop of 0.9, the view gate and the quality checks. All 862 calib and 1,485 test photos passed the checks used at the
time (min_sharpness 1.25). The rule was 30 random calib galleries, each enrolling half of the 47 animals with 3
photos each. Review = 95th percentile and accept = 99th percentile of the best similarity of **new-animal**
queries. Result: **review 0.5303, accept 0.748**. Cosine similarity; **not a probability**.

Test identities (30 random galleries per size):

| enrolled animals | new animal: any candidate ≥ review | new animal: ≥ accept | known (cross-burst): true animal ≥ review | known (cross-burst): rank-1 | known (cross-burst): a wrong animal ≥ review |
|---|---|---|---|---|---|
| 10 | 3.7 % | 0.08 % | 69.6 % | 78.6 % | 2.4 % |
| 20 | 6.7 % | 0.12 % | 73.2 % | 80.0 % | 7.1 % |
| 40 | 12.4 % | 0.23 % | 70.0 % | 75.7 % | 13.4 % |

**What this means:**
- With larger galleries, a new animal is more often shown with a candidate. That is why the website shows
  candidates for **human review only** and never asserts identity or ownership.
- With 40 animals, about 1 in 8 queries of a new animal shows an enrolled animal for review.
- About 30 % of genuine re-photographs from a different burst fall below review. In that case the website reports
  "no match" and suggests the animal may not be enrolled; that answer can be wrong.

## Quality gates (calib only)

- **View gate:** a frozen MobileNetV3 logistic head (`ml/gate/`); the muzzle class probability must be at least 0.5.
- **Brightness:** min_luma 35.
- **Blur:** min_sharpness **12.0** (`blur_threshold.py` → `blur_threshold_v1.json`). It is the 2nd percentile of
  calib photos with a short side ≥ 600 px; only 98 such photos exist, because half the database is under 230 px and
  cannot calibrate a blur check for phone photos.
  - Effect on those photos: 2 % of originals are rejected. Of the Gaussian-blurred copies, 0 % blurred at 1 % of the
    short side pass, 34 % at 0.5 %, and 17 % at sigma 8 px.
  - Therefore muzzle photos with a short side under **480 px** are refused (`low_resolution`).
- **Note:** the open-set thresholds above were computed with the earlier min_sharpness of 1.25, so they include
  small, soft database photos that the deployed checks would now refuse.

## Real-media sandbox check (2026-12-08; files in `e2e_media`, see docs/submission/SAMPLE_MEDIA.md)

`cattle_0600` (a test identity) was enrolled with 3 DSCF photos, and the query was a DJI photo from another camera.
- **Same animal:** best similarity **0.762**, above the accept threshold.
- **New animal** (`cattle_0300`): 0.546, **above review (false candidate)**. This is one of the expected
  new-animal false candidates, and the human reviewer must reject it.
- **Refused inputs:** too_dark, blurry, a side-view walking frame (muzzle_not_centred, gate 0.0005), and a BCS
  frame (low_resolution).
- **Speed:** about 0.8 s per photo in the subprocess sandbox; 70 ms per image for the ONNX model alone on CPU.

## Not done
- No phone-captured muzzle photos.
- No field test.
- No Indian breeds: the database is beef cattle in one research herd.
- Kaggle GPU rerun not done (no credentials; `ml/notebooks/muzzle_v1.ipynb` reproduces this on Kaggle).
