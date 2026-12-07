"""Experimental model result review and identity evidence endpoints."""
import uuid
from datetime import datetime, timezone
import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from app.core.db import get_db
from app.core.deps import get_current_user, get_animal_or_404, get_farm_or_404, can_access_farm
from app.core import audit
from app.models import (Animal, Farm, RecordingSession, ModelRun, ModelCorrection, ModelVersion,
                        IdentityQuery, MuzzleTemplate, MediaAsset, User)
from app.models.enums import Role
from app.schemas.common import CorrectionIn, CorrectionOut, IdentityDecisionIn, IdentityQueryOut
from app.api.serial import media_out
from app.services.model_results import serialize, identity_out
router = APIRouter(tags=["model-results"])

def _run(db, rid, user):
    r=db.get(ModelRun,rid); rec=db.get(RecordingSession,r.recording_id) if r else None
    if not r or not rec or not can_access_farm(db,user,db.get(Farm,rec.farm_id),"insurance" if user.role==Role.insurer else "health"):
        raise HTTPException(404,"model_run_not_found")
    if user.role==Role.insurer and (not rec.insurance_case_id or r.task not in ("lameness","bcs","muzzle_embed")):
        raise HTTPException(404,"model_run_not_found")
    return r,rec

@router.get("/recordings/{rec_id}/model-runs")
def recording_runs(rec_id: uuid.UUID,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    rec=db.get(RecordingSession,rec_id)
    if not rec or not can_access_farm(db,user,db.get(Farm,rec.farm_id),"insurance" if user.role==Role.insurer else "health"):
        raise HTTPException(404,"recording_not_found")
    if user.role==Role.insurer and not rec.insurance_case_id: raise HTTPException(404,"recording_not_found")
    return [serialize(db,r,user) for r in db.execute(sa.select(ModelRun).where(ModelRun.recording_id==rec.id).order_by(ModelRun.created_at.desc())).scalars()]

@router.get("/animals/{animal_id}/model-runs")
def animal_runs(animal_id:uuid.UUID,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    animal=get_animal_or_404(db,user,animal_id,"insurance" if user.role==Role.insurer else "health")
    q=sa.select(ModelRun).join(RecordingSession,ModelRun.recording_id==RecordingSession.id).where(RecordingSession.animal_id==animal.id)
    if user.role==Role.insurer: q=q.where(RecordingSession.insurance_case_id.is_not(None))
    return [serialize(db,r,user) for r in db.execute(q.order_by(ModelRun.created_at.desc())).scalars()]

@router.post("/model-runs/{run_id}/corrections",response_model=CorrectionOut)
def correct(run_id:uuid.UUID,body:CorrectionIn,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    r,rec=_run(db,run_id,user)
    if user.role not in (Role.vet,Role.platform_admin) or not can_access_farm(db,user,db.get(Farm,rec.farm_id),"health_write"):
        raise HTTPException(403 if user.role in (Role.farmer,Role.insurer) else 404,"correction_forbidden")
    if r.task=="lameness":
        if isinstance(body.value,str):
            if body.value not in ("no_concern","possible_concern","likely_lame"): raise HTTPException(422,"invalid_correction")
        elif not 1<=body.value<=5: raise HTTPException(422,"invalid_correction")
    elif r.task=="bcs":
        if isinstance(body.value,str) or not 1<=float(body.value)<=5 or round(float(body.value)*4)!=float(body.value)*4: raise HTTPException(422,"invalid_correction")
    c=ModelCorrection(run_id=r.id,reviewer_id=user.id,value=body.value,note=body.note);db.add(c);db.flush()
    audit.record(db,action="model_run.correction",entity_type="model_run",entity_id=r.id,actor=user,farm_id=rec.farm_id,details={"correction_id":str(c.id)})
    db.commit();return CorrectionOut(id=c.id,run_id=c.run_id,reviewer_id=c.reviewer_id,reviewer_name=user.full_name,value=c.value,note=c.note,created_at=c.created_at)

@router.get("/animals/{animal_id}/muzzle-templates")
def templates(animal_id:uuid.UUID,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    animal=get_animal_or_404(db,user,animal_id,"health")
    rows=db.execute(sa.select(MuzzleTemplate).where(MuzzleTemplate.animal_id==animal.id).order_by(MuzzleTemplate.created_at.desc())).scalars().all()
    return {"count":len(rows),"items":[{"id":t.id,"media_asset_id":t.media_asset_id,
        "thumb_url":media_out(db.get(MediaAsset,t.media_asset_id),user).thumb_url,
        "quality_score":(t.quality or {}).get("quality_score"),
        "model_version":(db.get(ModelVersion,t.model_version_id).version if t.model_version_id and db.get(ModelVersion,t.model_version_id) else "n/a"),
        "created_at":t.created_at} for t in rows]}

@router.delete("/muzzle-templates/{template_id}",status_code=204)
def delete_template(template_id:uuid.UUID,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    t=db.get(MuzzleTemplate,template_id);animal=db.get(Animal,t.animal_id) if t else None
    if not t or not animal: raise HTTPException(404,"template_not_found")
    farm=db.get(Farm,animal.farm_id)
    if not (user.role==Role.farmer and farm.owner_id==user.id) and not (user.role in (Role.vet,Role.platform_admin) and can_access_farm(db,user,farm,"health_write")):
        raise HTTPException(404,"template_not_found")
    audit.record(db,action="muzzle_template.delete",entity_type="muzzle_template",entity_id=t.id,actor=user,farm_id=farm.id)
    db.delete(t);db.commit()

@router.post("/identity-queries/{query_id}/decision",response_model=IdentityQueryOut)
def decide(query_id:uuid.UUID,body:IdentityDecisionIn,user:User=Depends(get_current_user),db:Session=Depends(get_db)):
    q=db.get(IdentityQuery,query_id); run=db.get(ModelRun,q.run_id) if q else None; rec=db.get(RecordingSession,run.recording_id) if run else None
    farm=db.get(Farm,rec.farm_id) if rec else None
    staff_ok = farm is not None and user.role in (Role.farmer,Role.vet,Role.platform_admin) and can_access_farm(db,user,farm,"health")
    # Insurers may record a human judgement only on identity evidence attached to an insurance case within their grant.
    insurer_ok = farm is not None and user.role==Role.insurer and rec.insurance_case_id is not None and can_access_farm(db,user,farm,"insurance")
    if not q or not (staff_ok or insurer_ok):
        raise HTTPException(404,"identity_query_not_found")
    # A human decision refers to one of the candidates actually offered for review, never to an arbitrary animal.
    offered={str(c.get("animal_id")) for c in (q.candidates or [])}
    if body.candidate_animal_id is not None and str(body.candidate_animal_id) not in offered:
        raise HTTPException(422,"candidate_not_offered")
    if body.decision=="confirmed" and body.candidate_animal_id is None:
        raise HTTPException(422,"candidate_required")
    q.decision=body.decision;q.decision_by=user.id;q.decision_note=body.note;q.decided_at=datetime.now(timezone.utc)
    audit.record(db,action="identity_query.decision",entity_type="identity_query",entity_id=q.id,actor=user,farm_id=farm.id,details={"decision":body.decision,"candidate_animal_id":str(body.candidate_animal_id) if body.candidate_animal_id else None})
    db.commit();return identity_out(db,q,user)
