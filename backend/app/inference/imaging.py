"""Image helpers shared by the muzzle and BCS sandbox modules (decode, crops, quality checks, view gate)."""
from __future__ import annotations

from pathlib import Path

import numpy as np

from app.inference import ModelUnavailable, resolve_model

GATE_CLASSES = ("muzzle", "rear_top", "side", "other")
_SESSIONS: dict[str, object] = {}


def session(path: Path):
    key = str(path)
    if key not in _SESSIONS:
        try:
            import onnxruntime as ort
        except ImportError as e:
            raise ModelUnavailable("onnxruntime_missing") from e
        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 2
        _SESSIONS[key] = ort.InferenceSession(key, sess_options=opts, providers=["CPUExecutionProvider"])
    return _SESSIONS[key]


def load_rgb(path: Path) -> np.ndarray | None:
    """Decode an image (EXIF orientation applied by OpenCV) to RGB uint8, or None."""
    import cv2

    img = cv2.imread(str(path), cv2.IMREAD_COLOR)
    return None if img is None else img[:, :, ::-1].copy()


def video_frames(path: Path, n: int = 5) -> list[np.ndarray]:
    import cv2

    cap = cv2.VideoCapture(str(path))
    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    out = []
    for k in range(n):
        if total > 0:
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(total * (k + 1) / (n + 1)))
        ok, f = cap.read()
        if ok:
            out.append(f[:, :, ::-1].copy())
    cap.release()
    return out


def centre_crop(img: np.ndarray, aspect_w_over_h: float, frac: float = 1.0) -> tuple[np.ndarray, list[int]]:
    """Largest centred crop with the given aspect ratio, scaled by frac. Returns (crop, [x0, y0, x1, y1])."""
    h, w = img.shape[:2]
    cw, ch = (w, w / aspect_w_over_h) if w / h < aspect_w_over_h else (h * aspect_w_over_h, h)
    cw, ch = cw * frac, ch * frac
    x0, y0 = int((w - cw) / 2), int((h - ch) / 2)
    box = [x0, y0, x0 + int(cw), y0 + int(ch)]
    return img[box[1]:box[3], box[0]:box[2]], box


def resize(img: np.ndarray, w: int, h: int) -> np.ndarray:
    import cv2

    return cv2.resize(img, (w, h), interpolation=cv2.INTER_AREA if img.shape[1] > w else cv2.INTER_LINEAR)


def luma(img: np.ndarray) -> float:
    return float((img[..., 0] * 0.299 + img[..., 1] * 0.587 + img[..., 2] * 0.114).mean())


def sharpness(img224: np.ndarray) -> float:
    import cv2

    g = cv2.cvtColor(img224, cv2.COLOR_RGB2GRAY)
    return float(cv2.Laplacian(g, cv2.CV_64F).var())


def gate_probs(entry: dict, model_dir: Path, img224: np.ndarray) -> dict:
    gate = (entry.get("extra_files") or {}).get("view_gate")
    if not gate:
        raise ModelUnavailable("view_gate_not_registered")
    p = session(resolve_model(gate, model_dir)).run(None, {"rgb": img224[None]})[0][0]
    return {c: round(float(v), 4) for c, v in zip(GATE_CLASSES, p)}


def basic_checks(img: np.ndarray, img224: np.ndarray, q: dict) -> tuple[list[dict], str | None]:
    """Brightness and focus checks with thresholds from the registry entry's ``quality`` block."""
    checks, reason = [], None
    lv, sv = luma(img), sharpness(img224)
    ok_l, ok_s = lv >= q["min_luma"], sv >= q["min_sharpness"]
    checks.append({"name": "mean_luma", "passed": ok_l, "value": round(lv, 1)})
    checks.append({"name": "sharpness_laplacian_var", "passed": ok_s, "value": round(sv, 1)})
    if not ok_l:
        reason = "too_dark"
    elif not ok_s:
        reason = "blurry"
    return checks, reason
