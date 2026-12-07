"""Lameness screening from a walking side-view video (sandbox only). See ml/lameness/MODEL_CARD.md.

Registry entry: ``file`` = the regression head (JSON), ``extra_files.segmenter`` = the ONNX cow segmenter. Both
are hash-verified. Output is a gait score on the UBC expert scale with an empirical 80% interval; it is referral
guidance only.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from app.inference import ModelUnavailable, gait, resolve_model

_SESSIONS: dict[str, object] = {}


def _session(path: Path):
    key = str(path)
    if key not in _SESSIONS:
        try:
            import onnxruntime as ort
        except ImportError as e:  # deployment without the inference dependency
            raise ModelUnavailable("onnxruntime_missing") from e
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 2
        _SESSIONS[key] = ort.InferenceSession(key, sess_options=opts, providers=["CPUExecutionProvider"])
    return _SESSIONS[key]


def category(score: float, head: dict) -> str:
    c = head["categories"]
    if score >= c["likely_lame"]:
        return "likely_lame"
    if score >= c["possible_concern"]:
        return "possible_concern"
    return "no_concern"


def predict(features: dict, head: dict) -> float:
    x = np.array([features[k] for k in head["features"]], float)
    z = (x - np.array(head["mean"])) / np.array(head["std"])
    return float(z @ np.array(head["coef"]) + head["intercept"])


def run(*, input_path: Path, kind: str, model_path: Path, model_dir: Path, entry: dict, **_) -> dict:
    if kind != "video":
        return {"status": "abstained", "output": None, "uncertainty": None,
                "quality": {"decision": "rejected", "checks": [], "reason": "not_walking"}}
    seg = (entry.get("extra_files") or {}).get("segmenter")
    if not seg:
        raise ModelUnavailable("segmenter_not_registered")
    seg_path = resolve_model(seg, model_dir)
    head = json.loads(model_path.read_text())
    frames, fps, seconds, luma, box = gait.read_frames(str(input_path))
    labels = gait.segment(_session(seg_path), frames)
    quality, features = gait.extract(labels, fps, seconds, luma, box)
    if quality["decision"] != "accepted":
        return {"status": "abstained", "quality": quality, "output": None, "uncertainty": None}
    score = predict(features, head)
    lo, hi = head["train_range"]
    clipped = float(min(5.0, max(1.0, score)))
    iv = head["interval_80"]
    return {
        "status": "ok",
        "quality": quality,
        "output": {"gait_score": round(clipped, 2), "scale": head["scale"], "category": category(clipped, head),
                   "features": {k: round(float(v), 4) for k, v in features.items()},
                   "frames_used": next((c["value"] for c in quality["checks"] if c["name"] == "analysed_frames"), 0),
                   "fps_analysed": round(fps, 2)},
        "uncertainty": {"interval_80": [round(max(1.0, clipped + iv["low"]), 2), round(min(5.0, clipped + iv["high"]), 2)],
                        "method": iv["method"],
                        "outside_training_range": not (lo <= score <= hi)},
    }
