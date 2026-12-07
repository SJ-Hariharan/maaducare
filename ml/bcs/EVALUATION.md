# BCS v1: evaluation (numbers produced by `train_bcs.py`; raw file `eval_bcs_v1.json`)

**Data.** The Ruchay et al. dairy cattle RGB-D BCS dataset (Zenodo 20290988, CC BY 4.0): 1,025 dairy cows, 4
dates, frames from a **fixed elevated camera behind and above a rotary parlour** (several cows in view; the labelled
cow is in the centre stall), vet BCS 2.75–5.00 on the Ferguson 5-point scale. The full archives are large,
so `sample_frames.py` streamed a sample of 2,502 frames (frames.csv records each frame's archive member and source
sha256) without downloading whole archives. RGB only: the dataset's depth channel is **not** used. The
deployed model takes an ordinary RGB photo, so it is not labelled a depth model, and it is not validated on phone
photos either (see below).

**Split.** Grouped by animal and stratified by score (`animal_split.json`, seed 42). Every metric is **per visit**
(the mean prediction over a visit's frames versus its label), so frames are never counted as independent animals.

| part | frames | animals | visits |
|---|---|---|---|
| train | 1,768 | 719 | – |
| calib (selection, interval) | 368 | 153 | 184 |
| test (report only) | 366 | 153 | 183 |

**Preprocessing (identical in training and in `backend/app/inference/bcs.py`).**
- Centre crop of the largest region with aspect 224:288 (on the parlour frames, stored as 640×360 JPEGs, this is x 0.28–0.72 at full
  height: the centre stall).
- Resize to 224×288 RGB uint8; normalisation happens inside the ONNX graph.
- For video input, 5 evenly spaced frames are averaged.

**Results (test animals, per visit):**

| model | MAE | RMSE | within ±0.25 | within ±0.5 | Spearman |
|---|---|---|---|---|---|
| B0 predict training mean | 0.326 | 0.457 | 38 % | 83 % | – |
| B1 frozen ImageNet ResNet-50 + ridge | 0.196 | 0.248 | 67 % | 96 % | 0.70 |
| **fine-tuned ResNet-50 (Huber, 12 epochs, selected on calib MAE)** | **0.159** | **0.209** | **80 %** | **98 %** | **0.78** |

**Per-score MAE, fine-tuned, test visits (n in brackets).**
- 3.00 (12): 0.165
- 3.25 (71): 0.110
- 3.50 (51): 0.144
- 3.75 (19): 0.178
- 4.00 (11): 0.282
- 4.25 (2): 0.180
- 4.50 (8): 0.258
- 4.75 (3): 0.256
- 5.00 (6): **0.382**

The error grows at the high end, where examples are few. **No test visit is below 3.0, and the training labels span
2.75–5.0**: thin cows (BCS < 2.75), the most important clinical case, are **not represented**. Outputs below 2.75
are flagged `out_of_training_range`.

**Uncertainty.**
- The 80 % interval comes from the quantiles of calib-animal visit residuals: −0.24 to +0.29.
- Coverage on test visits: **82.5 %**.

**Real-media sandbox check (2026-12-08; single held-out frames, not visit averages):**

| frame | label | output | 80 % interval |
|---|---|---|---|
| test animal 2610 | 3.0 | 3.22 | 2.98–3.51 |
| test animal 11108 | 3.5 | 3.85 | 3.61–4.14 |
| test animal 110407 | 4.25 | 4.59 | 4.35–4.88 |

Two of three single frames fall outside their interval, because single frames are noisier than the visit averages
the interval was calibrated on. Refused inputs:
- a side-view walking frame (`not_rear_top_view`, gate 0.0004)
- a walking video (`not_rear_top_view`)
- a muzzle close-up (`blurry` at sharpness threshold 160; its gate probability for rear_top was 0.0)

**Quality thresholds.**
- min_luma 35.
- min_sharpness 160: half the 1st percentile of training crops (321).
- min_gate_prob 0.5 for rear_top (`ml/gate/`).

**Not done.**
- No phone photos.
- No Indian breeds or buffalo: one research dairy herd.
- No field validation.
- No vet agreement study.
- Training ran on **CPU** (the process recorded `device: cpu`).
- Kaggle GPU rerun not done (`ml/notebooks/bcs_v1.ipynb`).
