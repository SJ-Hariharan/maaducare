# Model card: maaducare-view-gate 1.0.0 (input check, not a detector)

**Purpose.** It checks the input before the muzzle and BCS models run. It decides whether a photo or frame shows a
close-up muzzle (`muzzle`), one cow from behind and above (`rear_top`), a cow side view (`side`) or something else
(`other`). If the probability for the required view is below `quality.min_gate_prob` (0.5), the muzzle and BCS
models abstain with `muzzle_not_centred` or `not_rear_top_view`. The gate never produces a clinical or identity output.

| Item | Value |
|---|---|
| Artifact | `view_gate_v1.onnx`, sha256 `6555d73360dd056689b06335f49f73e241870a73d76cf52d7d21c6126dccdab7` |
| Architecture | Frozen ImageNet MobileNetV3-Large features (torchvision weights `mobilenet_v3_large-5c1a4163.pth`) feeding a 4-class multinomial logistic regression, exported as one ONNX graph (ONNX vs sklearn max abs diff 1.2e-7) |
| Input | RGB 224×224, ImageNet normalisation inside the graph (see `backend/app/inference/imaging.py: gate_probs`) |
| Training data | Muzzle: Xiong muzzle images (CC BY 4.0). rear_top: Ruchay BCS centre-stall crops (CC BY 4.0). side and other: UBC lameness frames (CC BY 4.0) with or without a segmented cow, plus parlour floor strips. See `ml/DATASETS.md` |
| Split | Grouped. Muzzle by identity (train+calib identities for training, test identities held out). rear_top by animal (BCS `animal_split.json` test animals). UBC by session (the last 5 sessions held out) |
| Code | `ml/gate/train_view_gate.py` (seed 42), torch 2.15.0, torchvision 0.29.2 |
| Held-out result | `eval_view_gate_v1.json`. Confusion matrix (rows true muzzle/rear_top/side/other): `[[240,0,0,0],[0,239,0,0],[0,0,42,0],[0,0,2,94]]`. At the 0.5 threshold every held-out muzzle and rear_top image is accepted for its task, and no image of another class is accepted |
| Rollback | Set the muzzle or BCS registry entry `enabled: false`; without a verified gate file, both models report `not_run` |

## Limitations (read before trusting the numbers)

- **Each class comes from a different dataset and camera.** Near-perfect held-out accuracy probably reflects, in
  part, recognising the *source* (parlour camera, muzzle rig, UBC barn) rather than the view. On phone photos from
  real farms, accuracy is unknown.
- `other` contains no people, hands, other animals, text or night images. An off-domain photo may get a confident
  wrong class, so the gate does not replace the downstream quality checks (brightness, sharpness).
- It is not a detector: it does not localise the animal and cannot count animals. The muzzle and BCS models use a
  fixed central crop and rely on capture guidance on screen.
- Not validated on phone captures; not field-tested.
