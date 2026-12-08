"""Body-condition-score estimate from rear-top body photos or a short video (sandbox only). See ml/bcs/MODEL_CARD.md.

Each image (or up to 5 frames of a video) is centre-cropped to the training aspect (w/h = 224/288), checked for
brightness, focus and view ("one cow's back/rump from behind and above"), and scored. Accepted views are averaged.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from app.inference import imaging


def run(*, input_path: Path, kind: str, model_path: Path, model_dir: Path, entry: dict, **_) -> dict:
    head_entry = (entry.get("extra_files") or {}).get("head")
    from app.inference import ModelUnavailable, resolve_model

    if not head_entry:
        raise ModelUnavailable("bcs_head_not_registered")
    head = json.loads(resolve_model(head_entry, model_dir).read_text())
    if kind == "image":
        img = imaging.load_rgb(input_path)
        images = [img] if img is not None else []
    elif kind == "video":
        images = imaging.video_frames(input_path, 5)
    else:
        images = []
    if not images:
        return {"status": "abstained", "output": None, "uncertainty": None,
                "quality": {"decision": "rejected", "checks": [], "reason": "corrupt_media"}}
    h, w = head["input_hw"]
    per, checks, reasons = [], [], []
    sess = imaging.session(model_path)
    for i, img in enumerate(images):
        crop, box = imaging.centre_crop(img, w / h)
        x = imaging.resize(crop, w, h)
        c, reason = imaging.basic_checks(crop, imaging.resize(crop, 224, 224), entry["quality"])
        probs = imaging.gate_probs(entry, model_dir, imaging.resize(crop, 224, 224))
        ok_gate = probs["rear_top"] >= entry["quality"]["min_gate_prob"]
        c.append({"name": "view_gate_rear_top_prob", "passed": ok_gate, "value": probs["rear_top"]})
        if reason is None and not ok_gate:
            reason = "not_rear_top_view"
        checks.append({"image": i, "checks": c, "reason": reason, "view_gate": probs})
        if reason:
            reasons.append(reason)
            continue
        raw = float(sess.run(None, {"rgb": x[None]})[0].reshape(-1)[0])
        per.append({"image": i, "bcs": round(raw, 2), "crop": box})
    if not per:
        reason = max(set(reasons), key=reasons.count)
        return {"status": "abstained", "output": None, "uncertainty": None,
                "quality": {"decision": "rejected", "checks": checks, "reason": reason}}
    raw = float(np.mean([p["bcs"] for p in per]))
    est = float(min(5.0, max(1.0, raw)))
    iv, (lo, hi) = head["interval_80"], head["train_range"]
    return {
        "status": "ok",
        "quality": {"decision": "accepted", "checks": checks, "reason": None,
                    "images_accepted": len(per), "images_total": len(images)},
        "output": {"bcs": round(est, 2), "scale": head["scale"], "per_image": per,
                   "band": "low" if est < head["bands"]["low"] else "high" if est > head["bands"]["high"] else "ok"},
        "uncertainty": {"interval_80": [round(max(1.0, est + iv["low"]), 2), round(min(5.0, est + iv["high"]), 2)],
                        "method": iv["method"], "out_of_training_range": not (lo <= raw <= hi)},
    }
