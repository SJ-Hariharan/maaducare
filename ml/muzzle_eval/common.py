"""Shared paths and helpers for the muzzle evaluation (offline experiment only).

Images are read directly from the downloaded Zenodo zip (no extraction), because free disk on
the development machine was too small to hold both the zip and an extracted copy.
"""
from __future__ import annotations

import json
import os
import zipfile
from functools import lru_cache
from pathlib import Path, PurePosixPath

import numpy as np

ML_DIR = Path(__file__).resolve().parent.parent
ZIP_PATH = Path(os.environ.get("MUZZLE_ZIP",
                               ML_DIR / "data" / "raw" / "BeefCattle_Muzzle_database.zip"))
RESULTS_DIR = Path(__file__).resolve().parent / "results"
CACHE_DIR = ML_DIR / "runs" / "muzzle_eval"  # gitignored
SEED = 42
os.environ.setdefault("TORCH_HOME", str(ML_DIR / "runs" / "torch_home"))  # weights cache
IMG_EXT = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff"}


@lru_cache(maxsize=1)
def _zip() -> zipfile.ZipFile:
    return zipfile.ZipFile(ZIP_PATH)


def read_bytes(member: str) -> bytes:
    return _zip().read(member)


def list_images() -> dict[str, list[str]]:
    """Map animal id (the image's parent folder name) -> sorted zip member names."""
    out: dict[str, list[str]] = {}
    for n in _zip().namelist():
        p = PurePosixPath(n)
        if n.endswith("/") or "__MACOSX" in p.parts or p.name.startswith("."):
            continue
        if p.suffix.lower() not in IMG_EXT or len(p.parts) < 2:
            continue
        out.setdefault(p.parent.as_posix(), []).append(n)
    return {a: sorted(v) for a, v in sorted(out.items())}


def save_json(name: str, obj) -> Path:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    p = RESULTS_DIR / name
    p.write_text(json.dumps(obj, indent=2, default=_default))
    return p


def load_json(name: str):
    return json.loads((RESULTS_DIR / name).read_text())


def _default(o):
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return float(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    if isinstance(o, Path):
        return str(o)
    raise TypeError(type(o))
