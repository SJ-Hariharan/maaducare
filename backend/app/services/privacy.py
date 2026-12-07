"""Erasure execution, legal holds and the self-service data export.

Erasure is executed by an authorised operator (never automatically) after the organisation's identity
check. It removes personal content and media bytes, and keeps structural rows as anonymised tombstones
so foreign keys, the audit chain and other people's records stay valid. Everything under a legal hold or
used as insurance evidence is retained and counted in the report. Re-running is safe (idempotent): once
holds are released, run it again to finish.

Restores: every executed erasure is also written to the erasure ledger (``ledger/erasures/<id>.json`` in
storage, UUIDs only). After restoring a backup, ``python -m app.cli reapply-erasures`` re-applies them so
a restore never resurrects erased data (docs/BACKUP_RESTORE.md).
"""
from __future__ import annotations

import json
import secrets
import uuid
from datetime import datetime, timezone

import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.core import audit
from app.core.security import hash_password
from app.core.storage import get_storage
from app.models import (Animal, AnimalIdentifier, BodyConditionScore, Consent, EnvironmentalAlert, EvidenceItem,
                        Farm, FarmAccessGrant, HealthObservation, InsuranceCase, LegalHold, MediaAsset, Notification,
                        PrivacyRequest, RecordingSession, User, VeterinaryRecord, WeatherObservation)
from app.models import ModelRun, MuzzleTemplate, AnalysisResult
from app.models.privacy import LegalHoldScope
from app.services.storage_ops import purge_asset

ERASED = "[erased]"


def active_holds(db: Session) -> dict[LegalHoldScope, set[uuid.UUID]]:
    out: dict[LegalHoldScope, set[uuid.UUID]] = {s: set() for s in LegalHoldScope}
    for scope, sid in db.execute(sa.select(LegalHold.scope, LegalHold.scope_id).where(LegalHold.released_at.is_(None))):
        out[scope].add(sid)
    return out


def holds_for_user(db: Session, user_id: uuid.UUID) -> int:
    holds = active_holds(db)
    farm_ids = set(db.execute(sa.select(Farm.id).where(Farm.owner_id == user_id)).scalars())
    animal_ids = set(db.execute(sa.select(Animal.id).where(Animal.farm_id.in_(farm_ids))).scalars()) if farm_ids else set()
    case_ids = set(db.execute(sa.select(InsuranceCase.id).where(InsuranceCase.farm_id.in_(farm_ids))).scalars()) \
        if farm_ids else set()
    return (int(user_id in holds[LegalHoldScope.user]) + len(farm_ids & holds[LegalHoldScope.farm])
            + len(animal_ids & holds[LegalHoldScope.animal]) + len(case_ids & holds[LegalHoldScope.insurance_case]))


def erase_user(db: Session, user_id: uuid.UUID, actor=None) -> dict:
    """Erase one data principal's personal data. Returns counts only (no personal data)."""
    user = db.get(User, user_id)
    if user is None:
        return {"user_found": False}
    holds = active_holds(db)
    now = datetime.now(timezone.utc)
    r = {"user_found": True, "media_purged": 0, "media_retained_evidence": 0, "media_retained_hold": 0,
         "animals_erased": 0, "animals_retained_hold": 0, "farms_erased": 0, "farms_retained_hold": 0,
         "identifiers_deleted": 0, "observations_redacted": 0, "vet_records_redacted": 0, "weather_rows_deleted": 0,
         "notifications_deleted": 0, "grants_revoked": 0, "account_anonymised": False, "account_retained_hold": False,
         "storage_failures": 0}
    evidence_assets = set(db.execute(sa.select(EvidenceItem.media_asset_id)).scalars())
    held_case_animals = set(db.execute(sa.select(InsuranceCase.animal_id).where(
        InsuranceCase.id.in_(holds[LegalHoldScope.insurance_case]))).scalars()) if holds[LegalHoldScope.insurance_case] else set()

    for farm in db.execute(sa.select(Farm).where(Farm.owner_id == user.id)).scalars().all():
        farm_held = farm.id in holds[LegalHoldScope.farm]
        any_animal_held = False
        for animal in db.execute(sa.select(Animal).where(Animal.farm_id == farm.id)).scalars().all():
            held = farm_held or animal.id in holds[LegalHoldScope.animal] or animal.id in held_case_animals
            if held:
                any_animal_held = True
                r["animals_retained_hold"] += 1
                continue
            for a in db.execute(sa.select(MediaAsset).where(MediaAsset.animal_id == animal.id)).scalars().all():
                if a.id in evidence_assets:  # insurance evidence retention (docs/PRIVACY_OPERATIONS.md)
                    r["media_retained_evidence"] += 1
                    any_animal_held = True
                    continue
                _erase_asset(db, a, now)
                r["media_purged"] += 1
            r["identifiers_deleted"] += db.execute(sa.delete(AnimalIdentifier).where(
                AnimalIdentifier.animal_id == animal.id)).rowcount or 0
            r["observations_redacted"] += db.execute(sa.update(HealthObservation).where(
                HealthObservation.animal_id == animal.id).values(notes=None)).rowcount or 0
            r["vet_records_redacted"] += db.execute(sa.update(VeterinaryRecord).where(
                VeterinaryRecord.animal_id == animal.id).values(vet_name=None, findings=None, treatment=None)).rowcount or 0
            db.execute(sa.update(BodyConditionScore).where(BodyConditionScore.animal_id == animal.id).values(note=None))
            animal.name, animal.notes, animal.profile_media_id = None, None, None
            r["animals_erased"] += 1
        # farm-level media not tied to an animal
        for a in db.execute(sa.select(MediaAsset).where(MediaAsset.farm_id == farm.id,
                                                        MediaAsset.animal_id.is_(None))).scalars().all():
            if a.id in evidence_assets or farm_held:
                r["media_retained_hold"] += 1
                continue
            _erase_asset(db, a, now)
            r["media_purged"] += 1
        db.execute(sa.update(RecordingSession).where(RecordingSession.farm_id == farm.id).values(client_ref=None))
        if farm_held or any_animal_held:
            r["farms_retained_hold"] += 1
            continue
        obs_ids = list(db.execute(sa.select(WeatherObservation.id).where(WeatherObservation.farm_id == farm.id)).scalars())
        if obs_ids:
            db.execute(sa.delete(EnvironmentalAlert).where(EnvironmentalAlert.weather_observation_id.in_(obs_ids)))
            r["weather_rows_deleted"] += db.execute(sa.delete(WeatherObservation).where(
                WeatherObservation.id.in_(obs_ids))).rowcount or 0
        r["grants_revoked"] += db.execute(sa.update(FarmAccessGrant).where(
            FarmAccessGrant.farm_id == farm.id, FarmAccessGrant.revoked_at.is_(None)).values(revoked_at=now)).rowcount or 0
        farm.name, farm.village, farm.district, farm.state = ERASED, None, None, None
        farm.latitude = farm.longitude = None
        r["farms_erased"] += 1

    # Media this person uploaded on other farms (e.g. a former member) — only their own, never others'.
    own_farms = set(db.execute(sa.select(Farm.id).where(Farm.owner_id == user.id)).scalars())
    for a in db.execute(sa.select(MediaAsset).where(MediaAsset.uploaded_by_id == user.id,
                                                    MediaAsset.deleted_at.is_(None))).scalars().all():
        if a.farm_id in own_farms:
            continue  # already handled (or deliberately retained) above
        if a.id in evidence_assets:
            r["media_retained_evidence"] += 1
            continue
        _erase_asset(db, a, now)
        r["media_purged"] += 1

    r["notifications_deleted"] = db.execute(sa.delete(Notification).where(Notification.user_id == user.id)).rowcount or 0
    db.execute(sa.update(PrivacyRequest).where(PrivacyRequest.user_id == user.id).values(details=None))
    if user.id in holds[LegalHoldScope.user]:
        r["account_retained_hold"] = True
    else:
        user.full_name = ERASED
        user.phone = f"erased-{secrets.token_hex(6)}"
        user.password_hash = hash_password(secrets.token_urlsafe(32))  # unusable
        user.is_active = False
        user.token_version += 1
        r["account_anonymised"] = True
    # Consent history is retained as the record of what was agreed (counsel to confirm the period).
    r["consent_rows_retained"] = db.execute(sa.select(sa.func.count(Consent.id)).where(Consent.user_id == user.id)).scalar()
    r["complete"] = not (r["media_retained_evidence"] or r["media_retained_hold"] or r["animals_retained_hold"]
                         or r["farms_retained_hold"] or r["account_retained_hold"])
    audit.record(db, action="privacy.erasure_executed", entity_type="user", entity_id=user.id, actor=actor,
                 details={k: v for k, v in r.items() if isinstance(v, (int, bool))})
    db.flush()
    # Bytes go only after the DB changes are durable; failures are retried by the sweeper (purged_at NULL).
    db.commit()
    for a in db.execute(sa.select(MediaAsset).where(MediaAsset.deleted_at.is_not(None),
                                                    MediaAsset.purged_at.is_(None))).scalars().all():
        if not purge_asset(db, a):
            r["storage_failures"] += 1
    return r


def _erase_asset(db: Session, a: MediaAsset, now: datetime) -> None:
    """Tombstone: bytes and every index that could re-identify or match the content are removed."""
    if a.deleted_at is None:
        a.deleted_at = now
    a.purged_at = None
    a.phash = None
    a.sha256 = None
    a.latitude = a.longitude = None
    a.original_filename = None
    a.media_info = None
    a.derived = []
    run_ids = list(db.execute(sa.select(ModelRun.id).where(ModelRun.media_asset_id == a.id)).scalars())
    if run_ids:
        db.execute(sa.delete(MuzzleTemplate).where(MuzzleTemplate.media_asset_id == a.id))
        db.execute(sa.delete(ModelRun).where(ModelRun.id.in_(run_ids)))
        db.execute(sa.delete(AnalysisResult).where(AnalysisResult.media_asset_id == a.id))


def write_ledger(request_id: uuid.UUID, user_id: uuid.UUID, complete: bool) -> None:
    entry = {"request_id": str(request_id), "user_id": str(user_id), "complete": complete,
             "executed_at": datetime.now(timezone.utc).isoformat()}
    get_storage().put_bytes(f"ledger/erasures/{request_id}.json", json.dumps(entry).encode(), "application/json")


def read_ledger() -> list[dict]:
    st = get_storage()
    out = []
    for key in st.list_keys("ledger/erasures/"):
        size = st.object_size(key) or 0
        if 0 < size < 10_000:
            try:
                out.append(json.loads(b"".join(st.iter_range(key, 0, size - 1))))
            except ValueError:
                continue
    return sorted(out, key=lambda e: e.get("executed_at", ""))


def data_export(db: Session, user: User) -> dict:
    """Self-service copy of the requester's own data (right of access). Media is listed, not embedded."""
    farms = db.execute(sa.select(Farm).where(Farm.owner_id == user.id)).scalars().all()
    out = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "account": {"id": str(user.id), "phone": user.phone, "full_name": user.full_name, "role": user.role.value,
                    "preferred_language": user.preferred_language, "created_at": user.created_at.isoformat()},
        "consents": [{"purpose": c.purpose.value, "granted": c.granted, "notice_version": c.notice_version,
                      "at": c.created_at.isoformat()} for c in db.execute(
            sa.select(Consent).where(Consent.user_id == user.id).order_by(Consent.created_at)).scalars()],
        "farms": [],
        "privacy_requests": [{"kind": p.kind.value, "status": p.status.value, "created_at": p.created_at.isoformat()}
                             for p in db.execute(sa.select(PrivacyRequest).where(PrivacyRequest.user_id == user.id))
                             .scalars()],
        "sharing": [],
    }
    for f in farms:
        animals = db.execute(sa.select(Animal).where(Animal.farm_id == f.id)).scalars().all()
        out["farms"].append({
            "id": str(f.id), "name": f.name, "village": f.village, "district": f.district, "state": f.state,
            "latitude": f.latitude, "longitude": f.longitude,
            "animals": [{
                "id": str(a.id), "local_id": a.local_id, "name": a.name, "species": a.species.value, "breed": a.breed,
                "status": a.status.value, "notes": a.notes,
                "identifiers": [{"kind": i.kind.value, "value": i.value, "verification": i.verification_status.value}
                                for i in a.identifiers],
                "observations": [{"observed_at": o.observed_at.isoformat(), "temperature_c": o.temperature_c,
                                  "notes": o.notes} for o in db.execute(sa.select(HealthObservation).where(
                                      HealthObservation.animal_id == a.id)).scalars()],
                "vet_records": [{"visit_date": v.visit_date.isoformat(), "vet_name": v.vet_name, "findings": v.findings,
                                 "treatment": v.treatment} for v in db.execute(sa.select(VeterinaryRecord).where(
                                     VeterinaryRecord.animal_id == a.id)).scalars()],
                "media": [{"id": str(m.id), "kind": m.kind.value, "stored_at": m.stored_at.isoformat() if m.stored_at else None,
                           "sha256": m.sha256, "deleted": m.deleted_at is not None}
                          for m in db.execute(sa.select(MediaAsset).where(MediaAsset.animal_id == a.id)).scalars()],
                "model_runs": [{"id": str(r.id), "task": r.task, "status": r.status,
                                "quality": r.quality, "output": r.output, "uncertainty": r.uncertainty,
                                "failure_reason": r.failure_reason}
                               for r in db.execute(sa.select(ModelRun).join(RecordingSession,
                                   ModelRun.recording_id == RecordingSession.id).where(RecordingSession.animal_id == a.id)).scalars()],
            } for a in animals],
        })
        out["sharing"] += [{"farm_id": str(g.farm_id), "organisation": g.organisation.name,
                            "granted_at": g.granted_at.isoformat(),
                            "revoked_at": g.revoked_at.isoformat() if g.revoked_at else None}
                           for g in db.execute(sa.select(FarmAccessGrant).where(FarmAccessGrant.farm_id == f.id)).scalars()]
    return out
