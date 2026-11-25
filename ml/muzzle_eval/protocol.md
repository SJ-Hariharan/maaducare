# Muzzle-print identity verification: evaluation protocol

Written before any metric was computed. Results are in `../RESULTS.md`.

## Dataset
- **Name:** Beef Cattle Muzzle/Noseprint database for individual identification.
- **Authors:** Xiong, Yijie; Li, Guoming; Erickson, Galen (2022). Zenodo, record 6324361,
  DOI 10.5281/zenodo.6324361.
- **Licence:** CC BY 4.0. Attribution text to use: "Beef Cattle Muzzle/Noseprint database for
  individual identification, Xiong Y., Li G., Erickson G. (2022), Zenodo,
  doi:10.5281/zenodo.6324361, licensed CC BY 4.0."
- **Capture (per the record):** 268 feedyard yearlings, Midwest US, March–July 2021. Breeds are
  Angus, Angus x Hereford, and Continental x British cross. Images were taken with a 26 MP
  mirrorless camera and a 70–300 mm lens from outside the pen, without touching the animals.
  The images are cropped to the muzzle, with one folder per animal.
- **Domain-shift caveat:** these are *Bos taurus* beef breeds photographed with a good camera
  and telephoto lens. Indian zebu (*Bos indicus*) cattle and water buffalo differ in muzzle
  pigmentation, ridge pattern, moisture and hair. Smartphone field capture adds blur, glare,
  low light, and uncontrolled pose and distance. Nothing measured here carries over to those
  conditions without a new evaluation.
- Stored in `ml/data/` (gitignored). The zip's MD5 is checked against the Zenodo checksum.

## Inventory (`inventory.py`)
Count the animals (folders), the images per animal, and the image dimensions (min, median,
max). Count files that fail to decode.

## Split (`split.py`)
- The unit is the **animal**. Seed 42. Animal ids are sorted and then shuffled.
  70% of animals go to **dev** and 30% to **test**. No animal is in both.
- Dev is used only to choose the decision threshold and to fit the optional Platt calibration.
  There is no fine-tuning and no augmentation, so no augmented copies exist to leak across
  splits.
- Animals with fewer than 2 decodable images can give no genuine pair. They stay in their
  split as impostor-only animals and are reported.

## Methods
1. **Primary method:** frozen ImageNet-pretrained torchvision backbones (ResNet-50
   IMAGENET1K_V2, plus MobileNetV3-Large IMAGENET1K_V2 as a second backbone). Each image is
   resized to 224x224 (whole muzzle crop, no centre crop), normalised with ImageNet
   statistics, global-average-pooled, and L2-normalised. Score = cosine similarity.
2. **Baseline:** OpenCV SIFT on grayscale images resized to a longest side of 512 px, with
   brute-force L2 kNN (k=2) and Lowe's ratio test at 0.75. Score = number of good matches.

## Metrics (all reported on test animals only)
- **Verification:** genuine = two different images of the same animal; impostor = images
  of two different animals.
  - CNN: all genuine and all impostor pairs (computing cosine similarity on every pair is
    cheap).
  - SIFT: a fixed-seed sample of pairs, sized in `sift_baseline.py` and documented in
    RESULTS.md.
  - Report ROC-AUC and EER. Two thresholds are chosen on **dev** pairs: (i) the dev EER point
    and (ii) the point where dev FPR is 1%. For each, report test TPR and test FPR.
- **Identification:** for each test animal, the first image in sorted filename order is the
  gallery entry (1 image per animal). All other test images are queries. Report rank-1,
  rank-5, and mAP. With one gallery image per animal, AP = 1/rank, so this mAP equals MRR.
  Also report leave-one-out retrieval mAP: each test image is a query against all other test
  images. SIFT identification uses a fixed-seed subset of queries.
- **Calibration (CNN only):** fit Platt scaling (logistic regression on the score) on dev
  pairs, then report Brier score, ECE (10 bins) and a reliability table on test pairs. With no
  calibration, scores are similarity scores, not probabilities.
- **Runtime:** wall-clock time per image on this machine's CPU (state the thread count;
  MPS is used only if available). For the CNNs, time decode + preprocess + forward at batch
  size 1. For SIFT, time feature extraction per image and time per pair match.
- **Failure analysis:** the highest-scoring impostor pairs, the lowest-scoring genuine pairs,
  and the decode failures.

## Deviations recorded during the run (no metric had been computed yet)
- The zip is **not extracted**. Images are decoded straight from the MD5-verified zip
  (`common.read_bytes`), because the machine did not have enough free disk for an extracted
  copy. The pixels are identical.
- Filenames show 4,875 `DSCF####.jpg` images (the EXIF that survives on sampled files says
  FUJIFILM X-M1) and 48 `DJI_####.jpg` images. Most files have had their EXIF stripped.
- Frame numbers within an animal folder are often consecutive (burst or session frames). Many
  genuine pairs are therefore near-duplicate captures from one session, which makes
  verification easier than re-identification across sessions.
