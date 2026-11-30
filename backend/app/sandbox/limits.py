"""Run the analyzer child under limits. No dependency on app configuration (used inside the sandbox)."""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

MAX_RESULT_BYTES = 2 * 1024 * 1024


class SandboxError(Exception):
    """The sandbox could not produce a result (timeout, crash, malformed output). Retryable."""


def child_env(workdir: Path) -> dict:
    """Only non-secret variables. The parent's environment (DB URL, keys) is never inherited."""
    tmp = workdir / "tmp"
    tmp.mkdir(exist_ok=True)
    env = {
        "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
        "LANG": "C.UTF-8",
        "HOME": str(workdir),
        "TMPDIR": str(tmp),
        "PYTHONDONTWRITEBYTECODE": "1",
        "OMP_NUM_THREADS": "1",
        "OPENBLAS_NUM_THREADS": "1",
        "OPENCV_FOR_THREADS_NUM": "1",
        "OPENCV_IO_MAX_IMAGE_PIXELS": "50000000",
    }
    if os.environ.get("TORCH_HOME"):  # pre-downloaded detector weights (optional ML)
        env["TORCH_HOME"] = os.environ["TORCH_HOME"]
    return env


def run_analyzer(workdir: Path, timeout_s: int) -> dict:
    """Execute ``python -I -m app.sandbox.analyze <workdir>``; return the parsed result.json."""
    out = workdir / "out"
    out.mkdir(exist_ok=True)
    started = time.monotonic()
    proc = subprocess.Popen(
        [sys.executable, "-I", "-m", "app.sandbox.analyze", str(workdir)],
        cwd=str(workdir), env=child_env(workdir), stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, start_new_session=True, close_fds=True)
    try:
        _, err = proc.communicate(timeout=timeout_s)
    except subprocess.TimeoutExpired:
        _kill_group(proc)
        raise SandboxError("sandbox_timeout") from None
    result_path = out / "result.json"
    if not result_path.is_file():
        tail = (err or b"")[-300:].decode("utf-8", "replace")
        if proc.returncode is not None and proc.returncode < 0:
            raise SandboxError(f"sandbox_killed_signal_{-proc.returncode}")
        raise SandboxError(f"sandbox_no_result rc={proc.returncode} {tail}")
    if result_path.stat().st_size > MAX_RESULT_BYTES:
        raise SandboxError("sandbox_result_too_large")
    try:
        res = json.loads(result_path.read_text())
    except ValueError:
        raise SandboxError("sandbox_result_malformed") from None
    if not isinstance(res, dict) or not isinstance(res.get("ok"), bool):
        raise SandboxError("sandbox_result_malformed")
    res["elapsed_s"] = round(time.monotonic() - started, 2)
    return res


def _kill_group(proc: subprocess.Popen) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        proc.kill()
    proc.wait(timeout=10)
