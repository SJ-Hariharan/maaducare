"""Sandboxed analyzer: ``python -I -m app.sandbox.analyze <workdir>``.

Reads ``<workdir>/request.json`` and ``<workdir>/input``; writes ``<workdir>/out/result.json`` plus
``thumb.jpg`` and (videos) ``preview.mp4``. Applies its own kernel resource limits BEFORE touching the
input, so every parser (and the ffmpeg/ffprobe children, which inherit the limits) is constrained.
This file must not import ``app.core.config`` or anything that reads secrets.
"""
from __future__ import annotations

import json
import os
import resource
import sys
import traceback
from pathlib import Path

ANALYZER_VERSION = "sandbox-analyze-1.0"


def apply_limits(lim: dict) -> list[str]:
    """Returns the limits that the OS refused (macOS does not enforce RLIMIT_AS, for example)."""
    refused = []
    mb = 1024 * 1024
    wanted = [
        (resource.RLIMIT_CPU, int(lim.get("cpu_s", 180))),
        (resource.RLIMIT_FSIZE, int(lim.get("fsize_mb", 512)) * mb),
        (resource.RLIMIT_NOFILE, 256),
        (resource.RLIMIT_CORE, 0),
    ]
    if sys.platform.startswith("linux"):
        wanted.append((resource.RLIMIT_AS, int(lim.get("memory_mb", 1536)) * mb))
    for which, value in wanted:
        try:
            _, hard = resource.getrlimit(which)
            v = value if hard == resource.RLIM_INFINITY else min(value, hard)
            # Hard limit lowered too, so a compromised parser cannot raise its own soft limit again.
            # CPU: SIGXCPU at the soft limit, SIGKILL 5 s later.
            new_hard = v + 5 if which == resource.RLIMIT_CPU else v
            if hard != resource.RLIM_INFINITY:
                new_hard = min(new_hard, hard)
            resource.setrlimit(which, (v, new_hard))
        except (ValueError, OSError):
            refused.append(str(which))
    os.umask(0o077)
    return refused


def _reject(reason: str, **extra) -> dict:
    return {"ok": False, "reason": reason, **extra}


def analyze(workdir: Path, req: dict) -> dict:
    from app.services import media as m

    path = workdir / "input"
    out = workdir / "out"
    kind, mime = req["kind"], req.get("mime")
    lim = req.get("limits", {})
    fmt = m.INPUT_FORMAT.get(mime) if kind == "video" else None
    info: dict = {}
    if kind == "video":
        if mime not in m.ALLOWED_VIDEO:
            return _reject("content_is_not_a_supported_video")
        try:
            info = m.probe(path, fmt=fmt)
        except m.ProbeError as e:
            return _reject(f"video_unreadable:{str(e)[:80]}")
        dur = info.get("duration_s")
        if dur is not None and dur > float(lim.get("max_video_seconds", 60)):
            return _reject("video_too_long", info=info)
        if dur is not None and dur < float(lim.get("min_video_seconds", 3)):
            return _reject("video_too_short", info=info)
        if (info.get("width") or 0) * (info.get("height") or 0) > 4096 * 4096:
            return _reject("video_resolution_too_high", info=info)
        try:
            frames = m.extract_frames(path, dur, fmt=fmt)
        except Exception as e:  # subprocess error/timeout
            return _reject(f"no_frames_decoded:{e.__class__.__name__}", info=info)
        if not frames:
            return _reject("no_frames_decoded", info=info)
        preview = out / "preview.mp4"
        has_preview = bool(req.get("make_preview", True)) and m.make_preview_mp4(path, preview, fmt=fmt)
    else:
        if mime not in m.ALLOWED_IMAGE:
            return _reject("content_is_not_a_supported_image")
        dims = m.image_dimensions(path)
        if dims is None:
            return _reject("image_unreadable")
        if dims[0] * dims[1] > m.MAX_IMAGE_PIXELS:
            return _reject("image_resolution_too_high")
        img = m.load_image(path)
        if img is None:
            return _reject("image_unreadable")
        frames = [img]
        info = {"width": dims[0], "height": dims[1]}
        has_preview = False

    qualities = [m.frame_quality(f) for f in frames]
    usable_idx = [i for i, q in enumerate(qualities) if q.usable]
    key_idx = usable_idx[len(usable_idx) // 2] if usable_idx else len(frames) // 2
    phash = m.phash(frames[key_idx])
    m.make_thumbnail(frames[key_idx], out / "thumb.jpg")
    motion = m.motion_scores(frames) if kind == "video" else []
    issue_counts: dict[str, int] = {}
    for q in qualities:
        for i in q.issues:
            issue_counts[i] = issue_counts.get(i, 0) + 1
    details = {
        "kind": kind,
        "frames_analysed": len(frames),
        "usable_frames": len(usable_idx),
        "usable_ratio": round(len(usable_idx) / len(frames), 2),
        "issue_counts": issue_counts,
        "frames": [{"brightness": q.brightness, "contrast": q.contrast, "sharpness": q.sharpness, "issues": q.issues}
                   for q in qualities],
        "motion_scores": motion,
        "median_motion": sorted(motion)[len(motion) // 2] if motion else None,
        # p75 rather than median: variable-frame-rate phones and throttled recorders duplicate frames,
        # which makes half the consecutive differences zero even when the animal is walking.
        "motion_p75": sorted(motion)[(3 * len(motion)) // 4] if motion else None,
        "duration_s": info.get("duration_s"),
        "width": info.get("width"),
        "height": info.get("height"),
        "phash": phash,
        "thresholds": {"dark_mean": m.DARK_MEAN, "bright_mean": m.BRIGHT_MEAN,
                       "blur_laplacian_var": m.BLUR_LAPLACIAN_VAR, "low_contrast_std": m.LOW_CONTRAST_STD},
    }
    presence = _presence(frames, bool(req.get("ml")))
    models = {}
    if req.get("tasks"):
        from app import inference

        models = inference.run_tasks(list(req["tasks"]), path, kind, fmt, frames, req)
    return {"ok": True, "reason": None, "info": info, "details": details, "phash": phash, "presence": presence,
            "models": models,
            "outputs": {"thumb": "thumb.jpg", "preview": "preview.mp4" if has_preview else None},
            "analyzer_version": ANALYZER_VERSION, "quality_version": m.QUALITY_VERSION}


def _presence(frames, enabled: bool) -> dict:
    """Optional experimental detector. Absence or failure never fails the analysis."""
    try:
        from app.ml import detector

        detector.configure(enabled)
        if not detector.available():
            return {"status": "not_run", "reason": detector.unavailable_reason()}
        out = detector.detect_cattle(frames[:12])
        return {"status": "ok", "version": detector.VERSION, "result": out}
    except Exception as e:
        return {"status": "error", "error": f"{e.__class__.__name__}: {str(e)[:200]}"}


def main(argv: list[str]) -> int:
    workdir = Path(argv[1]).resolve()
    out = workdir / "out"
    out.mkdir(exist_ok=True)
    try:
        req = json.loads((workdir / "request.json").read_text())
        refused = apply_limits(req.get("limits", {}))
        res = analyze(workdir, req)
        res["limits_refused"] = refused
    except MemoryError:
        res = {"ok": False, "reason": "sandbox_memory_limit", "transient": False}
    except Exception as e:
        res = {"ok": False, "reason": "sandbox_internal_error", "transient": True,
               "error": f"{e.__class__.__name__}: {str(e)[:200]}",
               "trace": traceback.format_exc(limit=3)[-800:]}
    tmp = out / "result.json.tmp"
    tmp.write_text(json.dumps(res, default=str))
    os.replace(tmp, out / "result.json")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
