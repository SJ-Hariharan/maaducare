"""Integration tests for purpose routing and model result persistence."""
import uuid
import sqlalchemy as sa
import pytest
from app.core.db import SessionLocal
from app.models import AnalysisResult, IdentityQuery, ModelRun, MuzzleTemplate, ProcessingJob, RecordingSession
from tests.conftest import add_animal, new_recording, upload_file
from tests.test_model_support import patch_analyzer, sandbox_data, process_photo

@pytest.mark.parametrize("purpose,task", [("mobility","lameness"),("identity","muzzle_embed"),
    ("body_condition","bcs"),("health",None)])
def test_task_mapping_is_passed_to_sandbox(client, make_farmer, jpeg_a, walking_video, monkeypatch, purpose, task):
    farmer=make_farmer(); animal=add_animal(client,farmer)
    calls=patch_analyzer(monkeypatch,lambda tasks:sandbox_data(task if tasks else None))
    rec=new_recording(client,farmer,animal["id"],purpose)
    path=walking_video if purpose=="mobility" else jpeg_a
    _,done=upload_file(client,farmer["headers"],rec["id"],path,kind="video" if purpose=="mobility" else "image")
    assert done.status_code==200
    assert client.post(f"/api/v1/recordings/{rec['id']}/submit",headers=farmer["headers"]).status_code==200
    assert calls[0]["tasks"] == ([task] if task else None)
    runs=client.get(f"/api/v1/recordings/{rec['id']}/model-runs",headers=farmer["headers"]).json()
    assert len(runs)==(1 if task else 0)

@pytest.mark.parametrize("status,expected,next_key", [
    ("ok","ok","next.lameness.no_concern"),("abstained","inconclusive","next.lameness.abstained"),
    ("not_run","not_run","next.lameness.not_run"),("error","error","next.model.error")])
def test_status_mapping_persists_model_run_and_analysis_result(client,make_farmer,walking_video,monkeypatch,status,expected,next_key):
    farmer=make_farmer(); animal=add_animal(client,farmer)
    patch_analyzer(monkeypatch,lambda tasks:sandbox_data("lameness",status,error="model_fixture_error" if status=="error" else None))
    rec=new_recording(client,farmer,animal["id"],"mobility")
    _,done=upload_file(client,farmer["headers"],rec["id"],walking_video)
    assert done.status_code==200
    client.post(f"/api/v1/recordings/{rec['id']}/submit",headers=farmer["headers"])
    with SessionLocal() as db:
        run=db.execute(sa.select(ModelRun).where(ModelRun.recording_id==uuid.UUID(rec["id"]))).scalar_one()
        result=db.execute(sa.select(AnalysisResult).where(AnalysisResult.recording_id==run.recording_id,
            AnalysisResult.module=="lameness")).scalar_one()
        assert run.status==status and run.task=="lameness" and run.timing_ms==15
        assert run.model_version_id is not None and run.quality["decision"]=="accepted"
        assert run.uncertainty and run.output == ({"gait_score":2.4,"category":"no_concern","scale":"UBC 1–5"} if status=="ok" else None)
        assert result.status.value==expected
        assert result.details["model_run_id"]==str(run.id)
        assert result.limitations and "limit.model_decision_support_only" in result.limitations
        assert run.failure_reason==("model_fixture_error" if status=="error" else None)
    out=client.get(f"/api/v1/recordings/{rec['id']}/model-runs",headers=farmer["headers"]).json()
    assert out[0]["next_step"]==next_key


def test_sandbox_exception_records_terminal_error_with_reason(client,make_farmer,jpeg_a,monkeypatch):
    from app.sandbox.limits import SandboxError
    farmer=make_farmer(); animal=add_animal(client,farmer)
    calls=[]
    def crash(*args,**kwargs): calls.append(kwargs.get("tasks")); raise SandboxError("fixture timeout")
    monkeypatch.setattr("app.sandbox.runner.analyze_file",crash)
    rec=new_recording(client,farmer,animal["id"],"identity")
    _,done=upload_file(client,farmer["headers"],rec["id"],jpeg_a,kind="image")
    assert done.status_code==200
    client.post(f"/api/v1/recordings/{rec['id']}/submit",headers=farmer["headers"])
    with SessionLocal() as db:
        run=db.execute(sa.select(ModelRun).where(ModelRun.recording_id==uuid.UUID(rec["id"]))).scalar_one()
        assert run.status=="error" and "media sandbox" in run.failure_reason
    assert calls==[["muzzle_embed"]]*3


def test_same_job_delivery_is_idempotent_for_runs_templates_queries(client,make_farmer,jpeg_a,monkeypatch):
    farmer=make_farmer(); animal=add_animal(client,farmer)
    patch_analyzer(monkeypatch,lambda tasks:sandbox_data("muzzle_embed"))
    rec_id,_=process_photo(client,farmer,animal["id"],jpeg_a)
    with SessionLocal() as db:
        job=db.execute(sa.select(ProcessingJob).where(ProcessingJob.recording_id==uuid.UUID(rec_id))).scalar_one()
        assert job.status.value=="succeeded"; job_id=str(job.id)
    from app.worker.tasks import process_recording, run_pipeline
    assert process_recording(rec_id,job_id)=="succeeded"
    with SessionLocal() as db:
        job=db.get(ProcessingJob,uuid.UUID(job_id));rec=db.get(RecordingSession,uuid.UUID(rec_id))
        run_pipeline(db,rec,job.id)
        run_pipeline(db,rec,job.id)
        db.commit()
    with SessionLocal() as db:
        assert db.scalar(sa.select(sa.func.count(ModelRun.id)))==1
        assert db.scalar(sa.select(sa.func.count(MuzzleTemplate.id)))==1
        assert db.scalar(sa.select(sa.func.count(IdentityQuery.id)))==1
