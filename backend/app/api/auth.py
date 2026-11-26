from __future__ import annotations

import time
from collections import defaultdict, deque

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core import audit
from app.core.db import get_db
from app.core.deps import get_current_user
from app.core.security import create_access_token, hash_password, verify_password
from app.models import Consent, MediaAsset, RecordingSession, User
from app.models.enums import ConsentPurpose, Role
from app.schemas.common import (ConsentIn, ConsentOut, LoginIn, PasswordChangeIn, RegisterIn, TokenOut, UserOut,
                                UserPatch)

router = APIRouter(prefix="/auth", tags=["auth"])
NOTICE_VERSION = "2026-11-v1"

# Simple per-process sliding-window limiter for login attempts. A multi-instance deployment should
# move this to Redis (docs/KNOWN_LIMITATIONS.md).
_attempts: dict[str, deque] = defaultdict(deque)
MAX_ATTEMPTS, WINDOW_S = 8, 300
_DUMMY_HASH = hash_password("not-a-real-password-placeholder")


MAX_ATTEMPTS_PER_PHONE = 20  # across all client addresses: limits credential stuffing on one account
_MAX_KEYS = 50_000


def _rate_limited(key: str, limit: int = MAX_ATTEMPTS) -> bool:
    now = time.monotonic()
    q = _attempts.get(key)  # .get(): checking must not create entries
    if q is None:
        return False
    while q and now - q[0] > WINDOW_S:
        q.popleft()
    if not q:
        _attempts.pop(key, None)
        return False
    return len(q) >= limit


def _record_failure(*keys: str) -> None:
    if len(_attempts) > _MAX_KEYS:  # bound memory: drop entries whose window has passed
        now = time.monotonic()
        for k in [k for k, q in _attempts.items() if not q or now - q[-1] > WINDOW_S]:
            _attempts.pop(k, None)
    for k in keys:
        _attempts[k].append(time.monotonic())


@router.post("/register", response_model=TokenOut, status_code=201)
def register(body: RegisterIn, db: Session = Depends(get_db)):
    if not body.consent_data_storage:
        raise HTTPException(422, "consent_data_storage_required")
    if db.execute(sa.select(User.id).where(User.phone == body.phone)).first():
        raise HTTPException(409, "phone_already_registered")
    user = User(phone=body.phone, full_name=body.full_name.strip(), password_hash=hash_password(body.password),
                role=Role.farmer, preferred_language=body.preferred_language)
    db.add(user)
    db.flush()
    for purpose, granted in ((ConsentPurpose.data_storage, True),
                             (ConsentPurpose.research_use, body.consent_research_use),
                             (ConsentPurpose.location, body.consent_location)):
        db.add(Consent(user_id=user.id, purpose=purpose, granted=granted, notice_version=NOTICE_VERSION))
    audit.record(db, action="user.register", entity_type="user", entity_id=user.id, actor=user,
                 details={"consents": {"research_use": body.consent_research_use, "location": body.consent_location}})
    db.commit()
    db.refresh(user)
    return TokenOut(access_token=create_access_token(user.id, user.role.value, user.token_version), user=UserOut.model_validate(user))


@router.post("/login", response_model=TokenOut)
def login(body: LoginIn, request: Request, db: Session = Depends(get_db)):
    phone = body.phone.replace(" ", "").replace("-", "")
    key = f"{phone}|{request.client.host if request.client else '-'}"
    phone_key = f"phone|{phone}"
    if _rate_limited(key) or _rate_limited(phone_key, MAX_ATTEMPTS_PER_PHONE):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "too_many_attempts")
    user = db.execute(sa.select(User).where(User.phone == phone)).scalar()
    ok = verify_password(body.password, user.password_hash if user else _DUMMY_HASH)  # same Argon2 cost either way
    if user is None or not user.is_active or not ok:
        _record_failure(key, phone_key)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid_credentials")
    _attempts.pop(key, None)
    return TokenOut(access_token=create_access_token(user.id, user.role.value, user.token_version), user=UserOut.model_validate(user))


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)):
    return user


@router.patch("/me", response_model=UserOut)
def update_me(body: UserPatch, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    for k, v in body.model_dump(exclude_unset=True).items():
        setattr(user, k, v)
    db.commit()
    db.refresh(user)
    return user


@router.get("/me/consents", response_model=list[ConsentOut])
def my_consents(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Latest consent per purpose."""
    rows = db.execute(sa.select(Consent).where(Consent.user_id == user.id).order_by(Consent.created_at)).scalars()
    latest: dict = {}
    for c in rows:
        latest[c.purpose] = c
    return list(latest.values())


@router.post("/me/consents", response_model=ConsentOut, status_code=201)
def set_consent(body: ConsentIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    if body.purpose == ConsentPurpose.data_storage and not body.granted:
        raise HTTPException(422, "withdraw_storage_consent_via_erasure_request")
    c = Consent(user_id=user.id, purpose=body.purpose, granted=body.granted, notice_version=NOTICE_VERSION)
    db.add(c)
    details: dict = {"purpose": body.purpose.value, "granted": body.granted}
    if body.purpose == ConsentPurpose.research_use and not body.granted:
        # Withdrawal applies to everything already submitted, not just future recordings.
        res = db.execute(sa.update(RecordingSession).where(
            RecordingSession.created_by_id == user.id, RecordingSession.consent_research.is_(True))
            .values(consent_research=False))
        details["recordings_withdrawn_from_research"] = res.rowcount
    if body.purpose == ConsentPurpose.location and not body.granted:
        res = db.execute(sa.update(MediaAsset).where(
            MediaAsset.uploaded_by_id == user.id, MediaAsset.latitude.is_not(None))
            .values(latitude=None, longitude=None))
        details["media_locations_cleared"] = res.rowcount
    audit.record(db, action="consent.change", entity_type="user", entity_id=user.id, actor=user, details=details)
    db.commit()
    db.refresh(c)
    return c


@router.post("/me/erasure-request", status_code=202)
def erasure_request(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Records a data-erasure request for the grievance officer. Insurance evidence under an open case may
    have to be retained; the officer completes erasure manually (docs/SECURITY_AND_PRIVACY.md)."""
    audit.record(db, action="user.erasure_requested", entity_type="user", entity_id=user.id, actor=user)
    from app.services import events

    for admin_id in db.execute(sa.select(User.id).where(User.role == Role.platform_admin)).scalars():
        events.notify(db, admin_id, kind="erasure_request", title="notif.erasure_request",
                      params={"user_id": str(user.id)})  # no phone/name copied into notifications
    db.commit()
    return {"status": "received"}


@router.post("/me/password", response_model=TokenOut)
def change_password(body: PasswordChangeIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Changes the password and signs out every other device (older tokens stop working)."""
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "wrong_current_password")
    user.password_hash = hash_password(body.new_password)
    user.token_version += 1
    audit.record(db, action="user.password_change", entity_type="user", entity_id=user.id, actor=user)
    db.commit()
    db.refresh(user)
    return TokenOut(access_token=create_access_token(user.id, user.role.value, user.token_version),
                    user=UserOut.model_validate(user))


@router.post("/me/sign-out-everywhere", status_code=204)
def sign_out_everywhere(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """For a lost or shared phone: every issued token, including this one, stops working."""
    user.token_version += 1
    audit.record(db, action="user.sign_out_everywhere", entity_type="user", entity_id=user.id, actor=user)
    db.commit()
