import shutil
import subprocess
import uuid
from datetime import datetime, timedelta, timezone

import pytest
import sqlalchemy as sa

from app.core.db import SessionLocal
from app.core.storage import get_storage
from app.models import AuditEvent, EvidenceFlag, MediaAsset, ProcessingJob, RecordingSession, TimelineEvent
from app.models.enums import JobStatus, RecordingStatus, UploadStatus
from tests.conftest import add_animal, new_recording, upload_file


def test_same_bytes_in_one_recording_are_rejected_without_object(client, make_farmer, jpeg_a):
    f = make_farmer()
    animal = add_animal(client, f, "DUP")
    rec = new_recording(client, f, animal["id"], "health")
    first_id, first = upload_file(client, f["headers"], rec["id"], jpeg_a, kind="image")
    assert first.status_code == 200
    second_id, second = upload_file(client, f["headers"], rec["id"], jpeg_a, kind="image")
    assert second.status_code == 422 and second.json()["detail"] == "duplicate_in_recording"
    assert second_id != first_id
    db = SessionLocal()
    second_asset = db.get(MediaAsset, uuid.UUID(second_id))
    assert second_asset.upload_status.value == "rejected"
    assert not get_storage().exists(second_asset.storage_key)
    db.close()


def test_chunk_storage_outage_is_retryable_503(client, make_farmer, jpeg_a, monkeypatch):
    f = make_farmer()
    animal = add_animal(client, f, "OUT")
    rec = new_recording(client, f, animal["id"], "health")
    slot = client.post(f"/api/v1/recordings/{rec['id']}/media", headers=f["headers"], json={
        "kind": "image", "mime_type": "image/jpeg", "size_bytes": jpeg_a.stat().st_size,
    })
    assert slot.status_code == 201
    from app.core.storage import get_storage
    monkeypatch.setattr(get_storage(), "append_part", lambda *_: (_ for _ in ()).throw(OSError("offline")))
    response = client.put(f"/api/v1/media/{slot.json()['id']}/chunk?offset=0", headers=f["headers"],
                          content=jpeg_a.read_bytes())
    assert response.status_code == 503
    assert response.json()["detail"] == "storage_unavailable_retry"


def test_media_slot_client_file_ref_is_idempotent(client, make_farmer):
    f = make_farmer()
    animal = add_animal(client, f, "SLOT")
    rec = new_recording(client, f, animal["id"], "health")
    payload = {"kind": "image", "mime_type": "image/jpeg", "size_bytes": 123,
               "client_file_ref": "draft-file-1"}
    first = client.post(f"/api/v1/recordings/{rec['id']}/media", headers=f["headers"], json=payload)
    retry = client.post(f"/api/v1/recordings/{rec['id']}/media", headers=f["headers"], json=payload)
    different = client.post(f"/api/v1/recordings/{rec['id']}/media", headers=f["headers"],
                            json={**payload, "client_file_ref": "draft-file-2"})
    assert first.status_code == retry.status_code == 201
    assert first.json()["id"] == retry.json()["id"]
    assert different.status_code == 201 and different.json()["id"] != first.json()["id"]
    with SessionLocal() as db:
        assert db.scalar(sa.select(sa.func.count(MediaAsset.id)).where(MediaAsset.recording_id == uuid.UUID(rec["id"]))) == 2


def _failed_transient_recording(client, f, animal_id, jpeg_a, monkeypatch):
    from app.worker import tasks
    rec = new_recording(client, f, animal_id, "health")
    upload_file(client, f["headers"], rec["id"], jpeg_a, kind="image")
    monkeypatch.setattr(tasks, "run_pipeline", lambda *_: (_ for _ in ()).throw(RuntimeError("temporary outage")))
    result = client.post(f"/api/v1/recordings/{rec['id']}/submit", headers=f["headers"])
    assert result.status_code == 200
    out = client.get(f"/api/v1/recordings/{rec['id']}", headers=f["headers"]).json()
    assert out["status"] == "FAILED" and out["status_detail"] == "processing_error_after_retries"
    return rec, out


def test_farmer_retry_processes_exhausted_recording_and_audits(client, make_farmer, jpeg_a, monkeypatch):
    from app.worker import tasks
    f = make_farmer()
    animal = add_animal(client, f, "RETRY")
    rec, before = _failed_transient_recording(client, f, animal["id"], jpeg_a, monkeypatch)
    assert before["retry_allowed"] is True
    previous = before["jobs"][-1]["id"]
    monkeypatch.setattr(tasks, "run_pipeline", lambda *_: RecordingStatus.COMPLETED)
    response = client.post(f"/api/v1/recordings/{rec['id']}/retry", headers=f["headers"])
    assert response.status_code == 200, response.text
    after = response.json()
    assert after["status"] == "COMPLETED" and after["retry_allowed"] is False
    assert len(after["jobs"]) == len(before["jobs"]) + 1
    assert after["jobs"][-1]["id"] != previous and after["jobs"][-1]["status"] == "succeeded"
    with SessionLocal() as db:
        assert db.scalar(sa.select(sa.func.count(AuditEvent.seq)).where(AuditEvent.action == "recording.retry")) == 1


def test_retry_refuses_permanent_failure_and_hides_recording_from_other_roles(client, make_farmer, make_staff,
                                                                                jpeg_a, tmp_path):
    from app.models.enums import Role
    f = make_farmer()
    animal = add_animal(client, f, "PERM")
    rec = new_recording(client, f, animal["id"], "health")
    corrupt = tmp_path / "corrupt.jpg"
    corrupt.write_bytes(jpeg_a.read_bytes()[:20])
    upload_file(client, f["headers"], rec["id"], corrupt, kind="image")
    client.post(f"/api/v1/recordings/{rec['id']}/submit", headers=f["headers"])
    result = client.get(f"/api/v1/recordings/{rec['id']}", headers=f["headers"]).json()
    assert result["status"] == "FAILED" and result["status_detail"] == "image_unreadable"
    response = client.post(f"/api/v1/recordings/{rec['id']}/retry", headers=f["headers"])
    assert response.status_code == 409 and response.json()["detail"] == "recording_not_retryable"
    other = make_farmer("Other")
    assert client.post(f"/api/v1/recordings/{rec['id']}/retry", headers=other["headers"]).status_code == 404
    admin = make_staff(Role.platform_admin)
    from tests.conftest import login
    admin_headers = login(client, admin["phone"], "staff-pass-1")
    assert client.post(f"/api/v1/recordings/{rec['id']}/retry", headers=admin_headers).status_code == 404


def test_retry_rate_limit_is_sixth_call(client, make_farmer, jpeg_a, monkeypatch):
    f = make_farmer()
    animal = add_animal(client, f, "LIMIT")
    rec, _ = _failed_transient_recording(client, f, animal["id"], jpeg_a, monkeypatch)
    calls = [client.post(f"/api/v1/recordings/{rec['id']}/retry", headers=f["headers"]) for _ in range(6)]
    assert [r.status_code for r in calls] == [200, 200, 200, 200, 200, 429]
    assert calls[-1].json()["detail"] == "retry_rate_limited"


def test_sweeper_caps_crashed_job_attempts(client, make_farmer, jpeg_a, monkeypatch):
    from app.core.config import get_settings
    from app.worker import queue
    f = make_farmer()
    animal = add_animal(client, f, "SWEEP")
    rec_full = new_recording(client, f, animal["id"], "health")
    rec_retry = new_recording(client, f, animal["id"], "health")
    with SessionLocal() as db:
        full = ProcessingJob(recording_id=uuid.UUID(rec_full["id"]), status=JobStatus.running, attempts=3,
                             max_attempts=3, started_at=datetime.now(timezone.utc) - timedelta(hours=1))
        db.add(full); db.flush()
        rid = uuid.UUID(rec_retry["id"])
        queued = ProcessingJob(recording_id=rid, status=JobStatus.running, attempts=1, max_attempts=3,
                               started_at=datetime.now(timezone.utc) - timedelta(hours=1))
        db.add(queued); db.commit()
        monkeypatch.setattr(get_settings(), "jobs_inline", False)
        monkeypatch.setattr(queue, "_push", lambda job: f"rq-{job.id}")
        result = queue.sweep_stale(db)
        assert full.id not in result
        assert len(result) == 1
        assert db.scalar(sa.select(sa.func.count(ProcessingJob.id)).where(
            ProcessingJob.recording_id == uuid.UUID(rec_full["id"]))) == 1
        assert db.get(ProcessingJob, queued.id).status == JobStatus.failed
        new_job = db.get(ProcessingJob, result[0])
        assert new_job.recording_id == rid and new_job.status == JobStatus.queued
        failed_rec = db.get(RecordingSession, uuid.UUID(rec_full["id"]))
        assert failed_rec.status == RecordingStatus.FAILED
        assert failed_rec.status_detail == "processing_error_after_retries"
        assert db.scalar(sa.select(sa.func.count(ProcessingJob.id)).where(ProcessingJob.recording_id == rid)) == 2


@pytest.mark.parametrize("operation", ["part_size", "exists", "read_part_head", "finalize"])
def test_complete_storage_failures_recover_without_duplicate_objects(client, make_farmer, jpeg_a, monkeypatch, operation):
    f = make_farmer()
    animal = add_animal(client, f, f"ST-{operation}")
    rec = new_recording(client, f, animal["id"], "health")
    data = jpeg_a.read_bytes()
    slot = client.post(f"/api/v1/recordings/{rec['id']}/media", headers=f["headers"], json={
        "kind": "image", "mime_type": "image/jpeg", "size_bytes": len(data)})
    mid = slot.json()["id"]
    client.put(f"/api/v1/media/{mid}/chunk?offset=0", headers=f["headers"], content=data)
    asset = uuid.UUID(mid)
    from app.models import MediaAsset as Asset
    storage = get_storage()
    original = getattr(storage, operation)
    monkeypatch.setattr(storage, operation, lambda *a, **k: (_ for _ in ()).throw(OSError("offline")))
    response = client.post(f"/api/v1/media/{mid}/complete", headers=f["headers"])
    assert response.status_code == 503 and response.json()["detail"] == "storage_unavailable_retry"
    with SessionLocal() as db:
        row = db.get(Asset, asset)
        assert row.upload_status != UploadStatus.stored
        key = row.storage_key
    monkeypatch.setattr(storage, operation, original)
    recovered = client.post(f"/api/v1/media/{mid}/complete", headers=f["headers"])
    assert recovered.status_code == 200 and recovered.json()["upload_status"] == "stored"
    assert storage.exists(key)
    assert sum(1 for k in storage.list_keys("objects/") if k == key) == 1


def test_processing_storage_read_failure_retries_without_rejecting_asset(client, make_farmer, jpeg_a, monkeypatch):
    f = make_farmer()
    animal = add_animal(client, f, "READ")
    rec = new_recording(client, f, animal["id"], "health")
    mid, _ = upload_file(client, f["headers"], rec["id"], jpeg_a, kind="image")
    monkeypatch.setattr(get_storage(), "download_to", lambda *_: (_ for _ in ()).throw(OSError("offline")))
    client.post(f"/api/v1/recordings/{rec['id']}/submit", headers=f["headers"])
    out = client.get(f"/api/v1/recordings/{rec['id']}", headers=f["headers"]).json()
    assert out["status"] == "FAILED" and out["jobs"][0]["attempts"] == 3
    assert out["media"][0]["upload_status"] == "stored" and out["media"][0]["rejection_reason"] is None


def test_same_offset_chunk_replay_is_idempotent_and_wrong_offset_reports_resume_point(client, make_farmer, jpeg_a):
    f = make_farmer()
    animal = add_animal(client, f, "CHUNK")
    rec = new_recording(client, f, animal["id"], "health")
    data = jpeg_a.read_bytes()
    slot = client.post(f"/api/v1/recordings/{rec['id']}/media", headers=f["headers"], json={
        "kind": "image", "mime_type": "image/jpeg", "size_bytes": len(data)})
    mid = slot.json()["id"]
    chunk = data[:128]
    first = client.put(f"/api/v1/media/{mid}/chunk?offset=0", headers=f["headers"], content=chunk)
    replay = client.put(f"/api/v1/media/{mid}/chunk?offset=0", headers=f["headers"], content=chunk)
    wrong = client.put(f"/api/v1/media/{mid}/chunk?offset=200", headers=f["headers"], content=data[128:256])
    assert first.status_code == replay.status_code == 200
    assert replay.json()["bytes_received"] == len(chunk)
    assert wrong.status_code == 409 and wrong.json()["detail"] == "offset_mismatch:128"


def _ffmpeg_or_skip():
    path = shutil.which("ffmpeg")
    if not path:
        pytest.skip("ffmpeg is not installed; synthetic media fixtures cannot be generated")
    return path


def _make_clip(ffmpeg, path, duration, mux=None):
    cmd = [ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=160x120:rate=5",
           "-t", str(duration), "-c:v", "mpeg4", "-q:v", "6"]
    if mux:
        cmd += ["-f", mux]
    subprocess.run([*cmd, str(path)], check=True)
    return path


def _recording_media(client, f, animal_id, path, purpose="health", mime=None):
    rec = new_recording(client, f, animal_id, purpose)
    if mime is None:
        mime = {".3gp": "video/3gpp", ".mov": "video/quicktime", ".webm": "video/webm"}.get(path.suffix)
    kind = "image" if mime and mime.startswith("image/") else "video"
    mid, complete = upload_file(client, f["headers"], rec["id"], path, kind=kind, mime=mime)
    if complete.status_code == 200:
        submitted = client.post(f"/api/v1/recordings/{rec['id']}/submit", headers=f["headers"])
        assert submitted.status_code == 200
    return rec, mid, complete


def test_adversarial_upload_and_processing_matrix(client, make_farmer, tmp_path):
    ffmpeg = _ffmpeg_or_skip()
    f = make_farmer()
    animal = add_animal(client, f, "MATRIX")

    zero = tmp_path / "zero.mp4"
    zero.write_bytes(b"")
    rec = new_recording(client, f, animal["id"], "health")
    zero_slot = client.post(f"/api/v1/recordings/{rec['id']}/media", headers=f["headers"], json={
        "kind": "video", "mime_type": "video/mp4", "size_bytes": 0})
    assert zero_slot.status_code == 422

    base = _make_clip(ffmpeg, tmp_path / "base.mp4", 4)
    truncated = tmp_path / "truncated.mp4"
    truncated.write_bytes(base.read_bytes()[:48])  # ftyp magic remains, moov is absent
    failed_rec, _, complete = _recording_media(client, f, animal["id"], truncated)
    assert complete.status_code == 200
    failed = client.get(f"/api/v1/recordings/{failed_rec['id']}", headers=f["headers"]).json()
    assert failed["status"] == "FAILED" and failed["status_detail"].startswith("video_unreadable:")

    random_media = tmp_path / "random.mp4"
    random_media.write_bytes(b"random bytes that are not a media container")
    random_rec = new_recording(client, f, animal["id"], "health")
    slot = client.post(f"/api/v1/recordings/{random_rec['id']}/media", headers=f["headers"], json={
        "kind": "video", "mime_type": "video/mp4", "size_bytes": random_media.stat().st_size})
    chunk = client.put(f"/api/v1/media/{slot.json()['id']}/chunk?offset=0", headers=f["headers"],
                       content=random_media.read_bytes())
    rejected = client.post(f"/api/v1/media/{slot.json()['id']}/complete", headers=f["headers"])
    assert chunk.status_code == 200 and rejected.status_code == 422
    assert rejected.json()["detail"] == "unrecognised_file_type"

    png = tmp_path / "valid.png"
    subprocess.run([ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i", "color=red:size=64x64",
                    "-frames:v", "1", str(png)], check=True)
    png_rec = new_recording(client, f, animal["id"], "health")
    png_mid, png_complete = upload_file(client, f["headers"], png_rec["id"], png, kind="image", mime="image/jpeg")
    assert png_complete.status_code == 200 and png_complete.json()["detected_mime"] == "image/png"
    client.post(f"/api/v1/recordings/{png_rec['id']}/submit", headers=f["headers"])
    assert client.get(f"/api/v1/recordings/{png_rec['id']}", headers=f["headers"]).json()["status"] in (
        "COMPLETED", "INCONCLUSIVE")

    short = _make_clip(ffmpeg, tmp_path / "short.mp4", 1)
    short_rec, _, _ = _recording_media(client, f, animal["id"], short)
    short_out = client.get(f"/api/v1/recordings/{short_rec['id']}", headers=f["headers"]).json()
    assert short_out["status"] == "FAILED" and short_out["status_detail"] == "video_too_short"

    long = _make_clip(ffmpeg, tmp_path / "long.mp4", 61)
    long_rec, _, _ = _recording_media(client, f, animal["id"], long)
    long_out = client.get(f"/api/v1/recordings/{long_rec['id']}", headers=f["headers"]).json()
    assert long_out["status"] == "FAILED" and long_out["status_detail"] == "video_too_long"

    for name, mux, ext in (("3gp", "3gp", "3gp"), ("quicktime", "mov", "mov")):
        clip = _make_clip(ffmpeg, tmp_path / f"{name}.{ext}", 4, mux)
        accepted_rec, _, accepted = _recording_media(client, f, animal["id"], clip)
        assert accepted.status_code == 200
        state = client.get(f"/api/v1/recordings/{accepted_rec['id']}", headers=f["headers"]).json()
        assert state["status"] in ("COMPLETED", "INCONCLUSIVE"), state["status_detail"]

    no_duration = tmp_path / "live.webm"
    subprocess.run([ffmpeg, "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=160x120:rate=5",
                    "-t", "4", "-c:v", "libvpx", "-deadline", "realtime", "-live", "1", "-f", "webm",
                    str(no_duration)], check=True)
    probe = subprocess.run([shutil.which("ffprobe") or "ffprobe", "-v", "error", "-show_entries",
                            "format=duration", "-of", "csv=p=0", str(no_duration)], capture_output=True,
                           text=True, check=True).stdout.strip()
    assert probe in ("N/A", "")
    webm_rec, _, webm_done = _recording_media(client, f, animal["id"], no_duration)
    assert webm_done.status_code == 200
    webm_out = client.get(f"/api/v1/recordings/{webm_rec['id']}", headers=f["headers"]).json()
    assert webm_out["status"] in ("COMPLETED", "INCONCLUSIVE"), webm_out["status_detail"]


def test_failed_observation_recording_has_no_triage_or_result_event(client, make_farmer, jpeg_a, tmp_path):
    f = make_farmer()
    animal = add_animal(client, f, "TRIAGE")
    observation = client.post(f"/api/v1/animals/{animal['id']}/observations", headers=f["headers"],
                              json={"gait": "limping"}).json()
    rec = new_recording(client, f, animal["id"], "health", observation_id=observation["id"])
    broken = tmp_path / "broken.jpg"
    broken.write_bytes(jpeg_a.read_bytes()[:20])
    try:
        upload_file(client, f["headers"], rec["id"], broken, kind="image")
        client.post(f"/api/v1/recordings/{rec['id']}/submit", headers=f["headers"])
        out = client.get(f"/api/v1/recordings/{rec['id']}", headers=f["headers"]).json()
        assert out["status"] == "FAILED" and out["status_detail"] == "image_unreadable"
        assert all(result["module"] != "triage" for result in out["results"])
        with SessionLocal() as db:
            assert db.scalar(sa.select(sa.func.count(TimelineEvent.id)).where(
                TimelineEvent.ref_id == uuid.UUID(rec["id"]), TimelineEvent.event_type == "recording_result")) == 0
            assert db.scalar(sa.select(sa.func.count(TimelineEvent.id)).where(
                TimelineEvent.ref_id == uuid.UUID(rec["id"]), TimelineEvent.event_type == "recording_submitted")) == 1
    finally:
        broken.unlink(missing_ok=True)


def test_rerun_does_not_duplicate_timeline_or_evidence_flags(client, make_farmer, jpeg_a):
    from app.worker.queue import enqueue_recording
    f = make_farmer()
    animal = add_animal(client, f, "RERUN")
    recordings = [new_recording(client, f, animal["id"], "health") for _ in range(2)]
    ids = []
    for rec in recordings:
        mid, done = upload_file(client, f["headers"], rec["id"], jpeg_a, kind="image")
        ids.append(mid)
        assert done.status_code == 200
        client.post(f"/api/v1/recordings/{rec['id']}/submit", headers=f["headers"])
    with SessionLocal() as db:
        second = db.get(RecordingSession, uuid.UUID(recordings[1]["id"]))
        enqueue_recording(db, second)  # inline reprocessing of the same exact duplicate
    with SessionLocal() as db:
        assert db.scalar(sa.select(sa.func.count(TimelineEvent.id)).where(
            TimelineEvent.ref_id == uuid.UUID(recordings[1]["id"]),
            TimelineEvent.event_type == "recording_result")) == 1
        assert db.scalar(sa.select(sa.func.count(EvidenceFlag.id)).where(
            EvidenceFlag.media_asset_id == uuid.UUID(ids[1]))) == 1
