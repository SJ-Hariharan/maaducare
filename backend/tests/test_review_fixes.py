"""Regression tests for the 2026-11-26 security/consent review fixes."""
import uuid

import sqlalchemy as sa

from app.core.db import SessionLocal
from app.models import AuditEvent, FarmMembership, MediaAsset, RecordingSession
from app.models.enums import OrgKind, Role
from tests.conftest import add_animal, grant, login, new_recording, upload_file


def _vet(client, make_staff, f, **scopes):
    vet = make_staff(Role.vet, OrgKind.veterinary)
    grant(f["farm"]["id"], vet["org_id"], f["user"]["id"], **scopes)
    return vet, login(client, vet["phone"], "staff-pass-1")


def test_view_only_health_grant_does_not_allow_vet_writes(client, make_farmer, make_staff):
    f = make_farmer()
    animal = add_animal(client, f)
    _, hv = _vet(client, make_staff, f, can_view_health=True, can_view_media=True)
    aid = animal["id"]
    assert client.get(f"/api/v1/animals/{aid}/observations", headers=hv).status_code == 200  # can read
    writes = [
        ("post", f"/api/v1/animals/{aid}/vet-records", {"visit_date": "2026-11-20", "findings": "x"}),
        ("post", f"/api/v1/animals/{aid}/observations", {"gait": "limping"}),
        ("post", f"/api/v1/animals/{aid}/bcs", {"score": 3.0, "assessed_on": "2026-11-20"}),
        ("post", "/api/v1/recordings", {"animal_id": aid, "purpose": "health", "consent_storage": True}),
    ]
    for method, url, body in writes:
        assert getattr(client, method)(url, headers=hv, json=body).status_code == 404, url


def test_write_grant_allows_vet_writes_and_bcs_is_audited(client, make_farmer, make_staff):
    f = make_farmer()
    animal = add_animal(client, f)
    _, hv = _vet(client, make_staff, f, can_view_health=True, can_add_health_records=True)
    r = client.post(f"/api/v1/animals/{animal['id']}/bcs", headers=hv, json={"score": 3.0, "assessed_on": "2026-11-20"})
    assert r.status_code == 201, r.text
    with SessionLocal() as db:
        assert db.execute(sa.select(AuditEvent).where(AuditEvent.action == "bcs.create")).first() is not None


def test_write_flag_alone_without_view_grants_nothing(client, make_farmer, make_staff):
    f = make_farmer()
    animal = add_animal(client, f)
    _, hv = _vet(client, make_staff, f, can_add_health_records=True)
    assert client.post(f"/api/v1/animals/{animal['id']}/bcs", headers=hv, json={"score": 3.0, "assessed_on": "2026-11-20"}).status_code == 404


def test_farmer_can_grant_write_scope_via_api(client, make_farmer, make_staff):
    f = make_farmer()
    vet = make_staff(Role.vet, OrgKind.veterinary)
    r = client.post(f"/api/v1/farms/{f['farm']['id']}/grants", headers=f["headers"], json={
        "organisation_id": str(vet["org_id"]), "can_view_health": True, "can_add_health_records": True})
    assert r.status_code == 201 and r.json()["can_add_health_records"] is True


def test_no_new_evidence_into_decided_case(client, make_farmer, make_staff, jpeg_a):
    f = make_farmer()
    animal = add_animal(client, f)
    ins = make_staff(Role.insurer, OrgKind.insurer)
    grant(f["farm"]["id"], ins["org_id"], f["user"]["id"], can_review_insurance=True, can_view_media=True)
    hi = login(client, ins["phone"], "staff-pass-1")
    case = client.post("/api/v1/insurance/cases", headers=f["headers"], json={
        "animal_id": animal["id"], "case_type": "enrolment", "description": "Enrolment for new policy"}).json()
    # recording created while the case is open, submitted after it was decided
    rec = new_recording(client, f, animal["id"], "identity", insurance_case_id=case["id"])
    _, done = upload_file(client, f["headers"], rec["id"], jpeg_a, kind="image", mime="image/jpeg",
                          evidence_role="registration_photo")
    assert done.status_code == 200
    assert client.post(f"/api/v1/insurance/cases/{case['id']}/actions", headers=hi, json={
        "kind": "decision", "decision": "not_verified", "note": "Insufficient evidence"}).status_code == 201
    r = client.post(f"/api/v1/recordings/{rec['id']}/submit", headers=f["headers"])
    assert r.status_code == 409 and r.json()["detail"] == "case_already_decided"
    d = client.get(f"/api/v1/insurance/cases/{case['id']}", headers=hi).json()
    assert d["evidence"] == []
    # and a new recording cannot target the decided case
    r = client.post("/api/v1/recordings", headers=f["headers"], json={
        "animal_id": animal["id"], "purpose": "identity", "consent_storage": True, "insurance_case_id": case["id"]})
    assert r.status_code == 409


def test_research_withdrawal_applies_to_past_recordings(client, make_farmer):
    f = make_farmer()
    animal = add_animal(client, f)
    rec = new_recording(client, f, animal["id"], consent_research=True)
    assert rec["consent_research"] is True
    r = client.post("/api/v1/auth/me/consents", headers=f["headers"], json={"purpose": "research_use", "granted": False})
    assert r.status_code == 201
    assert client.get(f"/api/v1/recordings/{rec['id']}", headers=f["headers"]).json()["consent_research"] is False


def test_location_stored_only_with_location_consent(client, make_farmer, jpeg_a):
    f = make_farmer()  # registered without location consent
    animal = add_animal(client, f)
    rec = new_recording(client, f, animal["id"], "identity")
    mid, _ = upload_file(client, f["headers"], rec["id"], jpeg_a, kind="image", mime="image/jpeg",
                         latitude=9.93, longitude=78.12)
    with SessionLocal() as db:
        assert db.get(MediaAsset, uuid.UUID(mid)).latitude is None
    client.post("/api/v1/auth/me/consents", headers=f["headers"], json={"purpose": "location", "granted": True})
    rec2 = new_recording(client, f, animal["id"], "identity")
    mid2, _ = upload_file(client, f["headers"], rec2["id"], jpeg_a, kind="image", mime="image/jpeg",
                          latitude=9.93, longitude=78.12)
    with SessionLocal() as db:
        assert db.get(MediaAsset, uuid.UUID(mid2)).latitude == 9.93
    # withdrawing location consent clears stored capture locations
    client.post("/api/v1/auth/me/consents", headers=f["headers"], json={"purpose": "location", "granted": False})
    with SessionLocal() as db:
        assert db.get(MediaAsset, uuid.UUID(mid2)).latitude is None


def test_only_owner_manages_sharing_and_farm(client, make_farmer, make_staff):
    owner, member = make_farmer("Owner"), make_farmer("Member")
    with SessionLocal() as db:
        db.add(FarmMembership(farm_id=uuid.UUID(owner["farm"]["id"]), user_id=uuid.UUID(member["user"]["id"])))
        db.commit()
    vet = make_staff(Role.vet, OrgKind.veterinary)
    fid = owner["farm"]["id"]
    assert client.get(f"/api/v1/farms/{fid}", headers=member["headers"]).status_code == 200  # member can work
    assert client.post(f"/api/v1/farms/{fid}/grants", headers=member["headers"],
                       json={"organisation_id": str(vet["org_id"]), "can_view_health": True}).status_code == 403
    assert client.patch(f"/api/v1/farms/{fid}", headers=member["headers"], json={"name": "mine"}).status_code == 403
    assert client.post(f"/api/v1/farms/{fid}/grants", headers=owner["headers"],
                       json={"organisation_id": str(vet["org_id"])}).status_code == 201


def test_revoking_twice_keeps_original_time(client, make_farmer, make_staff):
    f = make_farmer()
    vet = make_staff(Role.vet, OrgKind.veterinary)
    g = client.post(f"/api/v1/farms/{f['farm']['id']}/grants", headers=f["headers"],
                    json={"organisation_id": str(vet["org_id"])}).json()
    url = f"/api/v1/farms/{f['farm']['id']}/grants/{g['id']}"
    assert client.delete(url, headers=f["headers"]).status_code == 204
    first = client.get(f"/api/v1/farms/{f['farm']['id']}/grants", headers=f["headers"]).json()[0]["revoked_at"]
    assert client.delete(url, headers=f["headers"]).status_code == 204
    assert client.get(f"/api/v1/farms/{f['farm']['id']}/grants", headers=f["headers"]).json()[0]["revoked_at"] == first


def test_revoked_grant_stops_inflight_staff_upload(client, make_farmer, make_staff, jpeg_a):
    f = make_farmer()
    animal = add_animal(client, f)
    vet = make_staff(Role.vet, OrgKind.veterinary)
    g = client.post(f"/api/v1/farms/{f['farm']['id']}/grants", headers=f["headers"], json={
        "organisation_id": str(vet["org_id"]), "can_view_health": True, "can_view_media": True,
        "can_add_health_records": True}).json()
    hv = login(client, vet["phone"], "staff-pass-1")
    rec = client.post("/api/v1/recordings", headers=hv, json={
        "animal_id": animal["id"], "purpose": "health", "consent_storage": True}).json()
    data = jpeg_a.read_bytes()
    slot = client.post(f"/api/v1/recordings/{rec['id']}/media", headers=hv, json={
        "kind": "image", "mime_type": "image/jpeg", "size_bytes": len(data)}).json()
    client.delete(f"/api/v1/farms/{f['farm']['id']}/grants/{g['id']}", headers=f["headers"])
    assert client.put(f"/api/v1/media/{slot['id']}/chunk?offset=0", headers=hv, content=data).status_code == 404
    assert client.post(f"/api/v1/media/{slot['id']}/complete", headers=hv).status_code == 404


def test_client_ref_reuse_for_other_animal_is_rejected(client, make_farmer):
    f = make_farmer()
    a1, a2 = add_animal(client, f, "A1"), add_animal(client, f, "A2")
    new_recording(client, f, a1["id"], client_ref="draft-1")
    assert new_recording(client, f, a1["id"], client_ref="draft-1")  # same request retried: fine
    r = client.post("/api/v1/recordings", headers=f["headers"], json={
        "animal_id": a2["id"], "purpose": "mobility", "consent_storage": True, "client_ref": "draft-1"})
    assert r.status_code == 409


def test_undecodable_image_with_valid_magic_bytes_is_rejected(client, make_farmer, tmp_path):
    f = make_farmer()
    animal = add_animal(client, f)
    rec = new_recording(client, f, animal["id"], "identity")
    fake = tmp_path / "fake.jpg"
    fake.write_bytes(b"\xff\xd8\xff\xe0" + b"\x00JFIF" + b"garbage" * 500)
    mid, done = upload_file(client, f["headers"], rec["id"], fake, kind="image", mime="image/jpeg")
    # The API only checks magic bytes; decoding happens in the media sandbox during processing.
    assert done.status_code == 200, done.text
    client.post(f"/api/v1/recordings/{rec['id']}/submit", headers=f["headers"])
    out = client.get(f"/api/v1/recordings/{rec['id']}", headers=f["headers"]).json()
    assert out["status"] == "FAILED" and out["status_detail"] == "image_unreadable"
    assert out["jobs"][-1]["attempts"] == 1  # permanent: not retried
    from app.core.db import SessionLocal
    from app.models import MediaAsset

    with SessionLocal() as db:
        a = db.get(MediaAsset, uuid.UUID(mid))
        assert a.upload_status.value == "rejected" and a.rejection_reason == "image_unreadable"
        assert a.deleted_at is not None and a.purged_at is not None  # not evidence: bytes removed


def test_password_change_and_sign_out_everywhere_revoke_tokens(client, make_farmer):
    f = make_farmer()
    old = f["headers"]
    assert client.post("/api/v1/auth/me/password", headers=old, json={
        "current_password": "wrong-password", "new_password": "new-secret-2"}).status_code == 400
    r = client.post("/api/v1/auth/me/password", headers=old, json={
        "current_password": "secret-pass-1", "new_password": "new-secret-2"})
    assert r.status_code == 200
    assert client.get("/api/v1/auth/me", headers=old).status_code == 401  # other sessions signed out
    new = {"Authorization": f"Bearer {r.json()['access_token']}"}
    assert client.get("/api/v1/auth/me", headers=new).status_code == 200
    h2 = login(client, f["phone"], "new-secret-2")
    assert client.post("/api/v1/auth/me/sign-out-everywhere", headers=h2).status_code == 204
    assert client.get("/api/v1/auth/me", headers=h2).status_code == 401
    assert client.get("/api/v1/auth/me", headers=new).status_code == 401


def test_login_limit_per_phone_across_addresses_and_no_entries_for_checks(client, make_farmer):
    from app.api import auth
    from app.core import ratelimit

    f = make_farmer()
    for i in range(auth.MAX_ATTEMPTS_PER_PHONE):  # failures from distinct client addresses
        for k in auth._login_keys(f["phone"], f"10.0.0.{i}"):
            ratelimit.hit(k, auth.WINDOW_S)
    r = client.post("/api/v1/auth/login", json={"phone": f["phone"], "password": "secret-pass-1"})
    assert r.status_code == 429
    before = ratelimit.memory_limiter().size()
    assert not ratelimit.is_limited("never-seen", 1, 60)
    assert ratelimit.memory_limiter().size() == before  # checking never creates entries


def test_erasure_notification_does_not_copy_phone(client, make_farmer, make_staff):
    f = make_farmer()
    admin = make_staff(Role.platform_admin)
    client.post("/api/v1/auth/me/erasure-request", headers=f["headers"])
    ha = login(client, admin["phone"], "staff-pass-1")
    n = [n for n in client.get("/api/v1/notifications", headers=ha).json() if n["title"] == "notif.erasure_request"]
    assert n and f["phone"] not in str(n[0]["params"])


def test_animal_reports_whether_viewer_may_add_health_records(client, make_farmer, make_staff):
    f = make_farmer()
    animal = add_animal(client, f)
    assert client.get(f"/api/v1/animals/{animal['id']}", headers=f["headers"]).json()["viewer_can_add_health"] is True
    _, view_only = _vet(client, make_staff, f, can_view_health=True)
    assert client.get(f"/api/v1/animals/{animal['id']}", headers=view_only).json()["viewer_can_add_health"] is False
    _, writer = _vet(client, make_staff, f, can_view_health=True, can_add_health_records=True)
    assert client.get(f"/api/v1/animals/{animal['id']}", headers=writer).json()["viewer_can_add_health"] is True
