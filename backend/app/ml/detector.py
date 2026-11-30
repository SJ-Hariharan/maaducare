"""Experimental animal-presence detector (owner: Member 1).

Uses torchvision's SSDLite320-MobileNetV3 trained on COCO (which has a "cow" class) when PyTorch and the
weights are installed (``pip install -e '.[ml]'``). Purpose: tell the farmer whether an animal is visible
and reasonably framed — NOT any health judgement. COCO cows are mostly European breeds; performance on
Indian zebu cattle and buffalo has not been validated (see docs/AI_EVALUATION.md).
"""
from __future__ import annotations

from app.core.config import get_settings

VERSION = "ssdlite-coco-cow-0.1"
COCO_COW = 21  # torchvision COCO category id for "cow"
SCORE_MIN = 0.4

_model = None
_reason: str | None = None
_enabled: bool | None = None  # set by the media sandbox (which has no app configuration)


def configure(enabled: bool) -> None:
    global _enabled
    _enabled = enabled


def _load():
    global _model, _reason
    if _model is not None or _reason is not None:
        return
    enabled = _enabled if _enabled is not None else get_settings().ml_enabled
    if not enabled:
        _reason = "ml_disabled_by_config"
        return
    try:
        import torch  # noqa: F401
        from torchvision.models.detection import SSDLite320_MobileNet_V3_Large_Weights, ssdlite320_mobilenet_v3_large

        m = ssdlite320_mobilenet_v3_large(weights=SSDLite320_MobileNet_V3_Large_Weights.COCO_V1)
        m.eval()
        _model = m
    except ImportError:
        _reason = "pytorch_not_installed"
    except Exception as e:  # weights download failure etc.
        _reason = f"model_load_failed: {e.__class__.__name__}"


def available() -> bool:
    _load()
    return _model is not None


def unavailable_reason() -> str:
    _load()
    return _reason or ""


def detect_cattle(frames) -> dict:
    import cv2
    import torch

    _load()
    per_frame = []
    with torch.no_grad():
        for f in frames:
            rgb = cv2.cvtColor(f, cv2.COLOR_BGR2RGB)
            t = torch.from_numpy(rgb).permute(2, 0, 1).float() / 255.0
            out = _model([t])[0]
            h, w = f.shape[:2]
            best = None
            for box, label, score in zip(out["boxes"], out["labels"], out["scores"]):
                if int(label) == COCO_COW and float(score) >= SCORE_MIN:
                    if best is None or float(score) > best["score"]:
                        x1, y1, x2, y2 = [float(v) for v in box]
                        best = {
                            "score": round(float(score), 3),
                            "area_fraction": round((x2 - x1) * (y2 - y1) / (w * h), 3),
                            "touches_edge": x1 < 3 or y1 < 3 or x2 > w - 3 or y2 > h - 3,
                        }
            per_frame.append(best)
    seen = [p for p in per_frame if p]
    return {
        "frames_checked": len(per_frame),
        "frames_with_animal": len(seen),
        "median_area_fraction": sorted(p["area_fraction"] for p in seen)[len(seen) // 2] if seen else None,
        "frames_cut_off_at_edge": sum(1 for p in seen if p["touches_edge"]),
        "score_threshold": SCORE_MIN,
        "note": "Detector scores are uncalibrated model outputs, not probabilities.",
    }
