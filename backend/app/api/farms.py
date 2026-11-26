from __future__ import annotations

import uuid
from datetime import datetime, timezone

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core import audit
from app.core.db import get_db
from app.core.deps import accessible_farm_ids_query, get_current_user, get_farm_or_404, is_farm_owner
from app.models import Animal, Farm, FarmAccessGrant, Organisation, User
from app.models.enums import Role
from app.schemas.common import FarmIn, FarmOut, FarmPatch, GrantIn, GrantOut, OrgOut

router = APIRouter(tags=["farms"])


def _round(v: float | None) -> float | None:
    return round(v, 2) if v is not None else None  # ~1 km: enough for weather, avoids exact homestead location


def _farm_out(db: Session, farm: Farm) -> FarmOut:
    out = FarmOut.model_validate(farm)
    out.animal_count = db.execute(sa.select(sa.func.count(Animal.id)).where(Animal.farm_id == farm.id)).scalar() or 0
    return out


@router.get("/farms", response_model=list[FarmOut])
def list_farms(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    ids = accessible_farm_ids_query(user, "profile")
    farms = db.execute(sa.select(Farm).where(Farm.id.in_(ids)).order_by(Farm.created_at)).scalars().all()
    return [_farm_out(db, f) for f in farms]


@router.post("/farms", response_model=FarmOut, status_code=201)
def create_farm(body: FarmIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if user.role != Role.farmer:
        raise HTTPException(403, "only_farmers_create_farms")
    data = body.model_dump()
    data["latitude"], data["longitude"] = _round(data["latitude"]), _round(data["longitude"])
    farm = Farm(owner_id=user.id, **data)
    db.add(farm)
    db.flush()
    audit.record(db, action="farm.create", entity_type="farm", entity_id=farm.id, actor=user, farm_id=farm.id)
    db.commit()
    return _farm_out(db, farm)


@router.get("/farms/{farm_id}", response_model=FarmOut)
def get_farm(farm_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return _farm_out(db, get_farm_or_404(db, user, farm_id, "profile"))


@router.patch("/farms/{farm_id}", response_model=FarmOut)
def update_farm(farm_id: uuid.UUID, body: FarmPatch, user: User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    farm = get_farm_or_404(db, user, farm_id, "write")
    if not is_farm_owner(user, farm):
        raise HTTPException(403, "only_farm_owner")
    data = body.model_dump(exclude_unset=True)
    for k in ("latitude", "longitude"):
        if k in data:
            data[k] = _round(data[k])
    for k, v in data.items():
        setattr(farm, k, v)
    audit.record(db, action="farm.update", entity_type="farm", entity_id=farm.id, actor=user, farm_id=farm.id,
                 details={"fields": sorted(data)})
    db.commit()
    return _farm_out(db, farm)


@router.get("/organisations", response_model=list[OrgOut])
def list_orgs(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return db.execute(sa.select(Organisation).order_by(Organisation.name)).scalars().all()


@router.get("/farms/{farm_id}/grants", response_model=list[GrantOut])
def list_grants(farm_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    farm = get_farm_or_404(db, user, farm_id, "write")
    return db.execute(sa.select(FarmAccessGrant).where(FarmAccessGrant.farm_id == farm.id)
                      .order_by(FarmAccessGrant.granted_at.desc())).scalars().all()


@router.post("/farms/{farm_id}/grants", response_model=GrantOut, status_code=201)
def create_grant(farm_id: uuid.UUID, body: GrantIn, user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    """The farmer (data principal) decides which institution sees what about their farm."""
    farm = get_farm_or_404(db, user, farm_id, "write")
    if not is_farm_owner(user, farm):
        raise HTTPException(403, "only_farm_owner")
    if db.get(Organisation, body.organisation_id) is None:
        raise HTTPException(404, "organisation_not_found")
    for g in db.execute(sa.select(FarmAccessGrant).where(
            FarmAccessGrant.farm_id == farm.id, FarmAccessGrant.organisation_id == body.organisation_id,
            FarmAccessGrant.revoked_at.is_(None))).scalars():
        g.revoked_at = datetime.now(timezone.utc)  # replace, keeping history
    g = FarmAccessGrant(farm_id=farm.id, granted_by_id=user.id, **body.model_dump())
    db.add(g)
    db.flush()
    audit.record(db, action="grant.create", entity_type="farm_access_grant", entity_id=g.id, actor=user,
                 farm_id=farm.id, details=body.model_dump(mode="json"))
    db.commit()
    db.refresh(g)
    return g


@router.delete("/farms/{farm_id}/grants/{grant_id}", status_code=204)
def revoke_grant(farm_id: uuid.UUID, grant_id: uuid.UUID, user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    farm = get_farm_or_404(db, user, farm_id, "write")
    if not is_farm_owner(user, farm):
        raise HTTPException(403, "only_farm_owner")
    g = db.get(FarmAccessGrant, grant_id)
    if g is None or g.farm_id != farm.id:
        raise HTTPException(404, "grant_not_found")
    if g.revoked_at is not None:
        return  # already revoked: keep the original revocation time, no duplicate audit entry
    g.revoked_at = datetime.now(timezone.utc)
    audit.record(db, action="grant.revoke", entity_type="farm_access_grant", entity_id=g.id, actor=user,
                 farm_id=farm.id)
    db.commit()
