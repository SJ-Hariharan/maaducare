"""Silhouette-based gait features for cattle walking videos (shared by training and sandbox inference).

Pipeline: decode at ~12 fps -> letterbox to 640x360 RGB -> ONNX cow segmenter (VOC label 10 = cow) -> per-frame
silhouette geometry -> temporal aggregates. Runs only inside the media sandbox (it decodes untrusted video).

The features are deliberately few and interpretable (back arch, head bob, topline oscillation, speed, stride
regularity) because the only permitted labelled data set has 30 cows. They are NOT validated clinical measures.
"""
from __future__ import annotations

import math

import numpy as np

W, H = 640, 360
COW, PERSON = 10, 15
TARGET_FPS = 12.0
MAX_SECONDS = 30.0

FEATURES = (
    "back_arch", "back_arch_sd", "back_bump", "head_level", "head_bob", "withers_osc", "hip_osc",
    "speed_bl_s", "leg_area_sd", "stride_regularity",
)

# Quality-gate thresholds (fixed before evaluation; see ml/lameness/MODEL_CARD.md).
MIN_SECONDS = 2.0
MIN_LUMA = 35.0
MIN_COW_FRAMES = 3
MULTI_FRACTION = 0.3
MIN_ANALYSED_FRAMES = 10
MIN_ASPECT = 1.25
MIN_TRAVEL_BL = 0.4


def read_frames(path: str):
    """Decode up to MAX_SECONDS at ~TARGET_FPS. Returns (frames[list of HxWx3 uint8 RGB], fps_used, seconds, luma, box)
    where box is the (x0, y0, x1, y1) content region inside the letterbox."""
    import cv2

    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        return [], 0.0, 0.0, 0.0, (0, 0, W, H)
    fps = cap.get(cv2.CAP_PROP_FPS) or 0.0
    if not math.isfinite(fps) or fps < 1 or fps > 240:
        fps = 30.0
    step = max(1, int(round(fps / TARGET_FPS)))
    frames, lumas, i, box = [], [], 0, (0, 0, W, H)
    limit = int(fps * MAX_SECONDS)
    while i < limit:
        ok, f = cap.read()
        if not ok:
            break
        if i % step == 0:
            h, w = f.shape[:2]
            scale = min(W / w, H / h)
            nw, nh = max(1, int(round(w * scale))), max(1, int(round(h * scale)))
            canvas = np.zeros((H, W, 3), np.uint8)
            x0, y0 = (W - nw) // 2, (H - nh) // 2
            canvas[y0:y0 + nh, x0:x0 + nw] = cv2.resize(f, (nw, nh), interpolation=cv2.INTER_AREA)[:, :, ::-1]
            box = (x0, y0, x0 + nw, y0 + nh)
            frames.append(canvas)
            lumas.append(float(canvas[y0:y0 + nh, x0:x0 + nw].mean()))
        i += 1
    cap.release()
    seconds = i / fps if fps else 0.0
    return frames, fps / step, seconds, (float(np.median(lumas)) if lumas else 0.0), box


def segment(session, frames, batch: int = 1) -> list[np.ndarray]:
    name = session.get_inputs()[0].name
    out = []
    for f in frames:
        out.append(session.run(None, {name: f[None]})[0][0])
    return out


def _frame_geometry(lab: np.ndarray, box) -> dict | None:
    import cv2

    cow = (lab == COW).astype(np.uint8)
    n, cc, st, cen = cv2.connectedComponentsWithStats(cow)
    comps = [(int(st[k][4]), k) for k in range(1, n) if st[k][4] >= 1500]
    if not comps:
        return None
    comps.sort(reverse=True)
    area, k = comps[0]
    x, y, w, h = (int(v) for v in st[k][:4])
    multi = any(a >= 0.25 * area for a, _ in comps[1:])
    inside = x > box[0] + 2 and x + w < box[2] - 2 and area >= 4000
    return {"area": area, "x": x, "y": y, "w": w, "h": h, "cx": float(cen[k][0]), "multi": multi,
            "inside": inside, "mask": (cc[y:y + h, x:x + w] == k)}


def _topline(mask: np.ndarray, flip: bool) -> np.ndarray:
    m = mask[:, ::-1] if flip else mask
    has = m.any(0)
    top = np.where(has, m.argmax(0), m.shape[0]).astype(float)
    return top / max(1, m.shape[0])  # 0 = top of bbox, 1 = bottom; head end is the right side (u -> 1)


def extract(labels: list[np.ndarray], fps: float, seconds: float, luma: float, box) -> tuple[dict, dict]:
    """Returns (quality, features). quality = {decision, checks[], reason}; features empty when rejected."""
    checks = []

    def check(name, ok, value):
        checks.append({"name": name, "passed": bool(ok), "value": value})
        return ok

    if not labels:
        return {"decision": "rejected", "checks": checks, "reason": "corrupt_media"}, {}
    if not check("duration_s", seconds >= MIN_SECONDS, round(seconds, 2)):
        return {"decision": "rejected", "checks": checks, "reason": "too_short"}, {}
    if not check("median_luma", luma >= MIN_LUMA, round(luma, 1)):
        return {"decision": "rejected", "checks": checks, "reason": "too_dark"}, {}

    geo = [_frame_geometry(l, box) for l in labels]
    cow_frames = [g for g in geo if g]
    if not check("frames_with_cow", len(cow_frames) >= MIN_COW_FRAMES, len(cow_frames)):
        return {"decision": "rejected", "checks": checks, "reason": "no_animal"}, {}
    multi_frac = sum(g["multi"] for g in cow_frames) / len(cow_frames)
    if not check("multiple_animal_fraction", multi_frac < MULTI_FRACTION, round(multi_frac, 2)):
        return {"decision": "rejected", "checks": checks, "reason": "multiple_animals"}, {}

    idx = [i for i, g in enumerate(geo) if g and g["inside"] and not g["multi"]]
    if not check("analysed_frames", len(idx) >= MIN_ANALYSED_FRAMES, len(idx)):
        return {"decision": "rejected", "checks": checks, "reason": "not_walking"}, {}
    G = [geo[i] for i in idx]
    aspect = float(np.median([g["w"] / max(1, g["h"]) for g in G]))
    if not check("median_aspect_w_h", aspect >= MIN_ASPECT, round(aspect, 2)):
        return {"decision": "rejected", "checks": checks, "reason": "not_side_view"}, {}
    t = np.array(idx, float) / fps
    cx = np.array([g["cx"] for g in G])
    slope = float(np.polyfit(t, cx, 1)[0]) if len(set(t)) > 1 else 0.0
    body = float(np.median([g["w"] for g in G]))
    travel = abs(cx[-1] - cx[0]) / max(1.0, body)
    if not check("travel_body_lengths", travel >= MIN_TRAVEL_BL, round(travel, 2)):
        return {"decision": "rejected", "checks": checks, "reason": "not_walking"}, {}
    flip = slope < 0

    arch, bump, head, withers, hip, leg = [], [], [], [], [], []
    for g in G:
        top = _topline(g["mask"], flip)
        u = (np.arange(top.size) + 0.5) / top.size
        sel = (u >= 0.25) & (u <= 0.75) & (top < 1)
        if sel.sum() >= 5:
            coef = np.polyfit(u[sel], top[sel], 2)
            arch.append(coef[0])  # image y grows downward: an arched back (topline higher mid-body) gives a > 0
            bump.append(float(np.std(top[sel] - np.polyval(coef, u[sel]))))
        hs = (u >= 0.85) & (top < 1)
        head.append(float(top[hs].min()) if hs.any() else np.nan)
        ws = (u >= 0.6) & (u <= 0.75) & (top < 1)
        hp = (u >= 0.25) & (u <= 0.4) & (top < 1)
        withers.append(float(np.median(top[ws])) if ws.any() else np.nan)
        hip.append(float(np.median(top[hp])) if hp.any() else np.nan)
        lower = g["mask"][int(g["h"] * 0.65):]
        leg.append(float(lower.sum()) / max(1, g["mask"].sum()))

    def detrended_sd(v):
        v = np.asarray(v, float)
        ok = np.isfinite(v)
        if ok.sum() < 4:
            return 0.0
        tt = t[ok]
        return float(np.std(v[ok] - np.polyval(np.polyfit(tt, v[ok], 1), tt)))

    legv = np.asarray(leg) - np.mean(leg)
    reg = 0.0
    if legv.size >= 8 and legv.std() > 0:
        ac = np.correlate(legv, legv, "full")[legv.size - 1:] / (legv.var() * legv.size)
        lo, hi = max(1, int(0.4 * fps)), min(legv.size - 1, int(1.5 * fps))
        reg = float(ac[lo:hi + 1].max()) if hi >= lo else 0.0

    features = {
        "back_arch": float(np.median(arch)) if arch else 0.0,
        "back_arch_sd": float(np.std(arch)) if arch else 0.0,
        "back_bump": float(np.median(bump)) if bump else 0.0,
        "head_level": float(np.nanmedian(head)) if np.isfinite(head).any() else 0.0,
        "head_bob": detrended_sd(head),
        "withers_osc": detrended_sd(withers),
        "hip_osc": detrended_sd(hip),
        "speed_bl_s": abs(slope) / max(1.0, body),
        "leg_area_sd": float(np.std(leg)),
        "stride_regularity": reg,
    }
    return {"decision": "accepted", "checks": checks, "reason": None}, features


def vector(features: dict) -> np.ndarray:
    return np.array([features[k] for k in FEATURES], float)
