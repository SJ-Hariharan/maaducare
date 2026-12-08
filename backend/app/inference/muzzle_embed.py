"""Muzzle-print embedding (sandbox only). See ml/muzzle/MODEL_CARD.md.

The farmer fills the on-screen guide with the nose, so the centred square crop is the muzzle. A view gate must call
the crop a muzzle close-up, and brightness/focus checks must pass; otherwise the module abstains and nothing is
enrolled or matched. Matching happens in the worker; the similarity it computes is not a probability.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np

from app.inference import imaging

CROP_FRAC = 0.9
# The blur threshold is calibrated on phone-resolution photos (ml/muzzle/blur_threshold.py); smaller inputs (e.g.
# screenshots or thumbnails) cannot be judged for focus and are refused.
MIN_SIDE_PX = 480


def run(*, input_path: Path, kind: str, model_path: Path, model_dir: Path, entry: dict, **_) -> dict:
    if kind != "image":
        return {"status": "abstained", "output": None, "uncertainty": None,
                "quality": {"decision": "rejected", "checks": [], "reason": "muzzle_not_centred"}}
    img = imaging.load_rgb(input_path)
    if img is None:
        return {"status": "abstained", "output": None, "uncertainty": None,
                "quality": {"decision": "rejected", "checks": [], "reason": "corrupt_media"}}
    if min(img.shape[:2]) < MIN_SIDE_PX:
        return {"status": "abstained", "output": None, "uncertainty": None,
                "quality": {"decision": "rejected", "reason": "low_resolution",
                            "checks": [{"name": "min_side_px", "passed": False, "value": int(min(img.shape[:2]))}]}}
    crop, box = imaging.centre_crop(img, 1.0, CROP_FRAC)
    x = imaging.resize(crop, 224, 224)
    checks, reason = imaging.basic_checks(crop, x, entry["quality"])
    probs = imaging.gate_probs(entry, model_dir, x)
    ok_gate = probs["muzzle"] >= entry["quality"]["min_gate_prob"]
    checks.append({"name": "view_gate_muzzle_prob", "passed": ok_gate, "value": probs["muzzle"]})
    if reason is None and not ok_gate:
        reason = "muzzle_not_centred"
    quality = {"decision": "rejected" if reason else "accepted", "checks": checks, "reason": reason, "view_gate": probs}
    if reason:
        return {"status": "abstained", "quality": quality, "output": None, "uncertainty": None}
    emb = imaging.session(model_path).run(None, {"rgb": x[None]})[0][0].astype(float)
    emb = emb / max(1e-12, float(np.linalg.norm(emb)))
    return {"status": "ok", "quality": quality,
            "output": {"embedding": [round(float(v), 6) for v in emb], "dim": int(emb.size), "crop": box},
            "uncertainty": {"quality_score": probs["muzzle"],
                            "note": "cosine similarity between embeddings is a similarity, not a probability"}}
