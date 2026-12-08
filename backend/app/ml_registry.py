"""Registry of trained model artifacts (docs/ML_CONTRACT.md §1). Worker/API side: no model code, no media parsing."""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from app.core.config import get_settings

REGISTRY_PATH = Path(__file__).with_name("model_registry.json")


@lru_cache
def _read() -> dict:
    return json.loads(REGISTRY_PATH.read_text())


def load_registry() -> dict:
    return _read()


def sandbox_model_dir() -> Path:
    s = get_settings()
    if s.sandbox_model_dir is not None:
        return s.sandbox_model_dir
    return s.model_dir.resolve()


def entry(task: str) -> dict | None:
    return load_registry().get("models", {}).get(task)


def verify_files(model_dir: Path | None = None) -> dict[str, str]:
    """task -> 'ok' | 'missing:<file>' | 'hash_mismatch:<file>' | 'disabled'. Checks the main file and every
    ``extra_files`` entry. Used by `cli models-verify`."""
    from app.inference import sha256_file

    d = (model_dir or get_settings().model_dir)
    out = {}
    for task, e in load_registry().get("models", {}).items():
        if not e.get("enabled"):
            out[task] = "disabled"
            continue
        status = "ok"
        for f in [e, *(e.get("extra_files") or {}).values()]:
            p = d / f["file"]
            if not p.is_file():
                status = f"missing:{f['file']}"
                break
            if sha256_file(p) != f["sha256"]:
                status = f"hash_mismatch:{f['file']}"
                break
        out[task] = status
    return out
