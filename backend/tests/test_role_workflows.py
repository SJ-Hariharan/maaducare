"""Package D role workflow and authorisation regressions."""
import uuid

import pytest
import sqlalchemy as sa

from app.core.db import SessionLocal
from app.core.security import hash_password, sign_media_url
from app.models import EvidenceFlag, Notification, Organisation, ProcessingJob, User
from app.models.enums import FlagSeverity, FlagStatus, FlagType, OrgKind, Role
from tests.conftest import add_animal, grant, login, new_recording, upload_file


def test_vet_view_only_then_write_grant_completes_record_workflow(client, make_farmer, make_staff):
    farmer = make_farmer()
    animal = add_animal(client, farmer)
    vet = make_staff(Role.vet, OrgKind.veterinary)
    grant(farmer["farm"]["id"], vet["org_id"], farmer["user"]["id"], can_view_health=True, can_view_media=True)
    headers = login(client, vet["phone"], "staff-pass-1")
    assert client.get(f"/api/v1/animals/{animal['id']}/observations", headers=headers).status_code == 200
    denied = client.post(f"/api/v1/animals/{animal['id']}/vet-records", headers=headers,
                         json={"visit_date": "2026-12-01", "findings": "Follow-up noted"})
    assert denied.status_code == 404
    # Replacing the grant is how the farmer adds write scope; the prior row remains revoked.
    replaced = client.post(f"/api/v1/farms/{farmer['farm']['id']}/grants", headers=farmer["headers"], json={
        "organisation_id": str(vet["org_id"]), "can_view_health": True,
        "can_add_health_records": True, "can_view_media": True})
    assert replaced.status_code == 201
    saved = client.post(f"/api/v1/animals/{animal['id']}/vet-records", headers=headers,
                        json={"visit_date": "2026-12-01", "findings": "Follow-up noted"})
    assert saved.status_code == 201
    assert len(client.get(f"/api/v1/animals/{animal['id']}/vet-records", headers=headers).json()) == 1


def test_coop_and_insurer_dashboards_only_expose_granted_workflows(client, make_farmer, make_staff):
    farmer = make_farmer()
    animal = add_animal(client, farmer)
    coop = make_staff(Role.coop_admin, OrgKind.cooperative)
    insurer = make_staff(Role.insurer, OrgKind.insurer)
    grant(farmer["farm"]["id"], coop["org_id"], farmer["user"]["id"], can_view_profile=True,
          can_view_health=True)
    grant(farmer["farm"]["id"], insurer["org_id"], farmer["user"]["id"], can_review_insurance=True,
          can_view_media=True)
    ch, ih = login(client, coop["phone"], "staff-pass-1"), login(client, insurer["phone"], "staff-pass-1")
    overview = client.get("/api/v1/institution/overview", headers=ch).json()
    assert overview["farms"] == 1 and "health" in overview["sections"] and "insurance" not in overview["sections"]
    assert client.get(f"/api/v1/animals/{animal['id']}/observations", headers=ih).status_code == 404
    # Profile fields are shared by default; health endpoints remain hidden without health scope.
    assert client.get(f"/api/v1/animals/{animal['id']}", headers=ih).status_code == 200
    assert client.get("/api/v1/institution/overview", headers=ih).json()["sections"] == ["insurance"]


@pytest.fixture
def role_world(client, make_farmer, make_staff, jpeg_a):
    """One rich farmer world shared by the full read-resource authorization matrix."""
    owner = make_farmer("Owner A")
    unrelated = make_farmer("Farmer B")
    animal = add_animal(client, owner, "A-101")
    same_farm_animal = add_animal(client, owner, "A-102")
    other_animal = add_animal(client, unrelated, "B-201")
    ident = client.post(f"/api/v1/animals/{animal['id']}/identifiers", headers=owner["headers"],
                        json={"kind": "ear_tag", "value": "TAG-A101"}).json()
    assert client.post(f"/api/v1/animals/{animal['id']}/policies", headers=owner["headers"], json={
        "insurer_name": "Example Cover", "policy_number": "POL-101"}).status_code == 201
    observation = client.post(f"/api/v1/animals/{animal['id']}/observations", headers=owner["headers"],
                              json={"gait": "limping", "notes": "Reported by farmer"}).json()
    vet_record = client.post(f"/api/v1/animals/{animal['id']}/vet-records", headers=owner["headers"],
                             json={"visit_date": "2026-12-01", "findings": "Recorded follow-up"}).json()
    case = client.post("/api/v1/insurance/cases", headers=owner["headers"], json={
        "animal_id": animal["id"], "case_type": "enrolment", "description": "Matrix case"}).json()
    rec = new_recording(client, owner, animal["id"], purpose="health", observation_id=observation["id"])
    media_id, done = upload_file(client, owner["headers"], rec["id"], jpeg_a, kind="image", mime="image/jpeg",
                                 evidence_role="registration_photo")
    assert done.status_code == 200
    assert client.post(f"/api/v1/recordings/{rec['id']}/submit", headers=owner["headers"]).status_code == 200
    assert client.post(f"/api/v1/insurance/cases/{case['id']}/evidence", headers=owner["headers"], json={
        "media_asset_id": media_id, "role": "registration_photo"}).status_code == 201
    second_case = client.post("/api/v1/insurance/cases", headers=owner["headers"], json={
        "animal_id": animal["id"], "case_type": "enrolment", "description": "Second matrix case"}).json()
    assert client.post(f"/api/v1/insurance/cases/{second_case['id']}/evidence", headers=owner["headers"], json={
        "media_asset_id": media_id, "role": "registration_photo"}).status_code == 201

    v1 = make_staff(Role.vet, OrgKind.veterinary)
    v2 = make_staff(Role.vet, OrgKind.veterinary)
    i1 = make_staff(Role.insurer, OrgKind.insurer)
    i2 = make_staff(Role.insurer, OrgKind.insurer)
    c1 = make_staff(Role.coop_admin, OrgKind.cooperative)
    c2 = make_staff(Role.coop_admin, OrgKind.cooperative)
    revoked = make_staff(Role.vet, OrgKind.veterinary)
    admin = make_staff(Role.platform_admin)
    grant(owner["farm"]["id"], v1["org_id"], owner["user"]["id"], can_view_profile=True,
          can_view_health=True, can_view_media=True)
    grant(owner["farm"]["id"], v2["org_id"], owner["user"]["id"], can_view_profile=True,
          can_view_health=True, can_add_health_records=True, can_view_media=True)
    grant(owner["farm"]["id"], i1["org_id"], owner["user"]["id"], can_view_profile=True,
          can_review_insurance=True, can_view_media=True)
    grant(owner["farm"]["id"], c1["org_id"], owner["user"]["id"], can_view_profile=True, can_view_health=True)
    grant(owner["farm"]["id"], revoked["org_id"], owner["user"]["id"], can_view_profile=True,
          can_view_health=True, can_view_media=True)
    revoked_url_before = sign_media_url(uuid.UUID(media_id), uuid.UUID(str(revoked["id"])))
    g = client.get(f"/api/v1/farms/{owner['farm']['id']}/grants", headers=owner["headers"]).json()
    revoked_grant = next(x for x in g if x["organisation"]["id"] == str(revoked["org_id"]))
    assert client.delete(f"/api/v1/farms/{owner['farm']['id']}/grants/{revoked_grant['id']}",
                         headers=owner["headers"]).status_code == 204
    actors = {
        "owner": (owner["user"]["id"], owner["headers"]),
        "other_farmer": (unrelated["user"]["id"], unrelated["headers"]),
    }
    for key, account in (("vet_view", v1), ("vet_write", v2), ("vet_other_org", make_staff(Role.vet, OrgKind.veterinary)),
                         ("insurer", i1), ("insurer_other_org", i2), ("coop", c1),
                         ("coop_other_org", c2), ("revoked_vet", revoked), ("admin", admin)):
        actors[key] = (str(account["id"]), login(client, account["phone"], "staff-pass-1"))
    with SessionLocal() as db:
        flag = EvidenceFlag(flag_type=FlagType.exact_duplicate, severity=FlagSeverity.info,
                            status=FlagStatus.open, farm_id=uuid.UUID(owner["farm"]["id"]),
                            animal_id=uuid.UUID(animal["id"]), case_id=uuid.UUID(case["id"]),
                            media_asset_id=uuid.UUID(media_id), explanation="Possible duplicate for review.",
                            details={})
        db.add(flag)
        notification = Notification(user_id=uuid.UUID(owner["user"]["id"]), kind="staff_workflow",
                                    title="test.notification", params={}, link="/notifications")
        db.add(notification)
        db.commit()
        flag_id = str(flag.id)
        notification_id = str(notification.id)
        job_id = str(db.execute(sa.select(ProcessingJob.id)
                                .where(ProcessingJob.recording_id == uuid.UUID(rec["id"]))).scalar_one())
    request_row = client.post("/api/v1/privacy/requests", headers=owner["headers"], json={"kind": "correction"}).json()
    admin_headers = login(client, admin["phone"], "staff-pass-1")
    hold = client.post("/api/v1/admin/legal-holds", headers=admin_headers, json={
        "scope": "user", "scope_id": owner["user"]["id"], "reason": "Test workflow retention"}).json()
    return {"owner": owner, "unrelated": unrelated, "animal": animal, "ident": ident,
            "other_animal": other_animal,
            "same_farm_animal": same_farm_animal,
            "observation": observation, "vet_record": vet_record, "case": case, "second_case": second_case,
            "recording": rec, "media_id": media_id, "flag_id": flag_id, "job_id": job_id, "actors": actors,
            "farm_id": owner["farm"]["id"], "grant_id": revoked_grant["id"],
            "request_id": request_row["id"], "hold_id": hold["id"],
            "notification_id": notification_id, "revoked_media_url": revoked_url_before}


READ_RESOURCES = {
    "farm": ("/farms/{farm_id}", "profile"),
    "farm_animals": ("/farms/{farm_id}/animals", "profile"),
    "animal": ("/animals/{animal_id}", "profile"),
    "policies": ("/animals/{animal_id}/policies", "insurance"),
    "observations": ("/animals/{animal_id}/observations", "health"),
    "observation": ("/observations/{obs_id}", "health"),
    "vet_records": ("/animals/{animal_id}/vet-records", "health"),
    "bcs": ("/animals/{animal_id}/bcs", "health"),
    "timeline": ("/animals/{animal_id}/timeline", "profile"),
    "health_export": ("/animals/{animal_id}/export", "health"),
    "recording": ("/recordings/{rec_id}", "media"),
    "upload_status": ("/media/{asset_id}/upload", "uploaded_by"),
    "grants": ("/farms/{farm_id}/grants", "write"),
    "case": ("/insurance/cases/{case_id}", "insurance"),
    "case_report": ("/insurance/cases/{case_id}/report", "insurance"),
}

READ_ACCESS = {
    "farm": {"owner", "vet_view", "vet_write", "insurer", "coop", "admin"},
    "farm_animals": {"owner", "vet_view", "vet_write", "insurer", "coop", "admin"},
    "animal": {"owner", "vet_view", "vet_write", "insurer", "coop", "admin"},
    "policies": {"owner", "insurer", "admin"},
    "observations": {"owner", "vet_view", "vet_write", "coop", "admin"},
    "observation": {"owner", "vet_view", "vet_write", "coop", "admin"},
    "vet_records": {"owner", "vet_view", "vet_write", "coop", "admin"},
    "bcs": {"owner", "vet_view", "vet_write", "coop", "admin"},
    "timeline": {"owner", "vet_view", "vet_write", "insurer", "coop", "admin"},
    "health_export": {"owner", "vet_view", "vet_write", "coop", "admin"},
    "recording": {"owner", "vet_view", "vet_write", "admin"},
    "upload_status": {"owner"},
    "case": {"owner", "insurer", "admin"},
    "case_report": {"owner", "insurer", "admin"},
    "grants": {"owner"},
}


def test_authorisation_read_matrix(role_world, client):
    world = role_world
    paths = {
        "farm": f"/api/v1/farms/{world['farm_id']}",
        "farm_animals": f"/api/v1/farms/{world['farm_id']}/animals",
        "animal": f"/api/v1/animals/{world['animal']['id']}",
        "policies": f"/api/v1/animals/{world['animal']['id']}/policies",
        "observations": f"/api/v1/animals/{world['animal']['id']}/observations",
        "observation": f"/api/v1/observations/{world['observation']['id']}",
        "vet_records": f"/api/v1/animals/{world['animal']['id']}/vet-records",
        "bcs": f"/api/v1/animals/{world['animal']['id']}/bcs",
        "timeline": f"/api/v1/animals/{world['animal']['id']}/timeline",
        "health_export": f"/api/v1/animals/{world['animal']['id']}/export",
        "recording": f"/api/v1/recordings/{world['recording']['id']}",
        "upload_status": f"/api/v1/media/{world['media_id']}/upload",
        "grants": f"/api/v1/farms/{world['farm_id']}/grants",
        "case": f"/api/v1/insurance/cases/{world['case']['id']}",
        "case_report": f"/api/v1/insurance/cases/{world['case']['id']}/report",
        "grants": f"/api/v1/farms/{world['farm_id']}/grants",
    }
    table = [(actor, resource, 200 if actor in READ_ACCESS[resource] else 404)
             for actor in world["actors"] for resource in READ_RESOURCES]
    assert len(table) >= 60
    for actor, resource, expected in table:
        response = client.get(paths[resource], headers=world["actors"][actor][1])
        assert response.status_code == expected, (
            f"{actor} GET {resource}: expected {expected}, got {response.status_code}: {response.text[:120]}"
        )
    insurer_recording = client.get(f"/api/v1/recordings?animal_id={world['animal']['id']}",
                                   headers=world["actors"]["insurer"][1])
    assert insurer_recording.status_code == 200 and insurer_recording.json() == []
    for actor, (_, headers) in world["actors"].items():
        assert client.get("/api/v1/evidence-flags", headers=headers).status_code == 200, actor
        assert client.get("/api/v1/notifications", headers=headers).status_code == 200, actor
        assert client.get("/api/v1/notifications/unread-count", headers=headers).status_code == 200, actor
        own_requests = client.get("/api/v1/privacy/requests", headers=headers)
        assert own_requests.status_code == 200, actor
        if actor == "owner":
            assert any(r["id"] == world["request_id"] for r in own_requests.json())
        else:
            assert all(r["user_id"] != world["owner"]["user"]["id"] for r in own_requests.json())
    assert client.get("/api/v1/admin/audit", headers=world["actors"]["admin"][1]).status_code == 200
    assert client.get("/api/v1/admin/audit", headers=world["actors"]["coop"][1]).status_code == 200
    assert client.get("/api/v1/admin/privacy/requests", headers=world["actors"]["admin"][1]).status_code == 200
    assert client.get("/api/v1/admin/jobs", headers=world["actors"]["admin"][1]).status_code == 200
    notif_read = client.post(f"/api/v1/notifications/{world['notification_id']}/read",
                             headers=world["actors"]["owner"][1])
    assert notif_read.status_code == 204
    assert client.post(f"/api/v1/notifications/{world['notification_id']}/read",
                       headers=world["actors"]["other_farmer"][1]).status_code == 404
    # Signed links are personalized to each user and re-authorized at fetch time.
    for actor, (user_id, _) in world["actors"].items():
        url = sign_media_url(uuid.UUID(world["media_id"]), uuid.UUID(user_id))
        expected = 200 if actor in {"owner", "vet_view", "vet_write", "insurer", "admin"} else 404
        response = client.get(url)
        assert response.status_code == expected, f"{actor} signed media: expected {expected}, got {response.status_code}"


def test_revocation_blocks_next_resource_requests_and_previously_signed_media(role_world, client):
    world = role_world
    headers = world["actors"]["revoked_vet"][1]
    paths = [
        ("get", f"/api/v1/farms/{world['farm_id']}", None),
        ("get", f"/api/v1/animals/{world['animal']['id']}", None),
        ("get", f"/api/v1/observations/{world['observation']['id']}", None),
        ("get", f"/api/v1/animals/{world['animal']['id']}/vet-records", None),
        ("get", f"/api/v1/animals/{world['animal']['id']}/policies", None),
        ("get", f"/api/v1/recordings/{world['recording']['id']}", None),
        ("get", f"/api/v1/insurance/cases/{world['case']['id']}", None),
        ("patch", f"/api/v1/evidence-flags/{world['flag_id']}", {"status": "acknowledged", "note": "Revoked actor"}),
    ]
    for method, path, body in paths:
        if body is None:
            response = getattr(client, method)(path, headers=headers)
        else:
            response = getattr(client, method)(path, headers=headers, json=body)
        expected = 403 if path.endswith(f"/evidence-flags/{world['flag_id']}") else 404
        assert response.status_code == expected, path
    assert client.get(world["revoked_media_url"]).status_code == 404


def test_evidence_flags_never_change_claim_or_merge_animals(role_world, client):
    world = role_world
    owner = world["owner"]["headers"]
    insurer = world["actors"]["insurer"][1]
    cid, fid = world["case"]["id"], world["flag_id"]
    assert client.get(f"/api/v1/insurance/cases/{cid}", headers=insurer).json()["status"] == "open"
    for status in ("acknowledged", "dismissed"):
        r = client.patch(f"/api/v1/evidence-flags/{fid}", headers=insurer,
                         json={"status": status, "note": f"Human reviewed as {status}"})
        assert r.status_code == 200
        assert client.get(f"/api/v1/insurance/cases/{cid}", headers=insurer).json()["status"] == "open"
    animal_ids = {a["id"] for a in client.get("/api/v1/animals", headers=owner).json()}
    assert {world["animal"]["id"], world["same_farm_animal"]["id"]} <= animal_ids
    denied = client.post(f"/api/v1/insurance/cases/{cid}/actions", headers=insurer,
                         json={"kind": "decision", "decision": "not_verified"})
    assert denied.status_code == 422
    assert client.get(f"/api/v1/insurance/cases/{cid}", headers=insurer).json()["status"] == "open"
    decided = client.post(f"/api/v1/insurance/cases/{cid}/actions", headers=insurer,
                          json={"kind": "decision", "decision": "not_verified", "note": "Human review found evidence insufficient"})
    assert decided.status_code == 201
    assert client.get(f"/api/v1/insurance/cases/{cid}", headers=insurer).json()["status"] == "not_verified"


def test_staff_growing_lists_support_offset_pagination(role_world, client):
    world = role_world
    insurer = world["actors"]["insurer"][1]
    admin = world["actors"]["admin"][1]
    cases = client.get("/api/v1/insurance/cases?limit=1&offset=1", headers=insurer)
    assert cases.status_code == 200 and len(cases.json()) == 1
    flags = client.get("/api/v1/evidence-flags?limit=1&offset=1", headers=insurer)
    assert flags.status_code == 200
    jobs = client.get("/api/v1/admin/jobs?status=succeeded&limit=1&offset=0", headers=admin)
    assert jobs.status_code == 200 and len(jobs.json()) == 1
    audit = client.get("/api/v1/admin/audit?limit=1&offset=1", headers=admin)
    assert audit.status_code == 200 and len(audit.json()) == 1
    privacy = client.get("/api/v1/admin/privacy/requests?limit=1&offset=1", headers=admin)
    assert privacy.status_code == 200 and privacy.json() == []


# Explicit route manifest: method + router path for every id-bearing endpoint in these routers.
ID_ROUTE_COVERAGE = {
    ("GET", "/farms/{farm_id}/animals"), ("POST", "/farms/{farm_id}/animals"),
    ("GET", "/animals/{animal_id}"), ("PATCH", "/animals/{animal_id}"),
    ("POST", "/animals/{animal_id}/status"), ("POST", "/animals/{animal_id}/identifiers"),
    ("POST", "/animals/{animal_id}/identifiers/{ident_id}/verify"),
    ("GET", "/animals/{animal_id}/policies"), ("POST", "/animals/{animal_id}/policies"),
    ("POST", "/animals/{animal_id}/observations"), ("GET", "/animals/{animal_id}/observations"),
    ("GET", "/observations/{obs_id}"), ("POST", "/animals/{animal_id}/vet-records"),
    ("GET", "/animals/{animal_id}/vet-records"), ("POST", "/animals/{animal_id}/bcs"),
    ("GET", "/animals/{animal_id}/bcs"), ("GET", "/animals/{animal_id}/timeline"),
    ("GET", "/animals/{animal_id}/export"),
    ("GET", "/farms/{farm_id}"), ("PATCH", "/farms/{farm_id}"),
    ("GET", "/farms/{farm_id}/grants"), ("POST", "/farms/{farm_id}/grants"),
    ("DELETE", "/farms/{farm_id}/grants/{grant_id}"),
    ("GET", "/recordings/{rec_id}"), ("POST", "/recordings/{rec_id}/media"),
    ("GET", "/media/{asset_id}/upload"), ("PUT", "/media/{asset_id}/chunk"),
    ("POST", "/media/{asset_id}/complete"), ("POST", "/recordings/{rec_id}/submit"),
    ("POST", "/recordings/{rec_id}/retry"),
    ("DELETE", "/media/{asset_id}"), ("GET", "/media/{asset_id}/content"),
    ("POST", "/admin/jobs/{job_id}/requeue"),
    ("GET", "/insurance/cases/{case_id}"), ("POST", "/insurance/cases/{case_id}/evidence"),
    ("POST", "/insurance/cases/{case_id}/actions"), ("PATCH", "/evidence-flags/{flag_id}"),
    ("GET", "/insurance/cases/{case_id}/report"),
    ("PATCH", "/admin/privacy/requests/{req_id}"), ("POST", "/admin/privacy/requests/{req_id}/erase"),
    ("POST", "/admin/legal-holds/{hold_id}/release"), ("POST", "/notifications/{nid}/read"),
}

def test_every_id_route_has_an_authorisation_case():
    from app.main import app

    routed = set()
    for outer in app.routes:
        included = getattr(outer, "original_router", None)
        prefix = getattr(getattr(outer, "include_context", None), "prefix", "")
        routes = included.routes if included is not None else [outer]
        for route in routes:
            path = prefix + getattr(route, "path", "")
            methods = getattr(route, "methods", set())
            module = getattr(getattr(route, "endpoint", None), "__module__", "").rsplit(".", 1)[-1]
            if module in {"animals", "farms", "recordings", "media", "institution", "insurance", "privacy", "notifications"} and "{" in path:
                routed.update((method, path.removeprefix("/api/v1")) for method in methods)
    missing, stale = routed - ID_ROUTE_COVERAGE, ID_ROUTE_COVERAGE - routed
    assert not missing and not stale, f"id route manifest mismatch; missing={sorted(missing)}, stale={sorted(stale)}"
    read_paths = {("GET", path) for path, _ in READ_RESOURCES.values()}
    assert read_paths <= ID_ROUTE_COVERAGE


def test_route_id_matrix_covers_every_endpoint_method(role_world, client):
    world = role_world
    other = world["actors"]["other_farmer"][1]
    values = {
        "farm_id": world["farm_id"], "animal_id": world["animal"]["id"],
        "ident_id": world["ident"]["id"], "obs_id": world["observation"]["id"],
        "rec_id": world["recording"]["id"], "asset_id": world["media_id"],
        "job_id": world["job_id"], "case_id": world["case"]["id"],
        "flag_id": world["flag_id"], "req_id": world["request_id"],
        "hold_id": world["hold_id"], "nid": world["notification_id"],
        "grant_id": world["grant_id"],
    }
    reqs = {
        ("PATCH", "/animals/{animal_id}"): {"name": "unrelated"},
        ("POST", "/animals/{animal_id}/status"): {"status": "active", "event_date": "2026-12-01"},
        ("POST", "/animals/{animal_id}/identifiers"): {"kind": "ear_tag", "value": "UNRELATED"},
        ("POST", "/animals/{animal_id}/policies"): {"insurer_name": "X", "policy_number": "X"},
        ("POST", "/animals/{animal_id}/observations"): {"gait": "normal"},
        ("POST", "/animals/{animal_id}/vet-records"): {"visit_date": "2026-12-01", "findings": "x"},
        ("POST", "/animals/{animal_id}/bcs"): {"score": 3, "assessed_on": "2026-12-01"},
        ("PATCH", "/farms/{farm_id}"): {"name": "unrelated"},
        ("POST", "/farms/{farm_id}/animals"): {"local_id": "OTHER", "species": "cattle"},
        ("POST", "/farms/{farm_id}/grants"): {"organisation_id": str(uuid.uuid4())},
        ("POST", "/recordings/{rec_id}/media"): {"kind": "image", "mime_type": "image/jpeg", "size_bytes": 100},
        ("POST", "/insurance/cases/{case_id}/evidence"): {"media_asset_id": str(uuid.uuid4()), "role": "registration_photo"},
        ("POST", "/insurance/cases/{case_id}/actions"): {"kind": "comment", "note": "not authorised"},
        ("PATCH", "/evidence-flags/{flag_id}"): {"status": "acknowledged", "note": "not authorised"},
        ("PATCH", "/admin/privacy/requests/{req_id}"): {"status": "in_progress"},
        ("POST", "/admin/privacy/requests/{req_id}/erase"): {"confirm": "ERASE"},
    }
    deliberate_403 = {
        ("POST", "/animals/{animal_id}/identifiers/{ident_id}/verify"),
        ("POST", "/admin/jobs/{job_id}/requeue"),
        ("POST", "/insurance/cases/{case_id}/actions"),
        ("PATCH", "/evidence-flags/{flag_id}"),
        ("PATCH", "/admin/privacy/requests/{req_id}"),
        ("POST", "/admin/privacy/requests/{req_id}/erase"),
        ("POST", "/admin/legal-holds/{hold_id}/release"),
    }
    table = [("other_farmer", method, path, 403 if (method, path) in deliberate_403 else 404)
             for method, path in sorted(ID_ROUTE_COVERAGE)]
    assert len(table) == len(ID_ROUTE_COVERAGE)
    for _actor, method, template, expected in table:
        path = "/api/v1" + template.format(**values)
        if template == "/media/{asset_id}/content":
            path = sign_media_url(uuid.UUID(world["media_id"]), uuid.UUID(world["actors"]["other_farmer"][0]))
        body = reqs.get((method, template))
        if method == "GET":
            response = client.get(path, headers=other)
        elif method == "DELETE":
            response = client.delete(path, headers=other)
        elif method == "PUT":
            response = client.put(path + "?offset=0", headers=other, content=b"x")
        elif method == "PATCH":
            response = client.patch(path, headers=other, json=body or {})
        elif method == "POST":
            if template.endswith("/verify"):
                response = client.post(path + "?verified=true", headers=other)
            else:
                response = client.post(path, headers=other, json=body or {})
        else:
            raise AssertionError(f"Unhandled route method {method}")
        assert response.status_code == expected, f"other_farmer {method} {template}: {response.status_code} {response.text[:120]}"



def test_open_flag_count_only_for_owner_and_insurance_scope(role_world, client):
    """Evidence flags are insurance-review data: a vet or co-op seeing the animal must not learn it has open flags."""
    world = role_world
    path = f"/api/v1/animals/{world['animal']['id']}"
    counts = {actor: client.get(path, headers=world["actors"][actor][1]).json()["open_flag_count"]
              for actor in ("owner", "insurer", "admin", "vet_view", "vet_write", "coop")}
    assert counts["owner"] >= 1 and counts["insurer"] >= 1 and counts["admin"] >= 1, counts
    assert counts["vet_view"] == counts["vet_write"] == counts["coop"] == 0, counts
