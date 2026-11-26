"""Password hashing (Argon2id), JWT access tokens and HMAC-signed short-lived media URLs."""
from __future__ import annotations

import hashlib
import hmac
import time
import uuid
from datetime import datetime, timedelta, timezone

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError

from app.core.config import get_settings

_hasher = PasswordHasher()  # Argon2id with library defaults


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, hashed: str) -> bool:
    try:
        return _hasher.verify(hashed, password)
    except (VerificationError, ValueError):
        return False


def create_access_token(user_id: uuid.UUID, role: str, version: int = 0) -> str:
    s = get_settings()
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "role": role,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=s.access_token_minutes)).timestamp()),
        "typ": "access",
        "ver": version,
    }
    return jwt.encode(payload, s.secret_key, algorithm="HS256")


def decode_access_token(token: str) -> dict:
    return jwt.decode(token, get_settings().secret_key, algorithms=["HS256"], options={"require": ["exp", "sub"]})


def _media_sig(asset_id: str, user_id: str, exp: int, variant: str) -> str:
    msg = f"media:{asset_id}:{user_id}:{exp}:{variant}".encode()
    return hmac.new(get_settings().secret_key.encode(), msg, hashlib.sha256).hexdigest()


def sign_media_url(asset_id: uuid.UUID, user_id: uuid.UUID, variant: str = "original") -> str:
    """URL usable directly in <img>/<video> tags (which cannot send Authorization headers)."""
    exp = int(time.time()) + get_settings().media_url_seconds
    sig = _media_sig(str(asset_id), str(user_id), exp, variant)
    return f"/api/v1/media/{asset_id}/content?u={user_id}&exp={exp}&v={variant}&sig={sig}"


def verify_media_signature(asset_id: str, user_id: str, exp: int, variant: str, sig: str) -> bool:
    if exp < int(time.time()):
        return False
    return hmac.compare_digest(_media_sig(asset_id, user_id, exp, variant), sig)
