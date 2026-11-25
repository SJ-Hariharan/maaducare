"""Acceptance tests 8 (heat-stress advisory) and 10 (recovery from failures)."""
import httpx
import sqlalchemy as sa

from app.core import audit
from app.core.db import SessionLocal
from app.core.storage import get_storage
from app.models import AuditEvent, MediaAsset, ProcessingJob
from app.services import weather
from tests.conftest import add_animal, new_recording, upload_file


def test_8_heat_advisory_demo_provider(client, make_farmer):
    f = make_farmer()
    add_animal(client, f, "A1", "buffalo", breed="Murrah")
    add_animal(client, f, "A2", "cattle", breed="Jersey cross")
    r = client.post(f"/api/v1/farms/{f['farm']['id']}/environment/refresh?provider=demo", headers=f["headers"])
    assert r.status_code == 200
    env = r.json()
    assert env["weather"]["is_demo"] is True and "DEMONSTRATION" in env["weather"]["attribution"]
    groups = {a["species_group"] for a in env["alerts"]}
    assert groups == {"buffalo", "crossbred_cattle"}
    for a in env["alerts"]:
        assert a["current_level"] in ("low", "elevated", "high", "severe")
        assert a["actions"] and a["reasons"][0]["thi"] == a["current_thi"]
    assert len(env["forecast_thi"]) > 0
    assert "heat.disclaimer.regional_not_shed" in env["disclaimer_keys"]
    # stored and readable later
    assert client.get(f"/api/v1/farms/{f['farm']['id']}/environment", headers=f["headers"]).json()["alerts"]


def test_8_open_meteo_parsing(client, make_farmer, monkeypatch):
    f = make_farmer()
    add_animal(client, f)

    def fake_get(url, params, timeout):
        assert "temperature_2m" in params["current"]
        return httpx.Response(200, request=httpx.Request("GET", url), json={
            "current": {"time": "2026-11-25T08:00", "temperature_2m": 36.0, "relative_humidity_2m": 55},
            "hourly": {"time": ["2026-11-25T08:00", "2026-11-25T09:00"], "temperature_2m": [36.0, 38.0],
                       "relative_humidity_2m": [55, 50]}})
    monkeypatch.setattr(weather.httpx, "get", fake_get)
    env = client.post(f"/api/v1/farms/{f['farm']['id']}/environment/refresh?provider=open-meteo",
                      headers=f["headers"]).json()
    assert env["weather"]["provider"] == "open-meteo" and env["weather"]["is_demo"] is False
    a = env["alerts"][0]
    assert a["current_thi"] == 87.2  # 96.8 - 0.2475*38.8 and a["current_level"] == "severe"
    notes = client.get("/api/v1/notifications", headers=f["headers"]).json()
    assert any(n["kind"] == "heat_alert" for n in notes)


def test_10_weather_outage_keeps_previous_advisory(client, make_farmer, monkeypatch):
    f = make_farmer()
    add_animal(client, f)
    client.post(f"/api/v1/farms/{f['farm']['id']}/environment/refresh?provider=demo", headers=f["headers"])

    def boom(*a, **k):
        raise httpx.ConnectError("network down")
    monkeypatch.setattr(weather.httpx, "get", boom)
    env = client.post(f"/api/v1/farms/{f['farm']['id']}/environment/refresh?provider=open-meteo",
                      headers=f["headers"]).json()
    assert env["error"] == "weather_service_unavailable"
    assert env["weather"]["provider"] == "demo" and env["alerts"]  # last stored advisory still returned


def test_10_resume_interrupted_upload(client, make_farmer, walking_video):
    f = make_farmer()
    a = add_animal(client, f)
    rec = new_recording(client, f, a["id"], "mobility")
    data = walking_video.read_bytes()
    mid = client.post(f"/api/v1/recordings/{rec['id']}/media", headers=f["headers"], json={
        "kind": "video", "mime_type": "video/mp4", "size_bytes": len(data)}).json()["id"]
    half = len(data) // 2
    client.put(f"/api/v1/media/{mid}/chunk?offset=0", headers=f["headers"], content=data[:half])
    # connection drops; client asks where to resume
    st = client.get(f"/api/v1/media/{mid}/upload", headers=f["headers"]).json()
    assert st["bytes_received"] == half
    assert client.post(f"/api/v1/media/{mid}/complete", headers=f["headers"]).status_code == 409
    # wrong offset is refused with the correct resume point
    r = client.put(f"/api/v1/media/{mid}/chunk?offset={half + 10}", headers=f["headers"], content=data[half:half + 100])
    assert r.status_code == 409 and f"offset_mismatch:{half}" in r.text
    client.put(f"/api/v1/media/{mid}/chunk?offset={half}", headers=f["headers"], content=data[half:])
    done = client.post(f"/api/v1/media/{mid}/complete", headers=f["headers"])
    assert done.status_code == 200
    import hashlib
    assert done.json()["sha256"] == hashlib.sha256(data).hexdigest()


def test_10_processing_failure_retries_then_fails_without_losing_records(client, make_farmer, walking_video):
    f = make_farmer()
    a = add_animal(client, f)
    rec = new_recording(client, f, a["id"], "mobility")
    mid, _ = upload_file(client, f["headers"], rec["id"], walking_video)
    with SessionLocal() as db:
        key = db.get(MediaAsset, __import__("uuid").UUID(mid)).storage_key
    get_storage().local_path(key).unlink()  # simulate storage outage / lost file
    client.post(f"/api/v1/recordings/{rec['id']}/submit", headers=f["headers"])
    out = client.get(f"/api/v1/recordings/{rec['id']}", headers=f["headers"]).json()
    assert out["status"] == "FAILED"
    job = out["jobs"][0]
    assert job["status"] == "failed" and job["attempts"] == job["max_attempts"] == 3
    assert "FileNotFoundError" in job["last_error"]
    # animal + recording + observation history intact; farmer informed
    assert client.get(f"/api/v1/animals/{a['id']}", headers=f["headers"]).status_code == 200
    assert any(n["title"] == "notif.recording_failed" for n in client.get("/api/v1/notifications", headers=f["headers"]).json())


def test_10_queue_unavailable_job_kept_for_sweeper(client, make_farmer, walking_video, monkeypatch):
    from app.core.config import get_settings
    from app.worker import queue

    f = make_farmer()
    a = add_animal(client, f)
    rec = new_recording(client, f, a["id"], "mobility")
    upload_file(client, f["headers"], rec["id"], walking_video)
    monkeypatch.setattr(get_settings(), "jobs_inline", False)
    monkeypatch.setattr(get_settings(), "redis_url", "redis://127.0.0.1:1/0")  # nothing listens here
    r = client.post(f"/api/v1/recordings/{rec['id']}/submit", headers=f["headers"])
    assert r.status_code == 200
    out = r.json()
    assert out["status"] == "QUEUED" and out["status_detail"] == "waiting_for_worker"
    with SessionLocal() as db:
        job = db.execute(sa.select(ProcessingJob)).scalar()
        assert job.queue_job_id is None and job.status.value == "queued"
        # sweeper picks it up once the grace period passed (simulate with grace 0) and the queue is back
        monkeypatch.setattr(queue, "_push", lambda j: "rq-123")
        assert queue.sweep_stale(db, queued_grace_s=-1) == [job.id]


def test_audit_chain_detects_tampering(client, make_farmer):
    f = make_farmer()
    add_animal(client, f)
    with SessionLocal() as db:
        assert audit.verify_chain(db)["valid"]
        ev = db.execute(sa.select(AuditEvent).order_by(AuditEvent.seq).limit(1)).scalar()
        ev.details = {"tampered": True}
        db.commit()
        res = audit.verify_chain(db)
        assert res["valid"] is False and res["broken_at_seq"] == ev.seq
