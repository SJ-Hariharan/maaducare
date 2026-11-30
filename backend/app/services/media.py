"""Media validation and processing primitives (owner: Member 1 / Member 2).

Only ``sniff`` (a byte-prefix comparison) runs in the API process. Everything that parses untrusted
content — ffprobe, ffmpeg, OpenCV decoding — runs inside the media sandbox (app/sandbox/), never in the
API and never in the worker's own process. Every ffmpeg/ffprobe call is restricted to the ``file``
protocol and to the demuxer that matches the sniffed container, so a crafted file cannot make ffmpeg
open network URLs, playlists or other local files.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

QUALITY_VERSION = "media-quality-1.0"

# Heuristic cut-offs on 640-px-wide frames. Chosen by the team from OpenCV practice, not from a
# validated study; documented in docs/AI_EVALUATION.md and tunable.
DARK_MEAN = 45
BRIGHT_MEAN = 225
BLUR_LAPLACIAN_VAR = 60.0
LOW_CONTRAST_STD = 18.0
MOTION_MIN = 2.0  # mean absolute frame difference (0–255) indicating movement in the scene


def sniff(head: bytes) -> str | None:
    """Detect the real container type from magic bytes (never trust the client's Content-Type)."""
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    if head.startswith(b"\x1a\x45\xdf\xa3"):
        return "video/webm"  # Matroska/WebM (Chrome & Android MediaRecorder)
    if head[4:8] == b"ftyp":
        brand = head[8:12]
        if brand in (b"heic", b"heix", b"mif1", b"msf1", b"hevc"):
            return "image/heic"
        if brand.startswith(b"3gp") or brand.startswith(b"3g2"):
            return "video/3gpp"
        if brand == b"qt  ":
            return "video/quicktime"
        return "video/mp4"
    return None


ALLOWED_IMAGE = {"image/jpeg", "image/png", "image/webp"}
ALLOWED_VIDEO = {"video/mp4", "video/webm", "video/quicktime", "video/3gpp"}


# Demuxer forced per sniffed container (never ffmpeg auto-detection, which also knows hls/concat/...).
INPUT_FORMAT = {"video/webm": "matroska", "video/mp4": "mov", "video/quicktime": "mov", "video/3gpp": "mov"}


def input_args(fmt: str | None) -> list[str]:
    args = ["-protocol_whitelist", "file"]
    if fmt:
        args += ["-f", fmt]
    return args


class ProbeError(Exception):
    pass


def probe(path: Path, timeout: int = 20, fmt: str | None = None) -> dict:
    """ffprobe summary: duration, dimensions, codec, fps, creation_time tag."""
    if shutil.which("ffprobe") is None:
        raise ProbeError("ffprobe_not_installed")
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", *input_args(fmt), "-print_format", "json", "-show_format", "-show_streams",
             str(path)],
            capture_output=True, timeout=timeout, check=True,
        ).stdout
        data = json.loads(out)
    except (subprocess.SubprocessError, json.JSONDecodeError) as e:
        raise ProbeError(f"unreadable_media: {e.__class__.__name__}") from e
    vstreams = [s for s in data.get("streams", []) if s.get("codec_type") == "video"]
    if not vstreams:
        raise ProbeError("no_video_stream")
    v = vstreams[0]
    fmt_info = data.get("format", {})
    duration = _float(fmt_info.get("duration")) or _float(v.get("duration"))
    if duration is None:
        duration = _duration_by_packets(path, timeout, fmt)  # MediaRecorder WebM files often omit duration
    fps = None
    if v.get("avg_frame_rate") and v["avg_frame_rate"] != "0/0":
        n, d = v["avg_frame_rate"].split("/")
        fps = round(float(n) / float(d), 2) if float(d) else None
    rotation = 0
    for sd in v.get("side_data_list", []) or []:
        if "rotation" in sd:
            rotation = int(sd["rotation"])
    return {
        "format": fmt_info.get("format_name"),
        "duration_s": round(duration, 2) if duration else None,
        "width": v.get("width"),
        "height": v.get("height"),
        "codec": v.get("codec_name"),
        "fps": fps,
        "rotation": rotation,
        "has_audio": any(s.get("codec_type") == "audio" for s in data.get("streams", [])),
        "creation_time": (fmt_info.get("tags") or {}).get("creation_time"),
        "bit_rate": _float(fmt_info.get("bit_rate")),
    }


def _float(x) -> float | None:
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def _duration_by_packets(path: Path, timeout: int, fmt: str | None = None) -> float | None:
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", *input_args(fmt), "-select_streams", "v:0", "-show_entries", "packet=pts_time",
             "-of", "csv=p=0", str(path)],
            capture_output=True, timeout=timeout, check=True, text=True,
        ).stdout
        # csv output looks like "0.056000," — strip separators before parsing
        times = []
        for tok in out.replace(",", " ").split():
            try:
                times.append(float(tok))
            except ValueError:
                continue  # "N/A"
        return max(times) - min(times) if len(times) > 1 else None
    except (subprocess.SubprocessError, ValueError):
        return None


def extract_frames(path: Path, duration_s: float | None, max_frames: int = 12, width: int = 640,
                   fmt: str | None = None) -> list[np.ndarray]:
    """Evenly sampled frames via ffmpeg (handles rotation metadata and every container ffmpeg reads)."""
    dur = max(duration_s or 10.0, 0.5)
    rate = min(4.0, max_frames / dur)
    with tempfile.TemporaryDirectory(prefix="mc_frames_") as tmp:
        subprocess.run(
            ["ffmpeg", "-v", "error", "-nostdin", "-threads", "2", *input_args(fmt), "-i", str(path),
             "-vf", f"fps={rate:.4f},scale={width}:-2",
             "-frames:v", str(max_frames), "-q:v", "3", f"{tmp}/f_%03d.jpg"],
            capture_output=True, timeout=120, check=True,
        )
        frames = []
        for p in sorted(Path(tmp).glob("f_*.jpg")):
            img = cv2.imread(str(p))
            if img is not None:
                frames.append(img)
    return frames


MAX_IMAGE_PIXELS = 50_000_000  # ~50 MP; larger images are rejected before full decoding


def image_dimensions(path: Path) -> tuple[int, int] | None:
    """Fully decodes the image; returns (width, height) or None when it is not a decodable picture."""
    try:
        data = np.fromfile(str(path), dtype=np.uint8)
        img = cv2.imdecode(data, cv2.IMREAD_COLOR)
    except Exception:
        return None
    if img is None or img.size == 0:
        return None
    return int(img.shape[1]), int(img.shape[0])


def load_image(path: Path, width: int = 640) -> np.ndarray | None:
    img = cv2.imread(str(path), cv2.IMREAD_COLOR)
    if img is None:
        return None
    h, w = img.shape[:2]
    if w > width:
        img = cv2.resize(img, (width, int(h * width / w)), interpolation=cv2.INTER_AREA)
    return img


def make_preview_mp4(src: Path, dst: Path, fmt: str | None = None) -> bool:
    """H.264 preview for cross-browser playback (Safari cannot play every WebM). Original is kept as evidence."""
    try:
        subprocess.run(
            ["ffmpeg", "-v", "error", "-nostdin", "-y", "-threads", "2", *input_args(fmt), "-i", str(src), "-vf", "scale='min(854,iw)':-2",
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "28", "-pix_fmt", "yuv420p", "-an",
             "-movflags", "+faststart", str(dst)],
            capture_output=True, timeout=180, check=True,
        )
        return dst.exists() and dst.stat().st_size > 0
    except subprocess.SubprocessError:
        return False


def make_thumbnail(img: np.ndarray, dst: Path, width: int = 320) -> None:
    h, w = img.shape[:2]
    thumb = cv2.resize(img, (width, int(h * width / w)), interpolation=cv2.INTER_AREA) if w > width else img
    cv2.imwrite(str(dst), thumb, [cv2.IMWRITE_JPEG_QUALITY, 80])


@dataclass
class FrameQuality:
    brightness: float
    contrast: float
    sharpness: float
    issues: list[str]

    @property
    def usable(self) -> bool:
        return not self.issues


def frame_quality(img: np.ndarray) -> FrameQuality:
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    brightness = float(gray.mean())
    contrast = float(gray.std())
    sharpness = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    issues = []
    if brightness < DARK_MEAN:
        issues.append("too_dark")
    elif brightness > BRIGHT_MEAN:
        issues.append("overexposed")
    if contrast < LOW_CONTRAST_STD:
        issues.append("low_contrast")
    if sharpness < BLUR_LAPLACIAN_VAR:
        issues.append("blurry")
    return FrameQuality(round(brightness, 1), round(contrast, 1), round(sharpness, 1), issues)


def motion_scores(frames: list[np.ndarray]) -> list[float]:
    scores = []
    prev = None
    for f in frames:
        g = cv2.GaussianBlur(cv2.cvtColor(f, cv2.COLOR_BGR2GRAY), (5, 5), 0)
        if prev is not None and prev.shape == g.shape:
            scores.append(round(float(cv2.absdiff(prev, g).mean()), 2))
        prev = g
    return scores


def phash(img: np.ndarray) -> str:
    """64-bit DCT perceptual hash (hex). Robust to resizing/re-compression, not to crops/rotations."""
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
    small = cv2.resize(gray, (32, 32), interpolation=cv2.INTER_AREA).astype(np.float32)
    dct = cv2.dct(small)[:8, :8]
    med = np.median(dct.flatten()[1:])
    bits = (dct > med).flatten()
    value = 0
    for b in bits:
        value = (value << 1) | int(b)
    return f"{value:016x}"


def hamming(a: str, b: str) -> int:
    return (int(a, 16) ^ int(b, 16)).bit_count()
