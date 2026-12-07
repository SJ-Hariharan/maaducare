"""Acceptance tests 1–5: registration, animals, recording upload, background processing, results, history."""
from tests.conftest import add_animal, new_recording, upload_file


def test_1_register_farm_three_animals(client, make_farmer):
    f = make_farmer("Murugan")
    for i, (sp, breed) in enumerate([("cattle", "Jersey cross"), ("cattle", "Kangayam"), ("buffalo", "Murrah")]):
        add_animal(client, f, f"A{i + 1}", sp, breed=breed,
                   identifiers=[{"kind": "pashu_aadhaar", "value": f"10000000000{i}"}])
    animals = client.get(f"/api/v1/farms/{f['farm']['id']}/animals", headers=f["headers"]).json()
    assert [a["local_id"] for a in animals] == ["A1", "A2", "A3"]
    assert all(a["identifiers"][0]["verification_status"] == "unverified" for a in animals)
    assert client.get("/api/v1/farms", headers=f["headers"]).json()[0]["animal_count"] == 3


def test_registration_requires_storage_consent(client):
    r = client.post("/api/v1/auth/register", json={"phone": "9876500000", "full_name": "X Y", "password": "secret-pass-1",
                                                   "consent_data_storage": False})
    assert r.status_code == 422


def test_duplicate_local_id_rejected(client, make_farmer):
    f = make_farmer()
    add_animal(client, f, "A1")
    r = client.post(f"/api/v1/farms/{f['farm']['id']}/animals", headers=f["headers"], json={"local_id": "A1", "species": "cattle"})
    assert r.status_code == 409


def test_pashu_aadhaar_format(client, make_farmer):
    f = make_farmer()
    r = client.post(f"/api/v1/farms/{f['farm']['id']}/animals", headers=f["headers"],
                    json={"local_id": "Z", "species": "cattle", "identifiers": [{"kind": "pashu_aadhaar", "value": "12AB"}]})
    assert r.status_code == 422


def test_2_to_5_record_upload_process_result_history(client, make_farmer, walking_video):
    f = make_farmer()
    animal = add_animal(client, f, "A1", breed="HF cross")
    obs = client.post(f"/api/v1/animals/{animal['id']}/observations", headers=f["headers"],
                      json={"gait": "limping", "appetite": "normal"}).json()
    assert obs["triage"]["level"] == "contact_vet"

    rec = new_recording(client, f, animal["id"], "mobility", observation_id=obs["id"], client_ref="draft-1")
    assert rec["status"] == "PENDING"
    # Idempotent create: a retried POST with the same client_ref returns the same session.
    again = new_recording(client, f, animal["id"], "mobility", client_ref="draft-1")
    assert again["id"] == rec["id"]

    mid, done = upload_file(client, f["headers"], rec["id"], walking_video, captured_at="2026-11-25T06:00:00Z")
    assert done.status_code == 200, done.text
    m = done.json()
    assert m["upload_status"] == "stored" and len(m["sha256"]) == 64
    # The API only sniffs magic bytes; duration is measured later by the media sandbox.
    assert m["detected_mime"] == "video/mp4" and m["duration_s"] is None
    assert client.get(f"/api/v1/recordings/{rec['id']}", headers=f["headers"]).json()["status"] == "UPLOADING"

    sub = client.post(f"/api/v1/recordings/{rec['id']}/submit", headers=f["headers"])
    assert sub.status_code == 200, sub.text
    out = client.get(f"/api/v1/recordings/{rec['id']}", headers=f["headers"]).json()
    assert out["status"] in ("COMPLETED", "INCONCLUSIVE"), out["status_detail"]
    assert out["jobs"][0]["status"] == "succeeded" and out["jobs"][0]["attempts"] == 1
    modules = {r["module"]: r for r in out["results"]}
    assert {"media_quality", "recording_suitability", "evidence_integrity", "lameness", "triage",
            "animal_presence"} <= set(modules)
    q = modules["media_quality"]["details"]
    assert q["frames_analysed"] >= 8 and len(q["frames"]) == q["frames_analysed"]
    # The test video is a generated pattern with no cow: the lameness model must abstain (inconclusive) or, where no
    # verified model file is installed, report not_run. It must never produce a score.
    assert modules["lameness"]["status"] in ("not_run", "inconclusive")
    assert "gait_score" not in (modules["lameness"]["details"].get("output") or {})
    assert modules["triage"]["details"]["level"] == "contact_vet"
    assert all(r["limitations"] for r in out["results"])
    media = out["media"][0]
    assert 9 <= media["duration_s"] <= 11
    assert media["preview_url"] and media["thumb_url"]
    assert client.get(media["thumb_url"]).status_code == 200

    # 4. notification delivered
    notes = client.get("/api/v1/notifications", headers=f["headers"]).json()
    assert notes and notes[0]["link"] == f"/recordings/{rec['id']}"

    # 5. history of the correct animal
    tl = client.get(f"/api/v1/animals/{animal['id']}/timeline", headers=f["headers"]).json()
    types = [e["event_type"] for e in tl]
    assert {"registered", "observation", "recording_submitted", "recording_result"} <= set(types)
    other = add_animal(client, f, "A2")
    other_tl = client.get(f"/api/v1/animals/{other['id']}/timeline", headers=f["headers"]).json()
    assert [e["event_type"] for e in other_tl] == ["registered"]


def test_webm_from_android_mediarecorder_is_processed(client, make_farmer, webm_video):
    f = make_farmer()
    a = add_animal(client, f)
    rec = new_recording(client, f, a["id"], "health")
    _, done = upload_file(client, f["headers"], rec["id"], webm_video)
    assert done.status_code == 200, done.text
    assert done.json()["detected_mime"] == "video/webm"
    client.post(f"/api/v1/recordings/{rec['id']}/submit", headers=f["headers"])
    out = client.get(f"/api/v1/recordings/{rec['id']}", headers=f["headers"]).json()
    assert out["status"] in ("COMPLETED", "INCONCLUSIVE")
    assert out["media"][0]["preview_url"]


def test_dark_video_is_inconclusive_with_reason(client, make_farmer, dark_video):
    f = make_farmer()
    a = add_animal(client, f)
    rec = new_recording(client, f, a["id"], "mobility")
    upload_file(client, f["headers"], rec["id"], dark_video)
    client.post(f"/api/v1/recordings/{rec['id']}/submit", headers=f["headers"])
    out = client.get(f"/api/v1/recordings/{rec['id']}", headers=f["headers"]).json()
    assert out["status"] == "INCONCLUSIVE"
    q = next(r for r in out["results"] if r["module"] == "media_quality")
    assert q["details"]["issue_counts"].get("too_dark")


def test_health_export_and_bcs(client, make_farmer):
    f = make_farmer()
    a = add_animal(client, f)
    client.post(f"/api/v1/animals/{a['id']}/observations", headers=f["headers"], json={"milk_appearance": "blood"})
    assert client.post(f"/api/v1/animals/{a['id']}/bcs", headers=f["headers"],
                       json={"score": 3.25, "assessed_on": "2026-11-20"}).status_code == 201
    assert client.post(f"/api/v1/animals/{a['id']}/bcs", headers=f["headers"],
                       json={"score": 3.3, "assessed_on": "2026-11-20"}).status_code == 422
    html = client.get(f"/api/v1/animals/{a['id']}/export", headers=f["headers"])
    assert html.status_code == 200 and "not diagnoses" in html.text and "3.25" in html.text


def test_mediarecorder_style_webm_without_duration_header(client, make_farmer, streamed_webm):
    """Regression: Chrome MediaRecorder WebM has no duration; it must be measured from packets."""
    import subprocess
    hdr = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                          str(streamed_webm)], capture_output=True, text=True).stdout.strip()
    assert hdr == "N/A"
    f = make_farmer()
    a = add_animal(client, f)
    rec = new_recording(client, f, a["id"], "mobility")
    _, done = upload_file(client, f["headers"], rec["id"], streamed_webm)
    assert done.status_code == 200, done.text
    client.post(f"/api/v1/recordings/{rec['id']}/submit", headers=f["headers"])
    out = client.get(f"/api/v1/recordings/{rec['id']}", headers=f["headers"]).json()
    assert 6 <= out["media"][0]["duration_s"] <= 7  # measured from packets inside the media sandbox
    checks = {c["id"]: c for c in next(r for r in out["results"] if r["module"] == "recording_suitability")["details"]["checks"]}
    assert checks["duration_ok"]["passed"] is True


def test_duplicated_frame_video_still_shows_movement(client, make_farmer, tmp_path):
    """Regression: content changing ~1x/s (VFR phones, throttled recorders) must not read as 'no movement'."""
    import subprocess
    p = tmp_path / "dup.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=1", "-t", "8",
                    "-vf", "fps=15", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(p)], check=True)
    f = make_farmer()
    a = add_animal(client, f)
    rec = new_recording(client, f, a["id"], "mobility")
    upload_file(client, f["headers"], rec["id"], p)
    client.post(f"/api/v1/recordings/{rec['id']}/submit", headers=f["headers"])
    out = client.get(f"/api/v1/recordings/{rec['id']}", headers=f["headers"]).json()
    checks = {c["id"]: c for c in next(r for r in out["results"] if r["module"] == "recording_suitability")["details"]["checks"]}
    assert checks["movement_present"]["passed"] is True, checks["movement_present"]
