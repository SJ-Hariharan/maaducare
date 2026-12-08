from __future__ import annotations

import hmac
import logging
import time
import uuid

import sqlalchemy as sa
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse

from app.api import (animals, auth, environment, farms, institution, insurance, media, notifications, privacy,
                     recordings, model_results)
from app.core import audit
from app.core import logging as mclog
from app.core.config import get_settings
from app.core.db import SessionLocal
from app.core.ratelimit import client_ip

log = logging.getLogger("maaducare.request")

# API responses are JSON or small self-contained HTML reports: nothing may be framed, scripted or fetched.
API_CSP = ("default-src 'none'; style-src 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'; "
           "base-uri 'none'; form-action 'none'")


def create_app() -> FastAPI:
    s = get_settings()
    mclog.configure(s.log_format, s.log_level)
    docs = s.api_docs_enabled and s.env != "production"
    app = FastAPI(title="MaaduCare API", version="0.2.0",
                  description="Smartphone-first livestock health, identity-evidence and heat-stress platform.",
                  docs_url="/docs" if docs else None, redoc_url=None, openapi_url="/openapi.json" if docs else None)
    app.add_middleware(CORSMiddleware, allow_origins=s.cors_origins, allow_credentials=False,
                       allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
                       allow_headers=["Authorization", "Content-Type"], max_age=600)

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        rid = uuid.uuid4().hex[:16]
        start = time.perf_counter()
        try:
            resp = await call_next(request)
        except Exception:
            log.exception("unhandled error", extra={"request_id": rid, "method": request.method,
                                                     "path": request.url.path})
            resp = JSONResponse({"detail": "internal_error", "request_id": rid}, status_code=500)
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("Referrer-Policy", "no-referrer")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Content-Security-Policy", API_CSP)
        resp.headers.setdefault("Cross-Origin-Resource-Policy", "same-origin")
        resp.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        if request.url.path.startswith("/api/v1/") and "/content" not in request.url.path:
            resp.headers.setdefault("Cache-Control", "no-store")
        resp.headers["X-Request-ID"] = rid
        # Path only — query strings can carry signed-URL signatures. No bodies, no headers.
        log.info("request", extra={"request_id": rid, "method": request.method, "path": request.url.path,
                                   "status": resp.status_code, "client_ip": client_ip(request),
                                   "duration_ms": round((time.perf_counter() - start) * 1000, 1)})
        actor = getattr(request.state, "actor", None)
        if actor and actor[1] == "platform_admin" and request.method == "GET" and resp.status_code < 400:
            route = request.scope.get("route")
            params = {k: str(v) for k, v in (request.path_params or {}).items()}
            farm = params.get("farm_id")
            try:
                farm_uuid = uuid.UUID(farm) if farm else None
            except ValueError:
                farm_uuid = None
            audit.record_separately(
                action="admin.read", entity_type="route", entity_id=None, actor_id=actor[0], actor_role=actor[1],
                farm_id=farm_uuid,
                details={"route": getattr(route, "path", request.url.path), "params": params,
                         "query_keys": sorted(request.query_params.keys()), "request_id": rid})
        return resp

    for r in (auth, farms, animals, recordings, media, insurance, environment, notifications, institution, privacy, model_results):
        app.include_router(r.router, prefix="/api/v1")

    @app.get("/api/health")
    def health():
        """Liveness: the process answers. Does not touch dependencies."""
        return {"status": "ok"}

    @app.get("/api/ready")
    def ready():
        """Readiness: database, queue and storage reachable. Use for load-balancer health checks."""
        checks = {}
        try:
            with SessionLocal() as db:
                db.execute(sa.text("SELECT 1"))
            checks["database"] = "ok"
        except Exception:
            checks["database"] = "error"
        if s.jobs_inline:
            checks["queue"] = "inline"
        else:
            try:
                from redis import Redis

                Redis.from_url(s.redis_url, socket_connect_timeout=1).ping()
                checks["queue"] = "ok"
            except Exception:
                checks["queue"] = "error"
        try:
            from app.core.storage import get_storage

            checks["storage"] = "ok" if get_storage().healthy() else "error"
        except Exception:
            checks["storage"] = "error"
        ok = all(v in ("ok", "inline") for v in checks.values())
        return JSONResponse({"status": "ok" if ok else "degraded", **checks}, status_code=200 if ok else 503)

    @app.get("/api/internal/metrics", include_in_schema=False)
    def metrics(request: Request):
        token = s.metrics_token
        given = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
        if not token or not hmac.compare_digest(given.encode(), token.encode()):
            return PlainTextResponse("not found", status_code=404)
        from app.core.metrics import collect, prometheus

        return PlainTextResponse(prometheus(collect()), media_type="text/plain; version=0.0.4")

    return app


app = create_app()
