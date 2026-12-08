# AI / ML evaluation

Status classes used throughout the product:
**Operational** (rule/heuristic, in the app) · **Experimental** (in the app, labelled, off by default) · **Offline research only** (not in the app) · **Unavailable**.

| Capability | Class | Notes |
|---|---|---|
| Recording quality + purpose suitability (OpenCV) | Operational | Heuristic thresholds, not validated against expert labels |
| Exact / near-duplicate evidence (SHA-256, 64-bit DCT pHash ≤ 8) | Operational | pHash threshold chosen on synthetic tests; robust to resize/recompression, not to crops/rotation |
| Triage | Operational (rules, no ML) | See services/triage.py; needs veterinary review |
| Animal-presence detector (torchvision SSDLite, COCO "cow") | Experimental | Off unless PyTorch installed; not evaluated on Indian breeds |
| Muzzle identity candidates (ONNX in the media sandbox) | Experimental (in the app) | Candidates for human review only; open-set thresholds from calib identities; ml/muzzle/EVALUATION.md |
| Lameness gait score from video | Experimental (in the app) | UBC lameness videos (CC BY 4.0), 30 cows; ml/lameness/EVALUATION.md |
| Visual body-condition score | Experimental (in the app) | Ruchay RGB parlour frames (CC BY 4.0); domain gap to phone photos; ml/bcs/EVALUATION.md |

## Model release v1 (2026-12-08)
Three models now run inside the no-network media sandbox via ONNX Runtime, each with a version, a SHA-256-verified
artifact, a model card, an evaluation, an input-quality gate with abstention, and rollback (registry `enabled: false`
leads to `not_run`): `ml/lameness/`, `ml/muzzle/`, `ml/bcs/`, plus the shared view gate `ml/gate/`. Dataset licences:
`ml/DATASETS.md`. The section below records the earlier offline muzzle study (2026-11) and is kept for history; the
deployed muzzle model and its thresholds are documented in `ml/muzzle/EVALUATION.md`.

## Why muzzle identity was chosen as the primary experiment
Of the datasets the research agent checked (licences verified at source, 2026-11-25): Bristol coat-pattern sets (OpenCows2020, Cows2021) are
**non-commercial** (NCGL); BCS sets are academic-only; no lameness video set with clear licence and labels was found. The muzzle set
of Li, Erickson & Xiong (2022), Zenodo 6324361, is **CC BY 4.0**, organised per animal (enabling animal-level splits) and maps directly
to a product need (insurance identity evidence).

## Experiment (ml/muzzle_eval, full details and commands in ml/RESULTS.md)
- Data: 268 animals, 4,923 images (4–70 per animal, median 16; median 309×240 px), 0 unreadable; archive MD5 matched Zenodo.
  US feedyard beef cattle (*Bos taurus*), single capture campaign, mirrorless camera — **not** Indian breeds, **not** smartphones.
- Split by animal (seed 42): development 188 animals / 3,438 images; test 80 animals / 1,485 images; no animal in both. No augmentation.
- Primary method: frozen ImageNet ResNet-50, global-average-pooled, L2-normalised embedding, cosine similarity.
- Baseline: OpenCV SIFT (1,500 features, 512 px), Lowe ratio 0.75, score = good matches.
- Thresholds chosen on development animals, reported on test animals.

### Measured results (held-out 80 test animals)
| Metric | ResNet-50 (frozen) | SIFT baseline |
|---|---|---|
| ROC-AUC (verification) | 0.977 | 0.928 |
| EER | 7.7 % | 15.2 % |
| TPR / FPR at dev-EER threshold | 92.1 % / 7.2 % | 84.1 % / 14.5 % |
| TPR / FPR at dev FPR = 1 % threshold | 85.1 % / 0.97 % | 64.0 % / 0.75 % |
| Rank-1 / Rank-5 (1 gallery image per animal) | 87.3 % / 94.4 % | 81.7 % / 89.7 % |
| mAP (gallery-1) | 0.906 | 0.853 |
| Pairs evaluated | all: 18,186 genuine / 1,083,684 impostor | sampled (seed 42): 2,000 / 2,000; 300 identification queries |
| Inference (CPU, Apple Silicon, MPS unavailable) | 97.5 ms / image | 15.3 ms / image + 0.96 ms / pair |

MobileNetV3 was not evaluated (estimated runtime ~1 h on this CPU).

### Problems found and threats to validity
- **Probable label noise in the source data:** the highest-scoring "impostor" pair is visibly the same muzzle from the same frame filed under two
  animals; 485 frame names occur under more than one animal (70 animals). Some are genuinely two cows in one photo. Not corrected; error rate not measured.
- **Optimistic conditions:** images of one animal are mostly consecutive frames of one session (leave-one-out rank-1 is 99.4 %, hence we report the
  harder gallery-1 protocol). No ageing, dirt/season changes, or re-capture weeks later.
- Gallery of only 80 animals; identification difficulty grows with the number of enrolled animals.
- Scores are similarities. Platt scaling looked well calibrated overall (Brier 0.005) only because most pairs are easy impostors; it under-estimates in
  mid-range bins, so **scores must not be shown as probabilities**.

## Conclusion and decision
A frozen ImageNet embedding clearly beats classical SIFT on this public dataset, which makes muzzle matching a promising **candidate-match** tool.
The evidence is **not sufficient** to integrate it into insurance workflows: different breeds, camera, capture protocol, label noise, and no
smartphone or field data. Before integration: collect a consented smartphone muzzle set from Indian cattle and buffalo (multiple sessions per
animal), re-run this exact protocol, measure false-match rates at the gallery sizes a co-operative would have, and present results only as
"candidate match + score + human verification required". The app continues to work without any of this.

Reproduce: see `ml/RESULTS.md` and `ml/muzzle_eval/protocol.md`. Attribution: Li, G., Erickson, G. E., & Xiong, Y. (2022). Beef cattle muzzle/noseprint
database. Zenodo 6324361. CC BY 4.0.
