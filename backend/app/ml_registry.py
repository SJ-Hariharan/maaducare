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
    """task -> 'ok' | 'missing' | 'hash_mismatch' | 'disabled'. Used by `cli models-verify` and readiness."""
    from app.inference import sha256_file

    d = (model_dir or get_settings().model_dir)
    out = {}
    for task, e in load_registry().get("models", {}).items():
        if not e.get("enabled"):
            out[task] = "disabled"
            continue
        p = d / e["file"]
        out[task] = "missing" if not p.is_file() else ("ok" if sha256_file(p) == e["sha256"] else "hash_mismatch")
    return out
