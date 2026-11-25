from __future__ import annotations

import logging

import sqlalchemy as sa
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import animals, auth, environment, farms, institution, insurance, media, notifications, recordings
from app.core.config import get_settings
from app.core.db import SessionLocal

logging.basicConfig(level=logging.INFO)


def create_app() -> FastAPI:
    s = get_settings()
    app = FastAPI(title="MaaduCare API", version="0.1.0",
                  description="Smartphone-first livestock health, identity-evidence and heat-stress platform.")
    app.add_middleware(CORSMiddleware, allow_origins=s.cors_origins, allow_credentials=False,
                       allow_methods=["*"], allow_headers=["*"])

    @app.middleware("http")
    async def security_headers(request, call_next):
        resp = await call_next(request)
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("Referrer-Policy", "no-referrer")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        return resp

    for r in (auth, farms, animals, recordings, media, insurance, environment, notifications, institution):
        app.include_router(r.router, prefix="/api/v1")

    @app.get("/api/health")
    def health():
        return {"status": "ok"}

    @app.get("/api/ready")
    def ready():
        checks = {}
        try:
            with SessionLocal() as db:
                db.execute(sa.text("SELECT 1"))
            checks["database"] = "ok"
        except Exception as e:
            checks["database"] = f"error: {e.__class__.__name__}"
        if s.jobs_inline:
            checks["queue"] = "inline"
        else:
            try:
                from redis import Redis

                Redis.from_url(s.redis_url, socket_connect_timeout=1).ping()
                checks["queue"] = "ok"
            except Exception as e:
                checks["queue"] = f"error: {e.__class__.__name__}"
        return {"status": "ok" if all(v in ("ok", "inline") for v in checks.values()) else "degraded", **checks}

    return app


app = create_app()
