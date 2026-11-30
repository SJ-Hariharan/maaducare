# syntax=docker/dockerfile:1
# API, worker, media-sandbox and ops tooling share this image; each service runs a different command.
# Base pinned by digest (update procedure: docs/RELEASE_CHECKLIST.md "Dependency and image updates").
FROM python:3.12-slim-trixie@sha256:191083cdf6c7bda8c76158983163ead5d5cf7b77cf3033e805bb0f5296f51b4b

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1 \
    MC_STORAGE_ROOT=/data/storage MC_UPLOAD_STAGING_DIR=/data/staging MC_MEDIA_SPOOL_DIR=/spool \
    MC_BACKUP_DIR=/backups

# ffmpeg/ffprobe: used ONLY inside the media sandbox. postgresql-client: pg_dump/pg_restore for backups.
RUN apt-get update \
    && apt-get upgrade -y \
    && apt-get install -y --no-install-recommends ffmpeg postgresql-client \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 10001 app && useradd --uid 10001 --gid 10001 --no-create-home --home-dir /nonexistent app \
    && mkdir -p /data/storage /data/staging /spool /backups && chown -R app:app /data /spool /backups

WORKDIR /app
# Hash-verified, exactly the versions the test suite ran against (requirements.lock).
COPY requirements.lock ./
RUN pip install --require-hashes --no-deps -r requirements.lock
COPY alembic.ini ./
COPY alembic ./alembic
COPY app ./app
# Make /app importable from site-packages so `python -I -m app.sandbox.analyze` (isolated mode ignores
# PYTHONPATH and the working directory) still finds the package.
RUN python -c "import sysconfig,pathlib;pathlib.Path(sysconfig.get_paths()['purelib'],'maaducare.pth').write_text('/app\n')" \
    && MC_ENV=test MC_STORAGE_ROOT=/tmp/build-check python -c "import app.main, app.sandbox.analyze" && rm -rf /tmp/build-check \
    && python -m compileall -q app

USER 10001:10001
EXPOSE 8000
# No access log (uvicorn would log query strings, i.e. signed-URL signatures); the app logs requests itself.
# Proxy headers are NOT trusted by uvicorn; the app applies MC_TRUSTED_PROXIES (app/core/ratelimit.py).
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log", "--no-proxy-headers", \
     "--timeout-graceful-shutdown", "20"]
