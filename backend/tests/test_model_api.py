"""Authorization, review, insurance projection and privacy tests for model APIs."""
import uuid
import sqlalchemy as sa
from app.core.db import SessionLocal
from app.models import (AnalysisResult, AnimalIdentifier, AuditEvent, FarmAccessGrant, IdentityQuery,
                        InsuranceCase, ModelCorrection, ModelRun, MuzzleTemplate, User)
from app.models.enums import OrgKind, Role
from tests.conftest import add_animal, grant, login, new_recording, upload_file
from tests.test_model_support import patch_analyzer, sandbox_data, process_photo


def _lameness(client, farmer, animal, video, monkeypatch, case_id=None):
    patch_analyzer(monkeypatch,lambda tasks:sandbox_data("lameness"))
    rec=new_recording(client,farmer,animal,"mobility",insurance_case_id=case_id)
    _,done=upload_file(client,farmer["headers"],rec["id"],video)
    assert done.status_code==200
    client.post(f"/api/v1/recordings/{rec['id']}/submit",headers=farmer["headers"])
    runs=client.get(f"/api/v1/recordings/{rec['id']}/model-runs",headers=farmer["headers"]).json()
    return rec["id"],runs[0]


def test_corrections_auth_validation_preserve_output_and_audit(client,make_farmer,make_staff,jpeg_a,walking_video,monkeypatch):
    farmer=make_farmer(); animal=add_animal(client,farmer); ins=make_staff(Role.insurer,OrgKind.insurer)
    grant(farmer["farm"]["id"],ins["org_id"],farmer["user"]["id"],can_review_insurance=True,can_view_media=True)
    case=client.post("/api/v1/insurance/cases",headers=farmer["headers"],json={"animal_id":animal["id"],"case_type":"enrolment"}).json()
    _,run=_lameness(client,farmer,animal["id"],walking_video,monkeypatch,case["id"])
    assert client.post(f"/api/v1/model-runs/{run['id']}/corrections",headers=farmer["headers"],json={"value":"likely_lame","note":"review"}).status_code in (403,404)
    insurer=login(client,ins["phone"],"staff-pass-1")
    assert client.post(f"/api/v1/model-runs/{run['id']}/corrections",headers=insurer,json={"value":3.0,"note":"review"}).status_code in (403,404)
    vet=make_staff(Role.vet,OrgKind.veterinary)
    grant(farmer["farm"]["id"],vet["org_id"],farmer["user"]["id"],can_view_health=True,can_add_health_records=True)
    vh=login(client,vet["phone"],"staff-pass-1")
    assert client.post(f"/api/v1/model-runs/{run['id']}/corrections",headers=vh,json={"value":6,"note":"invalid"}).status_code==422
    good=client.post(f"/api/v1/model-runs/{run['id']}/corrections",headers=vh,json={"value":"likely_lame","note":"Vet observed uneven gait"})
    assert good.status_code==200,good.text
    numeric=client.post(f"/api/v1/model-runs/{run['id']}/corrections",headers=vh,json={"value":4,"note":"Expert gait score"})
    assert numeric.status_code==200,numeric.text
    assert client.post(f"/api/v1/model-runs/{run['id']}/corrections",headers=vh,json={"value":0,"note":"invalid score"}).status_code==422
    assert client.post(f"/api/v1/model-runs/{run['id']}/corrections",headers=vh,json={"value":"not_a_category","note":"x"}).status_code==422
    with SessionLocal() as db:
        row=db.get(ModelRun,uuid.UUID(run["id"]))
        assert row.output["category"]=="no_concern"
        assert db.scalar(sa.select(sa.func.count(ModelCorrection.id)))==2
        assert db.scalar(sa.select(sa.func.count(AuditEvent.seq)).where(AuditEvent.action=="model_run.correction"))==2


def test_bcs_correction_steps_and_limits(client,make_farmer,make_staff,jpeg_a,monkeypatch):
    farmer=make_farmer();animal=add_animal(client,farmer)
    patch_analyzer(monkeypatch,lambda tasks:sandbox_data("bcs"))
    rec=new_recording(client,farmer,animal["id"],"body_condition")
    _,done=upload_file(client,farmer["headers"],rec["id"],jpeg_a,kind="image");assert done.status_code==200
    client.post(f"/api/v1/recordings/{rec['id']}/submit",headers=farmer["headers"])
    run=client.get(f"/api/v1/recordings/{rec['id']}/model-runs",headers=farmer["headers"]).json()[0]
    vet=make_staff(Role.vet,OrgKind.veterinary);grant(farmer["farm"]["id"],vet["org_id"],farmer["user"]["id"],can_view_health=True,can_add_health_records=True)
    vh=login(client,vet["phone"],"staff-pass-1")
    for value in (0.75,5.25,3.3):
        assert client.post(f"/api/v1/model-runs/{run['id']}/corrections",headers=vh,json={"value":value,"note":"invalid BCS"}).status_code==422
    out=client.post(f"/api/v1/model-runs/{run['id']}/corrections",headers=vh,json={"value":3.25,"note":"Vet assessed score"})
    assert out.status_code==200,out.text
    assert client.get(f"/api/v1/recordings/{rec['id']}/model-runs",headers=farmer["headers"]).json()[0]["output"]["bcs"]==3.25


def test_identity_decision_audit_and_no_animal_mutation(client,make_farmer,jpeg_a,monkeypatch):
    owner,other=make_farmer("Owner"),make_farmer("Other");animal=add_animal(client,owner,identifiers=[{"kind":"ear_tag","value":"TAG-01"}])
    patch_analyzer(monkeypatch,lambda tasks:sandbox_data("muzzle_embed"))
    rec_id,_=process_photo(client,owner,animal["id"],jpeg_a,mode="query")
    run=client.get(f"/api/v1/recordings/{rec_id}/model-runs",headers=owner["headers"]).json()[0]
    qid=run["identity"]["id"]
    before=client.get(f"/api/v1/animals/{animal['id']}",headers=owner["headers"]).json()
    # "Confirmed" must name an offered candidate; this query has none (no enrolment).
    assert client.post(f"/api/v1/identity-queries/{qid}/decision",headers=owner["headers"],json={"decision":"confirmed","note":"x"}).status_code==422
    decision=client.post(f"/api/v1/identity-queries/{qid}/decision",headers=owner["headers"],json={"decision":"rejected","note":"Human review only"})
    assert decision.status_code==200,decision.text
    assert client.post(f"/api/v1/identity-queries/{qid}/decision",headers=other["headers"],json={"decision":"rejected"}).status_code==404
    after=client.get(f"/api/v1/animals/{animal['id']}",headers=owner["headers"]).json()
    assert before["id"]==after["id"] and before["farm_id"]==after["farm_id"] and before["identifiers"]==after["identifiers"]
    with SessionLocal() as db:
        assert db.scalar(sa.select(sa.func.count(AuditEvent.seq)).where(AuditEvent.action=="identity_query.decision"))==1


def test_model_run_history_authz_for_other_farmer(client,make_farmer,jpeg_a,monkeypatch):
    owner,other=make_farmer("Owner"),make_farmer("Other");animal=add_animal(client,owner)
    patch_analyzer(monkeypatch,lambda tasks:sandbox_data("muzzle_embed"))
    rec_id,_=process_photo(client,owner,animal["id"],jpeg_a,mode="enrol")
    assert client.get(f"/api/v1/animals/{animal['id']}/model-runs",headers=owner["headers"]).status_code==200
    assert client.get(f"/api/v1/recordings/{rec_id}/model-runs",headers=owner["headers"]).status_code==200
    assert client.get(f"/api/v1/animals/{animal['id']}/model-runs",headers=other["headers"]).status_code==404
    assert client.get(f"/api/v1/recordings/{rec_id}/model-runs",headers=other["headers"]).status_code==404


def test_insurer_case_projection_report_revocation_and_animal_export(client,make_farmer,make_staff,jpeg_a,walking_video,monkeypatch):
    farmer=make_farmer();target=add_animal(client,farmer,"T1");other=add_animal(client,farmer,"T2")
    ins=make_staff(Role.insurer,OrgKind.insurer)
    grant(farmer["farm"]["id"],ins["org_id"],farmer["user"]["id"],can_review_insurance=True,can_view_media=True)
    ih=login(client,ins["phone"],"staff-pass-1")
    case=client.post("/api/v1/insurance/cases",headers=farmer["headers"],json={"animal_id":target["id"],"case_type":"enrolment"}).json()
    rec_id,_=_lameness(client,farmer,target["id"],walking_video,monkeypatch,case["id"])
    patch_analyzer(monkeypatch,lambda tasks:sandbox_data("muzzle_embed"))
    identity_rec,_=process_photo(client,farmer,target["id"],jpeg_a,purpose="identity",mode="query",case_id=case["id"])
    _lameness(client,farmer,other["id"],walking_video,monkeypatch)
    status_before=client.get(f"/api/v1/insurance/cases/{case['id']}",headers=farmer["headers"]).json()["status"]
    detail=client.get(f"/api/v1/insurance/cases/{case['id']}",headers=ih)
    assert detail.status_code==200,detail.text
    payload=detail.json();assert payload["model_runs"] and all(r["animal_id"]==target["id"] for r in payload["model_runs"])
    assert {r["recording_id"] for r in payload["model_runs"]}=={rec_id,identity_rec}
    assert payload["identity_queries"] and all(q["run_id"] for q in payload["identity_queries"])
    assert any(r["recording_id"]==identity_rec for r in payload["model_runs"])
    assert client.get(f"/api/v1/insurance/cases/{case['id']}/report",headers=ih).text.find("Model outputs (decision support only)")>=0
    assert client.get(f"/api/v1/insurance/cases/{case['id']}",headers=farmer["headers"]).json()["status"]==status_before
    export=client.get(f"/api/v1/animals/{target['id']}/export",headers=farmer["headers"])
    assert "Model outputs (decision support only)" in export.text and "lameness" in export.text
    with SessionLocal() as db:
        g=db.execute(sa.select(FarmAccessGrant).where(FarmAccessGrant.organisation_id==ins["org_id"])).scalar_one();g.revoked_at=__import__('datetime').datetime.now(__import__('datetime').timezone.utc);db.commit()
    assert client.get(f"/api/v1/insurance/cases/{case['id']}",headers=ih).status_code==404


def test_erasure_removes_template_run_and_output(client,make_farmer,jpeg_a,monkeypatch):
    from app.services.privacy import erase_user
    farmer=make_farmer();animal=add_animal(client,farmer)
    patch_analyzer(monkeypatch,lambda tasks:sandbox_data("muzzle_embed"))
    rec_id,asset_id=process_photo(client,farmer,animal["id"],jpeg_a,mode="enrol")
    with SessionLocal() as db:
        result=erase_user(db,uuid.UUID(farmer["user"]["id"]))
        assert result["user_found"]
        assert db.scalar(sa.select(sa.func.count(MuzzleTemplate.id)))==0
        assert db.scalar(sa.select(sa.func.count(ModelRun.id)))==0
        assert db.scalar(sa.select(sa.func.count(AnalysisResult.id)).where(AnalysisResult.module=="muzzle_embed"))==0
