from __future__ import annotations

import html
import uuid
from datetime import datetime, timezone

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import HTMLResponse
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.serial import animal_out
from app.core import audit
from app.core.db import get_db
from app.core.deps import accessible_farm_ids_query, can_access_farm, get_animal_or_404, get_current_user, get_farm_or_404
from app.models import (
    Animal,
    AnimalIdentifier,
    BodyConditionScore,
    Farm,
    HealthObservation,
    InsurancePolicy,
    OwnershipEvent,
    TimelineEvent,
    TriageAssessment,
    User,
    VeterinaryRecord,
)
from app.models.enums import AnimalStatus, IdentifierKind, IdentifierSource, Role, TriageLevel, VerificationStatus
from app.schemas.common import (
    AnimalIn,
    AnimalOut,
    AnimalPatch,
    BcsIn,
    BcsOut,
    IdentifierIn,
    IdentifierOut,
    ObservationIn,
    ObservationOut,
    PolicyIn,
    PolicyOut,
    StatusChangeIn,
    TimelineOut,
    TriageOut,
    VetRecordIn,
    VetRecordOut,
)
from app.services import evidence_checks, events, triage

router = APIRouter(tags=["animals"])


def _validate_identifier(ident: IdentifierIn) -> None:
    if ident.kind == IdentifierKind.pashu_aadhaar and not (ident.value.isdigit() and len(ident.value) == 12):
        # Format check only. The check digit algorithm is not public and no API access exists, so the
        # number is stored as "unverified" until an authorised person confirms it.
        raise HTTPException(422, "pashu_aadhaar_must_be_12_digits")


def _add_identifier(db: Session, animal: Animal, ident: IdentifierIn, user: User) -> AnimalIdentifier:
    _validate_identifier(ident)
    source = IdentifierSource.vet_recorded if user.role == Role.vet else IdentifierSource.farmer_entered
    row = AnimalIdentifier(animal_id=animal.id, kind=ident.kind, value=ident.value, source=source,
                           created_by_id=user.id)
    db.add(row)
    db.flush()
    evidence_checks.check_identifier_conflict(db, row)
    return row


@router.get("/farms/{farm_id}/animals", response_model=list[AnimalOut])
def list_animals(farm_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    farm = get_farm_or_404(db, user, farm_id, "profile")
    health = can_access_farm(db, user, farm, "health")
    animals = db.execute(sa.select(Animal).where(Animal.farm_id == farm.id)
                         .order_by(Animal.status, Animal.local_id)).scalars().all()
    return [animal_out(db, a, user, include_health=health) for a in animals]


@router.post("/farms/{farm_id}/animals", response_model=AnimalOut, status_code=201)
def create_animal(farm_id: uuid.UUID, body: AnimalIn, user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    farm = get_farm_or_404(db, user, farm_id, "write")
    data = body.model_dump(exclude={"identifiers"})
    if data.get("registration_date") is None:
        data.pop("registration_date")
    animal = Animal(farm_id=farm.id, **data)
    db.add(animal)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "local_id_already_used_on_this_farm")
    for ident in body.identifiers:
        _add_identifier(db, animal, ident, user)
    db.add(OwnershipEvent(animal_id=animal.id, event="registered", to_farm_id=farm.id,
                          event_date=animal.registration_date, recorded_by_id=user.id))
    events.timeline(db, animal.id, event_type="registered", ref_type="animal", ref_id=animal.id,
                    summary={"local_id": animal.local_id}, actor_id=user.id)
    audit.record(db, action="animal.create", entity_type="animal", entity_id=animal.id, actor=user, farm_id=farm.id,
                 details={"local_id": animal.local_id, "species": animal.species.value})
    db.commit()
    db.refresh(animal)
    return animal_out(db, animal, user)


@router.get("/animals", response_model=list[AnimalOut])
def my_animals(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """All animals across the caller's accessible farms (farmer home screen)."""
    ids = accessible_farm_ids_query(user, "profile")
    animals = db.execute(sa.select(Animal).where(Animal.farm_id.in_(ids)).order_by(Animal.local_id)).scalars().all()
    return [animal_out(db, a, user, include_health=user.role == Role.farmer) for a in animals]


@router.get("/animals/{animal_id}", response_model=AnimalOut)
def get_animal(animal_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    a = get_animal_or_404(db, user, animal_id, "profile")
    return animal_out(db, a, user, include_health=can_access_farm(db, user, db.get(Farm, a.farm_id), "health"))


@router.patch("/animals/{animal_id}", response_model=AnimalOut)
def update_animal(animal_id: uuid.UUID, body: AnimalPatch, user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    a = get_animal_or_404(db, user, animal_id, "write")
    data = body.model_dump(exclude_unset=True)
    if data.get("profile_media_id"):
        from app.models import MediaAsset

        m = db.get(MediaAsset, data["profile_media_id"])
        if m is None or m.animal_id != a.id:
            raise HTTPException(422, "profile_media_must_belong_to_animal")
    for k, v in data.items():
        setattr(a, k, v)
    audit.record(db, action="animal.update", entity_type="animal", entity_id=a.id, actor=user, farm_id=a.farm_id,
                 details={"fields": sorted(data)})
    db.commit()
    return animal_out(db, a, user)


@router.post("/animals/{animal_id}/status", response_model=AnimalOut)
def change_status(animal_id: uuid.UUID, body: StatusChangeIn, user: User = Depends(get_current_user),
                  db: Session = Depends(get_db)):
    a = get_animal_or_404(db, user, animal_id, "write")
    old = a.status
    a.status = body.status
    db.add(OwnershipEvent(animal_id=a.id, event=body.status.value, from_farm_id=a.farm_id,
                          event_date=body.event_date, note=body.note, recorded_by_id=user.id))
    events.timeline(db, a.id, event_type="status_change", ref_type="animal", ref_id=a.id,
                    summary={"from": old.value, "to": body.status.value, "date": body.event_date.isoformat()},
                    actor_id=user.id)
    audit.record(db, action="animal.status", entity_type="animal", entity_id=a.id, actor=user, farm_id=a.farm_id,
                 details={"from": old.value, "to": body.status.value})
    db.commit()
    return animal_out(db, a, user)


@router.post("/animals/{animal_id}/identifiers", response_model=IdentifierOut, status_code=201)
def add_identifier(animal_id: uuid.UUID, body: IdentifierIn, user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    a = get_animal_or_404(db, user, animal_id, "write" if user.role == Role.farmer else "health_write")
    row = _add_identifier(db, a, body, user)
    audit.record(db, action="identifier.add", entity_type="animal_identifier", entity_id=row.id, actor=user,
                 farm_id=a.farm_id, details={"kind": body.kind.value, "value": body.value})
    db.commit()
    db.refresh(row)
    return row


@router.post("/animals/{animal_id}/identifiers/{ident_id}/verify", response_model=IdentifierOut)
def verify_identifier(animal_id: uuid.UUID, ident_id: uuid.UUID, verified: bool = True,
                      user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """An authorised vet/field officer records that they physically checked the tag. This is a human
    attestation, not a government-database verification."""
    if user.role != Role.vet:
        raise HTTPException(403, "only_vet_or_field_officer")
    a = get_animal_or_404(db, user, animal_id, "health_write")
    row = db.get(AnimalIdentifier, ident_id)
    if row is None or row.animal_id != a.id:
        raise HTTPException(404, "identifier_not_found")
    row.verification_status = VerificationStatus.verified if verified else VerificationStatus.disputed
    row.verified_by_id, row.verified_at = user.id, datetime.now(timezone.utc)
    audit.record(db, action="identifier.verify", entity_type="animal_identifier", entity_id=row.id, actor=user,
                 farm_id=a.farm_id, details={"result": row.verification_status.value})
    db.commit()
    return row


@router.get("/animals/{animal_id}/policies", response_model=list[PolicyOut])
def list_policies(animal_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    # Policies are insurance data, not part of the general animal profile.
    a = get_animal_or_404(db, user, animal_id, "insurance")
    return db.execute(sa.select(InsurancePolicy).where(InsurancePolicy.animal_id == a.id)).scalars().all()


@router.post("/animals/{animal_id}/policies", response_model=PolicyOut, status_code=201)
def add_policy(animal_id: uuid.UUID, body: PolicyIn, user: User = Depends(get_current_user),
               db: Session = Depends(get_db)):
    a = get_animal_or_404(db, user, animal_id, "write")
    p = InsurancePolicy(animal_id=a.id, **body.model_dump())
    db.add(p)
    db.flush()
    audit.record(db, action="policy.add", entity_type="insurance_policy", entity_id=p.id, actor=user, farm_id=a.farm_id)
    db.commit()
    return p


# ---------------- health ----------------
def _obs_out(db: Session, o: HealthObservation) -> ObservationOut:
    out = ObservationOut.model_validate(o)
    t = db.execute(sa.select(TriageAssessment).where(TriageAssessment.observation_id == o.id)).scalar()
    out.triage = TriageOut.model_validate(t) if t else None
    return out


@router.post("/animals/{animal_id}/observations", response_model=ObservationOut, status_code=201)
def add_observation(animal_id: uuid.UUID, body: ObservationIn, user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    a = get_animal_or_404(db, user, animal_id, "write" if user.role == Role.farmer else "health_write")
    data = body.model_dump(exclude_unset=True)
    if data.get("observed_at") is None:
        data.pop("observed_at", None)
    o = HealthObservation(animal_id=a.id, recorded_by_id=user.id, **data)
    db.add(o)
    db.flush()
    result = triage.assess(body.model_dump())
    t = TriageAssessment(observation_id=o.id, animal_id=a.id, **{**result, "level": TriageLevel(result["level"])})
    db.add(t)
    db.flush()
    events.timeline(db, a.id, event_type="observation", ref_type="observation", ref_id=o.id,
                    summary={"triage_level": t.level.value, "rules": [r["id"] for r in t.fired_rules]},
                    actor_id=user.id, occurred_at=o.observed_at)
    audit.record(db, action="observation.create", entity_type="observation", entity_id=o.id, actor=user,
                 farm_id=a.farm_id, details={"triage_level": t.level.value})
    db.commit()
    return _obs_out(db, o)


@router.get("/animals/{animal_id}/observations", response_model=list[ObservationOut])
def list_observations(animal_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    a = get_animal_or_404(db, user, animal_id, "health")
    rows = db.execute(sa.select(HealthObservation).where(HealthObservation.animal_id == a.id)
                      .order_by(HealthObservation.observed_at.desc())).scalars().all()
    return [_obs_out(db, o) for o in rows]


@router.get("/observations/{obs_id}", response_model=ObservationOut)
def get_observation(obs_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    o = db.get(HealthObservation, obs_id)
    if o is None:
        raise HTTPException(404, "observation_not_found")
    get_animal_or_404(db, user, o.animal_id, "health")
    return _obs_out(db, o)


@router.post("/animals/{animal_id}/vet-records", response_model=VetRecordOut, status_code=201)
def add_vet_record(animal_id: uuid.UUID, body: VetRecordIn, user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    a = get_animal_or_404(db, user, animal_id, "write" if user.role == Role.farmer else "health_write")
    r = VeterinaryRecord(animal_id=a.id, recorded_by_id=user.id, **body.model_dump())
    db.add(r)
    db.flush()
    events.timeline(db, a.id, event_type="vet_visit", ref_type="vet_record", ref_id=r.id,
                    summary={"vet_name": r.vet_name, "recorded_by_role": user.role.value}, actor_id=user.id)
    audit.record(db, action="vet_record.create", entity_type="vet_record", entity_id=r.id, actor=user, farm_id=a.farm_id)
    db.commit()
    return r


@router.get("/animals/{animal_id}/vet-records", response_model=list[VetRecordOut])
def list_vet_records(animal_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    a = get_animal_or_404(db, user, animal_id, "health")
    return db.execute(sa.select(VeterinaryRecord).where(VeterinaryRecord.animal_id == a.id)
                      .order_by(VeterinaryRecord.visit_date.desc())).scalars().all()


@router.post("/animals/{animal_id}/bcs", response_model=BcsOut, status_code=201)
def add_bcs(animal_id: uuid.UUID, body: BcsIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    a = get_animal_or_404(db, user, animal_id, "write" if user.role == Role.farmer else "health_write")
    r = BodyConditionScore(animal_id=a.id, assessed_by_id=user.id, assessor_role=user.role.value, **body.model_dump())
    db.add(r)
    db.flush()
    events.timeline(db, a.id, event_type="bcs", ref_type="bcs", ref_id=r.id,
                    summary={"score": r.score, "assessor_role": r.assessor_role}, actor_id=user.id)
    audit.record(db, action="bcs.create", entity_type="bcs", entity_id=r.id, actor=user, farm_id=a.farm_id,
                 details={"score": r.score})
    db.commit()
    return r


@router.get("/animals/{animal_id}/bcs", response_model=list[BcsOut])
def list_bcs(animal_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    a = get_animal_or_404(db, user, animal_id, "health")
    return db.execute(sa.select(BodyConditionScore).where(BodyConditionScore.animal_id == a.id)
                      .order_by(BodyConditionScore.assessed_on.desc())).scalars().all()


HEALTH_EVENTS = {"observation", "vet_visit", "bcs", "recording_result", "recording_submitted"}


@router.get("/animals/{animal_id}/timeline", response_model=list[TimelineOut])
def animal_timeline(animal_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    a = get_animal_or_404(db, user, animal_id, "profile")
    rows = db.execute(sa.select(TimelineEvent).where(TimelineEvent.animal_id == a.id)
                      .order_by(TimelineEvent.occurred_at.desc()).limit(200)).scalars().all()
    if not can_access_farm(db, user, db.get(Farm, a.farm_id), "health"):
        rows = [r for r in rows if r.event_type not in HEALTH_EVENTS]
    return rows


@router.get("/animals/{animal_id}/export", response_class=HTMLResponse)
def export_health_history(animal_id: uuid.UUID, user: User = Depends(get_current_user),
                          db: Session = Depends(get_db)):
    """Printable health history for a veterinary consultation (browser 'Save as PDF')."""
    a = get_animal_or_404(db, user, animal_id, "health")
    farm = db.get(Farm, a.farm_id)
    obs = db.execute(sa.select(HealthObservation).where(HealthObservation.animal_id == a.id)
                     .order_by(HealthObservation.observed_at.desc())).scalars().all()
    vets = db.execute(sa.select(VeterinaryRecord).where(VeterinaryRecord.animal_id == a.id)
                      .order_by(VeterinaryRecord.visit_date.desc())).scalars().all()
    bcs = db.execute(sa.select(BodyConditionScore).where(BodyConditionScore.animal_id == a.id)
                     .order_by(BodyConditionScore.assessed_on.desc())).scalars().all()
    e = html.escape
    rows = []
    for o in obs:
        t = db.execute(sa.select(TriageAssessment).where(TriageAssessment.observation_id == o.id)).scalar()
        signs = ", ".join(f"{k}={v}" for k, v in (t.inputs_used if t else {}).items()) or "—"
        rows.append(f"<tr><td>{o.observed_at:%Y-%m-%d %H:%M}</td><td>{e(signs)}</td>"
                    f"<td>{e(t.level.value if t else '—')}</td><td>{e(', '.join(r['id'] for r in (t.fired_rules if t else [])))}</td>"
                    f"<td>{e(o.notes or '')}</td></tr>")
    vrows = "".join(f"<tr><td>{v.visit_date}</td><td>{e(v.vet_name or '')}</td><td>{e(v.findings or '')}</td>"
                    f"<td>{e(v.treatment or '')}</td></tr>" for v in vets)
    brows = "".join(f"<tr><td>{b.assessed_on}</td><td>{b.score}</td><td>{e(b.assessor_role)}</td></tr>" for b in bcs)
    from app.models import ModelRun, RecordingSession, ModelVersion
    mruns = db.execute(sa.select(ModelRun).join(RecordingSession, ModelRun.recording_id == RecordingSession.id)
        .where(RecordingSession.animal_id == a.id).order_by(ModelRun.created_at.desc())).scalars().all()
    mrows = "".join(f"<tr><td>{e(r.task)}</td><td>{e(r.status)}</td><td>{e((db.get(ModelVersion,r.model_version_id).version if r.model_version_id and db.get(ModelVersion,r.model_version_id) else 'n/a'))}</td>"
        f"<td>{e(str(r.quality))}</td><td>{e(str(r.output))}</td><td>{e(str(r.uncertainty))}</td><td>{e(r.failure_reason or '')}</td></tr>" for r in mruns)
    ids = "".join(f"<li>{e(i.kind.value)}: {e(i.value)} ({e(i.verification_status.value)}, source {e(i.source.value)})</li>"
                  for i in a.identifiers)
    audit.record(db, action="animal.export", entity_type="animal", entity_id=a.id, actor=user, farm_id=a.farm_id)
    db.commit()
    doc = f"""<!doctype html><html><head><meta charset="utf-8"><title>Health history {e(a.local_id)}</title>
<style>body{{font-family:system-ui,sans-serif;margin:24px;color:#1c2b20}}table{{border-collapse:collapse;width:100%;margin:8px 0 20px}}
td,th{{border:1px solid #c8d2c9;padding:6px;font-size:13px;text-align:left;vertical-align:top}}th{{background:#eef3ee}}
.note{{background:#fff8e6;border:1px solid #e8d49a;padding:8px;font-size:12px}}</style></head><body>
<h1>Animal health history — {e(a.name or a.local_id)} ({e(a.local_id)})</h1>
<p>{e(a.species.value)} · {e(a.breed or 'breed not recorded')} · {e(a.sex.value)} · approx. birth year {a.approx_birth_year or '—'} ·
farm {e(farm.name)}, {e(farm.village or '')} {e(farm.district or '')}</p><ul>{ids or '<li>No identifiers recorded</li>'}</ul>
<p class="note">Generated {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC by MaaduCare. Observations are reported by the farmer or
field staff. Triage levels are rule-based referral guidance ({triage.ENGINE_VERSION}), <b>not diagnoses</b>.</p>
<h2>Observations &amp; triage</h2><table><tr><th>When</th><th>Reported signs</th><th>Triage</th><th>Rules</th><th>Notes</th></tr>
{''.join(rows) or '<tr><td colspan=5>None</td></tr>'}</table>
<h2>Veterinary records</h2><table><tr><th>Date</th><th>Vet</th><th>Findings</th><th>Treatment</th></tr>{vrows or '<tr><td colspan=4>None</td></tr>'}</table>
<h2>Body condition scores (manual, 1–5)</h2><table><tr><th>Date</th><th>Score</th><th>Assessed by</th></tr>{brows or '<tr><td colspan=3>None</td></tr>'}</table>
<h2>Model outputs (decision support only)</h2><table><tr><th>Task</th><th>Status</th><th>Version</th><th>Quality</th><th>Output</th><th>Uncertainty</th><th>Failure</th></tr>{mrows or '<tr><td colspan=7>None</td></tr>'}</table>
</body></html>"""
    return HTMLResponse(doc)
