"""Authentication dependencies and farm-level authorisation.

Authorisation model (docs/SECURITY_AND_PRIVACY.md):
* Farmers: full access to farms they own or are members of.
* Institutional roles: access ONLY to farms where their organisation holds an active FarmAccessGrant,
  intersected with a per-role ceiling — so a vet, an insurer and a co-op admin never get identical data.
* Platform admin: read access for support/audit; every access is still audited where it matters.
Records the caller cannot see return 404 (not 403) so IDs cannot be probed.
"""
from __future__ import annotations

import uuid
from typing import Literal

import jwt
import sqlalchemy as sa
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import decode_access_token
from app.models import Animal, Farm, FarmAccessGrant, FarmMembership, User
from app.models.enums import Role

Scope = Literal["profile", "health", "health_write", "media", "insurance", "environment", "write"]

ROLE_CEILING: dict[Role, set[str]] = {
    Role.vet: {"profile", "health", "health_write", "media", "environment"},
    Role.insurer: {"profile", "media", "insurance"},
    Role.coop_admin: {"profile", "health", "environment"},
    Role.platform_admin: {"profile", "health", "media", "insurance", "environment"},
}

# Every listed grant column must be true for the scope.
GRANT_FIELD: dict[str, tuple[str, ...]] = {
    "profile": ("can_view_profile",),
    "health": ("can_view_health",),
    "health_write": ("can_view_health", "can_add_health_records"),
    "media": ("can_view_media",),
    "insurance": ("can_review_insurance",),
    "environment": ("can_view_profile",),
}


def _grant_conditions(scope: str):
    return [getattr(FarmAccessGrant, f).is_(True) for f in GRANT_FIELD[scope]]

_bearer = HTTPBearer(auto_error=False)


def get_current_user(
    request: Request, creds: HTTPAuthorizationCredentials | None = Depends(_bearer), db: Session = Depends(get_db)
) -> User:
    if creds is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "not_authenticated")
    try:
        payload = decode_access_token(creds.credentials)
        user_id = uuid.UUID(payload["sub"])
    except (jwt.PyJWTError, ValueError, KeyError):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid_token")
    user = db.get(User, user_id)
    if user is None or not user.is_active or payload.get("ver", 0) != user.token_version:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid_token")
    # Read by the request middleware: every platform-admin read is written to the audit log.
    request.state.actor = (user.id, user.role.value)
    return user


def require_roles(*roles: Role):
    def dep(user: User = Depends(get_current_user)) -> User:
        if user.role not in roles:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "forbidden_role")
        return user

    return dep


def is_farmer_of(db: Session, user: User, farm: Farm) -> bool:
    if user.role != Role.farmer:
        return False
    if farm.owner_id == user.id:
        return True
    return (
        db.execute(
            sa.select(FarmMembership.id).where(FarmMembership.farm_id == farm.id, FarmMembership.user_id == user.id)
        ).first()
        is not None
    )


def is_farm_owner(user: User, farm: Farm) -> bool:
    """Only the owner (the data principal) may change sharing grants or farm details."""
    return user.role == Role.farmer and farm.owner_id == user.id


def can_access_farm(db: Session, user: User, farm: Farm, scope: Scope) -> bool:
    if user.role == Role.farmer:
        return is_farmer_of(db, user, farm)
    ceiling = ROLE_CEILING.get(user.role, set())
    if scope not in ceiling:
        return False
    if user.role == Role.platform_admin:
        return True
    if user.organisation_id is None:
        return False
    return (
        db.execute(
            sa.select(FarmAccessGrant.id).where(
                FarmAccessGrant.farm_id == farm.id,
                FarmAccessGrant.organisation_id == user.organisation_id,
                FarmAccessGrant.revoked_at.is_(None),
                *_grant_conditions(scope),
            )
        ).first()
        is not None
    )


def accessible_farm_ids_query(user: User, scope: Scope):
    """SELECT of farm ids the user may access with ``scope`` (for list endpoints)."""
    if user.role == Role.farmer:
        owned = sa.select(Farm.id).where(Farm.owner_id == user.id)
        member = sa.select(FarmMembership.farm_id).where(FarmMembership.user_id == user.id)
        return owned.union(member)
    if scope not in ROLE_CEILING.get(user.role, set()):
        return sa.select(Farm.id).where(sa.false())
    if user.role == Role.platform_admin:
        return sa.select(Farm.id)
    return sa.select(FarmAccessGrant.farm_id).where(
        FarmAccessGrant.organisation_id == user.organisation_id,
        FarmAccessGrant.revoked_at.is_(None),
        *_grant_conditions(scope),
    )


def get_farm_or_404(db: Session, user: User, farm_id: uuid.UUID, scope: Scope) -> Farm:
    farm = db.get(Farm, farm_id)
    if farm is None or not can_access_farm(db, user, farm, scope):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "farm_not_found")
    return farm


def get_animal_or_404(db: Session, user: User, animal_id: uuid.UUID, scope: Scope) -> Animal:
    animal = db.get(Animal, animal_id)
    if animal is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "animal_not_found")
    farm = db.get(Farm, animal.farm_id)
    if farm is None or not can_access_farm(db, user, farm, scope):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "animal_not_found")
    return animal
