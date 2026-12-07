"""Shared test-only sandbox fixtures for contract-shaped model results."""
from pathlib import Path
import hashlib
import tempfile
from app.sandbox.runner import SandboxResult

MODEL = {"name": "fixture-model", "version": "1.2.3", "sha256": hashlib.sha256(b"fixture-model").hexdigest()}

def sandbox_data(task=None, status="ok", output=None, quality=None, error=None):
    models = {}
    if task:
        if output is None:
            output = {"lameness": {"gait_score": 2.4, "category": "no_concern", "scale": "UBC 1–5"},
                      "bcs": {"bcs": 3.25, "scale": "Ferguson 5-point"},
                      "muzzle_embed": {"embedding": [1.0, 0.0], "crop": [0, 0, 1, 1], "dim": 2}}.get(task)
        models[task] = {"task": task, "status": status, "model": MODEL,
            "quality": quality or {"decision": "accepted", "checks": [], "reason": None},
            "output": output if status == "ok" else None,
            "uncertainty": {"quality_score": 0.9} if task == "muzzle_embed" else {"interval_80": [2, 3]},
            "timing_ms": 15, "error": error}
    return {"ok": True, "info": {"width": 64, "height": 64, "duration_s": 8, "fps": 10,
            "codec": "fixture", "has_audio": False}, "details": {"usable_frames": 8, "frames_analysed": 10,
            "usable_ratio": 0.8, "duration_s": 8, "motion_p75": 3}, "phash": "0123456789abcdef",
            "presence": {}, "models": models, "outputs": {}}

def patch_analyzer(monkeypatch, result_factory):
    calls = []
    def analyze(src: Path, kind: str, mime: str | None, ml: bool = False, tasks=None):
        calls.append({"kind": kind, "mime": mime, "ml": ml, "tasks": tasks})
        data = result_factory(tasks)
        return SandboxResult(True, None, data, Path(tempfile.mkdtemp(prefix="model-fixture-")))
    monkeypatch.setattr("app.sandbox.runner.analyze_file", analyze)
    return calls

def process_photo(client, farmer, animal_id, photo, *, purpose="identity", mode="enrol", case_id=None):
    from tests.conftest import new_recording, upload_file
    rec = new_recording(client, farmer, animal_id, purpose, identity_mode=mode if purpose == "identity" else None,
                        insurance_case_id=case_id)
    asset_id, done = upload_file(client, farmer["headers"], rec["id"], photo, kind="image", mime="image/jpeg")
    assert done.status_code == 200, done.text
    submitted = client.post(f"/api/v1/recordings/{rec['id']}/submit", headers=farmer["headers"])
    assert submitted.status_code == 200, submitted.text
    return rec["id"], asset_id
