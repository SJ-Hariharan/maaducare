# Honest limitations of this submission (2026-12-08)

## What was not done
- **No physical-phone field test.** Every browser test ran in Playwright's Pixel 7 **emulation** on a Mac. This is
  not a phone field test. The procedure for one is in `docs/FIELD_TEST_PROCEDURE.md`.
- **No real farm media.** Every model input in the demo and tests comes from public research datasets, plus
  derived negatives (rotated, two cows, truncated, darkened, blurred). These are not farmer phone captures.
- **No veterinary validation.** No vet has reviewed the model outputs, and no inter-rater agreement study exists. The
  vet correction path is built and tested with demo accounts only.
- **Kaggle notebooks not run on Kaggle.** No Kaggle credentials were available. The notebooks are generated from the
  same scripts that produced the local results; the owner's steps are in `ml/README.md`.
- **No external-dataset decisions taken on the owner's behalf.** The following were not used:
  - CattleLameness: no licence, YouTube-derived.
  - The Sydney pairwise-locomotion dataset: its terms could not be read automatically.

  See `ml/DATASETS.md`.
- Not deployed to a public domain; no infrastructure purchased.

## Model limits (details in each model card)
| Model | Biggest limits |
|---|---|
| Lameness 1.0.0 | 30 cows from one Canadian research barn; one feature (back arch) carries the model. Sensitivity 5/7 (95 % CI 0.36–0.92), specificity 18/23. It under-scores severe lameness (GS 3.87 → 2.53 in cross-validation). The demo video is **in the training set**, so its score (2.64) is an in-sample demonstration only |
| Muzzle 1.0.0 | One beef herd, research cameras. With 40 enrolled animals, about 1 in 8 new-animal queries shows a false candidate (the demo's new animal is one of them, at 0.546 against a review threshold of 0.530), and about 30 % of genuine re-photographs fall below review. Thresholds include database photos smaller than the website now accepts. Similarity is not a probability; matching never sets identity or ownership and is not used in insurance decisions |
| BCS 1.0.0 | Trained on a fixed parlour camera (RGB only; depth not used). Phone photos are out of domain with unknown accuracy. No labels below 2.75 (thin cows). Single photos are noisier than the evaluated visit averages |
| View gate 1.0.0 | Each class comes from a different dataset, so its near-perfect held-out accuracy partly reflects the source. Off-domain photos (people, other animals, night) are untested |

## Product and process limits
- Tamil strings for the model screens were written by the engineering team and need review by a native speaker in
  agricultural extension.
- Insurer decisions are always human. Model outputs and evidence flags never change a case status (this is tested),
  but the policy wording for using them in claims needs the insurer's and counsel's approval.
- The demo database, demo staff accounts and sample media are disposable, and none of them is included in this
  package.
