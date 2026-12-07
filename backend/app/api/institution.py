"""Institutional dashboard (vet / insurer / co-op) and platform-admin operations."""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core import audit
from app.core.db import get_db
from app.core.deps import accessible_farm_ids_query, get_current_user, require_roles
from app.models import (
    Animal,
    AuditEvent,
    EnvironmentalAlert,
    EvidenceFlag,
    Farm,
    InsuranceCase,
    ProcessingJob,
    RecordingSession,
    TriageAssessment,
    User,
    WeatherObservation,
)
from app.models.enums import CaseStatus, FlagStatus, JobStatus, RiskLevel, Role, TriageLevel
from app.schemas.common import JobOut
from app.worker.queue import requeue

router = APIRouter(tags=["institution"])
INSTITUTIONAL = (Role.vet, Role.insurer, Role.coop_admin, Role.platform_admin)


@router.get("/institution/overview")
def overview(user: User = Depends(require_roles(*INSTITUTIONAL)), db: Session = Depends(get_db)):
    """Counts and work queues limited to what this role + organisation grants allow."""
    since = datetime.now(timezone.utc) - timedelta(days=7)
    profile_farms = accessible_farm_ids_query(user, "profile")
    out: dict = {
        "role": user.role.value,
        "organisation": user.organisation.name if user.organisation else None,
        "farms": db.execute(sa.select(sa.func.count()).select_from(Farm).where(Farm.id.in_(profile_farms))).scalar(),
        "animals": db.execute(sa.select(sa.func.count()).select_from(Animal).where(Animal.farm_id.in_(profile_farms))).scalar(),
        "sections": [],
    }
    health_farms = accessible_farm_ids_query(user, "health")
    if user.role in (Role.vet, Role.coop_admin, Role.platform_admin):
        out["sections"].append("health")
        rows = db.execute(
            sa.select(TriageAssessment, Animal, Farm).join(Animal, Animal.id == TriageAssessment.animal_id)
            .join(Farm, Farm.id == Animal.farm_id)
            .where(Animal.farm_id.in_(health_farms), TriageAssessment.created_at >= since,
                   TriageAssessment.level.in_([TriageLevel.contact_vet, TriageLevel.urgent]))
            .order_by(TriageAssessment.created_at.desc()).limit(50)).all()
        out["health_attention"] = [
            {"assessment_id": str(t.id), "level": t.level.value, "created_at": t.created_at.isoformat(),
             "rules": [r["reason_key"] for r in t.fired_rules], "animal_id": str(a.id),
             "animal_label": f"{a.name or ''} ({a.local_id})", "farm_name": f.name, "village": f.village}
            for t, a, f in rows]
        env_farms = accessible_farm_ids_query(user, "environment")
        alerts = db.execute(
            sa.select(EnvironmentalAlert, Farm, WeatherObservation.is_demo).join(Farm, Farm.id == EnvironmentalAlert.farm_id)
            .join(WeatherObservation, WeatherObservation.id == EnvironmentalAlert.weather_observation_id)
            .where(EnvironmentalAlert.farm_id.in_(env_farms), EnvironmentalAlert.created_at >= since,
                   EnvironmentalAlert.peak_level.in_([RiskLevel.high, RiskLevel.severe]))
            .order_by(EnvironmentalAlert.created_at.desc()).limit(30)).all()
        out["heat_alerts"] = [
            {"farm_id": str(f.id), "farm_name": f.name, "species_group": a.species_group, "peak_thi": a.peak_thi,
             "peak_level": a.peak_level.value, "created_at": a.created_at.isoformat(), "is_demo": demo}
            for a, f, demo in alerts]
    if user.role in (Role.insurer, Role.platform_admin):
        out["sections"].append("insurance")
        ins_farms = accessible_farm_ids_query(user, "insurance")
        out["cases_by_status"] = {
            s.value: n for s, n in db.execute(
                sa.select(InsuranceCase.status, sa.func.count()).where(InsuranceCase.farm_id.in_(ins_farms))
                .group_by(InsuranceCase.status)).all()}
        out["open_flags"] = db.execute(sa.select(sa.func.count()).select_from(EvidenceFlag).where(
            EvidenceFlag.farm_id.in_(ins_farms), EvidenceFlag.status == FlagStatus.open)).scalar()
        out["pending_cases"] = db.execute(sa.select(sa.func.count()).select_from(InsuranceCase).where(
            InsuranceCase.farm_id.in_(ins_farms),
            InsuranceCase.status.in_([CaseStatus.open, CaseStatus.under_review]))).scalar()
    if user.role in (Role.vet, Role.platform_admin):
        media_farms = accessible_farm_ids_query(user, "media")
        out["recent_recordings"] = [
            {"id": str(r.id), "status": r.status.value, "purpose": r.purpose.value, "created_at": r.created_at.isoformat(),
             "animal_id": str(r.animal_id)}
            for r in db.execute(sa.select(RecordingSession).where(RecordingSession.farm_id.in_(media_farms))
                                .order_by(RecordingSession.created_at.desc()).limit(20)).scalars()]
    return out


@router.get("/institution/farms")
def institution_farms(user: User = Depends(require_roles(*INSTITUTIONAL)), db: Session = Depends(get_db)):
    farms = db.execute(sa.select(Farm).where(Farm.id.in_(accessible_farm_ids_query(user, "profile")))
                       .order_by(Farm.name)).scalars().all()
    return [{"id": str(f.id), "name": f.name, "village": f.village, "district": f.district, "is_demo": f.is_demo,
             "animals": db.execute(sa.select(sa.func.count(Animal.id)).where(Animal.farm_id == f.id)).scalar()}
            for f in farms]


# ---------------- platform admin ----------------
@router.get("/admin/jobs", response_model=list[JobOut])
def failed_jobs(status: JobStatus | None = None, limit: int = Query(100, ge=1, le=200),
                offset: int = Query(0, ge=0), user: User = Depends(require_roles(Role.platform_admin)),
                db: Session = Depends(get_db)):
    q = sa.select(ProcessingJob)
    q = q.where(ProcessingJob.status == status) if status else q.where(
        ProcessingJob.status.in_([JobStatus.failed, JobStatus.retryable, JobStatus.queued, JobStatus.running]))
    return db.execute(q.order_by(ProcessingJob.created_at.desc()).limit(limit).offset(offset)).scalars().all()


@router.post("/admin/jobs/{job_id}/requeue", response_model=JobOut)
def requeue_job(job_id: uuid.UUID, user: User = Depends(require_roles(Role.platform_admin)),
                db: Session = Depends(get_db)):
    job = db.get(ProcessingJob, job_id)
    if job is None:
        raise HTTPException(404, "job_not_found")
    rec = db.get(RecordingSession, job.recording_id)
    audit.record(db, action="job.requeue", entity_type="processing_job", entity_id=job.id, actor=user,
                 farm_id=rec.farm_id)
    return requeue(db, job)


@router.get("/admin/audit")
def audit_log(farm_id: uuid.UUID | None = None, limit: int = Query(100, ge=1, le=500),
              offset: int = Query(0, ge=0),
              user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Platform admin sees everything; co-op admins see events for farms they can access."""
    if user.role not in (Role.platform_admin, Role.coop_admin):
        raise HTTPException(403, "forbidden_role")
    q = sa.select(AuditEvent)
    if user.role == Role.coop_admin:
        # Co-op admins see farm/animal/health activity, not insurance reviews or media access.
        q = q.where(AuditEvent.farm_id.in_(accessible_farm_ids_query(user, "profile")),
                    ~AuditEvent.action.startswith("case."), ~AuditEvent.action.startswith("flag."),
                    ~AuditEvent.action.startswith("media."))
    if farm_id:
        q = q.where(AuditEvent.farm_id == farm_id)
    rows = db.execute(q.order_by(AuditEvent.seq.desc()).limit(limit).offset(offset)).scalars().all()
    names = {u.id: (u.full_name, u.role.value) for u in db.execute(
        sa.select(User).where(User.id.in_({r.actor_id for r in rows if r.actor_id}))).scalars()}
    return [{"seq": r.seq, "occurred_at": r.occurred_at.isoformat(), "actor": names.get(r.actor_id, (None, None))[0],
             "actor_role": r.actor_role, "action": r.action, "entity_type": r.entity_type, "entity_id": r.entity_id,
             "farm_id": str(r.farm_id) if r.farm_id else None, "details": r.details, "hash": r.hash} for r in rows]


@router.get("/admin/audit/verify")
def audit_verify(user: User = Depends(require_roles(Role.platform_admin)), db: Session = Depends(get_db)):
    return audit.verify_chain(db)
