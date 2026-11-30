"""Test fixtures. Tests run against SQLite by default (fast, no services needed) or PostgreSQL when
MC_TEST_DATABASE_URL is set. Jobs run inline with identical retry semantics to the RQ worker."""
from __future__ import annotations

import os
import subprocess
import tempfile
import uuid
from pathlib import Path

import pytest

_TMP = Path(tempfile.mkdtemp(prefix="mc_test_"))
os.environ["MC_ENV"] = "test"
os.environ["MC_JOBS_INLINE"] = "true"
os.environ["MC_STORAGE_ROOT"] = str(_TMP / "storage")
os.environ["MC_WEATHER_PROVIDER"] = "demo"
os.environ["MC_ML_ENABLED"] = "false"
os.environ["MC_DATABASE_URL"] = os.environ.get("MC_TEST_DATABASE_URL", f"sqlite:///{_TMP / 'test.db'}")

import cv2  # noqa: E402
import numpy as np  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.core.config import get_settings  # noqa: E402
from app.core.db import Base, SessionLocal, get_engine, reset_engine  # noqa: E402
from app.core.security import hash_password  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models import FarmAccessGrant, Organisation, User  # noqa: E402
from app.models.enums import OrgKind, Role  # noqa: E402

FIXTURES = _TMP / "fixtures"
FIXTURES.mkdir(exist_ok=True)


@pytest.fixture(autouse=True)
def fresh_db():
    from app.core import ratelimit

    ratelimit.memory_limiter()._hits.clear()
    import shutil

    get_settings.cache_clear()
    # Storage starts empty, like the database. Use the configured root: this module is imported twice
    # (as "conftest" and "tests.conftest"), each import with its own _TMP.
    shutil.rmtree(get_settings().storage_root, ignore_errors=True)
    reset_engine()
    eng = get_engine()
    if eng.dialect.name == "postgresql":
        import sqlalchemy as sa

        with eng.begin() as c:  # also removes objects from older schema versions
            c.execute(sa.text("DROP SCHEMA public CASCADE; CREATE SCHEMA public"))
    else:
        Base.metadata.drop_all(eng)
    Base.metadata.create_all(eng)
    yield
    reset_engine()


@pytest.fixture
def client():
    return TestClient(create_app())


def _phone() -> str:
    return "9" + str(uuid.uuid4().int)[:9]


@pytest.fixture
def make_farmer(client):
    def _make(name="Test Farmer"):
        phone = _phone()
        r = client.post("/api/v1/auth/register", json={
            "phone": phone, "full_name": name, "password": "secret-pass-1", "consent_data_storage": True})
        assert r.status_code == 201, r.text
        tok = r.json()["access_token"]
        h = {"Authorization": f"Bearer {tok}"}
        farm = client.post("/api/v1/farms", headers=h, json={
            "name": f"{name} farm", "village": "Testpatti", "district": "Madurai", "state": "Tamil Nadu",
            "latitude": 9.9252, "longitude": 78.1198}).json()
        return {"headers": h, "farm": farm, "user": r.json()["user"], "phone": phone}
    return _make


@pytest.fixture
def make_staff():
    def _make(role: Role, org_kind: OrgKind | None = None):
        db = SessionLocal()
        org = None
        if org_kind:
            org = Organisation(name=f"{org_kind.value} org {uuid.uuid4().hex[:4]}", kind=org_kind)
            db.add(org)
            db.flush()
        u = User(phone=_phone(), full_name=f"{role.value} user", password_hash=hash_password("staff-pass-1"),
                 role=role, organisation_id=org.id if org else None)
        db.add(u)
        db.commit()
        out = {"id": u.id, "org_id": org.id if org else None, "phone": u.phone}
        db.close()
        return out
    return _make


def login(client, phone, password):
    r = client.post("/api/v1/auth/login", json={"phone": phone, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


def grant(farm_id, org_id, farmer_user_id, **scopes):
    db = SessionLocal()
    db.add(FarmAccessGrant(farm_id=uuid.UUID(farm_id), organisation_id=org_id,
                           granted_by_id=uuid.UUID(farmer_user_id), **scopes))
    db.commit()
    db.close()


@pytest.fixture(scope="session")
def walking_video() -> Path:
    """10 s synthetic test pattern with moving content (ffmpeg testsrc2) — a real decodable H.264 MP4."""
    p = FIXTURES / "walk.mp4"
    if not p.exists():
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=15",
                        "-t", "10", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(p)], check=True)
    return p


@pytest.fixture(scope="session")
def webm_video() -> Path:
    p = FIXTURES / "walk.webm"
    if not p.exists():
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=480x270:rate=15",
                        "-t", "6", "-c:v", "libvpx", "-b:v", "300k", str(p)], check=True)
    return p


@pytest.fixture(scope="session")
def streamed_webm() -> Path:
    """Real Chrome MediaRecorder output (canvas animation recorded in the browser on 2026-11-25).
    Such files carry no duration in the container header."""
    return Path(__file__).parent / "fixtures" / "chrome_mediarecorder_canvas.webm"


@pytest.fixture(scope="session")
def dark_video() -> Path:
    p = FIXTURES / "dark.mp4"
    if not p.exists():
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=black:size=640x360:rate=15",
                        "-t", "8", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(p)], check=True)
    return p


def textured_image(seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    img = np.zeros((480, 640, 3), np.uint8)
    for _ in range(60):
        c = tuple(int(x) for x in rng.integers(0, 255, 3))
        x, y = int(rng.integers(0, 600)), int(rng.integers(0, 440))
        cv2.rectangle(img, (x, y), (x + int(rng.integers(20, 120)), y + int(rng.integers(20, 120))), c, -1)
    return img


@pytest.fixture(scope="session")
def jpeg_a() -> Path:
    p = FIXTURES / "a.jpg"
    cv2.imwrite(str(p), textured_image(1), [cv2.IMWRITE_JPEG_QUALITY, 92])
    return p


@pytest.fixture(scope="session")
def jpeg_a_recompressed() -> Path:
    """Same picture resized + recompressed: different SHA-256, near-identical pHash."""
    p = FIXTURES / "a_small.jpg"
    img = cv2.resize(textured_image(1), (512, 384))
    cv2.imwrite(str(p), img, [cv2.IMWRITE_JPEG_QUALITY, 70])
    return p


@pytest.fixture(scope="session")
def jpeg_b() -> Path:
    p = FIXTURES / "b.jpg"
    cv2.imwrite(str(p), textured_image(2), [cv2.IMWRITE_JPEG_QUALITY, 92])
    return p


def upload_file(client, headers, rec_id, path: Path, kind="video", mime=None, chunk=256 * 1024, **extra):
    data = path.read_bytes()
    mime = mime or ("video/mp4" if path.suffix == ".mp4" else "video/webm" if path.suffix == ".webm" else "image/jpeg")
    slot = client.post(f"/api/v1/recordings/{rec_id}/media", headers=headers, json={
        "kind": kind, "mime_type": mime, "size_bytes": len(data), "filename": path.name, **extra})
    assert slot.status_code == 201, slot.text
    mid = slot.json()["id"]
    for off in range(0, len(data), chunk):
        r = client.put(f"/api/v1/media/{mid}/chunk?offset={off}", headers=headers, content=data[off:off + chunk])
        assert r.status_code == 200, r.text
    return mid, client.post(f"/api/v1/media/{mid}/complete", headers=headers)


def add_animal(client, f, local_id="A1", species="cattle", **kw):
    r = client.post(f"/api/v1/farms/{f['farm']['id']}/animals", headers=f["headers"],
                    json={"local_id": local_id, "species": species, "name": f"Cow {local_id}", **kw})
    assert r.status_code == 201, r.text
    return r.json()


def new_recording(client, f, animal_id, purpose="mobility", **kw):
    r = client.post("/api/v1/recordings", headers=f["headers"],
                    json={"animal_id": animal_id, "purpose": purpose, "consent_storage": True, **kw})
    assert r.status_code == 201, r.text
    return r.json()
