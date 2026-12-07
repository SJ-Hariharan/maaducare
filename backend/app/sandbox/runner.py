"""Worker-side entry to the media sandbox. Chooses the transport from ``MC_MEDIA_SANDBOX``."""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from app.core.config import get_settings
from app.sandbox.limits import SandboxError, run_analyzer

MAX_THUMB_BYTES = 2 * 1024 * 1024
MAX_PREVIEW_BYTES = 80 * 1024 * 1024


@dataclass
class SandboxResult:
    ok: bool
    reason: str | None
    data: dict
    workdir: Path  # holds out/thumb.jpg, out/preview.mp4 until cleanup()

    def output(self, name: str, limit: int) -> Path | None:
        """A sandbox-produced file, size-checked. Treated as untrusted bytes: stored and served, never decoded."""
        rel = (self.data.get("outputs") or {}).get(name)
        if not rel or "/" in rel or rel.startswith("."):
            return None
        p = self.workdir / "out" / rel
        if not p.is_file() or p.is_symlink() or p.stat().st_size == 0 or p.stat().st_size > limit:
            return None
        return p

    def cleanup(self) -> None:
        shutil.rmtree(self.workdir, ignore_errors=True)


def _request(kind: str, mime: str | None, ml: bool, tasks: list[str] | None = None) -> dict:
    s = get_settings()
    extra = {}
    if tasks:
        from app.ml_registry import load_registry, sandbox_model_dir

        extra = {"tasks": list(tasks), "model_dir": str(sandbox_model_dir()), "registry": load_registry()}
    return {"kind": kind, "mime": mime, "ml": ml, "make_preview": True, **extra,
            "limits": {"cpu_s": s.media_sandbox_cpu_s, "memory_mb": s.media_sandbox_memory_mb, "fsize_mb": 512,
                       "max_video_seconds": s.max_video_seconds, "min_video_seconds": s.min_video_seconds}}


def analyze_file(src: Path, kind: str, mime: str | None, ml: bool = False,
                 tasks: list[str] | None = None) -> SandboxResult:
    """Run the analyzer on a private copy of ``src``. Raises SandboxError when no result was produced.
    ``tasks``: model tasks to run inside the sandbox (docs/ML_CONTRACT.md)."""
    s = get_settings()
    req = _request(kind, mime, ml, tasks)
    if s.media_sandbox == "spool":
        return _via_spool(src, req, s.media_spool_dir, s.media_sandbox_timeout_s)
    workdir = Path(tempfile.mkdtemp(prefix="mc_sbx_"))
    os.chmod(workdir, 0o700)
    try:
        shutil.copyfile(src, workdir / "input")
        (workdir / "request.json").write_text(json.dumps(req))
        data = run_analyzer(workdir, s.media_sandbox_timeout_s)
    except BaseException:
        shutil.rmtree(workdir, ignore_errors=True)
        raise
    return SandboxResult(data["ok"], data.get("reason"), data, workdir)


def _via_spool(src: Path, req: dict, spool: Path, timeout_s: int) -> SandboxResult:
    """Hand the file to the media-sandbox container: incoming/<id> → (rename) queue/<id>; the sandbox
    claims it into work/<id> and publishes done/<id>. Renames are atomic on one filesystem."""
    for d in ("incoming", "queue", "work", "done"):
        (spool / d).mkdir(parents=True, exist_ok=True)
    job = uuid.uuid4().hex
    staging = spool / "incoming" / job
    staging.mkdir(mode=0o700)
    shutil.copyfile(src, staging / "input")
    (staging / "request.json").write_text(json.dumps(req))
    os.replace(staging, spool / "queue" / job)
    done = spool / "done" / job
    deadline = time.monotonic() + timeout_s + 60  # analyzer timeout + queueing allowance
    while time.monotonic() < deadline:
        if (done / "out" / "result.json").is_file():
            local = Path(tempfile.mkdtemp(prefix="mc_sbx_"))
            try:
                shutil.copytree(done / "out", local / "out", symlinks=True)
            finally:
                shutil.rmtree(done, ignore_errors=True)
            p = local / "out" / "result.json"
            try:
                if p.is_symlink() or p.stat().st_size > 2 * 1024 * 1024:
                    raise SandboxError("sandbox_result_too_large")
                data = json.loads(p.read_text())
                if not isinstance(data, dict) or not isinstance(data.get("ok"), bool):
                    raise SandboxError("sandbox_result_malformed")
            except (ValueError, OSError):
                shutil.rmtree(local, ignore_errors=True)
                raise SandboxError("sandbox_result_malformed") from None
            except SandboxError:
                shutil.rmtree(local, ignore_errors=True)
                raise
            return SandboxResult(data["ok"], data.get("reason"), data, local)
        time.sleep(0.25)
    shutil.rmtree(spool / "queue" / job, ignore_errors=True)  # not yet claimed: withdraw it
    raise SandboxError("sandbox_unavailable_or_timeout")
