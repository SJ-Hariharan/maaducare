"""Muzzle enrolment and gallery query behavior, using only test-generated model outputs."""
import sqlalchemy as sa
from app.core.db import SessionLocal
from app.models import IdentityQuery, ModelRun, MuzzleTemplate
from tests.conftest import add_animal
from tests.test_model_support import patch_analyzer, sandbox_data, process_photo


def _mode_photo(client, farmer, animal, photo, mode, monkeypatch, embedding=(1.0,0.0), quality=None):
    patch_analyzer(monkeypatch,lambda tasks:sandbox_data("muzzle_embed",output={"embedding":list(embedding),"crop":[0,0,1,1],"dim":2},quality=quality))
    return process_photo(client,farmer,animal,photo,purpose="identity",mode=mode)[0]


def test_enrol_rejected_quality_and_duplicate_sha_across_animals(client,make_farmer,jpeg_a,jpeg_b,monkeypatch):
    farmer=make_farmer(); a1=add_animal(client,farmer,"A1"); a2=add_animal(client,farmer,"A2")
    _mode_photo(client,farmer,a1["id"],jpeg_a,"enrol",monkeypatch,quality={"decision":"rejected","checks":[],"reason":"blurry"})
    with SessionLocal() as db: assert db.scalar(sa.select(sa.func.count(MuzzleTemplate.id)))==0
    _mode_photo(client,farmer,a1["id"],jpeg_a,"enrol",monkeypatch)
    _mode_photo(client,farmer,a2["id"],jpeg_a,"enrol",monkeypatch)
    with SessionLocal() as db:
        rows=db.execute(sa.select(MuzzleTemplate)).scalars().all()
        assert len(rows)==1 and str(rows[0].animal_id)==a1["id"]
        states=[x.status for x in db.execute(sa.select(IdentityQuery).order_by(IdentityQuery.id)).scalars()]
        assert "rejected_quality" in states and "duplicate_of_enrolled_image" in states


def test_query_no_enrolment_and_cross_farm_gallery_exclusion(client,make_farmer,jpeg_a,monkeypatch):
    one,two=make_farmer("One"),make_farmer("Two"); a1=add_animal(client,one); a2=add_animal(client,two)
    _mode_photo(client,one,a1["id"],jpeg_a,"enrol",monkeypatch)
    query_id=_mode_photo(client,two,a2["id"],jpeg_a,"query",monkeypatch)
    run=client.get(f"/api/v1/recordings/{query_id}/model-runs",headers=two["headers"]).json()[0]
    assert run["identity"]["status"]=="no_enrolment" and run["next_step"]=="next.identity.no_enrolment"
    assert run["identity"]["candidates"]==[] and run["identity"]["gallery_scope"]["templates_count"]==0


def test_query_ranks_allowed_candidates_and_reports_duplicate_image(client,make_farmer,jpeg_a,jpeg_b,jpeg_a_recompressed,monkeypatch):
    from app.ml_registry import entry as original_entry
    monkeypatch.setattr("app.ml_registry.entry",lambda task:{"thresholds":{"accept":0.9,"review":0.5}})
    farmer=make_farmer(); low=add_animal(client,farmer,"LOW"); high=add_animal(client,farmer,"HIGH"); below=add_animal(client,farmer,"BELOW"); query=add_animal(client,farmer,"QUERY")
    _mode_photo(client,farmer,low["id"],jpeg_a,"enrol",monkeypatch,embedding=(0.6,0.8))
    _mode_photo(client,farmer,high["id"],jpeg_b,"enrol",monkeypatch,embedding=(1,0))
    _mode_photo(client,farmer,below["id"],jpeg_a_recompressed,"enrol",monkeypatch,embedding=(0,1))
    query_rec=_mode_photo(client,farmer,query["id"],jpeg_a,"query",monkeypatch,embedding=(1,0))
    out=client.get(f"/api/v1/recordings/{query_rec}/model-runs",headers=farmer["headers"]).json()[0]
    candidates=out["identity"]["candidates"]
    # The below-threshold animal is not offered as a candidate.
    assert [c["animal_id"] for c in candidates]==[high["id"],low["id"]]
    assert [c["band"] for c in candidates]==["above_review_threshold","above_review_threshold"]
    assert out["identity"]["status"]=="duplicate_of_enrolled_image" # query bytes equal enrolled A1 image
    monkeypatch.setattr("app.ml_registry.entry",original_entry)


def test_enrol_duplicate_check_never_reveals_or_blocks_on_another_farm(client,make_farmer,jpeg_a,monkeypatch):
    one,two=make_farmer("One"),make_farmer("Two"); a1=add_animal(client,one); a2=add_animal(client,two)
    r1=_mode_photo(client,one,a1["id"],jpeg_a,"enrol",monkeypatch)
    r2=_mode_photo(client,two,a2["id"],jpeg_a,"enrol",monkeypatch)  # same bytes, unrelated farm
    for rec,f in ((r1,one),(r2,two)):
        run=client.get(f"/api/v1/recordings/{rec}/model-runs",headers=f["headers"]).json()[0]
        assert run["identity"]["status"]=="enrolled" and run["next_step"]=="next.identity.enrolled"
    with SessionLocal() as db:
        assert sorted(str(t.animal_id) for t in db.execute(sa.select(MuzzleTemplate)).scalars())==sorted([a1["id"],a2["id"]])
