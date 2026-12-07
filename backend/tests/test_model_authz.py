"""Independent adversarial HTTP checks for model evidence authorization and privacy."""
import json
import uuid
from datetime import datetime, timezone

import sqlalchemy as sa

from app.core.db import SessionLocal
from app.models import (Animal, AuditEvent, FarmAccessGrant, IdentityQuery, InsuranceCase,
                        ModelCorrection, ModelRun, ModelVersion, MuzzleTemplate, OwnershipEvent,
                        ProcessingJob, RecordingSession, User)
from app.models.enums import JobStatus, MediaKind, OrgKind, RecordingPurpose, Role
from tests.conftest import add_animal, grant, login, new_recording, upload_file


def _seed_run(client, farmer, animal, photo, *, purpose="identity", case_id=None, embedding=None):
    """Create ordinary recording/media through HTTP, then deterministic model rows through the ORM."""
    rec = new_recording(client, farmer, animal["id"], purpose, identity_mode="query" if purpose == "identity" else None,
                       insurance_case_id=case_id)
    asset_id, done = upload_file(client, farmer["headers"], rec["id"], photo, kind="image")
    assert done.status_code == 200
    with SessionLocal() as db:
        r = db.get(RecordingSession, uuid.UUID(rec["id"]))
        job = ProcessingJob(recording_id=r.id, kind="process_recording", status=JobStatus.succeeded)
        ver = ModelVersion(name="authz-fixture", version="1", sha256=uuid.uuid4().hex * 2, status="active")
        db.add_all([job, ver]); db.flush()
        output = ({"embedding": embedding or [1.0, 0.0], "dim": 2} if purpose == "identity"
                  else {"bcs": 3.5} if purpose == "body_condition" else {"category": "possible_concern"})
        run = ModelRun(recording_id=r.id, media_asset_id=uuid.UUID(asset_id), job_id=job.id,
                       model_version_id=ver.id, task="muzzle_embed" if purpose == "identity" else
                       "bcs" if purpose == "body_condition" else "lameness", status="ok",
                       quality={"decision": "accepted", "checks": []}, output=output,
                       uncertainty={"interval_80": [2.5, 4.0]})
        db.add(run); db.flush()
        if purpose == "identity":
            q = IdentityQuery(run_id=run.id, status="candidates", candidates=[], gallery_scope={},
                              thresholds={"accept": .9, "review": .5}, decision="undecided")
            db.add(q)
        db.commit()
        return {"recording_id": rec["id"], "asset_id": asset_id, "run_id": str(run.id),
                "query_id": str(q.id) if purpose == "identity" else None}


def _contains_embedding(obj):
    if isinstance(obj, dict):
        return any(k.lower() == "embedding" or _contains_embedding(v) for k, v in obj.items())
    if isinstance(obj, list):
        return any(_contains_embedding(v) for v in obj)
    return False


def test_model_reads_templates_and_query_decision_are_private_and_scoped(client, make_farmer, jpeg_a):
    owner, stranger = make_farmer("Owner"), make_farmer("Stranger")
    animal = add_animal(client, owner)
    foreign_animal = add_animal(client, stranger)
    run = _seed_run(client, owner, animal, jpeg_a)
    with SessionLocal() as db:
        row = db.get(ModelRun, uuid.UUID(run["run_id"]))
        query = db.get(IdentityQuery, uuid.UUID(run["query_id"]))
        query.candidates = [{"animal_id": foreign_animal["id"], "animal_label": "private",
                             "farm_id": stranger["farm"]["id"], "similarity": .99,
                             "band": "above_review_threshold", "reference_media": []}]
        template = MuzzleTemplate(animal_id=uuid.UUID(animal["id"]), media_asset_id=uuid.UUID(run["asset_id"]),
                                  embedding=[.3, .4], quality={"quality_score": .8})
        db.add(template); db.commit(); template_id = str(template.id)
    for endpoint in (f"/api/v1/recordings/{run['recording_id']}/model-runs",
                     f"/api/v1/animals/{animal['id']}/model-runs",
                     f"/api/v1/animals/{animal['id']}/muzzle-templates"):
        response = client.get(endpoint, headers=owner["headers"])
        assert response.status_code == 200, response.text
        assert not _contains_embedding(response.json())
    assert client.get(f"/api/v1/recordings/{run['recording_id']}/model-runs",
                      headers=stranger["headers"]).status_code == 404
    for path in (f"/api/v1/animals/{animal['id']}/model-runs",
                 f"/api/v1/animals/{animal['id']}/muzzle-templates"):
        assert client.get(path, headers=stranger["headers"]).status_code == 404
    denied = client.get(f"/api/v1/animals/{animal['id']}/muzzle-templates", headers=stranger["headers"])
    assert denied.status_code == 404
    detail = client.get(f"/api/v1/recordings/{run['recording_id']}/model-runs", headers=owner["headers"]).json()[0]
    assert detail["output"].get("embedding") is None
    assert detail["identity"]["candidates"] == []
    # A decision may only name a candidate that was offered; an arbitrary animal id is refused.
    assert client.post(f"/api/v1/identity-queries/{run['query_id']}/decision", headers=owner["headers"],
                       json={"decision": "confirmed", "candidate_animal_id": animal["id"], "note": "x"}).status_code == 422
    decision = client.post(f"/api/v1/identity-queries/{run['query_id']}/decision", headers=owner["headers"],
                           json={"decision": "rejected", "candidate_animal_id": foreign_animal["id"], "note": "human review"})
    assert decision.status_code == 200, decision.text
    assert not _contains_embedding(decision.json())
    assert client.post(f"/api/v1/identity-queries/{run['query_id']}/decision", headers=stranger["headers"],
                       json={"decision": "rejected"}).status_code == 404
    with SessionLocal() as db:
        assert db.scalar(sa.select(sa.func.count(OwnershipEvent.id)).where(
            OwnershipEvent.animal_id == uuid.UUID(animal["id"]))) == 1
        assert db.scalar(sa.select(sa.func.count(AuditEvent.seq)).where(AuditEvent.action == "identity_query.decision")) == 1
    assert client.delete(f"/api/v1/muzzle-templates/{template_id}", headers=owner["headers"]).status_code == 204
    assert client.delete(f"/api/v1/muzzle-templates/{template_id}", headers=stranger["headers"]).status_code == 404


def test_changed_account_revokes_existing_token_and_wrong_recording_is_hidden(client, make_farmer, jpeg_a):
    owner, stranger = make_farmer("Owner"), make_farmer("Stranger")
    animal = add_animal(client, owner)
    record = _seed_run(client, owner, animal, jpeg_a)
    assert client.get(f"/api/v1/recordings/{record['recording_id']}/model-runs", headers=stranger["headers"]).status_code == 404
    assert client.get(f"/api/v1/animals/{animal['id']}/model-runs", headers=stranger["headers"]).status_code == 404
    with SessionLocal() as db:
        user = db.get(User, uuid.UUID(owner["user"]["id"])); user.token_version += 1; db.commit()
    assert client.get(f"/api/v1/recordings/{record['recording_id']}/model-runs", headers=owner["headers"]).status_code == 401


def test_health_write_required_corrections_validate_and_audit(client, make_farmer, make_staff, jpeg_a):
    farmer = make_farmer(); animal = add_animal(client, farmer)
    record = _seed_run(client, farmer, animal, jpeg_a, purpose="body_condition")
    vet = make_staff(Role.vet, OrgKind.veterinary)
    grant(farmer["farm"]["id"], vet["org_id"], farmer["user"]["id"], can_view_health=True)
    vh = login(client, vet["phone"], "staff-pass-1")
    endpoint = f"/api/v1/model-runs/{record['run_id']}/corrections"
    assert client.post(endpoint, headers=vh, json={"value": 3.25, "note": "check"}).status_code in (403, 404)
    with SessionLocal() as db:
        g = db.execute(sa.select(FarmAccessGrant).where(FarmAccessGrant.organisation_id == vet["org_id"])).scalar_one()
        g.can_add_health_records = True; db.commit()
    for invalid in (0.75, 5.25, 3.3):
        assert client.post(endpoint, headers=vh, json={"value": invalid, "note": "bad"}).status_code == 422
    good = client.post(endpoint, headers=vh, json={"value": 3.25, "note": "observed"})
    assert good.status_code == 200, good.text
    with SessionLocal() as db:
        assert db.scalar(sa.select(sa.func.count(AuditEvent.seq)).where(AuditEvent.action == "model_run.correction")) == 1
        assert db.get(ModelRun, uuid.UUID(record["run_id"])).output["bcs"] == 3.5


def test_insurer_case_scope_revocation_and_correction_status(client, make_farmer, make_staff, jpeg_a):
    farmer = make_farmer(); animal = add_animal(client, farmer); other_animal = add_animal(client, farmer, "B")
    case_res = client.post("/api/v1/insurance/cases", headers=farmer["headers"],
                           json={"animal_id": animal["id"], "case_type": "enrolment"})
    assert case_res.status_code == 201, case_res.text
    case = case_res.json()
    linked = _seed_run(client, farmer, animal, jpeg_a, purpose="mobility", case_id=case["id"])
    identity = _seed_run(client, farmer, animal, jpeg_a, purpose="identity", case_id=case["id"])
    unrelated = _seed_run(client, farmer, other_animal, jpeg_a, purpose="mobility")
    insurer = make_staff(Role.insurer, OrgKind.insurer)
    grant(farmer["farm"]["id"], insurer["org_id"], farmer["user"]["id"], can_review_insurance=True, can_view_media=True)
    ih = login(client, insurer["phone"], "staff-pass-1")
    runs = client.get(f"/api/v1/recordings/{linked['recording_id']}/model-runs", headers=ih)
    assert runs.status_code == 200 and [r["id"] for r in runs.json()] == [linked["run_id"]]
    assert client.get(f"/api/v1/recordings/{unrelated['recording_id']}/model-runs", headers=ih).status_code == 404
    identity_runs = client.get(f"/api/v1/recordings/{identity['recording_id']}/model-runs", headers=ih)
    assert identity_runs.status_code == 200 and not _contains_embedding(identity_runs.json())
    assert client.post(f"/api/v1/identity-queries/{identity['query_id']}/decision", headers=ih,
                       json={"decision": "rejected", "note": "case review"}).status_code == 200
    detail = client.get(f"/api/v1/insurance/cases/{case['id']}", headers=ih)
    assert detail.status_code == 200 and detail.json()["model_runs"] and detail.json()["identity_queries"]
    report = client.get(f"/api/v1/insurance/cases/{case['id']}/report", headers=ih)
    assert report.status_code == 200 and "Model outputs (decision support only)" in report.text
    # Insurer has no correction role: contract implementation returns 403 for a visible run.
    assert client.post(f"/api/v1/model-runs/{linked['run_id']}/corrections", headers=ih,
                       json={"value": 3.0, "note": "review"}).status_code == 403
    with SessionLocal() as db:
        g = db.execute(sa.select(FarmAccessGrant).where(FarmAccessGrant.organisation_id == insurer["org_id"])).scalar_one()
        g.revoked_at = datetime.now(timezone.utc); db.commit()
    assert client.get(f"/api/v1/recordings/{linked['recording_id']}/model-runs", headers=ih).status_code == 404
    assert client.post(f"/api/v1/identity-queries/{identity['query_id']}/decision", headers=ih,
                       json={"decision": "rejected"}).status_code == 404


def test_erasure_removes_subject_templates_and_run_outputs(client, make_farmer, jpeg_a):
    from app.services.privacy import erase_user
    farmer = make_farmer(); animal = add_animal(client, farmer)
    record = _seed_run(client, farmer, animal, jpeg_a)
    with SessionLocal() as db:
        run = db.get(ModelRun, uuid.UUID(record["run_id"]))
        db.add(MuzzleTemplate(animal_id=uuid.UUID(animal["id"]), media_asset_id=uuid.UUID(record["asset_id"]),
                              embedding=[.1, .9], quality={"quality_score": .9}))
        db.commit()
        result = erase_user(db, uuid.UUID(farmer["user"]["id"]))
        assert result["user_found"]
        assert db.scalar(sa.select(sa.func.count(MuzzleTemplate.id))) == 0
        assert db.scalar(sa.select(sa.func.count(ModelRun.id))) == 0


def test_insurer_sees_only_case_linked_model_runs_of_the_same_animal(client, make_farmer, make_staff, jpeg_a):
    farmer = make_farmer(); animal = add_animal(client, farmer)
    case = client.post("/api/v1/insurance/cases", headers=farmer["headers"],
                       json={"animal_id": animal["id"], "case_type": "enrolment"}).json()
    linked = _seed_run(client, farmer, animal, jpeg_a, purpose="mobility", case_id=case["id"])
    private = _seed_run(client, farmer, animal, jpeg_a, purpose="body_condition")  # same animal, not on the case
    insurer = make_staff(Role.insurer, OrgKind.insurer)
    grant(farmer["farm"]["id"], insurer["org_id"], farmer["user"]["id"], can_review_insurance=True, can_view_media=True)
    ih = login(client, insurer["phone"], "staff-pass-1")
    assert client.get(f"/api/v1/recordings/{private['recording_id']}/model-runs", headers=ih).status_code == 404
    listed = client.get(f"/api/v1/animals/{animal['id']}/model-runs", headers=ih)
    assert listed.status_code == 200 and [r["id"] for r in listed.json()] == [linked["run_id"]]
    assert client.get(f"/api/v1/animals/{animal['id']}/muzzle-templates", headers=ih).status_code in (403, 404)
    assert private["run_id"] not in client.get(f"/api/v1/insurance/cases/{case['id']}", headers=ih).text
    # An insurer without a grant on this farm sees nothing, not even the case-linked run.
    other = make_staff(Role.insurer, OrgKind.insurer); oh = login(client, other["phone"], "staff-pass-1")
    assert client.get(f"/api/v1/recordings/{linked['recording_id']}/model-runs", headers=oh).status_code == 404
    assert client.get(f"/api/v1/insurance/cases/{case['id']}", headers=oh).status_code == 404


def test_repeated_identity_decisions_are_each_audited_and_change_nothing_else(client, make_farmer, jpeg_a):
    farmer = make_farmer(); animal = add_animal(client, farmer); cand = add_animal(client, farmer, "C")
    run = _seed_run(client, farmer, animal, jpeg_a)
    with SessionLocal() as db:
        q = db.get(IdentityQuery, uuid.UUID(run["query_id"]))
        q.candidates = [{"animal_id": cand["id"], "animal_label": "C", "farm_id": farmer["farm"]["id"],
                         "similarity": .8, "band": "above_review_threshold", "reference_media": []}]
        db.commit()
    url = f"/api/v1/identity-queries/{run['query_id']}/decision"
    for d in ("confirmed", "rejected"):
        r = client.post(url, headers=farmer["headers"], json={"decision": d, "candidate_animal_id": cand["id"], "note": d})
        assert r.status_code == 200 and r.json()["decision"] == d
    with SessionLocal() as db:
        assert db.scalar(sa.select(sa.func.count(AuditEvent.seq)).where(AuditEvent.action == "identity_query.decision")) == 2
        for a in (animal, cand):
            assert db.get(Animal, uuid.UUID(a["id"])).farm_id == uuid.UUID(farmer["farm"]["id"])
            assert db.scalar(sa.select(sa.func.count(OwnershipEvent.id)).where(
                OwnershipEvent.animal_id == uuid.UUID(a["id"]))) == 1
