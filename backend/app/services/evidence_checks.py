"""Evidence anomaly detection (owner: Member 2).

Every check produces an EvidenceFlag for HUMAN REVIEW. Flags never change case status, never merge
animals and never label anyone as fraudulent. Explanations are phrased as observations.
"""
from __future__ import annotations

import math
import uuid
from datetime import datetime, timedelta, timezone

import sqlalchemy as sa
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import Animal, AnimalIdentifier, EvidenceFlag, EvidenceItem, Farm, InsuranceCase, MediaAsset
from app.models.enums import (
    AnimalStatus,
    CaseType,
    EvidenceRole,
    FlagSeverity,
    FlagType,
    IdentifierKind,
    UploadStatus,
)
from app.services import media as mediasvc

CHECKS_VERSION = "evidence-checks-1.0"
LOCATION_MAX_KM = 25.0

REQUIRED_ROLES: dict[CaseType, list[EvidenceRole]] = {
    CaseType.enrolment: [EvidenceRole.registration_photo, EvidenceRole.ear_tag_photo],
    CaseType.death_claim: [EvidenceRole.ear_tag_photo, EvidenceRole.incident_photo],
    CaseType.injury_claim: [EvidenceRole.ear_tag_photo, EvidenceRole.incident_photo],
    CaseType.other: [],
}


def _flag(db: Session, *, flag_type: FlagType, severity: FlagSeverity, farm_id: uuid.UUID,
          explanation: str, details: dict, animal_id=None, case_id=None, media_asset_id=None,
          related_key: str | None = None) -> EvidenceFlag | None:
    """Insert unless an identical flag already exists (idempotent re-processing)."""
    existing = db.execute(
        sa.select(EvidenceFlag.id).where(
            EvidenceFlag.flag_type == flag_type,
            EvidenceFlag.media_asset_id.is_(None) if media_asset_id is None else EvidenceFlag.media_asset_id == media_asset_id,
            EvidenceFlag.related_key.is_(None) if related_key is None else EvidenceFlag.related_key == related_key,
            EvidenceFlag.case_id.is_(None) if case_id is None else EvidenceFlag.case_id == case_id,
            EvidenceFlag.animal_id.is_(None) if animal_id is None else EvidenceFlag.animal_id == animal_id,
        )
    ).first()
    if existing:
        return None
    f = EvidenceFlag(flag_type=flag_type, severity=severity, farm_id=farm_id, animal_id=animal_id, case_id=case_id,
                     media_asset_id=media_asset_id, related_key=related_key, explanation=explanation,
                     details=details)
    db.add(f)
    db.flush()
    return f


def _cases_using(db: Session, asset_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[uuid.UUID]]:
    if not asset_ids:
        return {}
    rows = db.execute(
        sa.select(EvidenceItem.media_asset_id, EvidenceItem.case_id).where(EvidenceItem.media_asset_id.in_(asset_ids))
    ).all()
    out: dict[uuid.UUID, list[uuid.UUID]] = {}
    for a, c in rows:
        out.setdefault(a, []).append(c)
    return out


def check_asset(db: Session, asset: MediaAsset) -> list[dict]:
    """Run file-level checks for one stored asset. Returns a list of finding dicts (also persisted as flags)."""
    findings: list[dict] = []
    s = get_settings()
    others_q = sa.select(MediaAsset).where(
        MediaAsset.id != asset.id, MediaAsset.deleted_at.is_(None), MediaAsset.upload_status == UploadStatus.stored
    )

    # 1–3. Exact duplicates (SHA-256)
    if asset.sha256:
        dups = list(db.execute(others_q.where(MediaAsset.sha256 == asset.sha256)).scalars())
        for d in dups:
            other_animal = d.animal_id != asset.animal_id
            ftype = FlagType.cross_animal_reuse if other_animal else FlagType.exact_duplicate
            sev = FlagSeverity.high if other_animal else FlagSeverity.info
            expl = ("An identical file (same SHA-256) was previously submitted for a different animal record."
                    if other_animal else "This exact file was already submitted earlier for the same animal.")
            f = _flag(db, flag_type=ftype, severity=sev, farm_id=asset.farm_id, animal_id=asset.animal_id,
                      media_asset_id=asset.id, related_key=str(d.id), explanation=expl,
                      details={"check": "sha256", "sha256": asset.sha256, "other_asset_id": str(d.id),
                               "other_animal_id": str(d.animal_id) if d.animal_id else None,
                               "other_farm_id": str(d.farm_id), "other_uploaded_at": d.created_at.isoformat(),
                               "same_farm": d.farm_id == asset.farm_id})
            findings.append({"type": ftype.value, "other_asset_id": str(d.id), "new": f is not None})
            if other_animal:
                # Mirror flag on the earlier record, so a reviewer of EITHER animal/case sees the reuse.
                _flag(db, flag_type=ftype, severity=sev, farm_id=d.farm_id, animal_id=d.animal_id,
                      media_asset_id=d.id, related_key=str(asset.id),
                      explanation="An identical file (same SHA-256) was later submitted for a different animal record.",
                      details={"check": "sha256", "sha256": asset.sha256, "other_asset_id": str(asset.id),
                               "other_animal_id": str(asset.animal_id) if asset.animal_id else None,
                               "other_farm_id": str(asset.farm_id), "same_farm": d.farm_id == asset.farm_id})

    # Near duplicates (perceptual hash) — catches re-compressed / resized copies.
    if asset.phash:
        cands = db.execute(
            sa.select(MediaAsset.id, MediaAsset.phash, MediaAsset.animal_id, MediaAsset.farm_id, MediaAsset.sha256)
            .where(MediaAsset.id != asset.id, MediaAsset.phash.is_not(None), MediaAsset.deleted_at.is_(None))
        ).all()
        for cid, ph, c_animal, c_farm, c_sha in cands:
            if c_sha and c_sha == asset.sha256:
                continue  # already reported as exact duplicate
            dist = mediasvc.hamming(asset.phash, ph)
            if dist <= s.phash_near_duplicate_distance:
                other_animal = c_animal != asset.animal_id
                sev = FlagSeverity.warning if other_animal else FlagSeverity.info
                expl = (f"This image is visually near-identical (pHash distance {dist}/64) to media submitted for "
                        f"{'a different animal' if other_animal else 'the same animal'}. It may be a re-saved copy "
                        f"of the same photo — or a genuinely similar scene. Compare them side by side.")
                f = _flag(db, flag_type=FlagType.near_duplicate, severity=sev, farm_id=asset.farm_id,
                          animal_id=asset.animal_id, media_asset_id=asset.id, related_key=str(cid),
                          explanation=expl,
                          details={"check": "phash", "distance": dist, "threshold": s.phash_near_duplicate_distance,
                                   "other_asset_id": str(cid), "other_animal_id": str(c_animal) if c_animal else None,
                                   "different_animal": other_animal})
                findings.append({"type": "near_duplicate", "distance": dist, "other_asset_id": str(cid),
                                 "new": f is not None})

    # Timestamp sanity
    now = datetime.now(timezone.utc)
    cap = asset.client_captured_at
    if cap is not None:
        cap = cap if cap.tzinfo else cap.replace(tzinfo=timezone.utc)
        if cap > now + timedelta(minutes=10):
            f = _flag(db, flag_type=FlagType.timestamp_anomaly, severity=FlagSeverity.warning, farm_id=asset.farm_id,
                      animal_id=asset.animal_id, media_asset_id=asset.id, related_key="future_capture",
                      explanation="The capture time reported by the phone is in the future. The phone clock may be wrong.",
                      details={"client_captured_at": cap.isoformat(), "server_received_at": now.isoformat()})
            findings.append({"type": "timestamp_anomaly", "reason": "future_capture", "new": f is not None})
    ct = (asset.media_info or {}).get("creation_time")
    if ct and cap is not None:
        try:
            embedded = datetime.fromisoformat(ct.replace("Z", "+00:00"))
            if abs((embedded - cap).total_seconds()) > 86400 and asset.capture_source == "camera":
                f = _flag(db, flag_type=FlagType.timestamp_anomaly, severity=FlagSeverity.info, farm_id=asset.farm_id,
                          animal_id=asset.animal_id, media_asset_id=asset.id, related_key="embedded_time_mismatch",
                          explanation="The time stored inside the video file differs by more than a day from the "
                                      "time the app recorded it. This can happen with phone clock or file-copy issues.",
                          details={"embedded_creation_time": ct, "client_captured_at": cap.isoformat()})
                findings.append({"type": "timestamp_anomaly", "reason": "embedded_time_mismatch", "new": f is not None})
        except ValueError:
            pass

    # Optional location consistency (only when the farmer explicitly shared location for this capture)
    if asset.latitude is not None and asset.longitude is not None:
        farm = db.get(Farm, asset.farm_id)
        if farm and farm.latitude is not None and farm.longitude is not None:
            km = haversine_km(asset.latitude, asset.longitude, farm.latitude, farm.longitude)
            if km > LOCATION_MAX_KM:
                f = _flag(db, flag_type=FlagType.location_inconsistency, severity=FlagSeverity.warning,
                          farm_id=asset.farm_id, animal_id=asset.animal_id, media_asset_id=asset.id,
                          related_key="farm_distance",
                          explanation=f"Shared capture location is about {km:.0f} km from the registered farm location. "
                                      "The animal may have been elsewhere (e.g. a vet visit or market).",
                          details={"distance_km": round(km, 1), "threshold_km": LOCATION_MAX_KM})
                findings.append({"type": "location_inconsistency", "distance_km": round(km, 1), "new": f is not None})
    return findings


def check_case_reuse(db: Session, item: EvidenceItem) -> list[dict]:
    """When media is attached to a case: flag if the same file (or an exact copy) backs another case."""
    asset = db.get(MediaAsset, item.media_asset_id)
    case = db.get(InsuranceCase, item.case_id)
    findings: list[dict] = []
    same_file_ids = [asset.id]
    if asset.sha256:
        same_file_ids += [i for (i,) in db.execute(
            sa.select(MediaAsset.id).where(MediaAsset.sha256 == asset.sha256, MediaAsset.id != asset.id)).all()]
    near_ids = []
    if asset.phash:
        for cid, ph in db.execute(sa.select(MediaAsset.id, MediaAsset.phash).where(
                MediaAsset.phash.is_not(None), MediaAsset.id.not_in(same_file_ids),
                MediaAsset.deleted_at.is_(None), MediaAsset.upload_status == UploadStatus.stored)).all():
            if mediasvc.hamming(asset.phash, ph) <= get_settings().phash_near_duplicate_distance:
                near_ids.append(cid)
    usage = _cases_using(db, same_file_ids + near_ids)
    for aid, case_ids in usage.items():
        for other_case_id in case_ids:
            if other_case_id == case.id:
                continue
            other = db.get(InsuranceCase, other_case_id)
            exact = aid in same_file_ids
            f = _flag(db, flag_type=FlagType.cross_case_reuse, severity=FlagSeverity.high if exact else FlagSeverity.warning,
                      farm_id=case.farm_id, animal_id=case.animal_id, case_id=case.id, media_asset_id=asset.id,
                      related_key=str(other_case_id),
                      explanation=(f"{'The same file' if exact else 'A visually near-identical image'} is also used as "
                                   f"evidence in case {other.reference}. Please compare both cases."),
                      details={"other_case_id": str(other_case_id), "other_case_reference": other.reference,
                               "match": "sha256" if exact else "phash", "other_asset_id": str(aid)})
            findings.append({"type": "cross_case_reuse", "other_case": other.reference, "new": f is not None})
    return findings


def check_identifier_conflict(db: Session, ident: AnimalIdentifier) -> EvidenceFlag | None:
    """Same tag number recorded on another *active* animal → flag both sides for review (never auto-merge)."""
    if ident.kind not in (IdentifierKind.pashu_aadhaar, IdentifierKind.ear_tag, IdentifierKind.insurance_tag):
        return None
    clashes = db.execute(
        sa.select(AnimalIdentifier, Animal)
        .join(Animal, Animal.id == AnimalIdentifier.animal_id)
        .where(AnimalIdentifier.kind == ident.kind, AnimalIdentifier.value == ident.value,
               AnimalIdentifier.animal_id != ident.animal_id, Animal.status == AnimalStatus.active)
    ).all()
    animal = db.get(Animal, ident.animal_id)
    flag = None
    for other_ident, other_animal in clashes:
        flag = _flag(db, flag_type=FlagType.identifier_conflict, severity=FlagSeverity.high, farm_id=animal.farm_id,
                     animal_id=animal.id, related_key=f"{ident.kind.value}:{ident.value}:{other_animal.id}",
                     explanation=f"The {ident.kind.value.replace('_', ' ')} number {ident.value} is also recorded for "
                                 f"another active animal. One of the entries may be a typing mistake, or the tag may "
                                 f"have been moved. Needs verification.",
                     details={"kind": ident.kind.value, "value": ident.value, "other_animal_id": str(other_animal.id),
                              "other_farm_id": str(other_animal.farm_id),
                              "same_farm": other_animal.farm_id == animal.farm_id})
    return flag


def case_checklist(db: Session, case: InsuranceCase) -> dict:
    """Missing/inconsistent evidence summary — computed on read, so it always reflects current state."""
    roles_present = {e.role for e in case.evidence}
    required = REQUIRED_ROLES.get(case.case_type, [])
    missing = [r.value for r in required if r not in roles_present]
    animal = db.get(Animal, case.animal_id)
    notes = []
    if case.incident_date and animal and animal.registration_date and case.incident_date < animal.registration_date:
        notes.append("incident_before_registration")
    if case.case_type == CaseType.death_claim and animal and animal.status not in (AnimalStatus.deceased,):
        notes.append("animal_not_marked_deceased")
    idents = [i for i in (animal.identifiers if animal else []) if i.kind == IdentifierKind.pashu_aadhaar]
    if not idents:
        notes.append("no_national_tag_recorded")
    return {"required_roles": [r.value for r in required], "missing_roles": missing, "consistency_notes": notes}


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))
