# Model card: maaducare-bcs 1.0.0

| Item | Value |
|---|---|
| Task | Body condition score estimate on the **Ferguson 5-point scale**, as decision support. The vet can correct it; it never diagnoses or decides a claim |
| Artifacts | `bcs_resnet50_v1.onnx` (sha256 `5f771342980b3e0d8217ee93620d5d683c6fdacab226e00e2bfc63f2f2ee76e3`; ONNX vs torch max abs diff 7e-7) + `bcs_head_v1.json` (sha256 `f0c1c82f16e415a740afdb90dd8a2e1d5163f5c5f255bf80aa282d4af03835fa`: crop, interval, training range, bands) |
| Modality | **RGB** image, or 5 frames of a video. One cow **from behind and above**. The dataset's depth frames are not used; this is not a depth model |
| Input check | View gate rear_top ≥ 0.5 (`ml/gate/`), brightness ≥ 35, Laplacian sharpness ≥ 160 |
| Architecture | torchvision ResNet-50 (ImageNet weights, BSD-3-Clause), regression head, Huber loss, 12 epochs, augmentation (`train_bcs.py`, seed 42); trained on CPU |
| Data | Ruchay et al. dairy cattle RGB-D BCS dataset, Zenodo 20290988, **CC BY 4.0**; 2,502 sampled frames, 1,025 animals; animal-grouped 70/15/15 split stratified by score |
| Preprocessing | Centre crop at aspect 224:288 (the centre stall), resized to 224×288 RGB uint8; normalisation in the graph (`backend/app/inference/bcs.py`) |
| Output | `bcs` (mean over accepted images), `per_image`, `band` (low < 2.75, high > 4.0), scale label; uncertainty `interval_80` (calib residual quantiles −0.24/+0.29) and `out_of_training_range` |
| Evaluation | `EVALUATION.md`. Test visit MAE **0.159** (ridge baseline 0.196, mean baseline 0.326); 98 % of visits within ±0.5; interval coverage 82.5 % |
| Rollback | Registry `enabled: false` → `not_run`, and the farmer is told BCS is manual. No earlier version exists |

## Limits (read before use)
- **Domain gap.** The model was trained on a fixed parlour camera with the cow in a stall. A farmer's phone photo,
  taken at another height, angle, distance or background, is **out of domain**, and its accuracy is **unknown**.
- **No thin cows.** Training labels span 2.75–5.0, with no test visit below 3.0, yet the thin cow is the case that
  matters most. The website flags outputs outside the training range.
- Error is largest at BCS 5.0 (test MAE 0.38, n = 6).
- Single photos are noisier than the visit averages used for evaluation: 2 of 3 held-out single frames fell outside
  their 80 % interval.
- One research dairy herd. Indian breeds, buffalo, coat colours and humped zebu body shapes are **unvalidated**.
- The vet correction path exists in the website (corrections are stored and audited; the model output is never
  overwritten). No vet agreement study has been run.
