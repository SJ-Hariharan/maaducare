"""Acceptance test 9 and related authorisation checks."""
from app.models.enums import OrgKind, Role
from tests.conftest import add_animal, grant, login, new_recording, upload_file


def test_9_farmer_cannot_access_other_farmers_records(client, make_farmer, jpeg_a):
    a = make_farmer("Farmer A")
    b = make_farmer("Farmer B")
    animal = add_animal(client, a)
    rec = new_recording(client, a, animal["id"], "identity")
    mid, _ = upload_file(client, a["headers"], rec["id"], jpeg_a, kind="image", mime="image/jpeg")
    obs = client.post(f"/api/v1/animals/{animal['id']}/observations", headers=a["headers"], json={"gait": "limping"}).json()
    hb = b["headers"]
    for url in (f"/api/v1/farms/{a['farm']['id']}", f"/api/v1/farms/{a['farm']['id']}/animals",
                f"/api/v1/animals/{animal['id']}", f"/api/v1/animals/{animal['id']}/timeline",
                f"/api/v1/animals/{animal['id']}/observations", f"/api/v1/observations/{obs['id']}",
                f"/api/v1/recordings/{rec['id']}", f"/api/v1/media/{mid}/upload",
                f"/api/v1/animals/{animal['id']}/export", f"/api/v1/farms/{a['farm']['id']}/environment"):
        assert client.get(url, headers=hb).status_code == 404, url
    # writes
    assert client.post(f"/api/v1/farms/{a['farm']['id']}/animals", headers=hb,
                       json={"local_id": "X", "species": "cattle"}).status_code == 404
    assert client.post("/api/v1/recordings", headers=hb, json={
        "animal_id": animal["id"], "purpose": "health", "consent_storage": True}).status_code == 404
    assert client.patch(f"/api/v1/animals/{animal['id']}", headers=hb, json={"name": "stolen"}).status_code == 404
    assert client.delete(f"/api/v1/media/{mid}", headers=hb).status_code == 404
    # list endpoints only return own data
    assert client.get("/api/v1/recordings", headers=hb).json() == []
    assert client.get("/api/v1/animals", headers=hb).json() == []


def test_unauthenticated_and_bad_token(client):
    assert client.get("/api/v1/farms").status_code == 401
    assert client.get("/api/v1/farms", headers={"Authorization": "Bearer nope"}).status_code == 401


def test_signed_media_url_tamper_and_cross_user(client, make_farmer, jpeg_a):
    a = make_farmer("Farmer A")
    b = make_farmer("Farmer B")
    animal = add_animal(client, a)
    rec = new_recording(client, a, animal["id"], "identity")
    _, done = upload_file(client, a["headers"], rec["id"], jpeg_a, kind="image", mime="image/jpeg")
    url = done.json()["url"]
    assert client.get(url).status_code == 200
    assert client.get(url.replace("v=original", "v=thumb")).status_code == 403  # signature covers variant
    assert client.get(url[:-4] + "0000").status_code == 403
    b_id = b["user"]["id"]
    forged = url.replace(f"u={a['user']['id']}", f"u={b_id}")
    assert client.get(forged).status_code == 403


def test_institutional_scopes_differ_and_need_grants(client, make_farmer, make_staff, jpeg_a):
    f = make_farmer()
    animal = add_animal(client, f)
    client.post(f"/api/v1/animals/{animal['id']}/observations", headers=f["headers"], json={"gait": "limping"})
    vet = make_staff(Role.vet, OrgKind.veterinary)
    ins = make_staff(Role.insurer, OrgKind.insurer)
    hv = login(client, vet["phone"], "staff-pass-1")
    hi = login(client, ins["phone"], "staff-pass-1")
    # No grant -> nothing visible
    assert client.get(f"/api/v1/animals/{animal['id']}", headers=hv).status_code == 404
    assert client.get("/api/v1/farms", headers=hi).json() == []
    # Farmer grants: vet gets health, insurer gets insurance review (both via API for the vet)
    r = client.post(f"/api/v1/farms/{f['farm']['id']}/grants", headers=f["headers"], json={
        "organisation_id": str(vet["org_id"]), "can_view_health": True, "can_view_media": True})
    assert r.status_code == 201
    grant(f["farm"]["id"], ins["org_id"], f["user"]["id"], can_review_insurance=True, can_view_media=True,
          can_view_health=True)
    assert client.get(f"/api/v1/animals/{animal['id']}/observations", headers=hv).status_code == 200
    # Insurer role ceiling excludes health even though the grant flag is set
    assert client.get(f"/api/v1/animals/{animal['id']}/observations", headers=hi).status_code == 404
    assert client.get(f"/api/v1/animals/{animal['id']}", headers=hi).json()["latest_triage_level"] is None
    # Institutional users cannot create farmer data
    assert client.post(f"/api/v1/farms/{f['farm']['id']}/animals", headers=hv,
                       json={"local_id": "V", "species": "cattle"}).status_code == 404
    # Revocation takes effect immediately
    gid = r.json()["id"]
    assert client.delete(f"/api/v1/farms/{f['farm']['id']}/grants/{gid}", headers=f["headers"]).status_code == 204
    assert client.get(f"/api/v1/animals/{animal['id']}", headers=hv).status_code == 404


def test_spoofed_file_type_rejected(client, make_farmer, tmp_path):
    f = make_farmer()
    a = add_animal(client, f)
    rec = new_recording(client, f, a["id"], "health")
    fake = tmp_path / "evil.mp4"
    fake.write_bytes(b"#!/bin/sh\necho pwned\n" * 50)
    _, done = upload_file(client, f["headers"], rec["id"], fake)
    assert done.status_code == 422 and "unrecognised_file_type" in done.text


def test_oversize_declared_upload_rejected(client, make_farmer):
    f = make_farmer()
    a = add_animal(client, f)
    rec = new_recording(client, f, a["id"], "health")
    r = client.post(f"/api/v1/recordings/{rec['id']}/media", headers=f["headers"],
                    json={"kind": "video", "mime_type": "video/mp4", "size_bytes": 500 * 1024 * 1024})
    assert r.status_code == 413


def test_login_rate_limit(client, make_farmer):
    f = make_farmer()
    codes = [client.post("/api/v1/auth/login", json={"phone": f["phone"], "password": "wrong-pass"}).status_code
             for _ in range(10)]
    assert codes[:8] == [401] * 8 and codes[-1] == 429


def test_concurrent_duplicate_registration_is_409_not_500(client, monkeypatch):
    """Two registrations for one phone can both pass the existence check; the unique index must give a 409."""
    from sqlalchemy.orm import Session as OrmSession

    from tests.conftest import _phone

    phone = _phone()
    body = {"phone": phone, "full_name": "Race One", "password": "secret-pass-1", "consent_data_storage": True}
    assert client.post("/api/v1/auth/register", json=body).status_code == 201

    real_execute = OrmSession.execute

    class _NoRow:
        def first(self):
            return None

    def blind_phone_check(self, stmt, *a, **kw):  # the second request "loses" the race: its check sees no row
        if getattr(stmt, "is_select", False) and "users.phone" in str(stmt):
            return _NoRow()
        return real_execute(self, stmt, *a, **kw)

    monkeypatch.setattr(OrmSession, "execute", blind_phone_check)
    r = client.post("/api/v1/auth/register", json={**body, "full_name": "Race Two"})
    assert r.status_code == 409, r.text
    assert r.json()["detail"] == "phone_already_registered"
