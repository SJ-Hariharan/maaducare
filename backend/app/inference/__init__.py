"""Model inference that runs ONLY inside the media sandbox (see docs/ML_CONTRACT.md).

``run_tasks`` is called by ``app.sandbox.analyze`` with the private input file. Each task module loads its ONNX
model from the read-only model directory after checking the file's SHA-256 against the registry entry passed in
the request. A missing or mismatching file disables the task: it reports ``not_run`` / ``model_unavailable``.
This package must not import ``app.core.config`` or anything that reads secrets.
"""
from __future__ import annotations

import hashlib
import time
from pathlib import Path

TASKS = ("lameness", "muzzle_embed", "bcs")
_HASH_CACHE: dict[str, str] = {}


def sha256_file(path: Path) -> str:
    key = f"{path}:{path.stat().st_mtime_ns}:{path.stat().st_size}"
    if key not in _HASH_CACHE:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for block in iter(lambda: f.read(1 << 20), b""):
                h.update(block)
        _HASH_CACHE[key] = h.hexdigest()
    return _HASH_CACHE[key]


class ModelUnavailable(Exception):
    pass


def resolve_model(entry: dict, model_dir: Path) -> Path:
    """Return the verified path of one registry entry's file, or raise ModelUnavailable."""
    p = (model_dir / entry["file"]).resolve()
    if model_dir.resolve() not in p.parents:
        raise ModelUnavailable("model_path_outside_model_dir")
    if not p.is_file():
        raise ModelUnavailable("model_file_missing")
    if sha256_file(p) != entry["sha256"]:
        raise ModelUnavailable("model_hash_mismatch")
    return p


def _base(task: str, entry: dict | None) -> dict:
    model = {"name": entry.get("name"), "version": entry.get("version"), "sha256": entry.get("sha256")} if entry else None
    return {"task": task, "status": "not_run", "model": model, "quality": None, "output": None,
            "uncertainty": None, "timing_ms": None, "error": None}


def run_tasks(tasks: list[str], input_path: Path, kind: str, fmt: str | None, frames: list, req: dict) -> dict:
    registry = (req.get("registry") or {}).get("models", {})
    model_dir = Path(req.get("model_dir") or "/models")
    out: dict[str, dict] = {}
    for task in tasks:
        entry = registry.get(task)
        res = _base(task, entry)
        if task not in TASKS:
            res["error"] = "unknown_task"
        elif entry is None or not entry.get("enabled", False):
            res["error"] = "model_unavailable"
        else:
            t0 = time.monotonic()
            try:
                model_path = resolve_model(entry, model_dir)  # verify the artifact before any model code loads
                module = __import__(f"app.inference.{task}", fromlist=["run"])
                res.update(module.run(input_path=input_path, kind=kind, fmt=fmt, frames=frames, entry=entry,
                                      model_path=model_path, model_dir=model_dir, req=req))
            except ModelUnavailable as e:
                res.update(status="not_run", error="model_unavailable", output=None,
                           quality={"decision": "not_checked", "checks": [], "reason": str(e)})
            except MemoryError:
                res.update(status="error", error="out_of_memory", output=None)
            except Exception as e:  # never let a model failure fail the media analysis
                res.update(status="error", error=f"{e.__class__.__name__}"[:80], output=None)
            res["timing_ms"] = int((time.monotonic() - t0) * 1000)
        out[task] = res
    return out
