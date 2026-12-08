"""Application configuration loaded from environment variables (prefix ``MC_``).

* Nothing secret has a usable default. ``MC_ENV`` defaults to ``production``.
* Every secret can be injected either as ``MC_<NAME>`` or as ``MC_<NAME>_FILE`` pointing at a file
  (Docker/Kubernetes secrets, a secret-manager agent). The ``_FILE`` form keeps secrets out of
  ``docker inspect`` output and process listings.
* In production, :func:`production_errors` lists every unsafe or missing setting and startup fails
  closed if there is any (see docs/DEPLOYMENT.md "Configuration reference").
"""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

DEV_SECRET = "dev-insecure-key-change-me-0123456789abcdef"
# Values that must never be accepted as production credentials.
WEAK_VALUES = {"", "maaducare", "postgres", "password", "changeme", "change-me", "secret", "redis", "admin",
               "test", "example", DEV_SECRET}
SECRET_FIELDS = ("secret_key", "secret_key_previous", "database_url", "redis_url", "s3_access_key_id",
                 "s3_secret_access_key", "weather_api_key", "metrics_token", "backup_key")
FREE_OPEN_METEO_HOSTS = {"api.open-meteo.com"}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="MC_", env_file=".env", extra="ignore")

    env: str = "production"  # development | test | production (fail closed)
    secret_key: str = Field(default="", description="HMAC key for JWTs and signed media URLs (>= 32 chars)")
    # Previous key, accepted for verification only, so a key rotation does not sign everyone out at once.
    secret_key_previous: str = ""
    access_token_minutes: int = 60 * 12
    media_url_seconds: int = 600

    database_url: str = ""  # required; dev/test fall back to a local passwordless URL
    # Production requires sslmode=require/verify-ca/verify-full in the URL unless this is set to false,
    # which is only acceptable when PostgreSQL is on the same host / a private container network.
    database_require_tls: bool = True
    redis_url: str = ""
    redis_require_tls: bool = False  # set true for a managed Redis reached over a network (rediss://)
    jobs_inline: bool = False  # tests / environments without Redis only

    # Storage: "local" (development, single host) or "s3" (any S3-compatible private bucket)
    storage_backend: str = "local"
    storage_root: Path = Path("./var/storage")
    s3_bucket: str = ""
    s3_region: str = ""
    s3_endpoint_url: str = ""  # empty = AWS; set for S3-compatible services
    s3_access_key_id: str = ""  # empty = default credential chain (instance/workload role)
    s3_secret_access_key: str = ""
    s3_sse: str = "AES256"  # AES256 (SSE-S3) or aws:kms
    s3_kms_key_id: str = ""
    s3_prefix: str = ""  # optional key prefix inside the bucket
    # Staging directory for assembling uploads before they are written to the bucket.
    upload_staging_dir: Path = Path("./var/staging")

    max_video_bytes: int = 80 * 1024 * 1024
    max_image_bytes: int = 15 * 1024 * 1024
    max_video_seconds: float = 60.0
    min_video_seconds: float = 3.0
    upload_chunk_max_bytes: int = 4 * 1024 * 1024

    # Untrusted-media parsing (ffprobe/ffmpeg/OpenCV) never runs in the API process.
    #   subprocess: worker runs it in a resource-limited child process with an empty environment
    #   spool:      worker hands files to the separate no-network media-sandbox container (production)
    media_sandbox: str = "subprocess"
    media_spool_dir: Path = Path("./var/spool")
    media_sandbox_timeout_s: int = 240
    media_sandbox_memory_mb: int = 1536
    media_sandbox_cpu_s: int = 180

    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]
    # Peers whose X-Forwarded-For is trusted (the reverse proxy). Empty = use the socket peer address.
    trusted_proxies: list[str] = []

    rate_limit_backend: str = "redis"  # redis (shared across API instances) | memory (single process)
    register_limit_per_ip_hour: int = 20  # shared phones / village kiosks may register several farmers

    # Weather: open-meteo (free tier, NON-COMMERCIAL only), open-meteo-customer (paid plan, API key),
    # demo (labelled synthetic values) or disabled.
    weather_provider: str = "open-meteo"
    weather_cache_minutes: int = 60
    open_meteo_base_url: str = "https://api.open-meteo.com/v1/forecast"
    open_meteo_customer_url: str = "https://customer-api.open-meteo.com/v1/forecast"
    weather_api_key: str = ""

    # Experimental ML is never required. Disabled -> modules report "not run".
    ml_enabled: bool = True
    # Trained model artifacts (docs/ML_CONTRACT.md): files are verified against app/model_registry.json.
    model_dir: Path = Path("./var/models")
    # Path of the same directory as seen by the media sandbox ("/models" in the sandbox container).
    sandbox_model_dir: Path | None = None

    # Perceptual hash Hamming distance (64-bit pHash) at/below which images are "near duplicates".
    phash_near_duplicate_distance: int = 8

    log_format: str = "text"  # text | json (production)
    log_level: str = "INFO"
    metrics_token: str = ""  # bearer token for /api/internal/metrics; empty disables the endpoint
    api_docs_enabled: bool = True  # /docs and /openapi.json (disabled in production)

    # Privacy operations. Names and contacts are supplied by the operating organisation — never defaulted.
    data_fiduciary_name: str = ""
    grievance_contact_name: str = ""
    grievance_contact_phone: str = ""
    grievance_contact_email: str = ""
    # Set to true only after the organisation's counsel has approved the notice text for this version.
    privacy_notice_reviewed: bool = False
    privacy_request_due_days: int = 30  # internal target; the legal deadline is an operator/counsel decision
    backup_key: str = ""  # base64 32-byte key for encrypted backups (ops tooling only)
    backup_dir: Path = Path("./var/backups")
    backup_retention_days: int = 35  # proposal only; the operator decides (docs/BACKUP_RESTORE.md)
    # S3 only: also copy every object (originals, derivatives, erasure ledger) into the encrypted backup, so a
    # restore does not depend on the bucket surviving. Local storage is always archived.
    backup_include_media: bool = False


def _load_file_secrets() -> dict:
    """``MC_X_FILE=/run/secrets/x`` → value of X. The file must exist and be non-empty."""
    out = {}
    for name in SECRET_FIELDS:
        path = os.environ.get(f"MC_{name.upper()}_FILE")
        if path:
            try:
                value = Path(path).read_text().strip()
            except OSError as e:
                raise RuntimeError(f"cannot read MC_{name.upper()}_FILE ({e.__class__.__name__})") from None
            if not value:
                raise RuntimeError(f"MC_{name.upper()}_FILE is empty")
            out[name] = value
    return out


def _url_password(url: str) -> str | None:
    try:
        return urlsplit(url).password
    except ValueError:
        return None


def production_errors(s: Settings) -> list[str]:
    """Every reason this configuration must not run as production. Messages never echo secret values."""
    errs: list[str] = []
    if len(s.secret_key) < 32 or s.secret_key in WEAK_VALUES:
        errs.append("MC_SECRET_KEY must be a random value of at least 32 characters")
    if s.secret_key_previous and (len(s.secret_key_previous) < 32 or s.secret_key_previous == s.secret_key):
        errs.append("MC_SECRET_KEY_PREVIOUS must be a different value of at least 32 characters (or unset)")
    # database
    if not s.database_url:
        errs.append("MC_DATABASE_URL is required")
    elif not s.database_url.startswith("postgresql"):
        errs.append("MC_DATABASE_URL must be a PostgreSQL URL in production")
    else:
        pw = _url_password(s.database_url)
        if pw is None or pw in WEAK_VALUES or len(pw) < 16:
            errs.append("MC_DATABASE_URL must contain a strong database password (>= 16 characters, not a default)")
        if s.database_require_tls:
            mode = (parse_qs(urlsplit(s.database_url).query).get("sslmode") or [""])[0]
            if mode not in ("require", "verify-ca", "verify-full"):
                errs.append("MC_DATABASE_URL needs sslmode=verify-full (or require/verify-ca); set "
                            "MC_DATABASE_REQUIRE_TLS=false only for a database on a private host network")
    # redis / queue
    if s.jobs_inline:
        errs.append("MC_JOBS_INLINE must be false in production (jobs must run in the worker)")
    if not s.redis_url:
        errs.append("MC_REDIS_URL is required")
    else:
        pw = _url_password(s.redis_url)
        if pw is None or pw in WEAK_VALUES or len(pw) < 16:
            errs.append("MC_REDIS_URL must include a strong Redis password (ACL user or requirepass)")
        if s.redis_require_tls and not s.redis_url.startswith("rediss://"):
            errs.append("MC_REDIS_REQUIRE_TLS is true but MC_REDIS_URL is not rediss://")
    if s.rate_limit_backend != "redis":
        errs.append("MC_RATE_LIMIT_BACKEND must be redis in production (shared across API instances)")
    # origins / proxies
    if not s.cors_origins:
        errs.append("MC_CORS_ORIGINS must list the public https origin(s)")
    for o in s.cors_origins:
        if o == "*" or not o.startswith("https://") or "localhost" in o or "127.0.0.1" in o:
            errs.append("MC_CORS_ORIGINS entries must be explicit https origins (no *, no localhost)")
            break
    if any(p in ("*", "0.0.0.0/0", "::/0") for p in s.trusted_proxies):
        errs.append("MC_TRUSTED_PROXIES must list specific proxy addresses/networks, not a wildcard")
    # storage
    if s.storage_backend != "s3":
        errs.append("MC_STORAGE_BACKEND must be s3 in production (private bucket with encryption at rest)")
    else:
        if not s.s3_bucket:
            errs.append("MC_S3_BUCKET is required")
        if s.s3_sse not in ("AES256", "aws:kms"):
            errs.append("MC_S3_SSE must be AES256 or aws:kms")
        if s.s3_sse == "aws:kms" and not s.s3_kms_key_id:
            errs.append("MC_S3_KMS_KEY_ID is required with MC_S3_SSE=aws:kms")
        if s.s3_endpoint_url and not s.s3_endpoint_url.startswith("https://"):
            errs.append("MC_S3_ENDPOINT_URL must be https")
        if bool(s.s3_access_key_id) != bool(s.s3_secret_access_key):
            errs.append("set both MC_S3_ACCESS_KEY_ID and MC_S3_SECRET_ACCESS_KEY, or neither (role credentials)")
    if s.media_sandbox != "spool":
        errs.append("MC_MEDIA_SANDBOX must be spool in production (separate no-network media-sandbox container)")
    # weather licence
    if s.weather_provider == "open-meteo-customer" and \
            urlsplit(s.open_meteo_customer_url).hostname in FREE_OPEN_METEO_HOSTS:
        errs.append("MC_OPEN_METEO_CUSTOMER_URL points at the free API host")
    if s.weather_provider == "open-meteo":
        errs.append("MC_WEATHER_PROVIDER=open-meteo uses the free NON-COMMERCIAL API; use open-meteo-customer "
                    "(licensed plan + MC_WEATHER_API_KEY) or disabled")
    if s.weather_provider == "demo":
        errs.append("MC_WEATHER_PROVIDER=demo is synthetic data and is not allowed in production")
    if s.weather_provider == "open-meteo-customer" and not s.weather_api_key:
        errs.append("MC_WEATHER_API_KEY is required for open-meteo-customer")
    if s.weather_provider not in ("open-meteo", "open-meteo-customer", "demo", "disabled"):
        errs.append("MC_WEATHER_PROVIDER is not a known provider")
    # misc
    if s.media_url_seconds > 600 or s.media_url_seconds < 30:
        errs.append("MC_MEDIA_URL_SECONDS must be between 30 and 600")
    if s.access_token_minutes > 24 * 60:
        errs.append("MC_ACCESS_TOKEN_MINUTES must be at most 1440")
    if s.metrics_token and len(s.metrics_token) < 32:
        errs.append("MC_METRICS_TOKEN must be at least 32 characters (or unset to disable metrics)")
    if s.api_docs_enabled:
        errs.append("MC_API_DOCS_ENABLED must be false in production")
    if not s.data_fiduciary_name:
        errs.append("MC_DATA_FIDUCIARY_NAME must name the operating organisation (decided with counsel)")
    if not (s.grievance_contact_phone or s.grievance_contact_email):
        errs.append("MC_GRIEVANCE_CONTACT_PHONE or MC_GRIEVANCE_CONTACT_EMAIL must be published to users")
    if not s.privacy_notice_reviewed:
        errs.append("MC_PRIVACY_NOTICE_REVIEWED must be true: the consent/privacy notice needs counsel approval first")
    if s.log_format != "json":
        errs.append("MC_LOG_FORMAT must be json in production")
    return errs


class ConfigError(RuntimeError):
    pass


def build_settings() -> Settings:
    s = Settings(**_load_file_secrets())
    if s.env not in ("development", "test", "production"):
        raise ConfigError("MC_ENV must be development, test or production")
    if s.env in ("development", "test"):
        if not s.secret_key:
            s.secret_key = DEV_SECRET  # deterministic dev/test key; never accepted in production
        if not s.database_url:
            s.database_url = "postgresql+psycopg://maaducare@127.0.0.1:5432/maaducare"
        if not s.redis_url:
            s.redis_url = "redis://127.0.0.1:6379/0"
        return s
    errs = production_errors(s)
    if errs:
        raise ConfigError("refusing to start in production:\n- " + "\n- ".join(errs))
    return s


@lru_cache
def get_settings() -> Settings:
    return build_settings()
