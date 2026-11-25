"""Acceptance tests 6 (duplicate evidence) and 7 (insurance review)."""
from app.core import audit
from app.core.db import SessionLocal
from app.models.enums import OrgKind, Role
from tests.conftest import add_animal, grant, login, new_recording, upload_file


def _photo(client, f, animal_id, path, role="registration_photo", **kw):
    rec = new_recording(client, f, animal_id, "identity", **kw)
    mid, done = upload_file(client, f["headers"], rec["id"], path, kind="image", mime="image/jpeg", evidence_role=role)
    assert done.status_code == 200, done.text
    client.post(f"/api/v1/recordings/{rec['id']}/submit", headers=f["headers"])
    return mid, client.get(f"/api/v1/recordings/{rec['id']}", headers=f["headers"]).json()


def test_6_exact_duplicate_across_animals_and_farms(client, make_farmer, jpeg_a, jpeg_b):
    f1, f2 = make_farmer("One"), make_farmer("Two")
    a1, a2 = add_animal(client, f1, "A1"), add_animal(client, f2, "B1")
    _photo(client, f1, a1["id"], jpeg_a)
    m2, rec2 = _photo(client, f2, a2["id"], jpeg_a)  # same bytes, different farmer & animal
    integ = next(r for r in rec2["results"] if r["module"] == "evidence_integrity")
    assert integ["status"] == "warning"
    assert integ["details"]["findings"][0]["type"] == "cross_animal_reuse"
    flags = client.get("/api/v1/evidence-flags", headers=f2["headers"]).json()
    assert flags[0]["flag_type"] == "cross_animal_reuse" and flags[0]["severity"] == "high"
    assert "not" not in flags[0]["status"]  # open, awaiting human review
    # The first farmer's farm is not leaked through the flag list of farmer 2
    assert all(fl["farm_id"] == f2["farm"]["id"] for fl in flags)
    # ...nor the other farmer's record identifiers (review finding S2)
    assert "other_farm_id" not in flags[0]["details"] and "other_asset_id" not in flags[0]["details"]
    assert flags[0]["details"]["other_record"] == "outside_your_access"
    # the EARLIER submission is flagged too, so farm 1's reviewer also sees the reuse
    flags1 = client.get("/api/v1/evidence-flags", headers=f1["headers"]).json()
    assert [fl["flag_type"] for fl in flags1] == ["cross_animal_reuse"] and flags1[0]["animal_id"] == a1["id"]
    # unrelated photo -> no findings
    _, rec3 = _photo(client, f2, a2["id"], jpeg_b)
    assert next(r for r in rec3["results"] if r["module"] == "evidence_integrity")["status"] == "ok"


def test_near_duplicate_recompressed_photo(client, make_farmer, jpeg_a, jpeg_a_recompressed):
    f = make_farmer()
    a1, a2 = add_animal(client, f, "A1"), add_animal(client, f, "A2")
    _photo(client, f, a1["id"], jpeg_a)
    _, rec = _photo(client, f, a2["id"], jpeg_a_recompressed)
    finding = next(r for r in rec["results"] if r["module"] == "evidence_integrity")["details"]["findings"]
    assert finding and finding[0]["type"] == "near_duplicate" and finding[0]["distance"] <= 8


def test_identifier_conflict_flag(client, make_farmer):
    f1, f2 = make_farmer("One"), make_farmer("Two")
    add_animal(client, f1, "A1", identifiers=[{"kind": "pashu_aadhaar", "value": "123456789012"}])
    a2 = add_animal(client, f2, "B1", identifiers=[{"kind": "pashu_aadhaar", "value": "123456789012"}])
    flags = client.get("/api/v1/evidence-flags", headers=f2["headers"]).json()
    assert any(fl["flag_type"] == "identifier_conflict" and fl["animal_id"] == a2["id"] for fl in flags)
    # never auto-merged: both animals still exist independently
    assert client.get(f"/api/v1/animals/{a2['id']}", headers=f2["headers"]).status_code == 200


def test_7_insurance_review_flow(client, make_farmer, make_staff, jpeg_a, jpeg_b):
    f = make_farmer()
    animal = add_animal(client, f, "A1", identifiers=[{"kind": "pashu_aadhaar", "value": "555566667777"}])
    ins = make_staff(Role.insurer, OrgKind.insurer)
    grant(f["farm"]["id"], ins["org_id"], f["user"]["id"], can_review_insurance=True, can_view_media=True)
    hi = login(client, ins["phone"], "staff-pass-1")

    case = client.post("/api/v1/insurance/cases", headers=f["headers"], json={
        "animal_id": animal["id"], "case_type": "enrolment", "description": "Enrolment for new policy"}).json()
    _photo(client, f, animal["id"], jpeg_a, role="registration_photo", insurance_case_id=case["id"])

    detail = client.get(f"/api/v1/insurance/cases/{case['id']}", headers=hi)
    assert detail.status_code == 200
    d = detail.json()
    assert d["checklist"]["missing_roles"] == ["ear_tag_photo"]
    assert d["evidence"][0]["media"]["url"]
    assert client.get(d["evidence"][0]["media"]["url"]).status_code == 200

    r = client.post(f"/api/v1/insurance/cases/{case['id']}/actions", headers=hi, json={
        "kind": "request_evidence", "requested_roles": ["ear_tag_photo"], "note": "Please photograph the ear tag clearly"})
    assert r.status_code == 201
    assert client.get(f"/api/v1/insurance/cases/{case['id']}", headers=f["headers"]).json()["status"] == "evidence_requested"
    assert any(n["title"] == "notif.evidence_requested" for n in client.get("/api/v1/notifications", headers=f["headers"]).json())

    _photo(client, f, animal["id"], jpeg_b, role="ear_tag_photo", insurance_case_id=case["id"])
    d = client.get(f"/api/v1/insurance/cases/{case['id']}", headers=hi).json()
    assert d["status"] == "under_review" and d["checklist"]["missing_roles"] == []

    assert client.post(f"/api/v1/insurance/cases/{case['id']}/actions", headers=hi,
                       json={"kind": "decision", "decision": "verified"}).status_code == 422  # reason required
    r = client.post(f"/api/v1/insurance/cases/{case['id']}/actions", headers=hi,
                    json={"kind": "decision", "decision": "verified", "note": "Tag and photos consistent"})
    assert r.status_code == 201
    d = client.get(f"/api/v1/insurance/cases/{case['id']}", headers=hi).json()
    assert d["status"] == "verified" and [a["kind"] for a in d["actions"]] == ["request_evidence", "decision"]
    rep = client.get(f"/api/v1/insurance/cases/{case['id']}/report", headers=hi)
    assert rep.status_code == 200 and case["reference"] in rep.text and "not findings of fraud" in rep.text
    # farmers cannot decide their own case
    assert client.post(f"/api/v1/insurance/cases/{case['id']}/actions", headers=f["headers"],
                       json={"kind": "decision", "decision": "verified", "note": "x"}).status_code == 403
    # audit chain intact and contains the decision
    with SessionLocal() as db:
        assert audit.verify_chain(db)["valid"] is True


def test_cross_case_reuse_and_flag_resolution(client, make_farmer, make_staff, jpeg_a):
    f = make_farmer()
    a1, a2 = add_animal(client, f, "A1"), add_animal(client, f, "A2")
    ins = make_staff(Role.insurer, OrgKind.insurer)
    grant(f["farm"]["id"], ins["org_id"], f["user"]["id"], can_review_insurance=True, can_view_media=True)
    hi = login(client, ins["phone"], "staff-pass-1")
    c1 = client.post("/api/v1/insurance/cases", headers=f["headers"], json={"animal_id": a1["id"], "case_type": "death_claim"}).json()
    c2 = client.post("/api/v1/insurance/cases", headers=f["headers"], json={"animal_id": a2["id"], "case_type": "death_claim"}).json()
    _photo(client, f, a1["id"], jpeg_a, role="incident_photo", insurance_case_id=c1["id"])
    _photo(client, f, a2["id"], jpeg_a, role="incident_photo", insurance_case_id=c2["id"])
    d2 = client.get(f"/api/v1/insurance/cases/{c2['id']}", headers=hi).json()
    types = {fl["flag_type"] for fl in d2["flags"]}
    assert {"cross_case_reuse", "cross_animal_reuse"} <= types
    assert d2["status"] == "open"  # flags never change case status
    assert "animal_not_marked_deceased" in d2["checklist"]["consistency_notes"]
    flag = next(fl for fl in d2["flags"] if fl["flag_type"] == "cross_case_reuse")
    r = client.patch(f"/api/v1/evidence-flags/{flag['id']}", headers=hi,
                     json={"status": "acknowledged", "note": "Asked farmer to explain; field visit scheduled"})
    assert r.status_code == 200 and r.json()["status"] == "acknowledged"


def test_evidence_media_cannot_be_deleted(client, make_farmer, jpeg_a):
    f = make_farmer()
    a = add_animal(client, f)
    c = client.post("/api/v1/insurance/cases", headers=f["headers"], json={"animal_id": a["id"], "case_type": "enrolment"}).json()
    mid, _ = _photo(client, f, a["id"], jpeg_a, insurance_case_id=c["id"])
    assert client.delete(f"/api/v1/media/{mid}", headers=f["headers"]).status_code == 409


def test_decided_case_rules(client, make_farmer, make_staff, jpeg_a):
    f = make_farmer()
    a1, a2 = add_animal(client, f, "A1"), add_animal(client, f, "A2")
    ins = make_staff(Role.insurer, OrgKind.insurer)
    grant(f["farm"]["id"], ins["org_id"], f["user"]["id"], can_review_insurance=True, can_view_media=True)
    hi = login(client, ins["phone"], "staff-pass-1")
    case = client.post("/api/v1/insurance/cases", headers=f["headers"], json={"animal_id": a1["id"], "case_type": "enrolment"}).json()
    other_mid, _ = _photo(client, f, a2["id"], jpeg_a)
    # media of another animal cannot be attached to this case
    assert client.post(f"/api/v1/insurance/cases/{case['id']}/evidence", headers=f["headers"],
                       json={"media_asset_id": other_mid, "role": "registration_photo"}).status_code == 422
    url = f"/api/v1/insurance/cases/{case['id']}/actions"
    assert client.post(url, headers=hi, json={"kind": "decision", "decision": "not_verified", "note": "Tag unreadable"}).status_code == 201
    assert client.post(url, headers=hi, json={"kind": "request_evidence", "note": "x"}).status_code == 409
    assert client.post(url, headers=hi, json={"kind": "status_change", "status": "under_review"}).status_code == 422
    assert client.post(url, headers=hi, json={"kind": "status_change", "status": "under_review", "note": "Farmer appealed"}).status_code == 201
    d = client.get(f"/api/v1/insurance/cases/{case['id']}", headers=hi).json()
    assert d["status"] == "under_review" and d["decision"] is None and len(d["actions"]) == 2
