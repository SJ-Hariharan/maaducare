"""Regression tests for the 2026-11-27 production-hardening pass (config, limiter, storage, sandbox,
privacy operations, admin-read audit, metrics, backup crypto, weather licensing)."""
from __future__ import annotations

import base64
import json
import logging
import os
import shutil
import socket
import subprocess
import threading
import time
import uuid
from pathlib import Path

import pytest
import sqlalchemy as sa

from app.core.config import DEV_SECRET, Settings, get_settings, production_errors
from app.core.db import SessionLocal
from app.models import AuditEvent, MediaAsset, User
from app.models.enums import OrgKind, Role
from tests.conftest import add_animal, grant, login, new_recording, upload_file

STRONG = "x" * 40
GOOD_PROD = dict(
    env="production", secret_key="k" * 48,
    database_url=f"postgresql+psycopg://mc:{'p' * 24}@db.internal:5432/maaducare?sslmode=verify-full",
    redis_url=f"rediss://:{'r' * 24}@redis.internal:6380/0", redis_require_tls=True,
    cors_origins=["https://app.example.org"], trusted_proxies=["10.0.0.0/24"], storage_backend="s3",
    s3_bucket="mc-media", media_sandbox="spool", weather_provider="open-meteo-customer",
    weather_api_key="w" * 20, api_docs_enabled=False, log_format="json", jobs_inline=False,
    rate_limit_backend="redis", data_fiduciary_name="Operator (test value)", grievance_contact_email="g@example.org",
    privacy_notice_reviewed=True)


# ---------------- configuration ----------------
def test_production_defaults_are_refused():
    # explicit values override the test environment (conftest sets MC_JOBS_INLINE / MC_WEATHER_PROVIDER)
    errs = production_errors(Settings(_env_file=None, env="production", weather_provider="open-meteo",
                                      storage_backend="local", media_sandbox="subprocess", database_url="",
                                      redis_url="", secret_key=""))
    text = "\n".join(errs)
    for needle in ("MC_SECRET_KEY", "MC_DATABASE_URL", "MC_REDIS_URL", "MC_STORAGE_BACKEND", "MC_MEDIA_SANDBOX",
                   "NON-COMMERCIAL", "MC_API_DOCS_ENABLED", "MC_CORS_ORIGINS"):
        assert needle in text, needle


def test_known_weak_values_refused_and_good_config_passes():
    assert production_errors(Settings(_env_file=None, **GOOD_PROD)) == []
    bad = dict(GOOD_PROD, secret_key=DEV_SECRET,
               database_url="postgresql+psycopg://maaducare:maaducare@db:5432/maaducare?sslmode=require",
               cors_origins=["*"], trusted_proxies=["0.0.0.0/0"], weather_provider="demo")
    text = "\n".join(production_errors(Settings(_env_file=None, **bad)))
    assert "MC_SECRET_KEY" in text and "strong database password" in text and "explicit https" in text
    assert "wildcard" in text and "demo" in text
    assert "sslmode" in "\n".join(production_errors(Settings(_env_file=None, **dict(
        GOOD_PROD, database_url=GOOD_PROD["database_url"].split("?")[0]))))


def test_error_messages_never_echo_secret_values():
    leaky = dict(GOOD_PROD, secret_key="short-secret-AAAA",
                 database_url="postgresql+psycopg://mc:weakpw@db/x?sslmode=require")
    text = "\n".join(production_errors(Settings(_env_file=None, **leaky)))
    assert "short-secret-AAAA" not in text and "weakpw" not in text


def test_privacy_notice_endpoint_has_no_invented_contacts(client):
    r = client.get("/api/v1/privacy/notice").json()
    assert r["reviewed"] is False and r["data_fiduciary"] is None and r["contact"]["phone"] is None
    assert "MC_PRIVACY_NOTICE_REVIEWED" in "\n".join(production_errors(Settings(_env_file=None, **dict(
        GOOD_PROD, privacy_notice_reviewed=False))))


def test_file_secret_injection(tmp_path, monkeypatch):
    from app.core.config import build_settings

    f = tmp_path / "secret"
    f.write_text("s" * 40 + "\n")
    monkeypatch.setenv("MC_SECRET_KEY_FILE", str(f))
    assert build_settings().secret_key == "s" * 40
    f.write_text("")
    with pytest.raises(RuntimeError, match="empty"):
        build_settings()


def test_production_startup_fails_closed(monkeypatch):
    from app.core.config import ConfigError, build_settings

    monkeypatch.setenv("MC_ENV", "production")
    with pytest.raises(ConfigError, match="refusing to start"):
        build_settings()


def test_previous_key_accepted_during_rotation(monkeypatch):
    from app.core import security

    s = get_settings()
    old = security.create_access_token(uuid.uuid4(), "farmer")
    monkeypatch.setattr(s, "secret_key_previous", s.secret_key)
    monkeypatch.setattr(s, "secret_key", "n" * 48)
    assert security.decode_access_token(old)["role"] == "farmer"
    monkeypatch.setattr(s, "secret_key_previous", "")
    with pytest.raises(Exception):
        security.decode_access_token(old)


# ---------------- logging ----------------
def test_log_redaction():
    from app.core.logging import redact

    line = ("GET /api/v1/media/x/content?u=1&exp=2&v=thumb&sig=abcdef123 Authorization: Bearer eyJhbGciOi.eyJzdWIi.sig "
            "postgresql://mc:hunter2@db/x phone 9876543210 {\"password\": \"pw1\"} apikey=SECRETKEY")
    out = redact(line)
    for leaked in ("abcdef123", "hunter2", "9876543210", "pw1", "SECRETKEY", "eyJzdWIi"):
        assert leaked not in out, leaked


def test_request_log_has_no_query_string(client, make_farmer, caplog):
    f = make_farmer()
    with caplog.at_level(logging.INFO, logger="maaducare.request"):
        client.get("/api/v1/farms?secret_marker=1", headers=f["headers"])
    recs = [r for r in caplog.records if r.name == "maaducare.request"]
    assert recs and all("secret_marker" not in (getattr(r, "path", "") or "") for r in recs)


# ---------------- client address / limiter ----------------
def test_client_ip_trusts_forwarded_for_only_from_configured_proxy(monkeypatch):
    from starlette.requests import Request

    from app.core.ratelimit import client_ip

    def req(peer, xff):
        return Request({"type": "http", "client": (peer, 1), "headers": [(b"x-forwarded-for", xff.encode())]})

    s = get_settings()
    assert client_ip(req("203.0.113.9", "1.2.3.4")) == "203.0.113.9"  # no proxies configured
    monkeypatch.setattr(s, "trusted_proxies", ["10.0.0.0/24"])
    assert client_ip(req("10.0.0.5", "6.6.6.6, 198.51.100.7")) == "198.51.100.7"  # right-most untrusted
    assert client_ip(req("203.0.113.9", "1.2.3.4")) == "203.0.113.9"  # spoofed header from a non-proxy


@pytest.fixture
def redis_url(tmp_path):
    if not shutil.which("redis-server"):
        pytest.skip("redis-server not installed")
    with socket.socket() as so:
        so.bind(("127.0.0.1", 0))
        port = so.getsockname()[1]
    proc = subprocess.Popen(["redis-server", "--port", str(port), "--save", "", "--appendonly", "no",
                             "--dir", str(tmp_path)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    from redis import Redis

    for _ in range(50):
        try:
            Redis(port=port).ping()
            break
        except Exception:
            time.sleep(0.1)
    else:
        proc.kill()
        pytest.skip("redis-server did not start")
    yield f"redis://127.0.0.1:{port}/0"
    proc.kill()
    proc.wait()


def test_redis_limiter_is_shared_between_instances(redis_url, monkeypatch):
    from app.core import ratelimit

    a, b = ratelimit.RedisLimiter(redis_url), ratelimit.RedisLimiter(redis_url)  # two API processes
    for _ in range(3):
        a.hit("login:9999999999|1.1.1.1", 60)
    assert b.count("login:9999999999|1.1.1.1", 60) == 3
    from redis import Redis

    assert not any(b"9999999999" in k for k in Redis.from_url(redis_url).keys("*"))  # hashed keys
    b.reset("login:9999999999|1.1.1.1")
    assert a.count("login:9999999999|1.1.1.1", 60) == 0


def test_login_limit_enforced_through_redis(client, make_farmer, redis_url, monkeypatch):
    s = get_settings()
    f = make_farmer()
    monkeypatch.setattr(s, "jobs_inline", False)
    monkeypatch.setattr(s, "redis_url", redis_url)
    monkeypatch.setattr(s, "rate_limit_backend", "redis")
    for _ in range(8):
        assert client.post("/api/v1/auth/login", json={"phone": f["phone"], "password": "wrong-pass"}).status_code == 401
    assert client.post("/api/v1/auth/login", json={"phone": f["phone"], "password": "secret-pass-1"}).status_code == 429


def test_limiter_falls_back_when_redis_down(monkeypatch):
    from app.core import ratelimit

    s = get_settings()
    monkeypatch.setattr(s, "jobs_inline", False)
    monkeypatch.setattr(s, "redis_url", "redis://127.0.0.1:1/0")
    monkeypatch.setattr(s, "rate_limit_backend", "redis")
    ratelimit.hit("fallback-key", 60)
    assert ratelimit.is_limited("fallback-key", 1, 60)  # never unlimited


def test_password_change_attempts_are_limited(client, make_farmer):
    f = make_farmer()
    for _ in range(5):
        r = client.post("/api/v1/auth/me/password", headers=f["headers"],
                        json={"current_password": "nope-nope", "new_password": "another-pass-9"})
        assert r.status_code == 400
    r = client.post("/api/v1/auth/me/password", headers=f["headers"],
                    json={"current_password": "secret-pass-1", "new_password": "another-pass-9"})
    assert r.status_code == 429


# ---------------- headers / docs / metrics ----------------
def test_security_headers_and_no_store(client, make_farmer):
    f = make_farmer()
    r = client.get("/api/v1/farms", headers=f["headers"])
    assert r.headers["cache-control"] == "no-store"
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert r.headers["x-content-type-options"] == "nosniff" and r.headers.get("x-request-id")


def test_metrics_requires_token(client, monkeypatch):
    s = get_settings()
    assert client.get("/api/internal/metrics").status_code == 404  # disabled without a token
    monkeypatch.setattr(s, "metrics_token", "m" * 40)
    from fastapi.testclient import TestClient

    from app.main import create_app

    c = TestClient(create_app())
    assert c.get("/api/internal/metrics", headers={"Authorization": "Bearer wrong"}).status_code == 404
    r = c.get("/api/internal/metrics", headers={"Authorization": "Bearer " + "m" * 40})
    assert r.status_code == 200 and "maaducare_database_up 1" in r.text and "backup_last_success_age_s" in r.text


def test_ready_reports_storage(client):
    from app.core.storage import get_storage

    root = get_storage().root
    shutil.rmtree(root, ignore_errors=True)
    assert client.get("/api/ready").status_code == 503  # missing/unmounted volume = not ready
    root.mkdir(parents=True)
    r = client.get("/api/ready")
    assert r.status_code == 200 and r.json()["storage"] == "ok"


# ---------------- admin read audit / authorisation ----------------
def test_platform_admin_reads_are_audited(client, make_farmer, make_staff):
    f = make_farmer()
    admin = make_staff(Role.platform_admin)
    ha = login(client, admin["phone"], "staff-pass-1")
    client.get(f"/api/v1/farms/{f['farm']['id']}", headers=f["headers"])  # farmer read: not audited
    assert client.get(f"/api/v1/farms/{f['farm']['id']}", headers=ha).status_code == 200
    with SessionLocal() as db:
        rows = db.execute(sa.select(AuditEvent).where(AuditEvent.action == "admin.read")).scalars().all()
    assert len(rows) == 1 and str(rows[0].farm_id) == f["farm"]["id"]
    assert rows[0].details["route"].endswith("/farms/{farm_id}")


def test_platform_admin_cannot_write_farm_data(client, make_farmer, make_staff):
    f = make_farmer()
    admin = make_staff(Role.platform_admin)
    ha = login(client, admin["phone"], "staff-pass-1")
    r = client.post(f"/api/v1/farms/{f['farm']['id']}/animals", headers=ha, json={"local_id": "Z", "species": "cattle"})
    assert r.status_code == 404
    assert client.patch(f"/api/v1/farms/{f['farm']['id']}", headers=ha, json={"name": "x"}).status_code == 404


def test_revoked_grant_stops_signed_media_links(client, make_farmer, make_staff, jpeg_a):
    f = make_farmer()
    a = add_animal(client, f)
    rec = new_recording(client, f, a["id"], "identity")
    upload_file(client, f["headers"], rec["id"], jpeg_a, kind="image")
    vet = make_staff(Role.vet, OrgKind.veterinary)
    grant(f["farm"]["id"], vet["org_id"], f["user"]["id"], can_view_media=True)
    hv = login(client, vet["phone"], "staff-pass-1")
    url = client.get(f"/api/v1/recordings/{rec['id']}", headers=hv).json()["media"][0]["url"]
    assert client.get(url).status_code == 200
    gid = client.get(f"/api/v1/farms/{f['farm']['id']}/grants", headers=f["headers"]).json()[0]["id"]
    assert client.delete(f"/api/v1/farms/{f['farm']['id']}/grants/{gid}", headers=f["headers"]).status_code == 204
    assert client.get(url).status_code == 404


def test_media_range_requests(client, make_farmer, walking_video):
    f = make_farmer()
    a = add_animal(client, f)
    rec = new_recording(client, f, a["id"])
    mid, done = upload_file(client, f["headers"], rec["id"], walking_video)
    url = done.json()["url"]
    full = client.get(url)
    assert full.status_code == 200 and full.content == walking_video.read_bytes()
    part = client.get(url, headers={"Range": "bytes=10-19"})
    assert part.status_code == 206 and part.content == walking_video.read_bytes()[10:20]
    assert part.headers["content-range"].startswith("bytes 10-19/")
    assert client.get(url, headers={"Range": "bytes=999999999-"}).status_code == 416


# ---------------- media sandbox ----------------
def test_api_process_never_parses_media(client, make_farmer, walking_video, monkeypatch):
    """ffprobe/OpenCV decoding are poisoned in this (API) process; the upload still completes and the
    recording is processed, because parsing happens only in the sandbox child."""
    from app.services import media as m

    def boom(*a, **k):
        raise AssertionError("media parsed in the API/worker process")

    for name in ("probe", "image_dimensions", "extract_frames", "load_image", "make_preview_mp4"):
        monkeypatch.setattr(m, name, boom)
    f = make_farmer()
    a = add_animal(client, f)
    rec = new_recording(client, f, a["id"])
    _, done = upload_file(client, f["headers"], rec["id"], walking_video)
    assert done.status_code == 200
    client.post(f"/api/v1/recordings/{rec['id']}/submit", headers=f["headers"])
    out = client.get(f"/api/v1/recordings/{rec['id']}", headers=f["headers"]).json()
    assert out["status"] in ("COMPLETED", "INCONCLUSIVE"), out["status_detail"]


def test_sandbox_child_gets_no_secrets(tmp_path, monkeypatch):
    from app.sandbox.limits import child_env

    monkeypatch.setenv("MC_SECRET_KEY", "top-secret")
    monkeypatch.setenv("MC_DATABASE_URL", "postgresql://u:p@h/db")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "aws")
    env = child_env(tmp_path)
    assert not any(k.startswith(("MC_", "AWS_")) for k in env)
    assert "top-secret" not in json.dumps(env)


def test_sandbox_timeout_kills_child(tmp_path, walking_video):
    from app.sandbox.limits import SandboxError, run_analyzer

    shutil.copyfile(walking_video, tmp_path / "input")
    (tmp_path / "request.json").write_text(json.dumps({"kind": "video", "mime": "video/mp4"}))
    with pytest.raises(SandboxError, match="timeout"):
        run_analyzer(tmp_path, timeout_s=0)


def test_too_short_video_is_rejected_by_sandbox(client, make_farmer, tmp_path):
    p = tmp_path / "short.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=320x240:rate=15", "-t", "1",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", str(p)], check=True)
    f = make_farmer()
    a = add_animal(client, f)
    rec = new_recording(client, f, a["id"])
    upload_file(client, f["headers"], rec["id"], p)
    client.post(f"/api/v1/recordings/{rec['id']}/submit", headers=f["headers"])
    out = client.get(f"/api/v1/recordings/{rec['id']}", headers=f["headers"]).json()
    assert out["status"] == "FAILED" and out["status_detail"] == "video_too_short"


def test_ffmpeg_cannot_follow_playlist_references(tmp_path):
    """A text playlist renamed to look like media must not make ffprobe open other files or URLs."""
    from app.services import media as m

    secret = tmp_path / "other.mp4"
    shutil.copyfile(Path(__file__).parent / "fixtures" / "chrome_mediarecorder_canvas.webm", secret)
    evil = tmp_path / "evil"
    evil.write_bytes(b"\x00\x00\x00\x18ftypmp42" + b"\n#EXTM3U\n#EXTINF:1,\n" + str(secret).encode() + b"\n")
    with pytest.raises(m.ProbeError):
        m.probe(evil, fmt="mov")


def test_spool_transport_with_separate_sandbox_service(client, make_farmer, walking_video, tmp_path, monkeypatch):
    from app.sandbox import server

    spool = tmp_path / "spool"
    t = threading.Thread(target=server.serve, args=(spool, 120), daemon=True)
    t.start()
    s = get_settings()
    monkeypatch.setattr(s, "media_sandbox", "spool")
    monkeypatch.setattr(s, "media_spool_dir", spool)
    f = make_farmer()
    a = add_animal(client, f)
    rec = new_recording(client, f, a["id"])
    upload_file(client, f["headers"], rec["id"], walking_video)
    client.post(f"/api/v1/recordings/{rec['id']}/submit", headers=f["headers"])
    out = client.get(f"/api/v1/recordings/{rec['id']}", headers=f["headers"]).json()
    assert out["status"] in ("COMPLETED", "INCONCLUSIVE"), out["status_detail"]
    assert out["media"][0]["thumb_url"] and out["media"][0]["preview_url"]
    assert (spool / "heartbeat").exists()
    left = {d: [p.name for p in (spool / d).iterdir()] for d in ("queue", "work", "done", "incoming")}
    assert not any(left.values()), left  # nothing (no farmer media) left behind


def test_spool_without_sandbox_service_is_retryable(client, make_farmer, jpeg_a, tmp_path, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "media_sandbox", "spool")
    monkeypatch.setattr(s, "media_spool_dir", tmp_path / "spool")
    monkeypatch.setattr(s, "media_sandbox_timeout_s", -59)  # deadline = timeout + 60 → 1 s
    f = make_farmer()
    a = add_animal(client, f)
    rec = new_recording(client, f, a["id"], "identity")
    upload_file(client, f["headers"], rec["id"], jpeg_a, kind="image")
    client.post(f"/api/v1/recordings/{rec['id']}/submit", headers=f["headers"])
    out = client.get(f"/api/v1/recordings/{rec['id']}", headers=f["headers"]).json()
    assert out["status"] == "FAILED" and out["jobs"][-1]["attempts"] == 3  # transient: retried, not permanent
    assert "sandbox" in (out["jobs"][-1]["last_error"] or "")


# ---------------- S3 storage adapter (moto) ----------------
@pytest.fixture
def s3_storage(monkeypatch):
    moto = pytest.importorskip("moto")
    import boto3

    from app.core import storage as stmod

    with moto.mock_aws():
        c = boto3.client("s3", region_name="ap-south-1")
        c.create_bucket(Bucket="mc-test", CreateBucketConfiguration={"LocationConstraint": "ap-south-1"})
        st = stmod.S3Storage("mc-test", client=c, sse="AES256", prefix="env1")
        stmod.set_storage_for_tests(st)
        yield st, c
        stmod.set_storage_for_tests(None)


def test_s3_chunks_resume_and_finalize(s3_storage):
    st, c = s3_storage
    assert st.append_part("u1", 0, b"a" * 10) == 10
    assert st.append_part("u1", 10, b"b" * 5) == 15
    assert st.append_part("u1", 10, b"c" * 5) == 15  # re-sent chunk replaces
    with pytest.raises(ValueError):
        st.append_part("u1", 30, b"x")
    assert st.part_size("u1") == 15 and st.read_part_head("u1", 4) == b"aaaa"
    sha, size = st.finalize("u1", "objects/2026/11/u1", "video/mp4")
    assert size == 15 and st.part_size("u1") == 0
    head = c.head_object(Bucket="mc-test", Key="env1/objects/2026/11/u1")
    assert head["ServerSideEncryption"] == "AES256" and head["ContentType"] == "video/mp4"
    assert b"".join(st.iter_range("objects/2026/11/u1", 3, 12)) == (b"a" * 10 + b"c" * 5)[3:13]
    st.put_bytes("derived/u1/thumb.jpg", b"t")
    st.delete_prefix("derived/u1/")
    assert not st.exists("derived/u1/thumb.jpg")
    with pytest.raises(ValueError):
        st._k("../escape")


def test_full_flow_on_s3_backend(client, make_farmer, walking_video, s3_storage):
    st, _ = s3_storage
    f = make_farmer()
    a = add_animal(client, f)
    rec = new_recording(client, f, a["id"])
    mid, done = upload_file(client, f["headers"], rec["id"], walking_video)
    assert done.status_code == 200 and done.json()["sha256"]
    client.post(f"/api/v1/recordings/{rec['id']}/submit", headers=f["headers"])
    out = client.get(f"/api/v1/recordings/{rec['id']}", headers=f["headers"]).json()
    assert out["status"] in ("COMPLETED", "INCONCLUSIVE"), out["status_detail"]
    media = out["media"][0]
    assert client.get(media["thumb_url"]).status_code == 200
    assert client.get(media["url"], headers={"Range": "bytes=0-9"}).content == walking_video.read_bytes()[:10]
    from app.services.storage_ops import reconcile

    with SessionLocal() as db:
        r = reconcile(db)
    assert r["consistent"] and r["assets_live"] == 1 and not r["orphan_objects"]
    assert client.delete(f"/api/v1/media/{mid}", headers=f["headers"]).status_code == 204
    with SessionLocal() as db:
        r = reconcile(db)
    assert r["objects"] == 0 and r["derived_objects"] == 0 and not r["pending_purge"]  # original + derived gone


# ---------------- deletion consistency ----------------
def test_failed_purge_is_retried(client, make_farmer, jpeg_a, monkeypatch):
    from app.core import storage as stmod
    from app.services.storage_ops import purge_deleted

    f = make_farmer()
    a = add_animal(client, f)
    rec = new_recording(client, f, a["id"], "identity")
    mid, _ = upload_file(client, f["headers"], rec["id"], jpeg_a, kind="image")
    st = stmod.get_storage()
    real = st.delete
    monkeypatch.setattr(st, "delete", lambda key: (_ for _ in ()).throw(OSError("storage down")))
    assert client.delete(f"/api/v1/media/{mid}", headers=f["headers"]).status_code == 204
    with SessionLocal() as db:
        asset = db.get(MediaAsset, uuid.UUID(mid))
        assert asset.deleted_at is not None and asset.purged_at is None
    monkeypatch.setattr(st, "delete", real)
    with SessionLocal() as db:
        assert purge_deleted(db) == 1
        asset = db.get(MediaAsset, uuid.UUID(mid))
        assert asset.purged_at is not None and not st.exists(asset.storage_key)


# ---------------- privacy operations ----------------
def _admin(client, make_staff):
    admin = make_staff(Role.platform_admin)
    return login(client, admin["phone"], "staff-pass-1")


def test_privacy_request_lifecycle_and_isolation(client, make_farmer, make_staff):
    f, other = make_farmer(), make_farmer("Other")
    r = client.post("/api/v1/privacy/requests", headers=f["headers"], json={"kind": "correction", "details": "fix name"})
    assert r.status_code == 201 and r.json()["status"] == "received"
    rid = r.json()["id"]
    assert client.get("/api/v1/privacy/requests", headers=other["headers"]).json() == []
    assert client.get("/api/v1/admin/privacy/requests", headers=f["headers"]).status_code == 403
    ha = _admin(client, make_staff)
    listed = client.get("/api/v1/admin/privacy/requests", headers=ha).json()
    assert [x["id"] for x in listed] == [rid] and listed[0]["overdue"] is False
    assert client.patch(f"/api/v1/admin/privacy/requests/{rid}", headers=ha,
                        json={"status": "rejected"}).status_code == 422  # reason required
    ok = client.patch(f"/api/v1/admin/privacy/requests/{rid}", headers=ha,
                      json={"status": "completed", "response_note": "Name corrected"})
    assert ok.status_code == 200
    mine = client.get("/api/v1/privacy/requests", headers=f["headers"]).json()[0]
    assert mine["status"] == "completed" and mine["response_note"] == "Name corrected"
    with SessionLocal() as db:
        ev = db.execute(sa.select(AuditEvent).where(AuditEvent.action == "privacy.request_created")).scalar()
        assert "fix name" not in json.dumps(ev.details)  # free text not copied to the audit log


def test_self_service_export_contains_only_own_data(client, make_farmer):
    f, other = make_farmer("Alpha"), make_farmer("Beta")
    add_animal(client, f, "A1")
    add_animal(client, other, "B1")
    out = client.get("/api/v1/privacy/export", headers=f["headers"]).json()
    assert out["account"]["full_name"] == "Alpha" and len(out["farms"]) == 1
    assert out["farms"][0]["animals"][0]["local_id"] == "A1" and "Beta" not in json.dumps(out)


def test_erasure_purges_media_anonymises_account_and_respects_holds(client, make_farmer, make_staff, jpeg_a, jpeg_b):
    f = make_farmer("Erase Me")
    a1, a2 = add_animal(client, f, "A1"), add_animal(client, f, "A2")
    rec1 = new_recording(client, f, a1["id"], "identity")
    m1, _ = upload_file(client, f["headers"], rec1["id"], jpeg_a, kind="image")
    client.post(f"/api/v1/recordings/{rec1['id']}/submit", headers=f["headers"])
    # a2 has an insurance case with evidence → evidence retained
    case = client.post("/api/v1/insurance/cases", headers=f["headers"],
                       json={"animal_id": a2["id"], "case_type": "enrolment"}).json()
    rec2 = new_recording(client, f, a2["id"], "insurance", insurance_case_id=case["id"])
    m2, _ = upload_file(client, f["headers"], rec2["id"], jpeg_b, kind="image", evidence_role="muzzle_photo")
    client.post(f"/api/v1/recordings/{rec2['id']}/submit", headers=f["headers"])
    rid = client.post("/api/v1/auth/me/erasure-request", headers=f["headers"]).json()["request_id"]
    ha = _admin(client, make_staff)
    hold = client.post("/api/v1/admin/legal-holds", headers=ha, json={
        "scope": "user", "scope_id": f["user"]["id"], "reason": "open claim dispute", "reference": "LEGAL-1"})
    assert hold.status_code == 201
    assert client.post(f"/api/v1/admin/privacy/requests/{rid}/erase", headers=ha, json={"confirm": "nope"}).status_code == 422
    r = client.post(f"/api/v1/admin/privacy/requests/{rid}/erase", headers=ha, json={"confirm": "ERASE"}).json()
    assert r["status"] == "on_hold" and r["erasure_report"]["account_retained_hold"] is True
    assert r["erasure_report"]["media_purged"] == 1 and r["erasure_report"]["media_retained_evidence"] == 1
    with SessionLocal() as db:
        gone, kept = db.get(MediaAsset, uuid.UUID(m1)), db.get(MediaAsset, uuid.UUID(m2))
        assert gone.purged_at is not None and gone.sha256 is None and gone.phash is None
        assert kept.deleted_at is None and kept.sha256
    assert client.post(f"/api/v1/admin/legal-holds/{hold.json()['id']}/release", headers=ha).status_code == 200
    r2 = client.post(f"/api/v1/admin/privacy/requests/{rid}/erase", headers=ha, json={"confirm": "ERASE"}).json()
    assert r2["erasure_report"]["account_anonymised"] is True
    # insurance evidence is still retained, so the request stays on hold for the operator/counsel
    assert r2["status"] == "on_hold" and r2["erasure_report"]["media_retained_evidence"] == 1
    assert client.post("/api/v1/auth/login", json={"phone": f["phone"], "password": "secret-pass-1"}).status_code == 401
    assert client.get("/api/v1/farms", headers=f["headers"]).status_code == 401  # old token revoked
    with SessionLocal() as db:
        u = db.get(User, uuid.UUID(f["user"]["id"]))
        assert u.full_name == "[erased]" and u.phone.startswith("erased-") and not u.is_active
    from app.services.privacy import read_ledger

    assert {e["request_id"] for e in read_ledger()} == {rid}


def test_erasure_without_holds_completes(client, make_farmer, make_staff, jpeg_a):
    f = make_farmer()
    a = add_animal(client, f)
    rec = new_recording(client, f, a["id"], "identity")
    upload_file(client, f["headers"], rec["id"], jpeg_a, kind="image")
    rid = client.post("/api/v1/privacy/requests", headers=f["headers"], json={"kind": "erasure"}).json()["id"]
    ha = _admin(client, make_staff)
    r = client.post(f"/api/v1/admin/privacy/requests/{rid}/erase", headers=ha, json={"confirm": "ERASE"}).json()
    assert r["status"] == "completed" and r["erasure_report"]["complete"] is True
    assert r["erasure_report"]["farms_erased"] == 1
    from app.services.storage_ops import reconcile

    with SessionLocal() as db:
        rr = reconcile(db)
    from app.core.storage import get_storage
    assert rr["assets_live"] == 0 and not rr["orphan_objects"] and not rr["orphan_derived"]


def test_reapply_erasures_after_restore(client, make_farmer, make_staff, jpeg_a):
    """Simulates a restore of a pre-erasure backup: the ledger re-applies the erasure."""
    from app.services.privacy import erase_user, read_ledger

    f = make_farmer()
    rid = client.post("/api/v1/privacy/requests", headers=f["headers"], json={"kind": "erasure"}).json()["id"]
    ha = _admin(client, make_staff)
    client.post(f"/api/v1/admin/privacy/requests/{rid}/erase", headers=ha, json={"confirm": "ERASE"})
    with SessionLocal() as db:  # "restored" old state
        u = db.get(User, uuid.UUID(f["user"]["id"]))
        u.full_name, u.is_active = "Restored Name", True
        db.commit()
    with SessionLocal() as db:
        for e in read_ledger():
            erase_user(db, uuid.UUID(e["user_id"]))
            db.commit()
        assert db.get(User, uuid.UUID(f["user"]["id"])).full_name == "[erased]"


# ---------------- backup encryption ----------------
def test_backup_crypto_roundtrip_and_tamper_detection(tmp_path):
    from app.ops.crypto import BackupCryptoError, decrypt_file, encrypt_file, load_key, new_key

    key = load_key(new_key())
    src = tmp_path / "plain"
    src.write_bytes(os.urandom(3 * 1024 * 1024 + 17))
    meta = encrypt_file(src, tmp_path / "enc", key)
    assert decrypt_file(tmp_path / "enc", tmp_path / "out", key) == meta["plain_sha256"]
    assert (tmp_path / "out").read_bytes() == src.read_bytes()
    data = bytearray((tmp_path / "enc").read_bytes())
    data[100] ^= 1
    (tmp_path / "bad").write_bytes(bytes(data))
    with pytest.raises(BackupCryptoError):
        decrypt_file(tmp_path / "bad", None, key)
    (tmp_path / "trunc").write_bytes((tmp_path / "enc").read_bytes()[: 12 + 4 + 1024 * 1024 + 16])
    with pytest.raises(BackupCryptoError, match="truncated"):
        decrypt_file(tmp_path / "trunc", None, key)
    with pytest.raises(BackupCryptoError):
        decrypt_file(tmp_path / "enc", None, load_key(base64.b64encode(b"k" * 32).decode()))


# ---------------- weather licensing ----------------
def test_weather_free_tier_and_demo_refused_in_production(monkeypatch):
    from app.services import weather

    s = get_settings()
    monkeypatch.setattr(s, "env", "production")
    for p in ("open-meteo", "demo"):
        with pytest.raises(weather.WeatherUnavailable, match="not permitted"):
            weather.get_weather(9.9, 78.1, p)
    with pytest.raises(weather.WeatherUnavailable, match="no provider"):
        weather.get_weather(9.9, 78.1, "disabled")


def test_weather_customer_endpoint_uses_key_and_hides_it(monkeypatch):
    import httpx

    from app.services import weather

    s = get_settings()
    monkeypatch.setattr(s, "weather_api_key", "KEY-123456")
    seen = {}

    def fake_get(url, params=None, timeout=None):
        seen["url"], seen["params"] = url, params
        req = httpx.Request("GET", url, params=params)
        return httpx.Response(401, request=req)

    monkeypatch.setattr(weather.httpx, "get", fake_get)
    with pytest.raises(weather.WeatherUnavailable) as e:
        weather.get_weather(9.9, 78.1, "open-meteo-customer")
    assert seen["url"].startswith("https://customer-api.open-meteo.com") and seen["params"]["apikey"] == "KEY-123456"
    assert "KEY-123456" not in str(e.value) and "401" in str(e.value)


def test_operator_can_revoke_a_users_sessions(client, make_farmer, monkeypatch):
    import sys as _sys

    from app import cli

    f = make_farmer()
    assert client.get("/api/v1/auth/me", headers=f["headers"]).status_code == 200
    monkeypatch.setattr(_sys, "argv", ["cli", "revoke-sessions", f["user"]["id"]])
    cli.revoke_sessions()
    assert client.get("/api/v1/auth/me", headers=f["headers"]).status_code == 401
    assert client.post("/api/v1/auth/login", json={"phone": f["phone"], "password": "secret-pass-1"}).status_code == 200
    monkeypatch.setattr(_sys, "argv", ["cli", "revoke-sessions", f["user"]["id"], "--deactivate"])
    cli.revoke_sessions()
    assert client.post("/api/v1/auth/login", json={"phone": f["phone"], "password": "secret-pass-1"}).status_code == 401
    with SessionLocal() as db:
        assert db.execute(sa.select(sa.func.count(AuditEvent.seq)).where(
            AuditEvent.action == "user.sessions_revoked_by_operator")).scalar() == 2
