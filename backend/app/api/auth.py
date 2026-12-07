from __future__ import annotations

import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.core import audit, ratelimit
from app.core.config import get_settings
from app.core.db import get_db
from app.core.deps import get_current_user
from app.core.security import create_access_token, hash_password, verify_password
from app.models import Consent, MediaAsset, RecordingSession, User
from app.models.enums import ConsentPurpose, Role
from app.schemas.common import (ConsentIn, ConsentOut, LoginIn, PasswordChangeIn, RegisterIn, TokenOut, UserOut,
                                UserPatch)

router = APIRouter(prefix="/auth", tags=["auth"])
NOTICE_VERSION = "2026-11-v1"

# Shared sliding-window limits (Redis across API instances; per-process fallback): app/core/ratelimit.py
MAX_ATTEMPTS, WINDOW_S = 8, 300  # failed logins per phone+client address
MAX_ATTEMPTS_PER_PHONE = 20  # failed logins per phone from any address (credential stuffing on one account)
REGISTER_WINDOW_S = 3600
MAX_PASSWORD_CHANGE_FAILURES, PASSWORD_WINDOW_S = 5, 900
_DUMMY_HASH = hash_password("not-a-real-password-placeholder")


def _login_keys(phone: str, ip: str) -> tuple[str, str]:
    return f"login:{phone}|{ip}", f"login-phone:{phone}"


@router.post("/register", response_model=TokenOut, status_code=201)
def register(body: RegisterIn, request: Request, db: Session = Depends(get_db)):
    reg_key = f"register:{ratelimit.client_ip(request)}"
    if ratelimit.is_limited(reg_key, get_settings().register_limit_per_ip_hour, REGISTER_WINDOW_S):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "too_many_attempts")
    ratelimit.hit(reg_key, REGISTER_WINDOW_S)
    if not body.consent_data_storage:
        raise HTTPException(422, "consent_data_storage_required")
    if db.execute(sa.select(User.id).where(User.phone == body.phone)).first():
        raise HTTPException(409, "phone_already_registered")
    user = User(phone=body.phone, full_name=body.full_name.strip(), password_hash=hash_password(body.password),
                role=Role.farmer, preferred_language=body.preferred_language)
    db.add(user)
    try:
        db.flush()
    except sa.exc.IntegrityError:
        # Two registrations for the same phone can both pass the check above; the unique index decides.
        db.rollback()
        raise HTTPException(409, "phone_already_registered") from None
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
    key, phone_key = _login_keys(phone, ratelimit.client_ip(request))
    if ratelimit.is_limited(key, MAX_ATTEMPTS, WINDOW_S) or \
            ratelimit.is_limited(phone_key, MAX_ATTEMPTS_PER_PHONE, WINDOW_S):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "too_many_attempts")
    user = db.execute(sa.select(User).where(User.phone == phone)).scalar()
    ok = verify_password(body.password, user.password_hash if user else _DUMMY_HASH)  # same Argon2 cost either way
    if user is None or not user.is_active or not ok:
        ratelimit.hit(key, WINDOW_S)
        ratelimit.hit(phone_key, WINDOW_S)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "invalid_credentials")
    ratelimit.reset(key)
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
    """Kept for older app versions: records a trackable erasure request (app/api/privacy.py). Insurance
    evidence and anything under a legal hold may have to be retained; staff execute erasure after the
    organisation's identity check (docs/PRIVACY_OPERATIONS.md)."""
    from app.api.privacy import create_request
    from app.models.privacy import PrivacyRequestKind

    req = create_request(db, user, PrivacyRequestKind.erasure, None)
    audit.record(db, action="user.erasure_requested", entity_type="user", entity_id=user.id, actor=user)
    db.commit()
    return {"status": "received", "request_id": str(req.id)}


@router.post("/me/password", response_model=TokenOut)
def change_password(body: PasswordChangeIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Changes the password and signs out every other device (older tokens stop working)."""
    pw_key = f"password-change:{user.id}"
    if ratelimit.is_limited(pw_key, MAX_PASSWORD_CHANGE_FAILURES, PASSWORD_WINDOW_S):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "too_many_attempts")
    if not verify_password(body.current_password, user.password_hash):
        ratelimit.hit(pw_key, PASSWORD_WINDOW_S)
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "wrong_current_password")
    ratelimit.reset(pw_key)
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
