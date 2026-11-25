"""Application configuration loaded from environment variables (prefix ``MC_``).

Nothing secret has a usable default: ``MC_SECRET_KEY`` must be set outside of tests.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="MC_", env_file=".env", extra="ignore")

    env: str = "production"  # development | test | production (fail closed: no dev key unless set)
    secret_key: str = Field(default="", description="HMAC key for JWTs and signed media URLs")
    access_token_minutes: int = 60 * 12
    media_url_seconds: int = 600

    database_url: str = "postgresql+psycopg://maaducare:maaducare@localhost:5432/maaducare"
    redis_url: str = "redis://localhost:6379/0"
    # When true, jobs run synchronously in-process (tests / environments without Redis).
    jobs_inline: bool = False

    storage_root: Path = Path("./var/storage")
    max_video_bytes: int = 80 * 1024 * 1024
    max_image_bytes: int = 15 * 1024 * 1024
    max_video_seconds: float = 60.0
    min_video_seconds: float = 3.0
    upload_chunk_max_bytes: int = 4 * 1024 * 1024

    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]

    # Weather: "open-meteo" (live, non-commercial free tier) or "demo" (labelled synthetic values)
    weather_provider: str = "open-meteo"
    weather_cache_minutes: int = 60
    open_meteo_base_url: str = "https://api.open-meteo.com/v1/forecast"

    # Experimental ML is never required. Disabled -> modules report "not run".
    ml_enabled: bool = True

    # Perceptual hash Hamming distance (64-bit pHash) at/below which images are "near duplicates".
    phash_near_duplicate_distance: int = 8


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    if not s.secret_key:
        if s.env in ("development", "test"):
            # Deterministic dev/test key; production refuses to start without a real key.
            s.secret_key = "dev-insecure-key-change-me-0123456789abcdef"
        else:
            raise RuntimeError("MC_SECRET_KEY must be set in production")
    return s
