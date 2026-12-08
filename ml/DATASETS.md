# Dataset and licence register (checked 2026-12-07)

No dataset, frame or video is committed to Git or shipped in the submission package. Local copies live outside the
repository in `../maaducare-data/` and are checksum-verified. Retrieval steps are in `ml/README.md`.

## Used

| Dataset | Used for | Primary record | Licence | Content / labels | Grouping used | Local footprint |
|---|---|---|---|---|---|---|
| UBC lameness hierarchy (Univ. of British Columbia) | Lameness model training + evaluation; view-gate "side"/"other" | Borealis doi:10.5683/SP3/QF1VTK; paper doi:10.1016/j.compag.2025.110206 | **CC BY 4.0** | 30 side-view walking videos (one per cow), 1080p 29 fps, ~6.5 s; 5-expert mean gait score 1–5; Elo lameness hierarchy | session (date + camera clip), one video per cow | 570 MB videos + 39 MB zip, MD5 per file from the Dataverse API |
| Beef cattle muzzle/noseprint database (Xiong, Li, Erickson 2022) | Muzzle embedder training, thresholds, evaluation; view-gate "muzzle" | Zenodo 6324361, doi:10.5281/zenodo.6324361 | **CC BY 4.0** | 4,923 cropped muzzle JPEGs, 268 beef yearlings (US feedyard), 2 cameras (DSCF mirrorless, DJI) | identity (open-set split) | 644 MB zip (MD5 f2b19d9b…), read without extraction |
| Ruchay et al. dairy cattle RGB-D BCS dataset | BCS model training + evaluation; view-gate "rear_top"/"other" | Zenodo 20290988 | **CC BY 4.0** | 25,700 RGB + depth frames, 1,025 dairy cows, 4 dates (Dec 2024–Mar 2025), vet BCS 2.75–5.00, elevated rear-top camera over a rotary parlour (several cows in view; labelled cow in the centre stall) | animal (all of an animal's visits in one part) | Only 2 RGB frames per animal visit are fetched by HTTP range reads and stored as 640-px JPEGs (~0.1 GB). Sampling manifest records the zip member and the SHA-256 of each original PNG. The 80 GB archives are never downloaded. |
| torchvision pretrained weights | Backbones / segmenter | download.pytorch.org (hash prefix verified) | BSD-3-Clause (torchvision); ImageNet/COCO-VOC training data terms apply to the original weights | LR-ASPP MobileNetV3 (VOC labels), ResNet-50 IMAGENET1K_V2, MobileNetV3-Large IMAGENET1K_V2 | – | ~140 MB |

Attribution text, required by CC BY 4.0, is in `docs/submission/ATTRIBUTION.md` and in each model card.

## Considered and not used

| Dataset | Why not used |
|---|---|
| CattleLameness (GitHub, ~50 clips / 42 cattle) | No licence file. Clips are re-cut from YouTube videos whose uploaders hold the rights, and labels were assigned by the repository authors from internet footage. Not used for training or evaluation. Using it even as evaluation-only needs the owner's decision and must be reported separately. |
| Winkler & Boucheron BCS (CC0) | Depth / grayscale / edge images from an overhead 3D camera. They do not match phone RGB photos, so a model trained on them must not be labelled a phone-photo model. |
| Univ. of Sydney pairwise locomotion videos (Gardenier et al., J. Dairy Sci. 104:6185) | The repository's terms page refuses automated access, so the licence is unverified. Needs a manual check in a browser. |
| Kaggle-hosted re-uploads of the above | Not primary records. Provenance and licence chains are often missing, so the primary records above were used instead. |

## Rules applied
- Nothing relabelled. Labels are used as published.
- No video frame is treated as an independent animal. Splits are by session, identity or animal, and metrics for BCS
  are computed per animal visit (frames averaged).
- Near-duplicates: muzzle images of one animal come from consecutive camera bursts. Genuine-pair metrics are also
  reported across bursts and across cameras, the stricter case. Burst duplicates never cross the identity split.
- No restricted footage redistributed. Sample media for the demo are taken from the CC BY 4.0 sets above and are
  **not** included in the package; `docs/submission/SAMPLE_MEDIA.md` lists how to retrieve them.
